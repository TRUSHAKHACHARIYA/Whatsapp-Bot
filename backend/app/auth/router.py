

import logging
import re
import secrets
from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError
from pydantic import BaseModel, EmailStr, Field

from app.core.config import settings
from app.core.email import send_email
from app.core.utils import utcnow
from app.database.session import get_db
from app.database.models import User, Tenant
from app.auth import service

router = APIRouter(prefix="/auth", tags=["auth"])
logger = logging.getLogger(__name__)


# ─── Schemas ──────────────────────────────────────────────────────────────────

class SignupRequest(BaseModel):
    company_name: str
    owner_name: str
    owner_email: EmailStr
    password: str = Field(min_length=8, max_length=72)

    def derive_slug(self) -> str:
        slug = re.sub(r"[^a-z0-9]", "-", self.company_name.lower())
        slug = re.sub(r"-+", "-", slug).strip("-")
        return slug[:50]


class LoginRequest(BaseModel):
    email: EmailStr
    password: str
    tenant_slug: str


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    user: dict


class RefreshRequest(BaseModel):
    refresh_token: str


class PasswordResetRequest(BaseModel):
    email: EmailStr
    tenant_slug: str


class PasswordResetConfirm(BaseModel):
    token: str
    new_password: str = Field(min_length=8, max_length=72)


# ─── Endpoints ────────────────────────────────────────────────────────────────

@router.post("/signup", status_code=201)
async def signup(payload: SignupRequest, db: AsyncSession = Depends(get_db)):
    slug = payload.derive_slug()
    if not slug:
        raise HTTPException(status_code=400, detail="Company name must contain letters or numbers.")

    try:
        tenant, user = await service.register_tenant(
            db=db,
            company_name=payload.company_name,
            slug=slug,
            owner_name=payload.owner_name,
            owner_email=payload.owner_email,
            password=payload.password,
        )
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=400, detail="Company slug already exists. Try a different company name.")
    except Exception:
        await db.rollback()
        logger.exception("Registration failed")
        raise HTTPException(status_code=500, detail="Registration failed.")

    access_token = service.create_access_token(str(user.id), str(tenant.id), user.role)
    refresh_token = service.create_refresh_token(str(user.id))

    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        user={
            "id": str(user.id),
            "name": user.name,
            "email": user.email,
            "role": user.role,
            "tenant_id": str(tenant.id),
            "tenant_slug": tenant.slug,
            "tenant_name": tenant.name,
        },
    )


@router.post("/login", response_model=TokenResponse)
async def login(payload: LoginRequest, db: AsyncSession = Depends(get_db)):
    user = await service.authenticate_user(db, payload.email, payload.password, payload.tenant_slug)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials or tenant not found.",
        )

    tenant = await db.get(Tenant, user.tenant_id)

    access_token = service.create_access_token(str(user.id), str(user.tenant_id), user.role)
    refresh_token = service.create_refresh_token(str(user.id))

    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        user={
            "id": str(user.id),
            "name": user.name,
            "email": user.email,
            "role": user.role,
            "tenant_id": str(user.tenant_id),
            "tenant_slug": tenant.slug,
            "tenant_name": tenant.name,
        },
    )


@router.post("/refresh", response_model=TokenResponse)
async def refresh_token(payload: RefreshRequest, db: AsyncSession = Depends(get_db)):
    try:
        data = service.decode_token(payload.refresh_token)
        if data.get("type") != "refresh":
            raise ValueError("Not a refresh token")
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired refresh token.")

    result = await db.execute(select(User).where(User.id == data["sub"]))
    user = result.scalar_one_or_none()
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="User not found.")

    new_access = service.create_access_token(str(user.id), str(user.tenant_id), user.role)
    new_refresh = service.create_refresh_token(str(user.id))
    return TokenResponse(access_token=new_access, refresh_token=new_refresh, user={"id": str(user.id)})


@router.post("/password-reset/request")
async def request_password_reset(
    payload: PasswordResetRequest,
    background: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    tenant = await db.scalar(
        select(Tenant).where(Tenant.slug == payload.tenant_slug, Tenant.is_active == True)
    )
    user = await service.get_user_by_email(db, payload.email, tenant.id) if tenant else None

    if user and user.is_active:
        token = secrets.token_urlsafe(32)
        user.reset_token = service.hash_reset_token(token)
        user.reset_token_expires = utcnow() + timedelta(minutes=settings.PASSWORD_RESET_EXPIRE_MINUTES)
        await db.commit()

        link = f"{settings.FRONTEND_URL.rstrip('/')}/reset-password?token={token}"
        # Sent after the response, so timing does not reveal whether the account exists.
        background.add_task(
            send_email,
            user.email,
            f"Reset your {tenant.name} password",
            f"Hi {user.name},\n\n"
            f"Use this link to choose a new password for {tenant.name}:\n{link}\n\n"
            f"It expires in {settings.PASSWORD_RESET_EXPIRE_MINUTES} minutes. "
            "If you didn't ask for this, you can ignore this email.\n",
            tenant,
        )

    # Same answer either way: don't reveal which accounts exist.
    return {"message": "If the email exists, a reset link has been sent."}


@router.post("/password-reset/confirm")
async def confirm_password_reset(payload: PasswordResetConfirm, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(User).where(
            User.reset_token == service.hash_reset_token(payload.token),
            User.reset_token_expires > utcnow(),
        )
    )
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=400, detail="Invalid or expired reset token.")

    user.hashed_password = service.hash_password(payload.new_password)
    user.reset_token = None
    user.reset_token_expires = None
    await db.commit()
    return {"message": "Password updated successfully."}
