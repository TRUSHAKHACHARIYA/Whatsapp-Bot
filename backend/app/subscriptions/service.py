"""Plan limits and what a subscription currently allows."""
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.utils import utcnow
from app.database.models import Subscription, SubscriptionPlan, SubscriptionStatus

PLAN_CONFIG = {
    SubscriptionPlan.STARTER: {
        "name": "Starter",
        "price_monthly": 99900,   # paise (₹999)
        "price_annual": 899900,   # paise (₹8999)
        "max_agents": 2,
        "max_conversations_per_month": 1000,
        "max_whatsapp_numbers": 1,
    },
    SubscriptionPlan.GROWTH: {
        "name": "Growth",
        "price_monthly": 249900,
        "price_annual": 2199900,
        "max_agents": 10,
        "max_conversations_per_month": 10000,
        "max_whatsapp_numbers": 3,
    },
    SubscriptionPlan.ENTERPRISE: {
        "name": "Enterprise",
        "price_monthly": 699900,
        "price_annual": 5999900,
        "max_agents": 999,
        "max_conversations_per_month": 999999,
        "max_whatsapp_numbers": 999,
    },
}

# A renewal charge can take a while to be confirmed.
RENEWAL_GRACE = timedelta(days=3)


def is_usable(sub: Subscription | None) -> bool:
    """Whether paid features work. Workspaces without a record are allowed, as elsewhere."""
    if not sub:
        return True
    if sub.status == SubscriptionStatus.PAST_DUE:
        return False
    if not sub.current_period_end:
        return True
    grace = RENEWAL_GRACE if sub.status == SubscriptionStatus.ACTIVE else timedelta(0)
    return utcnow() < sub.current_period_end + grace


async def tenant_can_broadcast(db: AsyncSession, tenant_id) -> bool:
    return is_usable(
        await db.scalar(select(Subscription).where(Subscription.tenant_id == tenant_id))
    )


def start_paid_period(sub: Subscription, period_end=None) -> None:
    """Begin a paid period on sub.plan and apply that plan's limits."""
    plan = PLAN_CONFIG[sub.plan]
    now = utcnow()
    sub.status = SubscriptionStatus.ACTIVE
    sub.cancelled_at = None
    sub.current_period_start = now
    sub.current_period_end = period_end or now + timedelta(
        days=365 if sub.billing_cycle == "annual" else 30
    )
    sub.max_agents = plan["max_agents"]
    sub.max_conversations_per_month = plan["max_conversations_per_month"]
    sub.max_whatsapp_numbers = plan["max_whatsapp_numbers"]


def apply_pending(sub: Subscription) -> str | None:
    """
    Make the paid-for checkout the live plan. Returns the Razorpay subscription
    it replaces, which must then be cancelled or the customer pays for both.
    """
    replaced = sub.razorpay_subscription_id
    sub.plan = sub.pending_plan
    sub.billing_cycle = sub.pending_billing_cycle or "monthly"
    sub.razorpay_subscription_id = sub.pending_razorpay_subscription_id
    sub.pending_plan = None
    sub.pending_billing_cycle = None
    sub.pending_razorpay_subscription_id = None
    return replaced if replaced != sub.razorpay_subscription_id else None
