"""
DevPilot AI - Outgoing email (password reset and email verification).

Sending runs in a background task so the HTTP response time does not reveal whether an
account exists. If SMTP is not configured, nothing is sent: in development the link is
logged so the flow can be tested locally; in production only a warning is logged.
"""

import logging
import smtplib
import ssl
from email.message import EmailMessage

from .config import settings

logger = logging.getLogger(__name__)


def _send(to_address: str, subject: str, body: str) -> None:
    message = EmailMessage()
    message["From"] = settings.SMTP_FROM
    message["To"] = to_address
    message["Subject"] = subject
    message.set_content(body)

    context = ssl.create_default_context()
    if settings.SMTP_SECURITY == "ssl":
        server: smtplib.SMTP = smtplib.SMTP_SSL(settings.SMTP_HOST, settings.SMTP_PORT, context=context, timeout=15)
    else:
        server = smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15)
    with server:
        if settings.SMTP_SECURITY == "starttls":
            server.starttls(context=context)
        if settings.SMTP_USERNAME:
            server.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD or "")
        server.send_message(message)


def send_email(to_address: str, subject: str, body: str, dev_link: str | None = None) -> None:
    """Send an email, never raising (failures are logged without the message body)."""
    if not settings.email_enabled:
        if not settings.is_production and dev_link:
            logger.warning("SMTP not configured; development link for %s: %s", to_address, dev_link)
        else:
            logger.warning("SMTP not configured; could not send '%s' email.", subject)
        return
    try:
        _send(to_address, subject, body)
    except Exception:
        logger.exception("Failed to send '%s' email", subject)


def send_password_reset_email(to_address: str, token: str) -> None:
    link = f"{settings.PUBLIC_BASE_URL}/reset-password?token={token}"
    body = (
        "Someone (hopefully you) asked to reset the password for your DevPilot AI account.\n\n"
        f"Reset it here (the link expires in {settings.PASSWORD_RESET_TOKEN_MINUTES} minutes and works once):\n"
        f"{link}\n\n"
        "If you didn't ask for this, you can ignore this email; your password won't change."
    )
    send_email(to_address, "Reset your DevPilot AI password", body, dev_link=link)


def send_verification_email(to_address: str, token: str) -> None:
    link = f"{settings.PUBLIC_BASE_URL}/verify-email?token={token}"
    body = (
        "Please confirm your email address for DevPilot AI:\n\n"
        f"{link}\n\n"
        f"This link expires in {settings.EMAIL_VERIFY_TOKEN_HOURS} hours."
    )
    send_email(to_address, "Confirm your DevPilot AI email address", body, dev_link=link)
