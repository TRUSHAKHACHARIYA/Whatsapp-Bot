from pydantic_settings import BaseSettings, SettingsConfigDict

INSECURE_SECRET_KEYS = {"", "change-me-in-production", "CHANGE_THIS_TO_A_LONG_RANDOM_SECRET_KEY"}


class Settings(BaseSettings):
    # App
    APP_NAME: str = "WapiSend"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = False
    SECRET_KEY: str = "change-me-in-production"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24  # 24 hours
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30
    PASSWORD_RESET_EXPIRE_MINUTES: int = 60
    # Public URL of the web app, used for links in emails
    FRONTEND_URL: str = "http://localhost:3000"
    # Day boundaries for charts
    REPORTING_TIMEZONE: str = "Asia/Kolkata"

    # Database
    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/wapisend"
    DATABASE_POOL_SIZE: int = 10
    DATABASE_MAX_OVERFLOW: int = 20

    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"

    # Celery
    CELERY_BROKER_URL: str = "redis://localhost:6379/1"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/2"

    # WhatsApp / Meta
    WHATSAPP_API_URL: str = "https://graph.facebook.com/v19.0"
    WHATSAPP_VERIFY_TOKEN: str = "wapisend_webhook_verify_token"
    WHATSAPP_APP_SECRET: str = ""

    # Razorpay
    RAZORPAY_KEY_ID: str = ""
    RAZORPAY_KEY_SECRET: str = ""
    # Set on the webhook in the Razorpay dashboard; it is not the API key secret
    RAZORPAY_WEBHOOK_SECRET: str = ""
    # Plan ids created in the Razorpay dashboard
    RAZORPAY_PLAN_STARTER_MONTHLY: str = ""
    RAZORPAY_PLAN_STARTER_ANNUAL: str = ""
    RAZORPAY_PLAN_GROWTH_MONTHLY: str = ""
    RAZORPAY_PLAN_GROWTH_ANNUAL: str = ""
    RAZORPAY_PLAN_ENTERPRISE_MONTHLY: str = ""
    RAZORPAY_PLAN_ENTERPRISE_ANNUAL: str = ""

    # Cloudflare R2
    R2_ACCOUNT_ID: str = ""
    R2_ACCESS_KEY: str = ""
    R2_SECRET_KEY: str = ""
    R2_BUCKET_NAME: str = "wapisend-media"

    # Email (SMTP)
    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    EMAIL_FROM: str = "noreply@wapisend.com"

    # CORS
    ALLOWED_ORIGINS: list[str] = ["http://localhost:3000", "https://app.wapisend.com"]

    model_config = SettingsConfigDict(env_file=".env", case_sensitive=True, extra="ignore")


settings = Settings()
