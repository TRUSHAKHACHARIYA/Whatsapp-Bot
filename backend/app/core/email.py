"""
Outbound transactional email (password reset, team invites, billing reminders).
"""
import logging
from email.message import EmailMessage

import aiosmtplib

from app.core.config import settings

logger = logging.getLogger(__name__)


async def send_email(to_email: str, subject: str, html_body: str, text_body: str | None = None) -> bool:
    """
    Send a transactional email. Returns True if sent, False if skipped/failed.
    Never raises — callers (signup/invite/password-reset flows) must not fail
    the request just because an email couldn't go out.
    """
    if not settings.SMTP_USER or not settings.SMTP_PASSWORD:
        logger.warning(f"SMTP not configured — skipping email to {to_email}: {subject}")
        return False

    message = EmailMessage()
    message["From"] = settings.EMAIL_FROM
    message["To"] = to_email
    message["Subject"] = subject
    message.set_content(text_body or _strip_html(html_body))
    message.add_alternative(html_body, subtype="html")

    try:
        await aiosmtplib.send(
            message,
            hostname=settings.SMTP_HOST,
            port=settings.SMTP_PORT,
            username=settings.SMTP_USER,
            password=settings.SMTP_PASSWORD,
            start_tls=True,
        )
        return True
    except Exception as e:
        logger.error(f"Failed to send email to {to_email}: {e}")
        return False


def _strip_html(html: str) -> str:
    import re
    return re.sub(r"<[^>]+>", "", html).strip()


def _email_shell(title: str, body_html: str) -> str:
    return f"""
    <div style="font-family: -apple-system, Helvetica, Arial, sans-serif; max-width: 480px; margin: 0 auto;">
      <div style="background: #25D366; padding: 24px; border-radius: 12px 12px 0 0;">
        <h1 style="color: #fff; font-size: 18px; margin: 0;">WapiSend</h1>
      </div>
      <div style="background: #fff; padding: 24px; border: 1px solid #eee; border-top: none; border-radius: 0 0 12px 12px;">
        <h2 style="font-size: 16px; color: #111; margin-top: 0;">{title}</h2>
        {body_html}
      </div>
    </div>
    """


async def send_password_reset_email(to_email: str, reset_token: str) -> bool:
    link = f"{settings.FRONTEND_URL}/reset-password?token={reset_token}"
    html = _email_shell(
        "Reset your password",
        f"""
        <p style="color:#444; font-size:14px;">We received a request to reset your WapiSend password.
        This link expires in {settings.PASSWORD_RESET_TOKEN_EXPIRE_MINUTES} minutes.</p>
        <p><a href="{link}" style="display:inline-block; background:#25D366; color:#fff; text-decoration:none;
        padding:10px 20px; border-radius:8px; font-size:14px;">Reset Password</a></p>
        <p style="color:#999; font-size:12px;">If you didn't request this, you can safely ignore this email.</p>
        """,
    )
    return await send_email(to_email, "Reset your WapiSend password", html)


async def send_team_invite_email(to_email: str, inviter_name: str, tenant_name: str, tenant_slug: str) -> bool:
    link = f"{settings.FRONTEND_URL}/login?tenant_slug={tenant_slug}"
    html = _email_shell(
        f"You've been added to {tenant_name}",
        f"""
        <p style="color:#444; font-size:14px;">{inviter_name} added you to the <b>{tenant_name}</b> workspace
        on WapiSend. Sign in with the email and password they shared with you to get started.</p>
        <p><a href="{link}" style="display:inline-block; background:#25D366; color:#fff; text-decoration:none;
        padding:10px 20px; border-radius:8px; font-size:14px;">Sign In</a></p>
        <p style="color:#999; font-size:12px;">Workspace: {tenant_slug}</p>
        """,
    )
    return await send_email(to_email, f"You've been added to {tenant_name} on WapiSend", html)


async def send_subscription_expiry_email(to_email: str, tenant_name: str, expires_at) -> bool:
    html = _email_shell(
        "Your subscription is expiring soon",
        f"""
        <p style="color:#444; font-size:14px;">The subscription for <b>{tenant_name}</b> expires on
        <b>{expires_at.strftime('%d %b %Y')}</b>. Renew to avoid any interruption to your WhatsApp automation.</p>
        <p><a href="{settings.FRONTEND_URL}/billing" style="display:inline-block; background:#25D366; color:#fff;
        text-decoration:none; padding:10px 20px; border-radius:8px; font-size:14px;">Manage Billing</a></p>
        """,
    )
    return await send_email(to_email, f"Your WapiSend subscription expires soon", html)
