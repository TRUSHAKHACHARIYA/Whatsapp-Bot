"""
Celery application and all background tasks.
Workers handle campaign broadcasts, scheduled campaigns, archiving received media,
and subscription reminders.
"""

from celery import Celery
from celery.schedules import crontab

from app.core.config import settings

# ─── App ─────────────────────────────────────────────────────────────────────

celery_app = Celery(
    "wapisend",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
    include=[
        "app.core.tasks",
    ],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="Asia/Kolkata",
    enable_utc=True,
    task_track_started=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    # Redis hands an unfinished task to another worker after this long. It must be
    # longer than the biggest broadcast, or that broadcast would run twice.
    broker_transport_options={"visibility_timeout": 12 * 3600},
    task_routes={
        "app.core.tasks.send_campaign_broadcast": {"queue": "campaigns"},
    },
)

# ─── Periodic tasks ──────────────────────────────────────────────────────────

celery_app.conf.beat_schedule = {
    # Run scheduled campaigns every minute
    "check-scheduled-campaigns": {
        "task": "app.core.tasks.check_scheduled_campaigns",
        "schedule": 60.0,  # every 60 seconds
    },
    # Remind owners and expire ended subscriptions at 10am
    "subscription-expiry-reminders": {
        "task": "app.core.tasks.send_subscription_reminders",
        "schedule": crontab(hour=10, minute=0),
    },
}
