from __future__ import annotations

import logging
import os
import smtplib
import ssl
from datetime import UTC, datetime
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import urlparse

logger = logging.getLogger(__name__)


def local_site() -> bool:
    url = os.environ.get("FAIRPLAY_PUBLIC_URL", "http://127.0.0.1:3000")
    return urlparse(url).hostname in {"127.0.0.1", "localhost"}


def available() -> bool:
    return bool(os.environ.get("FAIRPLAY_SMTP_HOST")) or local_site()


def send_recovery(data_dir: Path, to: str, username: str, code: str, minutes: int):
    send(
        data_dir,
        to,
        "Your Odlin recovery code",
        (
            f"Your Odlin username is {username}.\n\n"
            f"To set a new password, enter this code: {code}\n"
            f"It works once and expires in {minutes} minutes.\n\n"
            "If you did not ask for this, ignore this email. Your password has not changed.\n"
        ),
    )


def notify_signup(data_dir: Path, username: str, email: str, method: str, total: int):
    owner = os.environ.get("FAIRPLAY_ADMIN_EMAIL")
    if owner:
        when = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
        send(
            data_dir,
            owner,
            f"New Odlin account: {username}",
            (
                f"Username: {username}\nEmail: {email}\nSigned up with: {method}\n"
                f"When: {when}\nAccounts in total: {total}\n"
            ),
        )


def send(data_dir: Path, to: str, subject: str, body: str):
    if not available():
        logger.warning("Email not sent: FAIRPLAY_SMTP_HOST is not set")
        return
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = (
        os.environ.get("FAIRPLAY_SMTP_FROM") or os.environ.get("FAIRPLAY_SMTP_USER") or "odlin@localhost"
    )
    message["To"] = to
    message.set_content(body)
    host = os.environ.get("FAIRPLAY_SMTP_HOST")
    try:
        if not host:
            runtime = data_dir / "runtime"
            runtime.mkdir(parents=True, exist_ok=True)
            with (runtime / "outbox.log").open("a", encoding="utf-8") as stream:
                stream.write(message.as_string() + "\n")
            return
        port = int(os.environ.get("FAIRPLAY_SMTP_PORT", "587"))
        context = ssl.create_default_context()
        if port == 465:
            server = smtplib.SMTP_SSL(host, port, timeout=20, context=context)
        else:
            server = smtplib.SMTP(host, port, timeout=20)
        with server:
            if port != 465:
                server.starttls(context=context)
            user = os.environ.get("FAIRPLAY_SMTP_USER")
            if user:
                server.login(user, os.environ.get("FAIRPLAY_SMTP_PASSWORD", ""))
            server.send_message(message)
    except (OSError, smtplib.SMTPException):
        logger.exception("Email could not be sent")
