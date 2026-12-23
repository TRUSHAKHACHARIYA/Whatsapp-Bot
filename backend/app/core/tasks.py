"""
All background Celery tasks.
"""
import asyncio
import logging
import mimetypes
from datetime import timedelta
from uuid import UUID

import httpx
from kombu.exceptions import OperationalError
from sqlalchemy import func, or_, select, update

from app.core.celery_app import celery_app
from app.core.utils import utcnow

logger = logging.getLogger(__name__)


def run_async(coro):
    """
    Run a coroutine inside a sync Celery task.

    Each task gets its own event loop, and pooled database connections are tied
    to the loop that opened them, so the pool is emptied before the loop closes.
    Otherwise every second task in a worker process would fail.
    """
    from app.database.session import engine

    async def runner():
        try:
            return await coro
        finally:
            await engine.dispose()

    return asyncio.run(runner())


def enqueue(task, *args) -> bool:
    """Queue a task without blocking the API when the broker is down."""
    try:
        task.apply_async(args=args, retry=False)
        return True
    except OperationalError:
        logger.exception("Could not queue %s", task.name)
        return False


# ─── Campaign broadcast ───────────────────────────────────────────────────────

@celery_app.task(
    bind=True,
    name="app.core.tasks.send_campaign_broadcast",
    max_retries=3,
    default_retry_delay=60,
    acks_late=True,
    reject_on_worker_lost=True,
)
def send_campaign_broadcast(self, campaign_id: str):
    """
    Broadcast a campaign to all audience members.

    Progress is saved per recipient. If the worker dies half-way, the retried
    task carries on with the contacts that have not been messaged yet.
    """
    resuming = self.request.retries > 0 or bool(
        (self.request.delivery_info or {}).get("redelivered")
    )
    try:
        return run_async(broadcast_campaign(UUID(campaign_id), resuming))
    except Exception as exc:
        if self.request.retries >= self.max_retries:
            # Out of retries: leave it resumable from the UI rather than "running" forever.
            run_async(pause_campaign(UUID(campaign_id)))
        raise self.retry(exc=exc)


async def pause_campaign(campaign_id: UUID) -> None:
    from app.database.models import Campaign, CampaignStatus
    from app.database.session import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        await db.execute(
            update(Campaign)
            .where(Campaign.id == campaign_id, Campaign.status == CampaignStatus.RUNNING)
            .values(status=CampaignStatus.PAUSED)
        )
        await db.commit()


async def broadcast_campaign(campaign_id: UUID, resuming: bool = False) -> dict:
    from app.campaigns.service import audience_query, template_payload
    from app.database.models import (
        Campaign, CampaignStatus, Conversation, ConversationStatus,
        Message, MessageDirection, MessageStatus, WhatsAppAccount,
    )
    from app.database.session import AsyncSessionLocal
    from app.subscriptions.service import tenant_can_broadcast
    from app.whatsapp.client import message_id, send_whatsapp_message

    claimable = [CampaignStatus.DRAFT, CampaignStatus.SCHEDULED, CampaignStatus.PAUSED]
    if resuming:
        claimable.append(CampaignStatus.RUNNING)

    async with AsyncSessionLocal() as db:
        # Claim it in one statement: a double click or an overlapping schedule
        # check must not send the campaign twice.
        claimed = await db.execute(
            update(Campaign)
            .where(Campaign.id == campaign_id, Campaign.status.in_(claimable))
            .values(
                status=CampaignStatus.RUNNING,
                started_at=func.coalesce(Campaign.started_at, utcnow()),
            )
        )
        await db.commit()
        if not claimed.rowcount:
            return {"error": "Campaign not found or already sent"}

        campaign = await db.get(Campaign, campaign_id)
        wa_account = await db.scalar(
            select(WhatsAppAccount)
            .where(
                WhatsAppAccount.tenant_id == campaign.tenant_id,
                WhatsAppAccount.is_active == True,
            )
            .order_by(WhatsAppAccount.created_at)
            .limit(1)
        )
        problem = None
        if not wa_account:
            problem = "No WhatsApp account configured"
        elif not await tenant_can_broadcast(db, campaign.tenant_id):
            problem = "Subscription has ended"
        if problem:
            campaign.status = CampaignStatus.PAUSED
            await db.commit()
            return {"error": problem}

        contacts = (
            await db.scalars(audience_query(campaign.tenant_id, campaign.audience_filter))
        ).all()
        already_sent = set(
            await db.scalars(
                select(Conversation.contact_id)
                .join(Message, Message.conversation_id == Conversation.id)
                .where(Message.campaign_id == campaign_id)
            )
        )
        campaign.audience_count = len(contacts)
        await db.commit()

        failed = 0
        for contact in contacts:
            if contact.id in already_sent:
                continue
            try:
                response = await send_whatsapp_message(
                    wa_account.phone_number_id,
                    wa_account.access_token,
                    contact.phone,
                    "template",
                    template_payload(campaign, contact),
                )
            except httpx.HTTPError as exc:
                logger.warning("Campaign %s: send failed for contact %s: %s", campaign_id, contact.id, exc)
                failed += 1
                continue

            # The conversation this message belongs to, so it shows in the inbox
            # and delivery updates can be tracked.
            conversation = await db.scalar(
                select(Conversation)
                .where(
                    Conversation.tenant_id == campaign.tenant_id,
                    Conversation.contact_id == contact.id,
                )
                .order_by(Conversation.created_at)
                .limit(1)
            )
            if not conversation:
                conversation = Conversation(
                    tenant_id=campaign.tenant_id,
                    contact_id=contact.id,
                    whatsapp_account_id=wa_account.id,
                    status=ConversationStatus.BOT,
                    bot_active=True,
                    extra_data={},
                )
                db.add(conversation)
                await db.flush()

            preview = f"[Campaign: {campaign.name}] {campaign.template_name}"
            db.add(Message(
                conversation_id=conversation.id,
                tenant_id=campaign.tenant_id,
                campaign_id=campaign_id,
                direction=MessageDirection.OUTBOUND,
                message_type="template",
                content=preview,
                template_name=campaign.template_name,
                status=MessageStatus.SENT,
                wa_message_id=message_id(response),
            ))
            conversation.last_message_at = utcnow()
            conversation.last_message_preview = preview[:100]
            # Counters are changed in SQL because delivery webhooks update them meanwhile.
            await db.execute(
                update(Campaign)
                .where(Campaign.id == campaign_id)
                .values(sent_count=func.coalesce(Campaign.sent_count, 0) + 1)
                .execution_options(synchronize_session=False)
            )
            await db.commit()

            await asyncio.sleep(0.05)  # stay under WhatsApp's rate limit

        sent = await db.scalar(
            select(func.count(Message.id)).where(Message.campaign_id == campaign_id)
        )
        await db.execute(
            update(Campaign)
            .where(Campaign.id == campaign_id)
            .values(
                failed_count=func.coalesce(Campaign.failed_count, 0) + failed,
                status=CampaignStatus.COMPLETED,
                completed_at=utcnow(),
            )
            .execution_options(synchronize_session=False)
        )
        await db.commit()
        return {
            "campaign_id": str(campaign_id),
            "sent": sent,
            "failed": failed,
            "total": len(contacts),
        }


# ─── Check scheduled campaigns ───────────────────────────────────────────────

@celery_app.task(name="app.core.tasks.check_scheduled_campaigns")
def check_scheduled_campaigns():
    """Check for campaigns that are due to be sent and trigger them."""

    async def _run():
        from app.database.session import AsyncSessionLocal
        from app.database.models import Campaign, CampaignStatus

        async with AsyncSessionLocal() as db:
            return [str(i) for i in await db.scalars(
                select(Campaign.id).where(
                    Campaign.status == CampaignStatus.SCHEDULED,
                    Campaign.scheduled_at <= utcnow(),
                )
            )]

    due = run_async(_run())
    for campaign_id in due:
        enqueue(send_campaign_broadcast, campaign_id)
    return {"triggered": due, "count": len(due)}


# ─── Media archive ───────────────────────────────────────────────────────────

@celery_app.task(
    bind=True, name="app.core.tasks.archive_media", max_retries=3, default_retry_delay=60
)
def archive_media(self, message_id: str):
    """Copy a received attachment to our storage: Meta deletes its copy after 30 days."""

    async def _run():
        from app.core.storage import put_object
        from app.database.models import Conversation, Message, WhatsAppAccount
        from app.database.session import AsyncSessionLocal
        from app.whatsapp.client import download_media

        async with AsyncSessionLocal() as db:
            message = await db.get(Message, UUID(message_id))
            extra = (message.extra_data or {}) if message else {}
            if not extra.get("media_id") or extra.get("storage_key"):
                return
            token = await db.scalar(
                select(WhatsAppAccount.access_token)
                .join(Conversation, Conversation.whatsapp_account_id == WhatsAppAccount.id)
                .where(Conversation.id == message.conversation_id)
            )
            data, mime_type = await download_media(extra["media_id"], token or "")
            extension = mimetypes.guess_extension(mime_type.split(";")[0]) or ""
            key = f"{message.tenant_id}/{message.id}{extension}"
            await put_object(key, data, mime_type)
            message.extra_data = {**extra, "storage_key": key, "mime_type": mime_type}
            await db.commit()

    try:
        run_async(_run())
    except Exception as exc:
        raise self.retry(exc=exc)


# ─── Subscriptions ───────────────────────────────────────────────────────────

@celery_app.task(name="app.core.tasks.send_subscription_reminders")
def send_subscription_reminders():
    """
    Daily: email owners whose access is about to end, and mark expired
    subscriptions as past due. A live monthly/annual plan renews by itself, so
    only trials and cancelled plans get a reminder.
    """
    return run_async(remind_and_expire())


async def remind_and_expire() -> dict:
    from app.core.config import settings
    from app.core.email import send_email
    from app.database.models import Subscription, SubscriptionStatus, Tenant, User, UserRole
    from app.database.session import AsyncSessionLocal
    from app.subscriptions.service import RENEWAL_GRACE

    async with AsyncSessionLocal() as db:
        now = utcnow()
        expired = await db.execute(
            update(Subscription)
            .where(or_(
                (Subscription.status == SubscriptionStatus.TRIALING)
                & (Subscription.current_period_end < now),
                (Subscription.status == SubscriptionStatus.ACTIVE)
                & (Subscription.current_period_end < now - RENEWAL_GRACE),
            ))
            .values(status=SubscriptionStatus.PAST_DUE)
        )
        await db.commit()

        # Exactly one day wide, so the daily run reminds each owner once.
        rows = await db.execute(
            select(Subscription, Tenant, User)
            .join(Tenant, Tenant.id == Subscription.tenant_id)
            .join(User, User.tenant_id == Tenant.id)
            .where(
                Subscription.status.in_([SubscriptionStatus.TRIALING, SubscriptionStatus.CANCELLED]),
                Subscription.current_period_end > now + timedelta(days=2),
                Subscription.current_period_end <= now + timedelta(days=3),
                User.role == UserRole.OWNER,
                User.is_active == True,
            )
        )
        reminded = 0
        for sub, tenant, owner in rows.all():
            what = "free trial" if sub.status == SubscriptionStatus.TRIALING else "plan"
            reminded += await send_email(
                owner.email,
                f"Your {settings.APP_NAME} {what} ends on {sub.current_period_end:%d %b}",
                f"Hi {owner.name},\n\n"
                f"The {what} for {tenant.name} ends on {sub.current_period_end:%d %B %Y}. "
                f"To keep sending campaigns, choose a plan here:\n"
                f"{settings.FRONTEND_URL.rstrip('/')}/billing\n",
            )
        return {"reminded": reminded, "expired": expired.rowcount}
