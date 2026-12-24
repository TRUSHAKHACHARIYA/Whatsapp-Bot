from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Date, case, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.utils import utcnow
from app.database.session import get_db
from app.database.models import (
    Message, Conversation, Lead, Campaign, User,
    MessageDirection, LeadStage, CampaignStatus, ConversationStatus
)
from app.auth.dependencies import get_current_user
from app.core.config import settings

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("/dashboard")
async def dashboard_stats(
    days: int = Query(default=30, ge=1, le=365),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    tenant_id = current_user.tenant_id
    since = utcnow() - timedelta(days=days)

    # Total messages
    msg_result = await db.execute(
        select(func.count(Message.id)).where(
            Message.tenant_id == tenant_id,
            Message.is_internal_note.isnot(True),
            Message.created_at >= since,
        )
    )
    total_messages = msg_result.scalar() or 0

    # Inbound vs outbound
    inbound_result = await db.execute(
        select(func.count(Message.id)).where(
            Message.tenant_id == tenant_id,
            Message.direction == MessageDirection.INBOUND,
            Message.created_at >= since,
        )
    )
    inbound_count = inbound_result.scalar() or 0

    # New leads
    leads_result = await db.execute(
        select(func.count(Lead.id)).where(
            Lead.tenant_id == tenant_id,
            Lead.created_at >= since,
        )
    )
    new_leads = leads_result.scalar() or 0

    # Won leads (scoped to the same period as the rest of the dashboard)
    won_result = await db.execute(
        select(func.count(Lead.id)).where(
            Lead.tenant_id == tenant_id,
            Lead.stage == LeadStage.WON,
            Lead.created_at >= since,
        )
    )
    won_leads = won_result.scalar() or 0

    # Conversion rate, over the same period
    conversion_rate = round((won_leads / new_leads) * 100, 1) if new_leads else 0.0

    # Same figures for the period just before, so the dashboard can show a trend
    before = since - timedelta(days=days)
    previous_messages = await db.scalar(
        select(func.count(Message.id)).where(
            Message.tenant_id == tenant_id,
            Message.is_internal_note.isnot(True),
            Message.created_at >= before,
            Message.created_at < since,
        )
    ) or 0
    previous_leads, previous_won = (await db.execute(
        select(
            func.count(Lead.id),
            func.coalesce(func.sum(case((Lead.stage == LeadStage.WON, 1), else_=0)), 0),
        ).where(Lead.tenant_id == tenant_id, Lead.created_at >= before, Lead.created_at < since)
    )).one()

    # Active campaigns
    active_campaigns_result = await db.execute(
        select(Campaign.status, func.count(Campaign.id))
        .where(
            Campaign.tenant_id == tenant_id,
            Campaign.status.in_([CampaignStatus.RUNNING, CampaignStatus.SCHEDULED]),
        )
        .group_by(Campaign.status)
    )
    campaigns_by_status = dict(active_campaigns_result.tuples().all())
    running_campaigns = campaigns_by_status.get(CampaignStatus.RUNNING, 0)
    scheduled_campaigns = campaigns_by_status.get(CampaignStatus.SCHEDULED, 0)

    # Campaign delivery rollup for the period
    campaign_totals_result = await db.execute(
        select(
            func.coalesce(func.sum(Campaign.sent_count), 0),
            func.coalesce(func.sum(Campaign.delivered_count), 0),
            func.coalesce(func.sum(Campaign.read_count), 0),
            func.coalesce(func.sum(Campaign.failed_count), 0),
        ).where(
            Campaign.tenant_id == tenant_id,
            Campaign.created_at >= since,
        )
    )
    sent_total, delivered_total, read_total, failed_total = campaign_totals_result.one()

    # Conversations by status
    conv_result = await db.execute(
        select(Conversation.status, func.count(Conversation.id))
        .where(Conversation.tenant_id == tenant_id)
        .group_by(Conversation.status)
    )
    conversations_by_status = {row[0]: row[1] for row in conv_result.all()}

    # Bot vs agent handled
    bot_handled = conversations_by_status.get(ConversationStatus.BOT, 0)
    agent_handled = sum(
        conversations_by_status.get(s, 0)
        for s in [ConversationStatus.OPEN, ConversationStatus.ASSIGNED, ConversationStatus.RESOLVED]
    )
    automation_rate = round((bot_handled / max(bot_handled + agent_handled, 1)) * 100, 1)

    return {
        "period_days": days,
        "messages": {
            "total": total_messages,
            "inbound": inbound_count,
            "outbound": total_messages - inbound_count,
        },
        "leads": {
            "new": new_leads,
            "won": won_leads,
            "conversion_rate": conversion_rate,
        },
        "campaigns": {
            "active": running_campaigns + scheduled_campaigns,
            "running": running_campaigns,
            "scheduled": scheduled_campaigns,
            "sent": sent_total,
            "delivered": delivered_total,
            "read": read_total,
            "failed": failed_total,
        },
        "conversations": {
            "bot_handled": bot_handled,
            "agent_handled": agent_handled,
            "automation_rate": automation_rate,
        },
        "previous": {
            "messages": previous_messages,
            "leads": previous_leads,
            "conversion_rate": (
                round((previous_won / previous_leads) * 100, 1) if previous_leads else 0.0
            ),
        },
    }


@router.get("/timeseries")
async def message_timeseries(
    days: int = Query(default=7, ge=1, le=365),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Messages per calendar day, oldest first, including days with none."""
    tz = settings.REPORTING_TIMEZONE
    today = utcnow().astimezone(ZoneInfo(tz)).date()
    first = today - timedelta(days=days - 1)
    day = cast(func.timezone(tz, Message.created_at), Date)

    result = await db.execute(
        select(day, Message.direction, func.count(Message.id))
        .where(
            Message.tenant_id == current_user.tenant_id,
            Message.is_internal_note.isnot(True),
            Message.created_at >= datetime.combine(first, time.min, ZoneInfo(tz)),
        )
        .group_by(day, Message.direction)
    )
    counts = {(d, direction): n for d, direction, n in result.all()}
    return [
        {
            "date": d.isoformat(),
            "inbound": counts.get((d, MessageDirection.INBOUND), 0),
            "outbound": counts.get((d, MessageDirection.OUTBOUND), 0),
        }
        for d in (first + timedelta(days=i) for i in range(days))
    ]


@router.get("/agent-performance")
async def agent_performance(
    days: int = Query(default=30, ge=1, le=90),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    tenant_id = current_user.tenant_id
    since = utcnow() - timedelta(days=days)

    # Conversations assigned per agent — outer join + the date filter in the
    # ON clause (not WHERE) so agents with zero conversations in the period
    # still show up with a count of 0, instead of disappearing entirely.
    result = await db.execute(
        select(User.id, User.name, func.count(Conversation.id).label("chat_count"))
        .outerjoin(
            Conversation,
            (Conversation.assigned_agent_id == User.id) & (Conversation.created_at >= since),
        )
        .where(
            User.tenant_id == tenant_id,
            User.is_active == True,
        )
        .group_by(User.id, User.name)
        .order_by(func.count(Conversation.id).desc())
    )
    rows = result.all()
    return [
        {"agent_id": str(r[0]), "name": r[1], "conversations": r[2]}
        for r in rows
    ]


@router.get("/faq-performance")
async def faq_performance(
    limit: int = 10,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.database.models import FAQ
    result = await db.execute(
        select(FAQ)
        .where(FAQ.tenant_id == current_user.tenant_id, FAQ.is_active == True)
        .order_by(FAQ.hit_count.desc())
        .limit(limit)
    )
    faqs = result.scalars().all()
    return [
        {"id": str(f.id), "question": f.question, "category": f.category, "hits": f.hit_count}
        for f in faqs
    ]
