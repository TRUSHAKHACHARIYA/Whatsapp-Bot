import hashlib
import hmac
import json
import logging
from datetime import timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Query
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.storage import storage_configured
from app.core.utils import normalize_phone, phone_variants, utcnow
from app.chat.ws import manager
from app.core.config import settings
from app.database.session import get_db
from app.database.models import (
    WhatsAppAccount, Contact, Conversation, Message, Campaign,
    ConversationStatus, MessageDirection, MessageStatus, Subscription, User,
)
from app.auth.dependencies import get_current_user, require_admin_or_owner

router = APIRouter(prefix="/whatsapp", tags=["whatsapp"])
logger = logging.getLogger(__name__)


# ─── Webhook verification ─────────────────────────────────────────────────────

@router.get("/webhook")
async def verify_webhook(
    hub_mode: str = Query(alias="hub.mode"),
    hub_verify_token: str = Query(alias="hub.verify_token"),
    hub_challenge: str = Query(alias="hub.challenge"),
):
    if hub_mode == "subscribe" and hmac.compare_digest(hub_verify_token, settings.WHATSAPP_VERIFY_TOKEN):
        try:
            return int(hub_challenge)
        except ValueError:
            raise HTTPException(status_code=403, detail="Verification failed.")
    raise HTTPException(status_code=403, detail="Verification failed.")


def verify_webhook_signature(body: bytes, signature_header: str) -> bool:
    """Verify Meta's X-Hub-Signature-256 HMAC over the raw request body."""
    if not settings.WHATSAPP_APP_SECRET:
        # No app secret configured — only tolerated outside production. Fail closed otherwise.
        if settings.DEBUG:
            logger.warning("WHATSAPP_APP_SECRET is not set; skipping webhook signature verification (DEBUG mode).")
            return True
        logger.error("WHATSAPP_APP_SECRET is not set; rejecting webhook.")
        return False

    if not signature_header or not signature_header.startswith("sha256="):
        return False

    expected = hmac.new(
        settings.WHATSAPP_APP_SECRET.encode(), body, hashlib.sha256
    ).hexdigest()
    received = signature_header.removeprefix("sha256=")
    return hmac.compare_digest(expected, received)


# ─── Webhook receiver ─────────────────────────────────────────────────────────

@router.post("/webhook")
async def receive_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    body = await request.body()

    signature = request.headers.get("X-Hub-Signature-256", "")
    if not verify_webhook_signature(body, signature):
        raise HTTPException(status_code=403, detail="Invalid webhook signature.")

    try:
        payload = json.loads(body)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid JSON.")
    await process_webhook_payload(payload, db)
    return {"status": "ok"}


async def process_webhook_payload(payload: dict, db: AsyncSession):
    """Parse and store incoming WhatsApp messages."""
    updated: set[tuple[str, str]] = set()
    media_messages: list[str] = []

    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            phone_number_id = value.get("metadata", {}).get("phone_number_id")

            wa_account = await db.scalar(
                select(WhatsAppAccount)
                .where(
                    WhatsAppAccount.phone_number_id == phone_number_id,
                    WhatsAppAccount.is_active == True,
                )
                .order_by(WhatsAppAccount.created_at)
                .limit(1)
            )
            if not wa_account:
                continue

            profile_names = {
                c.get("wa_id"): c.get("profile", {}).get("name") for c in value.get("contacts", [])
            }

            for msg in value.get("messages", []):
                message = await handle_incoming_message(
                    msg, wa_account, db, profile_names.get(msg.get("from"))
                )
                if message:
                    updated.add((str(message.tenant_id), str(message.conversation_id)))
                    if (message.extra_data or {}).get("media_id"):
                        media_messages.append(str(message.id))

            for status_update in value.get("statuses", []):
                message = await handle_status_update(status_update, wa_account, db)
                if message:
                    updated.add((str(message.tenant_id), str(message.conversation_id)))

    await db.commit()

    # Only after the commit, so agents who refetch see the new rows.
    for tenant_id, conversation_id in updated:
        await manager.broadcast_to_tenant(
            tenant_id, {"event": "new_message", "conversation_id": conversation_id}
        )
    if media_messages and storage_configured():
        from app.core.tasks import enqueue, archive_media

        for media_message_id in media_messages:
            enqueue(archive_media, media_message_id)


async def is_within_conversation_limit(tenant_id, db: AsyncSession) -> bool:
    """Whether the tenant can still open a new conversation this billing period."""
    sub_result = await db.execute(
        select(Subscription).where(Subscription.tenant_id == tenant_id)
    )
    sub = sub_result.scalar_one_or_none()
    if not sub:
        return True  # no subscription record — fail open, matches agent-limit behavior

    # The allowance is monthly even when the plan is billed yearly.
    month_ago = utcnow() - timedelta(days=30)
    period_start = max(sub.current_period_start or month_ago, month_ago)

    count = await db.scalar(
        select(func.count(Conversation.id)).where(
            Conversation.tenant_id == tenant_id,
            Conversation.created_at >= period_start,
        )
    )
    return (count or 0) < sub.max_conversations_per_month


MEDIA_TYPES = {"image", "document", "audio", "video", "sticker"}
OPT_OUT_WORDS = {"stop", "unsubscribe"}
OPT_IN_WORDS = {"start", "subscribe"}


def parse_message(msg: dict) -> tuple[str, dict]:
    """Return the text of an incoming message and any metadata worth keeping."""
    msg_type = msg.get("type", "text")
    part = msg.get(msg_type) or {}
    if msg_type == "text":
        return part.get("body", ""), {}
    if msg_type == "interactive":
        reply = part.get(part.get("type", "")) or {}
        return reply.get("title", ""), {"reply_id": reply.get("id")}
    if msg_type == "button":  # quick reply on a template message
        return part.get("text", ""), {}
    if msg_type in MEDIA_TYPES:
        return part.get("caption", ""), {
            "media_id": part.get("id"),
            "mime_type": part.get("mime_type"),
            "filename": part.get("filename"),
        }
    if msg_type == "location":
        place = ", ".join(filter(None, [part.get("name"), part.get("address")]))
        return f"📍 {place} ({part.get('latitude')}, {part.get('longitude')})".replace("  ", " "), {}
    return "", {}


async def handle_incoming_message(
    msg: dict,
    wa_account: WhatsAppAccount,
    db: AsyncSession,
    profile_name: str | None = None,
) -> Message | None:
    phone = normalize_phone(msg.get("from"))
    wa_msg_id = msg.get("id")
    msg_type = msg.get("type", "text")
    if not phone or msg_type == "reaction":
        return None

    # Meta redelivers a webhook until it gets a 200, so the same message can arrive twice.
    if wa_msg_id and await db.scalar(
        select(Message.id).where(
            Message.tenant_id == wa_account.tenant_id, Message.wa_message_id == wa_msg_id
        ).limit(1)
    ):
        return None

    contact = await db.scalar(
        select(Contact)
        .where(Contact.tenant_id == wa_account.tenant_id, Contact.phone.in_(phone_variants(phone)))
        .order_by(Contact.created_at)
        .limit(1)
    )
    if not contact:
        contact = Contact(
            tenant_id=wa_account.tenant_id,
            phone=phone,
            name=profile_name,
            source="organic",
        )
        db.add(contact)
        await db.flush()
    elif not contact.name and profile_name:
        contact.name = profile_name

    conversation = await db.scalar(
        select(Conversation)
        .where(
            Conversation.tenant_id == wa_account.tenant_id,
            Conversation.contact_id == contact.id,
        )
        .order_by(Conversation.created_at)
        .limit(1)
    )
    if not conversation:
        if not await is_within_conversation_limit(wa_account.tenant_id, db):
            logger.warning(
                "Tenant %s hit its monthly conversation limit; dropping a new conversation.",
                wa_account.tenant_id,
            )
            return None
        conversation = Conversation(
            tenant_id=wa_account.tenant_id,
            contact_id=contact.id,
            whatsapp_account_id=wa_account.id,
            status=ConversationStatus.BOT,
            bot_active=True,
            extra_data={},
        )
        db.add(conversation)
        await db.flush()
    elif conversation.status == ConversationStatus.RESOLVED:
        # A message on a closed conversation starts a new one: hand it to the bot again.
        conversation.status = ConversationStatus.BOT
        conversation.bot_active = True
        conversation.assigned_agent_id = None
        conversation.extra_data = {}

    # Reply through the number the customer last wrote to.
    conversation.whatsapp_account_id = wa_account.id

    content, extra = parse_message(msg)
    message = Message(
        conversation_id=conversation.id,
        tenant_id=wa_account.tenant_id,
        direction=MessageDirection.INBOUND,
        message_type=msg_type,
        content=content,
        wa_message_id=wa_msg_id,
        status=MessageStatus.DELIVERED,
        extra_data=extra,
        created_at=utcnow(),
    )
    db.add(message)
    await db.flush()

    conversation.last_message_at = message.created_at
    conversation.last_message_preview = (content or f"[{msg_type}]")[:100]
    conversation.unread_count = (conversation.unread_count or 0) + 1

    from app.bot.engine import process_message, reply_text

    word = content.strip().lower()
    if word in OPT_OUT_WORDS:
        contact.opted_out = True
        await reply_text(
            conversation, contact, wa_account, db,
            "You won't receive any more broadcasts from us. Reply START to opt back in.",
        )
    elif contact.opted_out and word in OPT_IN_WORDS:
        contact.opted_out = False
        await reply_text(
            conversation, contact, wa_account, db, "Welcome back! You'll receive our updates again."
        )
    elif conversation.bot_active and content:
        await process_message(
            content, conversation, contact, wa_account, db, reply_id=extra.get("reply_id")
        )
    return message


STATUS_RANK = {MessageStatus.SENT: 0, MessageStatus.DELIVERED: 1, MessageStatus.READ: 2}


async def handle_status_update(
    status_update: dict, wa_account: WhatsAppAccount, db: AsyncSession
) -> Message | None:
    try:
        new_status = MessageStatus(status_update.get("status"))
    except ValueError:
        return None

    message = await db.scalar(
        select(Message)
        .where(
            Message.tenant_id == wa_account.tenant_id,
            Message.wa_message_id == status_update.get("id"),
        )
        .limit(1)
        .with_for_update()
    )
    # Updates can repeat or arrive out of order; each step must count only once.
    if not message or message.status == MessageStatus.FAILED:
        return None
    old_status = message.status
    if new_status != MessageStatus.FAILED and STATUS_RANK[new_status] <= STATUS_RANK[old_status]:
        return None

    message.status = new_status
    if new_status == MessageStatus.FAILED:
        errors = status_update.get("errors") or [{}]
        message.extra_data = {**(message.extra_data or {}), "error": errors[0].get("title")}

    if message.campaign_id:
        # "read" can arrive without a "delivered" before it
        if new_status == MessageStatus.READ and old_status == MessageStatus.SENT:
            await bump_campaign_status_count(message.campaign_id, MessageStatus.DELIVERED, db)
        await bump_campaign_status_count(message.campaign_id, new_status, db)
    return message


async def bump_campaign_status_count(campaign_id, status: MessageStatus, db: AsyncSession):
    """Roll a delivery-status webhook update up into the campaign's counters."""
    field = {
        MessageStatus.DELIVERED: "delivered_count",
        MessageStatus.READ: "read_count",
        MessageStatus.FAILED: "failed_count",
    }.get(status)
    if not field:
        return
    # In SQL rather than on the object: the worker updates the same row concurrently.
    column = getattr(Campaign, field)
    await db.execute(
        update(Campaign)
        .where(Campaign.id == campaign_id)
        .values({field: func.coalesce(column, 0) + 1})
        .execution_options(synchronize_session=False)
    )


# ─── CRUD endpoints for WhatsApp accounts ─────────────────────────────────────

class WhatsAppAccountCreate(BaseModel):
    phone_number: str
    phone_number_id: str
    waba_id: str
    access_token: str
    display_name: str | None = None


@router.post("/accounts", status_code=201)
async def create_whatsapp_account(
    payload: WhatsAppAccountCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin_or_owner),
):
    sub_result = await db.execute(
        select(Subscription).where(Subscription.tenant_id == current_user.tenant_id)
    )
    sub = sub_result.scalar_one_or_none()

    count_result = await db.execute(
        select(WhatsAppAccount).where(
            WhatsAppAccount.tenant_id == current_user.tenant_id,
            WhatsAppAccount.is_active == True,
        )
    )
    current_count = len(count_result.scalars().all())

    if sub and current_count >= sub.max_whatsapp_numbers:
        raise HTTPException(
            status_code=403,
            detail=f"WhatsApp number limit reached ({sub.max_whatsapp_numbers}). Please upgrade your plan.",
        )

    # Incoming webhooks are routed by this id alone, so it can only belong to one workspace.
    if await db.scalar(
        select(WhatsAppAccount.id).where(
            WhatsAppAccount.phone_number_id == payload.phone_number_id,
            WhatsAppAccount.is_active == True,
        ).limit(1)
    ):
        raise HTTPException(status_code=400, detail="This WhatsApp number is already connected.")

    account = WhatsAppAccount(
        tenant_id=current_user.tenant_id,
        **payload.model_dump(),
    )
    db.add(account)
    await db.commit()
    await db.refresh(account)
    return {"id": str(account.id), "phone_number": account.phone_number}


@router.get("/accounts")
async def list_whatsapp_accounts(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(WhatsAppAccount).where(
            WhatsAppAccount.tenant_id == current_user.tenant_id,
            WhatsAppAccount.is_active == True,
        )
    )
    accounts = result.scalars().all()
    return [
        {"id": str(a.id), "phone_number": a.phone_number, "display_name": a.display_name}
        for a in accounts
    ]


@router.delete("/accounts/{account_id}", status_code=204)
async def disconnect_whatsapp_account(
    account_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin_or_owner),
):
    """Disconnect a number. The row stays so existing conversations keep their history."""
    account = await db.get(WhatsAppAccount, account_id)
    if not account or account.tenant_id != current_user.tenant_id:
        raise HTTPException(status_code=404, detail="WhatsApp account not found.")
    account.is_active = False
    account.access_token = ""
    await db.commit()
