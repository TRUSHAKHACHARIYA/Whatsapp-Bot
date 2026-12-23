from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import AwareDatetime, BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_db
from app.database.models import Campaign, CampaignStatus, LeadStage, Message, User
from app.auth.dependencies import get_current_user, require_admin_or_owner
from app.campaigns.service import audience_query
from app.core.tasks import enqueue, send_campaign_broadcast
from app.core.utils import utcnow
from app.subscriptions.service import tenant_can_broadcast

router = APIRouter(prefix="/campaigns", tags=["campaigns"])


# ─── Schemas ──────────────────────────────────────────────────────────────────

class AudienceFilter(BaseModel):
    tags: list[str] = []
    lead_stages: list[LeadStage] = []


class CampaignCreate(BaseModel):
    name: str
    template_name: str
    template_language: str = "en"
    # Values for {{1}}, {{2}}… {{name}}, {{phone}} and {{city}} are filled in per contact.
    template_variables: list[str] = []
    audience_filter: AudienceFilter = AudienceFilter()
    scheduled_at: Optional[AwareDatetime] = None


class CampaignUpdate(BaseModel):
    name: Optional[str] = None
    template_name: Optional[str] = None
    template_language: Optional[str] = None
    template_variables: Optional[list[str]] = None
    scheduled_at: Optional[AwareDatetime] = None
    audience_filter: Optional[AudienceFilter] = None


async def check_can_broadcast(db: AsyncSession, tenant_id) -> None:
    if not await tenant_can_broadcast(db, tenant_id):
        raise HTTPException(
            status_code=402, detail="Your trial or plan has ended. Choose a plan to send campaigns."
        )


# ─── Endpoints ────────────────────────────────────────────────────────────────

@router.get("/")
async def list_campaigns(
    status: Optional[CampaignStatus] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = select(Campaign).where(Campaign.tenant_id == current_user.tenant_id).order_by(Campaign.created_at.desc())
    if status:
        query = query.where(Campaign.status == status)

    result = await db.execute(query)
    campaigns = result.scalars().all()
    return [
        {
            "id": str(c.id),
            "name": c.name,
            "template_name": c.template_name,
            "template_language": c.template_language,
            "template_variables": c.template_variables,
            "audience_filter": c.audience_filter,
            "status": c.status,
            "audience_count": c.audience_count,
            "sent_count": c.sent_count,
            "delivered_count": c.delivered_count,
            "read_count": c.read_count,
            "failed_count": c.failed_count,
            "scheduled_at": c.scheduled_at.isoformat() if c.scheduled_at else None,
            "created_at": c.created_at.isoformat(),
        }
        for c in campaigns
    ]


@router.post("/", status_code=201)
async def create_campaign(
    payload: CampaignCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin_or_owner),
):
    if payload.scheduled_at:
        await check_can_broadcast(db, current_user.tenant_id)
        if payload.scheduled_at <= utcnow():
            raise HTTPException(status_code=422, detail="Choose a time in the future.")
    campaign = Campaign(
        tenant_id=current_user.tenant_id,
        **payload.model_dump(exclude={"audience_filter"}),
        audience_filter=payload.audience_filter.model_dump(mode="json"),
        status=CampaignStatus.SCHEDULED if payload.scheduled_at else CampaignStatus.DRAFT,
    )
    db.add(campaign)
    await db.commit()
    await db.refresh(campaign)
    return {"id": str(campaign.id), "status": campaign.status}


@router.post("/audience-preview")
async def preview_audience(
    payload: AudienceFilter,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """How many contacts a filter reaches right now."""
    query = audience_query(current_user.tenant_id, payload.model_dump(mode="json"))
    return {"count": await db.scalar(select(func.count()).select_from(query.subquery()))}


SENDABLE = (CampaignStatus.DRAFT, CampaignStatus.SCHEDULED, CampaignStatus.PAUSED)


@router.post("/{campaign_id}/send")
async def send_campaign(
    campaign_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin_or_owner),
):
    campaign = await db.get(Campaign, campaign_id)
    if not campaign or campaign.tenant_id != current_user.tenant_id:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    if campaign.status not in SENDABLE:
        raise HTTPException(status_code=400, detail=f"Cannot send a {campaign.status.value} campaign.")
    await check_can_broadcast(db, current_user.tenant_id)

    # Hand off to the Celery worker — a broadcast can be thousands of contacts,
    # which shouldn't run inline in the API's event loop.
    if not enqueue(send_campaign_broadcast, str(campaign_id)):
        raise HTTPException(status_code=503, detail="The sending queue is unavailable. Please try again.")
    return {"message": "Campaign broadcast queued.", "campaign_id": str(campaign_id)}


@router.post("/{campaign_id}/unschedule")
async def unschedule_campaign(
    campaign_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin_or_owner),
):
    """Turn a scheduled campaign back into a draft."""
    # One statement, so it cannot race the worker picking the campaign up.
    result = await db.execute(
        update(Campaign)
        .where(
            Campaign.id == campaign_id,
            Campaign.tenant_id == current_user.tenant_id,
            Campaign.status == CampaignStatus.SCHEDULED,
        )
        .values(status=CampaignStatus.DRAFT, scheduled_at=None)
    )
    await db.commit()
    if not result.rowcount:
        raise HTTPException(status_code=400, detail="This campaign is not scheduled.")
    return {"message": "Campaign moved back to drafts."}


@router.patch("/{campaign_id}")
async def update_campaign(
    campaign_id: UUID,
    payload: CampaignUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin_or_owner),
):
    campaign = await db.get(Campaign, campaign_id)
    if not campaign or campaign.tenant_id != current_user.tenant_id:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    if campaign.status != CampaignStatus.DRAFT:
        raise HTTPException(status_code=400, detail="Only draft campaigns can be edited.")
    if payload.scheduled_at:
        await check_can_broadcast(db, current_user.tenant_id)
        if payload.scheduled_at <= utcnow():
            raise HTTPException(status_code=422, detail="Choose a time in the future.")
        campaign.status = CampaignStatus.SCHEDULED

    changes = payload.model_dump(exclude_none=True, exclude={"audience_filter"})
    if payload.audience_filter:
        changes["audience_filter"] = payload.audience_filter.model_dump(mode="json")
    for field, value in changes.items():
        setattr(campaign, field, value)

    await db.commit()
    return {"id": str(campaign.id)}


@router.delete("/{campaign_id}", status_code=204)
async def delete_campaign(
    campaign_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin_or_owner),
):
    campaign = await db.get(Campaign, campaign_id)
    if not campaign or campaign.tenant_id != current_user.tenant_id:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    if campaign.status == CampaignStatus.RUNNING:
        raise HTTPException(status_code=400, detail="This campaign is being sent right now.")
    # The messages stay in the inbox; they just no longer point at a campaign.
    await db.execute(
        update(Message).where(Message.campaign_id == campaign_id).values(campaign_id=None)
    )
    await db.delete(campaign)
    await db.commit()
