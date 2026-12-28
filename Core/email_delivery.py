"""Email delivery for password recovery codes, using standard SMTP.

Set these environment variables to turn on email delivery:
    BANK_APP_SMTP_HOST      SMTP server, for example smtp.gmail.com
    BANK_APP_SMTP_PORT      port, default 587 (STARTTLS); use 465 for SSL
    BANK_APP_SMTP_USER      user name for the server
    BANK_APP_SMTP_PASSWORD  password or app password
    BANK_APP_SMTP_FROM      sender address, default is the user name

When BANK_APP_SMTP_HOST is not set, the app shows the recovery code on screen
instead. No extra Python package is needed: smtplib is in the standard library.
"""

import os
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage

from .errors import ValidationError

SMTP_TIMEOUT_SECONDS = 10


@dataclass(frozen=True)
class EmailSettings:
    host: str = ""
    port: int = 587
    user: str = ""
    password: str = ""
    sender: str = ""

    @property
    def configured(self) -> bool:
        return bool(self.host)


def email_settings_from_env(environ=None) -> EmailSettings:
    """Read the SMTP settings from the environment (or a given mapping)."""
    env = os.environ if environ is None else environ
    host = (env.get("BANK_APP_SMTP_HOST") or "").strip()
    user = (env.get("BANK_APP_SMTP_USER") or "").strip()
    password = env.get("BANK_APP_SMTP_PASSWORD") or ""
    sender = (env.get("BANK_APP_SMTP_FROM") or user).strip()
    try:
        port = int(env.get("BANK_APP_SMTP_PORT") or 587)
    except (TypeError, ValueError):
        port = 587
    return EmailSettings(host=host, port=port, user=user, password=password, sender=sender)


def build_recovery_email(sender: str, to_email: str, code: str, ttl_hours: int = 24) -> EmailMessage:
    """Build the recovery email message."""
    message = EmailMessage()
    if sender:
        message["From"] = sender
    message["To"] = to_email
    message["Subject"] = "My Bank - password recovery code"
    message.set_content(
        "Hello,\n\n"
        f"Your My Bank recovery code is: {code}\n\n"
        f"The code is valid for {ttl_hours} hours and can be used one time.\n"
        "If you did not ask to reset your password, ignore this email.\n"
    )
    return message


def send_recovery_code(
    settings: EmailSettings,
    to_email: str,
    code: str,
    *,
    ttl_hours: int = 24,
    smtp_factory=None,
) -> None:
    """Send the recovery code by email. Raise ValidationError if sending fails.

    `smtp_factory` is for tests: a callable with the same arguments as
    smtplib.SMTP that returns an SMTP-like object.
    """
    if not settings.configured:
        raise ValidationError("Email delivery is not set up.")

    message = build_recovery_email(settings.sender, to_email, code, ttl_hours)
    if smtp_factory is not None:
        smtp_class = smtp_factory
    else:
        smtp_class = smtplib.SMTP_SSL if settings.port == 465 else smtplib.SMTP

    try:
        client = smtp_class(settings.host, settings.port, timeout=SMTP_TIMEOUT_SECONDS)
    except (OSError, smtplib.SMTPException) as error:
        raise ValidationError(f"Could not connect to the email server ({error}).") from None

    try:
        client.ehlo()
        if settings.port != 465 and client.has_extn("starttls"):
            client.starttls(context=ssl.create_default_context())
            client.ehlo()
        if settings.user:
            client.login(settings.user, settings.password)
        client.send_message(message)
    except (OSError, smtplib.SMTPException) as error:
        raise ValidationError(f"The email server did not accept the message ({error}).") from None
    finally:
        try:
            client.quit()
        except (OSError, smtplib.SMTPException):
            pass
