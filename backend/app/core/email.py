"""Outgoing email over SMTP."""
import asyncio
import logging
import smtplib
from email.message import EmailMessage
from email.utils import formataddr

from app.core.config import settings

logger = logging.getLogger(__name__)


def email_configured() -> bool:
    return bool(settings.SMTP_HOST and settings.SMTP_USER and settings.SMTP_PASSWORD)


def _send(msg: EmailMessage) -> None:
    if settings.SMTP_PORT == 465:
        with smtplib.SMTP_SSL(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as smtp:
            smtp.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
            smtp.send_message(msg)
        return
    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as smtp:
        smtp.starttls()
        smtp.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
        smtp.send_message(msg)


def _one_line(value: str | None) -> str:
    return " ".join((value or "").split())


async def send_email(to: str, subject: str, body: str, tenant=None) -> bool:
    """
    Send a plain-text email and report whether it went out. Never raises.

    A tenant's branding is applied as display name and Reply-To. The envelope
    address stays EMAIL_FROM, because sending from a domain this server is not
    authorised for would fail SPF/DMARC.
    """
    if not email_configured():
        logger.warning("SMTP is not configured; email %r was not sent.", subject)
        return False

    msg = EmailMessage()
    from_name = _one_line(getattr(tenant, "email_from_name", None)) or settings.APP_NAME
    msg["From"] = formataddr((from_name, settings.EMAIL_FROM))
    msg["To"] = to
    msg["Subject"] = _one_line(subject)
    reply_to = _one_line(getattr(tenant, "email_from_address", None))
    if reply_to:
        msg["Reply-To"] = reply_to
    msg.set_content(body)

    try:
        await asyncio.to_thread(_send, msg)
        return True
    except Exception:
        logger.exception("Failed to send email %r", subject)
        return False
