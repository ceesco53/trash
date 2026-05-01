#!/usr/bin/env python3
"""
Craven County Solid Waste notifier (Craven County, NC)
- Finds address point for "" using ArcGIS MapServer Find (layer 1)
- Gets trash pickup weekday from layer 2 polygon (field: Day) and computes next date
- Gets recycling next pickup date from layer 3 polygon (fields: NextService/1/2) with fallback to C_Day weekday
- Finds nearest convenience center from layer 0 points
- Sends summary to Discord webhook

Backed by ArcGIS REST MapServer:
https://gis.cravencountync.gov/arcgis/rest/services/Solid_Waste/Solid_Waste/MapServer

Layers (as used by this script):
0 = convenience_sites
1 = Address_Points
2 = Trash_Pickup_Areas
3 = Recycle_Day_Areas
"""

from __future__ import annotations

import os
import sys
import json
import math
import datetime as dt
from typing import Any, Dict, Optional, Tuple, List

import requests


# --- Config ---
MAPSERVER = "https://gis.cravencountync.gov/arcgis/rest/services/Solid_Waste/Solid_Waste/MapServer"
SR_WKID = 2264  # Native SR for this MapServer (NC State Plane feet)

ADDRESS = os.getenv("CRAVEN_ADDRESS", "")
DISCORD_WEBHOOK = os.getenv("DISCORD_WEBHOOK", "0") == 1
# --- Output control ---
POST_TO_WEBHOOK = os.getenv("TRASH_POST_WEBHOOK", "0") == "1"

TIMEOUT = 25


# --- Helpers ---
def arcgis_get(url: str, params: Dict[str, Any]) -> Dict[str, Any]:
    params = {**params, "f": "json"}
    r = requests.get(url, params=params, timeout=TIMEOUT)
    r.raise_for_status()
    data = r.json()
    if "error" in data:
        raise RuntimeError(f"ArcGIS error: {data['error']}")
    return data


def send_discord(webhook: str, content: str) -> None:
    r = requests.post(webhook, json={"content": content}, timeout=TIMEOUT)
    r.raise_for_status()


def feet_to_miles(feet: float) -> float:
    return feet / 5280.0


def next_date_for_weekday(day_name: str, today: Optional[dt.date] = None) -> dt.date:
    """
    Returns the next occurrence of the weekday (including today if it matches).
    """
    if today is None:
        today = dt.date.today()

    lookup = {
        "monday": 0,
        "tuesday": 1,
        "wednesday": 2,
        "thursday": 3,
        "friday": 4,
        "saturday": 5,
        "sunday": 6,
    }
    d = lookup.get(day_name.strip().lower())
    if d is None:
        raise ValueError(f"Unrecognized weekday: {day_name}")

    delta = (d - today.weekday()) % 7
    return today + dt.timedelta(days=delta)


def best_site_label(attrs: Dict[str, Any]) -> str:
    """
    Craven convenience_sites layer fields (observed):
      - CONSITENAM: site name (e.g., "Sanders Lane")
      - CONSITEADD: street address (e.g., "121 Sanders Ln")
      - CONSITEHRS: hours
      - CONSITEPHN: phone
      - CONSITENUM / OBJECTID: numeric IDs (avoid)
      - CONSITEPID: internal code (avoid)
    """

    name = (attrs.get("CONSITENAM") or "").strip()
    addr = (attrs.get("CONSITEADD") or "").strip()
    hrs = (attrs.get("CONSITEHRS") or "").strip()
    phn = (attrs.get("CONSITEPHN") or "").strip()

    # Prefer Name — Address
    if name and addr:
        return f"{name} — {addr}"
    if name:
        return name
    if addr:
        return addr

    # Fallback: pick something human, explicitly skipping IDs/codes
    skip_keys = {
        "CONSITENUM", "CONSITEPID", "OBJECTID", "GlobalID", "WASTE_URL",
        "FID", "ID", "PID", "GLOBALID"
    }
    for k, v in attrs.items():
        if k in skip_keys:
            continue
        if v in (None, "", 0):
            continue
        s = str(v).strip()
        if not s:
            continue
        # Skip values that look like pure IDs/codes
        if s.isdigit():
            continue
        return s

    return "Convenience Center"


# --- ArcGIS specific ---
def find_address_point(address: str) -> Tuple[str, float, float, Dict[str, Any]]:
    """
    MapServer /find on layer 1 (Address_Points).
    Returns (display_text, x, y, attributes) in SR_WKID (2264).
    """
    url = f"{MAPSERVER}/find"
    data = arcgis_get(
        url,
        {
            "searchText": address,
            "contains": "true",
            "layers": "1",
            "returnGeometry": "true",
            "sr": str(SR_WKID),  # /find uses 'sr'
        },
    )

    results = data.get("results") or []
    if not results:
        raise RuntimeError(f"No address match found for: {address}")

    candidates = [r for r in results if (r.get("geometry") or {}).get("x") is not None]
    if not candidates:
        raise RuntimeError("Find returned results but none had geometry.")

    def score_key(item: Dict[str, Any]) -> Tuple[int, int]:
        val = (item.get("value") or "").lower()
        exact = 1 if address.lower() in val else 0
        scr = int(item.get("score") or 0)
        return (exact, scr)

    best = sorted(candidates, key=score_key, reverse=True)[0]
    geom = best.get("geometry") or {}
    x = geom.get("x")
    y = geom.get("y")
    if x is None or y is None:
        raise RuntimeError(f"Missing geometry on best result: {geom}")

    value = best.get("value") or address
    attrs = best.get("attributes") or {}
    return value, float(x), float(y), attrs


def query_trash_day(x: float, y: float) -> str:
    """
    Layer 2 (Trash_Pickup_Areas): field 'Day'
    """
    url = f"{MAPSERVER}/2/query"
    point_geom = {"x": x, "y": y, "spatialReference": {"wkid": SR_WKID}}

    data = arcgis_get(
        url,
        {
            "where": "1=1",
            "geometry": json.dumps(point_geom),
            "geometryType": "esriGeometryPoint",
            "inSR": str(SR_WKID),
            "spatialRel": "esriSpatialRelIntersects",
            "outFields": "Day",
            "returnGeometry": "false",
            "resultRecordCount": 1,
        },
    )

    feats = data.get("features") or []
    if not feats:
        raise RuntimeError(f"No trash polygon match for point {x},{y}")

    attrs = feats[0].get("attributes") or {}
    day = attrs.get("Day")
    if not day:
        raise RuntimeError(f"Trash layer did not return 'Day'. Attributes: {attrs}")

    return str(day).strip()


def parse_service_date(value):
    """
    Parse ArcGIS NextService* values.
    Handles:
      - epoch milliseconds
      - epoch seconds
      - common string date formats
    Returns datetime.date or None.
    """
    import datetime as dt

    if value is None or value == "":
        return None

    # Epoch milliseconds or seconds
    if isinstance(value, (int, float)):
        try:
            if value > 10_000_000_000:  # ms
                return dt.datetime.utcfromtimestamp(value / 1000).date()
            if value > 1_000_000_000:   # seconds
                return dt.datetime.utcfromtimestamp(value).date()
        except Exception:
            return None

    # Numeric timestamp as string
    s = str(value).strip()
    if s.isdigit():
        try:
            return parse_service_date(int(s))
        except Exception:
            pass

    # Common string formats
    for fmt in ("%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d", "%Y/%m/%d"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            continue

    return None


def query_recycling_info(x: float, y: float) -> Tuple[Optional[str], Optional[dt.date], Dict[str, Any]]:
    """
    Layer 3 (Recycle_Day_Areas):
      - C_Day (weekday)
      - NextService / NextService1 / NextService2 (date-ish)
    Returns (weekday_or_none, next_date_or_none, raw_attributes)
    """
    url = f"{MAPSERVER}/3/query"
    point_geom = {"x": x, "y": y, "spatialReference": {"wkid": SR_WKID}}

    data = arcgis_get(
        url,
        {
            "where": "1=1",
            "geometry": json.dumps(point_geom),
            "geometryType": "esriGeometryPoint",
            "inSR": str(SR_WKID),
            "spatialRel": "esriSpatialRelIntersects",
            "outFields": "C_Day,NextService,NextService1,NextService2",
            "returnGeometry": "false",
            "resultRecordCount": 1,
        },
    )

    feats = data.get("features") or []
    if not feats:
        raise RuntimeError(f"No recycling polygon match for point {x},{y}")

    attrs = feats[0].get("attributes") or {}

    c_day = attrs.get("C_Day")
    weekday = str(c_day).strip() if c_day not in (None, "") else None

    today = dt.date.today()
    candidates = [
        parse_service_date(attrs.get("NextService")),
        parse_service_date(attrs.get("NextService1")),
        parse_service_date(attrs.get("NextService2")),
    ]
    candidates = [d for d in candidates if d is not None and d >= today]
    next_service = min(candidates) if candidates else None

    return weekday, next_service, attrs


def fetch_convenience_sites() -> List[Dict[str, Any]]:
    """
    Layer 0 (convenience_sites): points
    """
    url = f"{MAPSERVER}/0/query"
    data = arcgis_get(
        url,
        {
            "where": "1=1",
            "outFields": "*",
            "returnGeometry": "true",
            "outSR": str(SR_WKID),
        },
    )
    return data.get("features") or []


# --- Main ---
def main() -> int:
    value, x, y, _addr_attrs = find_address_point(ADDRESS)

    # Trash: weekday -> next date
    trash_day = query_trash_day(x, y)
    trash_next = next_date_for_weekday(trash_day)

    # Recycling: prefer NextService* (real next date), else fallback to weekday
    recycle_weekday, recycle_next_date, recycle_attrs = query_recycling_info(x, y)
    if recycle_next_date is None:
        if not recycle_weekday:
            raise RuntimeError(f"Recycling layer returned neither NextService* nor C_Day. Attributes: {recycle_attrs}")
        recycle_next_date = next_date_for_weekday(recycle_weekday)

    # Closest convenience site: planar distance in feet (SR 2264)
    sites = fetch_convenience_sites()
    if not sites:
        raise RuntimeError("No convenience sites returned.")

    best = None
    best_dist_ft = float("inf")

    for feat in sites:
        geom = feat.get("geometry") or {}
        sx = geom.get("x")
        sy = geom.get("y")
        if sx is None or sy is None:
            continue
        dist_ft = math.hypot(float(sx) - x, float(sy) - y)
        if dist_ft < best_dist_ft:
            best_dist_ft = dist_ft
            best = feat

    if not best:
        raise RuntimeError("Could not compute nearest convenience site (no geometries).")

    site_attrs = best.get("attributes") or {}

    site_name = best_site_label(site_attrs)
    best_dist_mi = feet_to_miles(best_dist_ft)
    hrs = (site_attrs.get("CONSITEHRS") or "").strip()
    phn = (site_attrs.get("CONSITEPHN") or "").strip()

    extra = ""
    if hrs:
        extra += f"\n🕒 Hours: {hrs}"
    if phn:
        extra += f"\n☎️ Phone: {phn}"

    msg = (
        f"**Craven County Solid Waste**\n"
        f"Address: **{value}**\n\n"
        f"🗑️ Trash pickup: **{trash_day}** → **{trash_next:%A, %b %d, %Y}**\n"
        f"♻️ Recycling pickup: **{recycle_next_date:%A, %b %d, %Y}**"
        + (f" _(zone weekday: {recycle_weekday})_" if recycle_weekday else "")
        + "\n\n"
        f"🏁 Closest convenience center: **{site_name}**\n"
        f"📍 Approx. distance: **{best_dist_mi:.2f} mi**"
        f"{extra}"
    )

    if POST_TO_WEBHOOK:
        send_discord(DISCORD_WEBHOOK, msg)

    print(msg)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as e:
        err = f"Solid waste script failed: {e}"
        print(err, file=sys.stderr)
        if POST_TO_WEBHOOK:
            try:
                send_discord(DISCORD_WEBHOOK, f"⚠️ {err}")
            except Exception:
                pass
        raise

