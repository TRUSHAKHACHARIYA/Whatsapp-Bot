import asyncio
import hashlib
import hmac
import json
import logging
from datetime import datetime, timezone
from typing import Literal

import razorpay
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.utils import utcnow
from app.core.config import settings
from app.database.session import get_db
from app.database.models import Subscription, SubscriptionPlan, SubscriptionStatus, Tenant, User
from app.auth.dependencies import get_current_user, require_owner
from app.subscriptions.service import PLAN_CONFIG, apply_pending, is_usable, start_paid_period

router = APIRouter(prefix="/subscriptions", tags=["subscriptions"])
logger = logging.getLogger(__name__)

def get_razorpay_client():
    if not (settings.RAZORPAY_KEY_ID and settings.RAZORPAY_KEY_SECRET):
        raise HTTPException(status_code=503, detail="Billing is not set up on this server yet.")
    return razorpay.Client(auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))


class CreateSubscriptionPayload(BaseModel):
    plan: SubscriptionPlan
    billing_cycle: Literal["monthly", "annual"] = "monthly"


class VerifyPaymentPayload(BaseModel):
    razorpay_payment_id: str
    razorpay_subscription_id: str
    razorpay_signature: str


@router.get("/me")
async def get_my_subscription(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Subscription).where(Subscription.tenant_id == current_user.tenant_id)
    )
    sub = result.scalar_one_or_none()
    if not sub:
        raise HTTPException(status_code=404, detail="No subscription found.")

    plan_cfg = PLAN_CONFIG.get(sub.plan, {})
    return {
        "id": str(sub.id),
        "plan": sub.plan,
        "status": sub.status,
        "is_usable": is_usable(sub),
        "billing_cycle": sub.billing_cycle,
        "plan_name": plan_cfg.get("name"),
        "max_agents": sub.max_agents,
        "max_conversations_per_month": sub.max_conversations_per_month,
        "max_whatsapp_numbers": sub.max_whatsapp_numbers,
        "current_period_start": sub.current_period_start.isoformat() if sub.current_period_start else None,
        "current_period_end": sub.current_period_end.isoformat() if sub.current_period_end else None,
        "razorpay_subscription_id": sub.razorpay_subscription_id,
        "cancelled_at": sub.cancelled_at.isoformat() if sub.cancelled_at else None,
    }


@router.get("/plans")
async def list_plans():
    """Public endpoint returning all plan details."""
    return [
        {
            "id": plan.value,
            "name": cfg["name"],
            "price_monthly": cfg["price_monthly"] // 100,
            "price_annual": cfg["price_annual"] // 100,
            "max_agents": cfg["max_agents"],
            "max_conversations_per_month": cfg["max_conversations_per_month"],
            "max_whatsapp_numbers": cfg["max_whatsapp_numbers"],
        }
        for plan, cfg in PLAN_CONFIG.items()
    ]


async def cancel_replaced(subscription_id: str | None) -> None:
    """Stop the plan an upgrade replaced. Failure is logged for manual follow-up."""
    if not subscription_id:
        return
    try:
        client = get_razorpay_client()
        await asyncio.to_thread(client.subscription.cancel, subscription_id, {"cancel_at_cycle_end": 0})
    except Exception:
        logger.exception(
            "Could not cancel replaced Razorpay subscription %s; cancel it in the dashboard "
            "or the customer is billed twice.", subscription_id,
        )


@router.post("/create")
async def create_subscription(
    payload: CreateSubscriptionPayload,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_owner),
):
    """Start a Razorpay checkout. The current plan stays until the payment is confirmed."""
    plan_id = getattr(settings, f"RAZORPAY_PLAN_{payload.plan.value}_{payload.billing_cycle}".upper())
    client = get_razorpay_client()
    if not plan_id:
        raise HTTPException(status_code=503, detail="This plan is not available for purchase yet.")

    sub = await db.scalar(select(Subscription).where(Subscription.tenant_id == current_user.tenant_id))
    if not sub:
        sub = Subscription(tenant_id=current_user.tenant_id)
        db.add(sub)

    try:
        if not sub.razorpay_customer_id:
            tenant = await db.get(Tenant, current_user.tenant_id)
            customer = await asyncio.to_thread(client.customer.create, {
                "name": tenant.name,
                "email": current_user.email,
                "fail_existing": "0",  # return the customer if it exists already
            })
            sub.razorpay_customer_id = customer["id"]

        rz_sub = await asyncio.to_thread(client.subscription.create, {
            "plan_id": plan_id,
            "customer_notify": 1,
            "total_count": 12 if payload.billing_cycle == "monthly" else 1,
            "quantity": 1,
        })
    except Exception:
        logger.exception("Razorpay checkout failed")
        raise HTTPException(status_code=502, detail="Could not start the payment. Please try again.")

    sub.pending_plan = payload.plan
    sub.pending_billing_cycle = payload.billing_cycle
    sub.pending_razorpay_subscription_id = rz_sub["id"]
    await db.commit()

    return {
        "razorpay_subscription_id": rz_sub["id"],
        "razorpay_key_id": settings.RAZORPAY_KEY_ID,
        "plan": payload.plan,
    }


@router.post("/verify-payment")
async def verify_payment(
    payload: VerifyPaymentPayload,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Verify Razorpay payment signature and activate subscription."""
    if not settings.RAZORPAY_KEY_SECRET:
        raise HTTPException(status_code=503, detail="Billing is not set up on this server yet.")
    generated = hmac.new(
        settings.RAZORPAY_KEY_SECRET.encode(),
        f"{payload.razorpay_payment_id}|{payload.razorpay_subscription_id}".encode(),
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(generated, payload.razorpay_signature):
        raise HTTPException(status_code=400, detail="Payment signature verification failed.")

    sub = await db.scalar(
        select(Subscription)
        .where(Subscription.tenant_id == current_user.tenant_id)
        .with_for_update()
    )
    if not sub:
        raise HTTPException(status_code=404, detail="Subscription not found.")

    # A valid signature only proves that *some* subscription was paid. It has to be the
    # one this workspace is checking out, or an old payment could unlock any plan.
    if sub.pending_razorpay_subscription_id == payload.razorpay_subscription_id:
        replaced = apply_pending(sub)
        start_paid_period(sub)
        await db.commit()
        await cancel_replaced(replaced)
    elif sub.razorpay_subscription_id != payload.razorpay_subscription_id:
        raise HTTPException(status_code=400, detail="This payment does not match your checkout.")
    # else: the webhook got here first and the plan is already live

    return {"status": sub.status, "plan": sub.plan}


@router.post("/cancel")
async def cancel_subscription(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_owner),
):
    sub = await db.scalar(select(Subscription).where(Subscription.tenant_id == current_user.tenant_id))
    if not sub or not sub.razorpay_subscription_id or sub.status == SubscriptionStatus.CANCELLED:
        raise HTTPException(status_code=404, detail="No active subscription found.")

    client = get_razorpay_client()
    try:
        await asyncio.to_thread(
            client.subscription.cancel, sub.razorpay_subscription_id, {"cancel_at_cycle_end": 1}
        )
    except Exception:
        logger.exception("Razorpay cancellation failed")
        raise HTTPException(status_code=502, detail="Could not cancel right now. Please try again.")

    sub.status = SubscriptionStatus.CANCELLED
    sub.cancelled_at = utcnow()
    await db.commit()
    return {"message": "Subscription cancelled. Access continues until period end."}


@router.post("/webhook")
async def razorpay_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    """Handle Razorpay subscription webhooks."""
    # Without a secret the HMAC key would be empty and anyone could sign a request.
    if not settings.RAZORPAY_WEBHOOK_SECRET:
        logger.error("RAZORPAY_WEBHOOK_SECRET is not set; rejecting webhook.")
        raise HTTPException(status_code=503, detail="Billing webhook is not configured.")

    body = await request.body()
    expected = hmac.new(settings.RAZORPAY_WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, request.headers.get("X-Razorpay-Signature", "")):
        raise HTTPException(status_code=400, detail="Invalid webhook signature.")

    event = json.loads(body)
    event_type = event.get("event") or ""
    entity = event.get("payload", {}).get("subscription", {}).get("entity") or {}
    if not event_type.startswith("subscription.") or not entity.get("id"):
        return {"status": "ignored"}

    sub = await db.scalar(
        select(Subscription)
        .where(or_(
            Subscription.razorpay_subscription_id == entity["id"],
            Subscription.pending_razorpay_subscription_id == entity["id"],
        ))
        .with_for_update()
    )
    if not sub:  # e.g. the old plan after an upgrade
        return {"status": "ignored"}

    is_pending = sub.pending_razorpay_subscription_id == entity["id"]
    replaced = None

    if event_type in ("subscription.activated", "subscription.charged"):
        if is_pending:
            replaced = apply_pending(sub)
        end = entity.get("current_end")
        start_paid_period(sub, datetime.fromtimestamp(end, timezone.utc) if end else None)
    elif is_pending:
        pass  # an abandoned checkout must not affect the live plan
    elif event_type in ("subscription.cancelled", "subscription.completed"):
        sub.status = SubscriptionStatus.CANCELLED
        sub.cancelled_at = sub.cancelled_at or utcnow()
    elif event_type == "subscription.halted":  # every retry of the charge failed
        sub.status = SubscriptionStatus.PAST_DUE

    await db.commit()
    await cancel_replaced(replaced)
    return {"status": "ok"}
