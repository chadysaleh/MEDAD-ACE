"""
Live wind / dust connector for ACE Analytics (Layer 2 · External Signals).

Reads current dust, PM10, wind gusts and visibility for a coordinate from the
free Open-Meteo APIs (no API key) and rates them Low / Medium / Severe, the
three values the analytics engine accepts for ``dust_risk``.

Pure Python (no Streamlit), so it can be unit-tested on its own.
"""

from __future__ import annotations

import json
import math
import re
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

AIR_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
WEATHER_URL = "https://api.open-meteo.com/v1/forecast"
TIMEOUT_S = 4.0
RETRY_AFTER_FAILURE_S = 60.0

CUSTOM = "Custom site"
LOCATIONS: dict[str, tuple[float, float]] = {
    "Medad Holding": (25.201542122671935, 55.27449786778163),
    "Dubai": (25.2048, 55.2708),
    "Abu Dhabi": (24.4539, 54.3773),
    "Sharjah": (25.3463, 55.4209),
    "Doha": (25.2854, 51.5310),
    "Riyadh": (24.7136, 46.6753),
}

# Rating thresholds (tunable). Dust / PM10 in µg/m³, visibility in metres, gusts in km/h.
SEVERE_DUST, SEVERE_PM10, SEVERE_VIS_M = 300.0, 500.0, 1000.0
MEDIUM_DUST, MEDIUM_PM10, MEDIUM_VIS_M, MEDIUM_GUST = 100.0, 150.0, 5000.0, 50.0
# Visibility and gusts only count when particulates corroborate them, so fog or a
# plain windy day is not mistaken for a dust event.
CORROB_DUST, CORROB_PM10 = 50.0, 100.0


class LiveFeedError(Exception):
    """Any failure to obtain a usable reading (network, bad data, no particulates)."""


@dataclass(frozen=True)
class DustConditions:
    level: str  # "Low" | "Medium" | "Severe"
    reason: str
    dust: float | None
    pm10: float | None
    visibility_m: float | None
    wind_kmh: float | None
    gust_kmh: float | None
    observed: str  # local observation time as reported by the API
    fetched_at: float  # epoch seconds


def _num(value) -> float | None:
    """A finite, non-negative float, or None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) and value >= 0 else None


def valid_coords(lat, lon) -> bool:
    return (
        isinstance(lat, (int, float)) and isinstance(lon, (int, float))
        and math.isfinite(lat) and math.isfinite(lon)
        and -90 <= lat <= 90 and -180 <= lon <= 180
    )


_DMS = re.compile(
    r"(\d+(?:\.\d+)?)\s*°\s*(?:(\d+(?:\.\d+)?)\s*['′’]\s*)?(?:(\d+(?:\.\d+)?)\s*[\"″”]\s*)?([NSEWnsew])"
)
# A hemisphere letter binds to the number it touches: prefix form ("S25.2") first, so a
# trailing letter can never swallow the next number's prefix ("S25.2 W55.3").
_DEC = re.compile(r"([NSEWnsew])\s*(-?\d+(?:\.\d+)?)\s*°?|(-?\d+(?:\.\d+)?)\s*°?\s*([NSEWnsew])?(?![A-Za-z])")
_LABEL = re.compile(r"\b(lat(?:itude)?|lon(?:g|gitude)?|lng)\b\s*[:=]?", re.I)


def parse_coordinates(text: str) -> tuple[float, float]:
    """Parse a pasted coordinate pair into (lat, lon).

    Accepts decimal degrees ("25.2048, 55.2708", "25.2048 55.2708", "(25.2, 55.3)",
    "25.2048°N 55.2708°E", "N25.2 E55.3") and degrees-minutes-seconds as copied from
    Google Maps ("25°12'17.3\"N 55°16'15.0\"E"). Raises LiveFeedError otherwise.
    """
    if not isinstance(text, str) or not text.strip():
        raise LiveFeedError("enter a coordinate pair, e.g. 25.2048, 55.2708")
    t = text.strip()[:120]
    labels = [m.group(1).lower()[:3] for m in _LABEL.finditer(t)]  # "lat"/"lon"/"lng"
    t = _LABEL.sub(" ", t)
    parts: list[tuple[float, str | None]] = []  # (signed value, hemisphere letter)
    dms = list(_DMS.finditer(t))
    if dms:
        for m in dms:
            deg, minutes, seconds, hemi = float(m.group(1)), float(m.group(2) or 0), float(m.group(3) or 0), m.group(4).upper()
            value = deg + minutes / 60 + seconds / 3600
            parts.append((-value if hemi in "SW" else value, hemi))
    else:
        for m in _DEC.finditer(t):
            hemi = (m.group(1) or m.group(4) or "").upper() or None
            value = float(m.group(2) or m.group(3))
            parts.append((-abs(value) if hemi in ("S", "W") else value, hemi))
    if len(parts) != 2:
        raise LiveFeedError("could not read two numbers — use latitude, longitude")
    (a, ha), (b, hb) = parts
    if len(labels) == 2 and labels[0] != labels[1] and not (ha or hb):
        if labels[0] in ("lon", "lng"):  # "lon 55.3 lat 25.2"
            a, b = b, a
    elif len(labels) == 2 and labels[0] == labels[1]:
        raise LiveFeedError("use one latitude and one longitude label, or none")
    if ha in ("E", "W") or hb in ("N", "S"):  # longitude written first
        a, b, ha, hb = b, a, hb, ha
    if (ha in ("E", "W")) or (hb in ("N", "S")):
        raise LiveFeedError("need one latitude (N/S) and one longitude (E/W)")
    if not valid_coords(a, b):
        raise LiveFeedError("out of range — latitude ±90, longitude ±180")
    return a, b


def classify_dust_risk(dust, pm10, visibility_m, gust_kmh) -> tuple[str, str]:
    """Return (level, reason). Raises LiveFeedError if there is no particulate data."""
    dust, pm10, vis, gust = _num(dust), _num(pm10), _num(visibility_m), _num(gust_kmh)
    if dust is None and pm10 is None:
        raise LiveFeedError("no dust or PM10 reading available")
    d, p = dust or 0.0, pm10 or 0.0
    corroborated = d >= CORROB_DUST or p >= CORROB_PM10

    if d >= SEVERE_DUST:
        return "Severe", f"dust {d:.0f} µg/m³ ≥ {SEVERE_DUST:.0f}"
    if p >= SEVERE_PM10:
        return "Severe", f"PM10 {p:.0f} µg/m³ ≥ {SEVERE_PM10:.0f}"
    if vis is not None and vis < SEVERE_VIS_M and (d >= MEDIUM_DUST or p >= MEDIUM_PM10):
        return "Severe", f"visibility {vis / 1000:.1f} km with airborne dust"
    if d >= MEDIUM_DUST:
        return "Medium", f"dust {d:.0f} µg/m³ ≥ {MEDIUM_DUST:.0f}"
    if p >= MEDIUM_PM10:
        return "Medium", f"PM10 {p:.0f} µg/m³ ≥ {MEDIUM_PM10:.0f}"
    if vis is not None and vis < MEDIUM_VIS_M and corroborated:
        return "Medium", f"visibility {vis / 1000:.1f} km with airborne dust"
    if gust is not None and gust >= MEDIUM_GUST and corroborated:
        return "Medium", f"gusts {gust:.0f} km/h with airborne dust"
    return "Low", "dust and visibility within normal range"


def _get_json(url: str, params: dict) -> dict:
    req = urllib.request.Request(
        f"{url}?{urllib.parse.urlencode(params)}", headers={"User-Agent": "ace-analytics-dashboard"}
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:  # network, HTTP, TLS, JSON — all mean "feed unavailable"
        raise LiveFeedError(f"feed unreachable ({type(exc).__name__})") from exc
    current = data.get("current") if isinstance(data, dict) else None
    if not isinstance(current, dict):
        raise LiveFeedError("unexpected response from feed")
    return current


def fetch_conditions(lat: float, lon: float) -> DustConditions:
    """One live reading. Raises LiveFeedError on any failure."""
    if not valid_coords(lat, lon):
        raise LiveFeedError("invalid coordinates")
    base = {"latitude": round(lat, 4), "longitude": round(lon, 4), "timezone": "auto"}
    with ThreadPoolExecutor(max_workers=2) as pool:
        air_f = pool.submit(_get_json, AIR_URL, {**base, "current": "pm10,dust"})
        wx_f = pool.submit(_get_json, WEATHER_URL, {**base, "current": "wind_speed_10m,wind_gusts_10m,visibility", "wind_speed_unit": "kmh"})
        air, wx = air_f.result(), wx_f.result()
    level, reason = classify_dust_risk(air.get("dust"), air.get("pm10"), wx.get("visibility"), wx.get("wind_gusts_10m"))
    return DustConditions(
        level=level, reason=reason,
        dust=_num(air.get("dust")), pm10=_num(air.get("pm10")),
        visibility_m=_num(wx.get("visibility")), wind_kmh=_num(wx.get("wind_speed_10m")), gust_kmh=_num(wx.get("wind_gusts_10m")),
        observed=str(wx.get("time") or air.get("time") or ""), fetched_at=time.time(),
    )


# Readings are reused for REFRESH_S, then fetched again on the next request (the app reruns every
# few seconds on its tick clock, so an idle page refreshes too). Shared by all sessions; failures are
# never stored. Bounded to CACHE_MAX locations (the oldest reading is dropped first).
REFRESH_S = 600.0
CACHE_MAX = 32
_cache: dict[tuple[float, float], DustConditions] = {}
_cache_lock = threading.Lock()


def cached_conditions(lat: float, lon: float) -> DustConditions:
    """The cached reading for (lat, lon) while it is younger than REFRESH_S (by its fetched_at),
    otherwise a new fetch_conditions(). Raises LiveFeedError on failure (nothing is cached then)."""
    key = (round(lat, 4), round(lon, 4))
    with _cache_lock:
        hit = _cache.get(key)
    if hit is not None and 0 <= time.time() - hit.fetched_at < REFRESH_S:
        return hit
    fresh = fetch_conditions(lat, lon)
    with _cache_lock:
        _cache[key] = fresh
        while len(_cache) > CACHE_MAX:
            del _cache[min(_cache, key=lambda k: _cache[k].fetched_at)]
    return fresh


# After a failure, don't hit the network again for a minute: otherwise every widget
# interaction would wait out the timeout while the feed is down.
_failed_until: dict[tuple[float, float], tuple[float, str]] = {}


def note_failure(lat: float, lon: float, message: str) -> None:
    _failed_until[(round(lat, 4), round(lon, 4))] = (time.monotonic() + RETRY_AFTER_FAILURE_S, message)


def recent_failure(lat: float, lon: float) -> str | None:
    key = (round(lat, 4), round(lon, 4))
    entry = _failed_until.get(key)
    if entry and entry[0] > time.monotonic():
        return entry[1]
    _failed_until.pop(key, None)
    return None
