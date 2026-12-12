"""Send a message by Gmail (free, standard library only).

Needs in .env: GMAIL_ADDRESS and GMAIL_APP_PASSWORD (a 16-character "app password", not your
normal password). ALERT_EMAIL_TO is optional; without it you email yourself.
"""
from __future__ import annotations

import os
import smtplib
import ssl
from email.message import EmailMessage
from typing import Callable, Optional

from alerts.common import ApiError

HOST, PORT = "smtp.gmail.com", 465          # TLS from the first byte


def email_sender() -> Optional[Callable[[str], None]]:
    """A function that sends one message, or None if Gmail is not configured.
    The first line of the message becomes the subject."""
    address = os.environ.get("GMAIL_ADDRESS", "").strip()
    password = os.environ.get("GMAIL_APP_PASSWORD", "").replace(" ", "")   # Google shows it in groups
    if not address or not password:
        return None
    to = os.environ.get("ALERT_EMAIL_TO", "").strip() or address

    def send(text: str) -> None:
        subject, _, body = text.partition("\n")
        if body.strip():
            subject = f"{subject}: {len(body.strip().splitlines())} line(s)"
        message = EmailMessage()
        message["From"], message["To"], message["Subject"] = address, to, subject
        message.set_content(text)
        try:
            with smtplib.SMTP_SSL(HOST, PORT, context=ssl.create_default_context(), timeout=60) as smtp:
                smtp.login(address, password)
                smtp.send_message(message)
        except smtplib.SMTPAuthenticationError:
            raise ApiError("Gmail refused the login: check GMAIL_ADDRESS and GMAIL_APP_PASSWORD") from None
        except (smtplib.SMTPException, OSError) as exc:
            raise ApiError(f"email failed: {type(exc).__name__}") from None
    return send
