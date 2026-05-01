#!/usr/bin/env python3
"""Simple HTTP frontend for Craven County solid waste schedule."""

from __future__ import annotations

from dotenv import load_dotenv
load_dotenv()

import datetime as dt
import re
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Optional

import scrape
import subscribers
import notify

PORT = 8080
CACHE_TTL = 21600  # seconds

_cache_lock = threading.Lock()
_cache_data: Optional[dict] = None
_cache_time: float = 0


def fetch_data() -> dict:
    global _cache_data, _cache_time
    now = time.monotonic()
    with _cache_lock:
        if _cache_data is not None and (now - _cache_time) < CACHE_TTL:
            return _cache_data

    try:
        value, x, y, _ = scrape.find_address_point(scrape.ADDRESS)
        trash_day = scrape.query_trash_day(x, y)
        trash_next = scrape.next_date_for_weekday(trash_day)
        recycle_weekday, recycle_next, recycle_attrs = scrape.query_recycling_info(x, y)
        if recycle_next is None:
            if not recycle_weekday:
                raise RuntimeError("No recycling data")
            recycle_next = scrape.next_date_for_weekday(recycle_weekday)

        sites = scrape.fetch_convenience_sites()
        import math
        best = None
        best_dist_ft = float("inf")
        for feat in sites:
            geom = feat.get("geometry") or {}
            sx, sy = geom.get("x"), geom.get("y")
            if sx is None or sy is None:
                continue
            d = math.hypot(float(sx) - x, float(sy) - y)
            if d < best_dist_ft:
                best_dist_ft = d
                best = feat

        site_attrs = (best or {}).get("attributes") or {}
        site_name = scrape.best_site_label(site_attrs) if best else "Unknown"
        site_dist = scrape.feet_to_miles(best_dist_ft) if best else 0.0
        site_hrs = (site_attrs.get("CONSITEHRS") or "").strip()
        site_phn = (site_attrs.get("CONSITEPHN") or "").strip()

        result = {
            "address": value,
            "trash_day": trash_day,
            "trash_next": trash_next,
            "recycle_weekday": recycle_weekday,
            "recycle_next": recycle_next,
            "site_name": site_name,
            "site_dist_mi": site_dist,
            "site_hrs": site_hrs,
            "site_phn": site_phn,
            "fetched_at": dt.datetime.now(),
            "error": None,
        }
    except Exception as e:
        result = {"error": str(e), "fetched_at": dt.datetime.now()}

    with _cache_lock:
        _cache_data = result
        _cache_time = time.monotonic()

    return result


def normalize_phone(raw: str) -> Optional[str]:
    """Convert common US phone formats to E.164 (+1XXXXXXXXXX)."""
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 10:
        return f"+1{digits}"
    if len(digits) == 11 and digits.startswith("1"):
        return f"+{digits}"
    return None


# --- Scheduled notification jobs ---

def _send_monday_recycling() -> None:
    print("[scheduler] Sending Monday recycling notifications...")
    data = fetch_data()
    if data.get("error"):
        print(f"[scheduler] Skipping — fetch error: {data['error']}")
        return
    recycle_next: dt.date = data["recycle_next"]
    subject = f"Recycling Pickup: {recycle_next:%A, %b %d}"
    body = (
        f"Your next recycling pickup is on {recycle_next:%A, %B %d, %Y}.\n"
        f"Put your bins out the night before!"
    )
    for sub in subscribers.get_all():
        notify.dispatch(sub["email"], sub["phone"], sub["token"], subject, body)


def _send_wednesday_trash() -> None:
    print("[scheduler] Sending Wednesday trash notifications...")
    data = fetch_data()
    if data.get("error"):
        print(f"[scheduler] Skipping — fetch error: {data['error']}")
        return
    trash_next: dt.date = data["trash_next"]
    subject = f"Trash Day Reminder: {trash_next:%A, %b %d}"
    body = (
        f"Reminder: Your trash pickup is on {trash_next:%A, %B %d, %Y}.\n"
        f"Don't forget to put your bins out!"
    )
    for sub in subscribers.get_all():
        notify.dispatch(sub["email"], sub["phone"], sub["token"], subject, body)


# --- HTML helpers ---

_SUBSCRIBE_SECTION = """
<section class="subscribe-section">
  <h2>&#128276; Get Reminders</h2>
  <p>Receive a recycling update every <strong>Monday at 10&nbsp;AM</strong>
     and a trash reminder every <strong>Wednesday at 2&nbsp;PM</strong> EST
     — by email or text.</p>
  <form class="subscribe-form" method="post" action="/subscribe" id="sub-form">
    <div class="field-row">
      <input type="email" name="email" id="sub-email"
             placeholder="your@email.com" autocomplete="email">
      <input type="tel" name="phone" id="sub-phone"
             placeholder="(910) 555-1234" autocomplete="tel">
    </div>
    <button type="submit">Subscribe</button>
    <p class="form-note">Enter at least one. Unsubscribe anytime via the link in each message.</p>
  </form>
</section>
<script>
  document.getElementById('sub-form').addEventListener('submit', function(e) {
    var email = document.getElementById('sub-email').value.trim();
    var phone = document.getElementById('sub-phone').value.trim();
    if (!email && !phone) {
      e.preventDefault();
      alert('Please enter at least an email address or a phone number.');
    }
  });
</script>"""

_CSS = """
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: #f0f4f8;
      color: #2d3748;
      min-height: 100vh;
      padding: 2rem 1rem;
    }
    header { text-align: center; margin-bottom: 2rem; }
    header h1 { font-size: 2rem; color: #1a365d; }
    header p { color: #718096; margin-top: .4rem; }
    .address {
      text-align: center;
      margin-bottom: 1.5rem;
      color: #4a5568;
      font-size: 1.05rem;
    }
    .cards {
      display: flex;
      flex-wrap: wrap;
      gap: 1.5rem;
      justify-content: center;
      max-width: 960px;
      margin: 0 auto 1.5rem;
    }
    .card {
      background: #fff;
      border-radius: 12px;
      padding: 2rem 1.5rem;
      text-align: center;
      flex: 1 1 260px;
      max-width: 300px;
      box-shadow: 0 2px 12px rgba(0,0,0,.08);
    }
    .card.error {
      background: #fff5f5;
      border: 1px solid #fc8181;
      color: #c53030;
      max-width: 600px;
      margin: 0 auto;
    }
    .card.trash   { border-top: 4px solid #4299e1; }
    .card.recycle { border-top: 4px solid #48bb78; }
    .card.center  { border-top: 4px solid #ed8936; }
    .icon { font-size: 2.5rem; margin-bottom: .75rem; }
    .card h2 { font-size: 1.1rem; color: #4a5568; margin-bottom: .75rem; }
    .day  { font-size: 1.3rem; font-weight: 700; color: #2d3748; }
    .date { font-size: 1rem; color: #718096; margin-top: .3rem; }
    .away { font-size: .95rem; font-weight: 600; color: #e53e3e; margin-top: .4rem; }
    .detail { font-size: .85rem; color: #718096; margin-top: .3rem; }
    .updated { text-align: center; font-size: .8rem; color: #a0aec0; margin-top: 1rem; }
    /* Subscribe section */
    .subscribe-section {
      max-width: 560px;
      margin: 2.5rem auto 0;
      background: #fff;
      border-radius: 12px;
      padding: 2rem 1.5rem;
      box-shadow: 0 2px 12px rgba(0,0,0,.08);
      text-align: center;
    }
    .subscribe-section h2 { font-size: 1.3rem; color: #1a365d; margin-bottom: .6rem; }
    .subscribe-section > p { color: #4a5568; font-size: .95rem; margin-bottom: 1.2rem; line-height: 1.5; }
    .field-row {
      display: flex;
      flex-wrap: wrap;
      gap: .75rem;
      justify-content: center;
      margin-bottom: .75rem;
    }
    .field-row input {
      flex: 1 1 200px;
      max-width: 220px;
      padding: .55rem .75rem;
      border: 1px solid #cbd5e0;
      border-radius: 8px;
      font-size: .95rem;
      outline: none;
    }
    .field-row input:focus { border-color: #3182ce; box-shadow: 0 0 0 2px rgba(49,130,206,.25); }
    .subscribe-section button {
      background: #3182ce;
      color: #fff;
      border: none;
      border-radius: 8px;
      padding: .6rem 2rem;
      font-size: 1rem;
      cursor: pointer;
      transition: background .15s;
    }
    .subscribe-section button:hover { background: #2b6cb0; }
    .form-note { margin-top: .75rem; font-size: .8rem; color: #a0aec0; }
    /* Result pages */
    .result-card {
      max-width: 480px;
      margin: 0 auto;
      background: #fff;
      border-radius: 12px;
      padding: 2.5rem 2rem;
      box-shadow: 0 2px 12px rgba(0,0,0,.08);
      text-align: center;
    }
    .result-card h2 { font-size: 1.5rem; color: #1a365d; margin-bottom: 1rem; }
    .result-card p { color: #4a5568; line-height: 1.6; margin-top: .75rem; }
    .result-card a { color: #3182ce; }
    @media (max-width: 600px) {
      .card { max-width: 100%; }
      .field-row input { max-width: 100%; }
    }"""

_HTML_HEADER = """  <header>
    <h1>Craven County Solid Waste</h1>
    <p>Pickup schedule &amp; convenience centers</p>
  </header>"""


def _page(body: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Craven County Solid Waste</title>
  <style>{_CSS}
  </style>
</head>
<body>
{_HTML_HEADER}
{body}
</body>
</html>"""


def render_page(data: dict) -> str:
    today = dt.date.today()

    def days_away(d: Optional[dt.date]) -> str:
        if d is None:
            return ""
        delta = (d - today).days
        if delta == 0:
            return "today!"
        if delta == 1:
            return "tomorrow"
        return f"in {delta} days"

    if data.get("error"):
        main = f"""
  <div class="card error" style="max-width:600px;margin:0 auto">
    <h2>Error fetching schedule</h2>
    <p>{data['error']}</p>
  </div>"""
    else:
        trash_next: dt.date = data["trash_next"]
        recycle_next: dt.date = data["recycle_next"]
        fetched: dt.datetime = data["fetched_at"]

        site_extra = ""
        if data["site_hrs"]:
            site_extra += f'<p class="detail">Hours: {data["site_hrs"]}</p>'
        if data["site_phn"]:
            site_extra += f'<p class="detail">Phone: {data["site_phn"]}</p>'

        main = f"""
  <p class="address">Schedule for <strong>{data['address']}</strong></p>
  <div class="cards">
    <div class="card trash">
      <div class="icon">&#128465;</div>
      <h2>Trash Pickup</h2>
      <p class="day">{data['trash_day']}</p>
      <p class="date">{trash_next:%A, %b %d, %Y}</p>
      <p class="away">{days_away(trash_next)}</p>
    </div>
    <div class="card recycle">
      <div class="icon">&#9851;</div>
      <h2>Recycling Pickup</h2>
      {'<p class="day">' + data['recycle_weekday'] + ' (zone)</p>' if data['recycle_weekday'] else ''}
      <p class="date">{recycle_next:%A, %b %d, %Y}</p>
      <p class="away">{days_away(recycle_next)}</p>
    </div>
    <div class="card center">
      <div class="icon">&#127987;</div>
      <h2>Nearest Convenience Center</h2>
      <p class="day">{data['site_name']}</p>
      <p class="date">{data['site_dist_mi']:.2f} mi away</p>
      {site_extra}
    </div>
  </div>
  <p class="updated">Updated {fetched:%H:%M:%S} &mdash; refreshes every 6 hours</p>"""

    return _page(main + _SUBSCRIBE_SECTION)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        if self.path == "/health":
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"ok")
            return

        if self.path.startswith("/unsubscribe"):
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            token = (qs.get("token") or [""])[0]
            if token and subscribers.remove_subscriber(token):
                body = """
  <div class="result-card">
    <h2>&#10003; Unsubscribed</h2>
    <p>You have been removed from all reminders.</p>
    <p><a href="/">Subscribe again</a> anytime.</p>
  </div>"""
            else:
                body = """
  <div class="result-card">
    <h2>Link not found</h2>
    <p>This unsubscribe link is invalid or was already used.</p>
    <p><a href="/">Go home</a></p>
  </div>"""
            self._send_html(_page(body))
            return

        data = fetch_data()
        self._send_html(render_page(data))

    def do_POST(self):
        if self.path != "/subscribe":
            self.send_response(404)
            self.end_headers()
            return

        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length).decode()
        params = urllib.parse.parse_qs(raw)

        email_raw = (params.get("email") or [""])[0].strip()
        phone_raw = (params.get("phone") or [""])[0].strip()

        email = email_raw if "@" in email_raw else ""
        phone = normalize_phone(phone_raw) if phone_raw else ""

        if not email and not phone:
            body = """
  <div class="result-card">
    <h2>&#9888; Missing info</h2>
    <p>Please enter a valid email address or phone number.</p>
    <p><a href="/">&#8592; Try again</a></p>
  </div>"""
        elif phone_raw and not phone:
            body = """
  <div class="result-card">
    <h2>&#9888; Invalid phone number</h2>
    <p>Please enter a 10-digit US number, e.g. <strong>(910) 555-1234</strong>.</p>
    <p><a href="/">&#8592; Try again</a></p>
  </div>"""
        else:
            token = subscribers.add_subscriber(email or None, phone or None)
            channels = []
            if email:
                channels.append(f"<strong>{email}</strong>")
            if phone:
                channels.append(f"<strong>{phone}</strong>")
            channels_str = " and ".join(channels)
            body = f"""
  <div class="result-card">
    <h2>&#127881; You're subscribed!</h2>
    <p>Reminders will be sent to {channels_str}.</p>
    <p>Recycling updates arrive <strong>Monday at 10&nbsp;AM</strong> and
       trash reminders on <strong>Wednesday at 2&nbsp;PM</strong>&nbsp;EST.</p>
    <p><a href="/">&#8592; Back to schedule</a></p>
  </div>"""

        self._send_html(_page(body))

    def _send_html(self, html: str) -> None:
        data = html.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    import pytz
    from apscheduler.schedulers.background import BackgroundScheduler
    from apscheduler.triggers.cron import CronTrigger

    subscribers.init_db()

    _EST = pytz.timezone("America/New_York")
    _scheduler = BackgroundScheduler(timezone=_EST)
    _scheduler.add_job(
        _send_monday_recycling,
        CronTrigger(day_of_week="mon", hour=10, minute=0, timezone=_EST),
        id="monday_recycling",
    )
    _scheduler.add_job(
        _send_wednesday_trash,
        CronTrigger(day_of_week="wed", hour=14, minute=0, timezone=_EST),
        id="wednesday_trash",
    )
    _scheduler.start()
    print("[scheduler] Jobs scheduled: Monday 10 AM (recycling), Wednesday 2 PM (trash) EST")

    threading.Thread(target=fetch_data, daemon=True).start()
    server = HTTPServer(("0.0.0.0", PORT), Handler)
    print(f"Listening on :{PORT}")
    server.serve_forever()
