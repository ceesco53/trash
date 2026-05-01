#!/usr/bin/env python3
"""Send SMS notifications to subscribers via Twilio."""
from __future__ import annotations

import os

TWILIO_SID   = os.getenv("TWILIO_ACCOUNT_SID", "")
TWILIO_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
TWILIO_FROM  = os.getenv("TWILIO_FROM_NUMBER", "")

BASE_URL = os.getenv("BASE_URL", "http://localhost:8080")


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


def send_welcome(phone: str) -> None:
    msg = (
        "You're subscribed to Craven County solid waste reminders. "
        "Reply STOP to unsubscribe."
    )
    try:
        send_sms(phone, msg)
        print(f"[notify] welcome sms -> {phone}")
    except Exception as exc:
        print(f"[notify] welcome sms failed ({phone}): {exc}")


def dispatch(phone: str, token: str, subject: str, body: str) -> None:
    unsub_url = f"{BASE_URL}/unsubscribe?token={token}"
    trailer = f"\nStop: {unsub_url}"
    full = f"{subject}\n{body}"
    sms_body = full if len(full) + len(trailer) <= 160 else full[: 160 - len(trailer)]
    try:
        send_sms(phone, sms_body + trailer)
        print(f"[notify] sms -> {phone}")
    except Exception as exc:
        print(f"[notify] sms failed ({phone}): {exc}")
