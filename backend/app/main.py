import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings, INSECURE_SECRET_KEYS
from app.auth.router import router as auth_router
from app.whatsapp.router import router as whatsapp_router
from app.whatsapp.contacts_router import router as contacts_router
from app.whatsapp.templates_router import router as templates_router
from app.leads.router import router as leads_router
from app.campaigns.router import router as campaigns_router
from app.analytics.router import router as analytics_router
from app.chat.router import router as chat_router
from app.faq.router import router as faq_router
from app.forms.router import router as forms_router
from app.tenants.router import router as tenants_router
from app.subscriptions.router import router as subscriptions_router
from app.bot.router import router as bot_router

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # The schema is owned by Alembic (python scripts/migrate.py), not created here.
    if settings.SECRET_KEY in INSECURE_SECRET_KEYS and not settings.DEBUG:
        raise RuntimeError(
            "SECRET_KEY is missing or still the published example value. Anyone could forge "
            "logins with it. Set a long random value, e.g. `openssl rand -hex 32`."
        )
    logger.info("%s started, v%s", settings.APP_NAME, settings.APP_VERSION)
    yield


app = FastAPI(
    lifespan=lifespan,
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="Multi-tenant WhatsApp Business SaaS Platform",
    docs_url="/api/docs" if settings.DEBUG else None,
    redoc_url="/api/redoc" if settings.DEBUG else None,
)

# ─── Middleware ────────────────────────────────────────────────────────────────

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ─── Routers ──────────────────────────────────────────────────────────────────

API_PREFIX = "/api"

app.include_router(auth_router, prefix=API_PREFIX)
app.include_router(whatsapp_router, prefix=API_PREFIX)
app.include_router(contacts_router, prefix=API_PREFIX)
app.include_router(templates_router, prefix=API_PREFIX)
app.include_router(leads_router, prefix=API_PREFIX)
app.include_router(campaigns_router, prefix=API_PREFIX)
app.include_router(analytics_router, prefix=API_PREFIX)
app.include_router(chat_router, prefix=API_PREFIX)
app.include_router(faq_router, prefix=API_PREFIX)
app.include_router(forms_router, prefix=API_PREFIX)
app.include_router(tenants_router, prefix=API_PREFIX)
app.include_router(subscriptions_router, prefix=API_PREFIX)
app.include_router(bot_router, prefix=API_PREFIX)


# ─── Health check ─────────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    return {"status": "ok", "version": settings.APP_VERSION}
