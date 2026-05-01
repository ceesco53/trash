#!/usr/bin/env python3
"""Send email and SMS notifications to subscribers."""
from __future__ import annotations

import os
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Optional

SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASS = os.getenv("SMTP_PASS", "")
SMTP_FROM = os.getenv("SMTP_FROM", "") or SMTP_USER

TWILIO_SID   = os.getenv("TWILIO_ACCOUNT_SID", "")
TWILIO_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
TWILIO_FROM  = os.getenv("TWILIO_FROM_NUMBER", "")

BASE_URL = os.getenv("BASE_URL", "http://localhost:8080")


def send_email(to: str, subject: str, body: str) -> None:
    if not SMTP_USER or not SMTP_PASS:
        print(f"[notify] SMTP not configured — skipping email to {to}")
        return
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = SMTP_FROM
    msg["To"] = to
    msg.attach(MIMEText(body, "plain"))
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as smtp:
        smtp.ehlo()
        smtp.starttls()
        smtp.login(SMTP_USER, SMTP_PASS)
        smtp.sendmail(SMTP_FROM, to, msg.as_string())


def send_sms(to: str, body: str) -> None:
    if not all([TWILIO_SID, TWILIO_TOKEN, TWILIO_FROM]):
        print(f"[notify] Twilio not configured — skipping SMS to {to}")
        return
    try:
        from twilio.rest import Client  # type: ignore
        Client(TWILIO_SID, TWILIO_TOKEN).messages.create(
            body=body, from_=TWILIO_FROM, to=to
        )
    except ImportError:
        print("[notify] twilio package not installed; pip install twilio to enable SMS")


def dispatch(
    email: Optional[str],
    phone: Optional[str],
    token: str,
    subject: str,
    body: str,
) -> None:
    unsub_url = f"{BASE_URL}/unsubscribe?token={token}"
    if email:
        try:
            send_email(email, subject, body + f"\n\nUnsubscribe: {unsub_url}")
            print(f"[notify] email -> {email}")
        except Exception as exc:
            print(f"[notify] email failed ({email}): {exc}")
    if phone:
        trailer = f"\nStop: {unsub_url}"
        sms_body = body if len(body) + len(trailer) <= 160 else body[: 160 - len(trailer)]
        try:
            send_sms(phone, sms_body + trailer)
            print(f"[notify] sms -> {phone}")
        except Exception as exc:
            print(f"[notify] sms failed ({phone}): {exc}")
