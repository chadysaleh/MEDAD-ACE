"""
ACE Analytics Control Center — Proof of Concept

Simulates the 4-layer ACE Analytics intelligence stack (Sensing -> Network/Model ->
Integration/Middleware -> Intelligence) as an interactive Streamlit dashboard.
Move the sidebar sliders to mimic live sensor readings and external risk signals;
the app computes the Brain Power Index (BPI) and a composite Building Health
Rating, then simulates the BACnet/IP commands and service tickets a real
Niagara 4 / ThingsBoard deployment would fire in response.

File layout:
    1. Page config + theme palettes (dark / light)
    2. Analytics engine (pure functions — the business logic, untouched by the UI)
    3. UI layer: global CSS, HTML component builders, Plotly figure builders,
       and render_* functions that place them on the page
    4. Script flow: state bootstrap -> sidebar inputs -> compute -> render

URL parameter (kept in sync by the theme control itself):
    ?theme=light   start in light mode (dark is the default)
"""

import base64
import html
import importlib
import io
import math
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from PIL import Image
from streamlit.runtime.scriptrunner import get_script_run_ctx

# Sibling modules resolve no matter how the script is launched.
if str(Path(__file__).parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent))
import live_feed  # noqa: E402
import people_sim as ps  # noqa: E402

# A long-running server keeps imported modules in memory; reload the connector whenever
# its file changes so an edit never leaves the app on a stale copy.
_LF_MTIME = Path(live_feed.__file__).stat().st_mtime
if getattr(live_feed, "_loaded_mtime", None) != _LF_MTIME:
    live_feed = importlib.reload(live_feed)
    live_feed._loaded_mtime = _LF_MTIME

LOGO_PATH = Path(__file__).parent / "medad-tech-logo.png"

# --------------------------------------------------------------------------
# Page config & theme palettes
# --------------------------------------------------------------------------

st.set_page_config(
    page_title="ACE Analytics Control Center",
    page_icon=":material/sensors:",
    layout="wide",
    # "auto": expanded on desktop, collapsed on phones so the dashboard isn't
    # hidden behind the slider panel on first load.
    initial_sidebar_state="auto",
)

# The dashboard relies on Streamlit 1.58+ (keyed containers, bind="query-params",
# segmented_control(required=...)). Fail with a clear message, not a traceback.
def _streamlit_too_old() -> bool:
    try:
        return tuple(int(p) for p in st.__version__.split(".")[:2]) < (1, 58)
    except ValueError:
        return False


if _streamlit_too_old():
    st.error(
        f"This dashboard needs Streamlit 1.58 or newer, but this Python is running {st.__version__}.\n\n"
        "Run it with the project environment:\n\n"
        "`.venv/bin/streamlit run app.py`\n\n"
        "or upgrade: `pip install -r requirements.txt`"
    )
    st.stop()

# Every color used by custom HTML and Plotly comes from the active palette.
# Each key is also exported as a CSS custom property (--ace-<key>), so the
# stylesheet itself contains no hard-coded theme colors.
_STATUS_DARK = {
    "cyan": "#06B6D4", "cyan_hi": "#22D3EE", "blue": "#3B82F6", "violet": "#A78BFA",
    "emerald": "#10B981", "yellow": "#EAB308", "amber": "#F59E0B", "orange": "#F97316", "rose": "#F43F5E",
}
# Deeper status hues keep text/lines legible (WCAG-friendly) on white surfaces.
_STATUS_LIGHT = {
    "cyan": "#0E7490", "cyan_hi": "#155E75", "blue": "#1D4ED8", "violet": "#6D28D9",
    "emerald": "#047857", "yellow": "#A16207", "amber": "#B45309", "orange": "#C2410C", "rose": "#BE123C",
}

THEME_PALETTES = {
    "dark": {
        **_STATUS_DARK,
        "scheme": "dark",
        "bg": "#0F111A", "bg_inset": "#0A0C10", "surface": "#1A1E29", "surface_lo": "#151924",
        "tile_a": "#1C2130", "tile_b": "#161A25", "card_a": "#1A1E29", "card_b": "#161A24",
        "well": "rgba(10,12,16,0.55)", "header_bg": "rgba(13,15,23,0.86)", "banner_bg": "#141823",
        "border": "#2A2F3D", "border_hi": "#3A4152", "off": "#3A4152", "led_off": "#4B5263",
        "text": "#E6E9F0", "text_dim": "#9AA3B2", "text_faint": "#5F6779", "label": "#C3C9D5",
        "glow_a": "rgba(6,182,212,0.08)", "glow_b": "rgba(59,130,246,0.06)", "glow_pct": "45%", "tint": "14%",
        "shadow": "0 4px 6px -1px rgba(0,0,0,0.5)", "shadow_lg": "0 12px 30px -14px rgba(0,0,0,0.7)",
        "sidebar_a": "#0D1018", "sidebar_b": "#0A0C12", "exp_a": "rgba(26,30,41,0.9)", "exp_b": "rgba(19,23,33,0.9)",
        "input_bg": "#0A0C10", "hover_bg": "rgba(255,255,255,0.035)",
        "bp_bg": "#0B1018", "bp_bar_a": "#121722", "bp_bar_b": "#0E121B", "bp_canvas": "#0B1220",
        "bp_grid_major": "rgba(59,130,246,0.11)", "bp_grid_minor": "rgba(59,130,246,0.045)",
        "bp_ink": "rgba(148,163,184,0.42)", "bp_ink_faint": "rgba(148,163,184,0.14)",
        "bp_label": "rgba(148,163,184,0.6)", "bp_plan_bg": "rgba(11,18,32,0.55)",
        "room_a": "rgba(17,21,31,0.96)", "room_b": "rgba(12,15,23,0.96)", "room_tint": "15%", "air_max": "38%",
        "room_edge": "rgba(0,0,0,0.35)", "room_lift": "rgba(0,0,0,0.85)",
        "tip_bg": "#080A0E", "tip_shadow": "rgba(0,0,0,0.9)",
        "btn_a": "#2B3142", "btn_b": "#1E2333", "btn_c": "#171B27", "btn_d": "#121620",
        "btn_border": "#3A4152", "btn_border_top": "#4B5468", "btn_border_bottom": "#07080C",
        "btn_text": "#E6E9F0", "btn_hover_text": "#FFFFFF", "btn_hi": "rgba(255,255,255,0.07)",
        "btn_press_a": "#11141D", "btn_press_b": "#1A1F2D", "btn_press_shadow": "rgba(0,0,0,0.65)",
        "btn_dis_a": "#141822", "btn_dis_b": "#10131B", "btn_dis_text": "#6B7385", "btn_dis_border": "#222736",
        "plot_grid": "rgba(42,47,61,0.6)", "proto_bacnet": "#4ADE80", "proto_facilio": "#FACC15",
    },
    "light": {
        **_STATUS_LIGHT,
        "scheme": "light",
        "bg": "#F3F5F9", "bg_inset": "#EEF1F6", "surface": "#FFFFFF", "surface_lo": "#F8FAFC",
        "tile_a": "#FFFFFF", "tile_b": "#F7F9FC", "card_a": "#FFFFFF", "card_b": "#F9FAFC",
        "well": "rgba(241,244,249,0.95)", "header_bg": "rgba(255,255,255,0.86)", "banner_bg": "#FFFFFF",
        "border": "#DCE1E9", "border_hi": "#C5CDD8", "off": "#C5CDD8", "led_off": "#A3ACBA",
        "text": "#0B1220", "text_dim": "#334155", "text_faint": "#4B5870", "label": "#1E293B",
        "glow_a": "rgba(6,182,212,0.07)", "glow_b": "rgba(59,130,246,0.05)", "glow_pct": "16%", "tint": "9%",
        "shadow": "0 1px 2px rgba(15,23,42,0.06), 0 4px 10px -2px rgba(15,23,42,0.08)",
        "shadow_lg": "0 10px 24px -14px rgba(15,23,42,0.28)",
        "sidebar_a": "#FFFFFF", "sidebar_b": "#F7F9FC", "exp_a": "#FFFFFF", "exp_b": "#FAFBFD",
        "input_bg": "#FFFFFF", "hover_bg": "rgba(15,23,42,0.045)",
        "bp_bg": "#FFFFFF", "bp_bar_a": "#FFFFFF", "bp_bar_b": "#F6F8FB", "bp_canvas": "#F5F9FF",
        "bp_grid_major": "rgba(37,99,235,0.13)", "bp_grid_minor": "rgba(37,99,235,0.05)",
        "bp_ink": "rgba(30,58,138,0.55)", "bp_ink_faint": "rgba(30,58,138,0.15)",
        "bp_label": "rgba(30,58,138,0.92)", "bp_plan_bg": "rgba(255,255,255,0.65)",
        "room_a": "#FFFFFF", "room_b": "#FAFCFF", "room_tint": "9%", "air_max": "28%",
        "room_edge": "rgba(15,23,42,0.03)", "room_lift": "rgba(15,23,42,0.22)",
        "tip_bg": "#FFFFFF", "tip_shadow": "rgba(15,23,42,0.25)",
        "btn_a": "#FFFFFF", "btn_b": "#F5F7FA", "btn_c": "#ECEFF4", "btn_d": "#E4E8EE",
        "btn_border": "#C9D1DC", "btn_border_top": "#DCE2EA", "btn_border_bottom": "#A9B3C1",
        "btn_text": "#1E293B", "btn_hover_text": "#0F172A", "btn_hi": "rgba(255,255,255,0.95)",
        "btn_press_a": "#E4E8EE", "btn_press_b": "#EEF1F5", "btn_press_shadow": "rgba(15,23,42,0.18)",
        "btn_dis_a": "#F1F3F7", "btn_dis_b": "#E9ECF1", "btn_dis_text": "#5B6679", "btn_dis_border": "#DCE1E9",
        "plot_grid": "rgba(15,23,42,0.08)", "proto_bacnet": "#15803D", "proto_facilio": "#A16207",
    },
}

# The terminal log is intentionally dark in both themes (an inset console),
# so its colors are fixed rather than theme-driven.
TERM = {
    "bg": "#0A0C10", "border": "#1E2330", "bar_a": "#151923", "bar_b": "#10131B",
    "faint": "#5F6779", "dim": "#9AA3B2", "tree": "#3A4152", "label": "#22D3EE", "cyan": "#06B6D4",
    "green": "#4ADE80", "yellow": "#FACC15", "rose": "#F43F5E", "amber": "#F59E0B", "emerald": "#10B981",
}


def _resolve_theme_mode() -> str:
    """Theme for this run, decided *before* anything renders.

    The theme control's value is already in session_state when a rerun starts;
    on a fresh session it falls back to the ?theme= URL parameter the control
    is bound to. Anything unrecognised resolves to dark.
    """
    mode = st.session_state.get("theme")
    if mode not in THEME_PALETTES:
        mode = st.query_params.get("theme")
    return mode if mode in THEME_PALETTES else "dark"


def _repair_theme_state() -> None:
    """An empty or unknown ?theme= (or a corrupted widget value) would leave the theme control with
    no option selected. Drop the bad value so the control falls back to its default (dark), which
    is also the theme the page renders in."""
    try:
        if "theme" in st.query_params and st.query_params.get("theme") not in THEME_PALETTES:
            del st.query_params["theme"]
        if "theme" in st.session_state and st.session_state["theme"] not in THEME_PALETTES:
            del st.session_state["theme"]
    except Exception:
        pass


_repair_theme_state()
THEME_MODE = _resolve_theme_mode()
T = THEME_PALETTES[THEME_MODE]

RISK_STATUS_COLOR = {"Normal": T["emerald"], "Elevated": T["amber"], "Critical": T["rose"]}
SEVERITY_COLOR = {"info": T["cyan"], "elevated": T["amber"], "critical": T["rose"]}
SEVERITY_TAG = {"info": "INFO", "elevated": "WARN", "critical": "CRIT"}

NAV_OVERVIEW = "overview"
NAV_ZONES = "zones"
NAV_DOCS = "docs"
NAV_LABELS = {
    NAV_OVERVIEW: ":material/space_dashboard: Building Overview",
    NAV_ZONES: ":material/apartment: Floor Plan & Zones",
    NAV_DOCS: ":material/menu_book: Documentation",
}

# --------------------------------------------------------------------------
# Analytics engine (pure functions)
# --------------------------------------------------------------------------


def calc_bpi(co2: float) -> float:
    """Brain Power Index from the ACE Analytics deck's cognitive-decay formula."""
    bpi = 100 - ((co2 - 600) / 400 * 21)
    return float(np.clip(bpi, 0, 100))


def calc_bio_hazard_score(tvoc: float, pm25: float, flu_intensity: float, sickness_index: float) -> float:
    """Composite 0-100 Building Health Rating (100 = healthiest).

    Each input is normalized to a 0-100 risk contribution, then combined with
    fixed weights (TVOC 30%, PM2.5 30%, flu season 20%, sickness index 20%)
    reflecting that air quality is the more directly controllable lever versus
    the two external epidemiological signals.
    """
    risk_tvoc = min(tvoc / 1000, 1.0) * 100
    risk_pm25 = min(pm25 / 150, 1.0) * 100
    risk_flu = (flu_intensity / 10) * 100
    risk_sick = (sickness_index / 10) * 100

    composite_risk = 0.30 * risk_tvoc + 0.30 * risk_pm25 + 0.20 * risk_flu + 0.20 * risk_sick
    return float(np.clip(100 - composite_risk, 0, 100))


# Sick Building Syndrome (SBS) risk weights. CO2 and TVOC lead because they are
# the direct, well-documented drivers of classic SBS symptoms (headaches, brain
# fog, mucous membrane irritation); PM2.5 and occupancy follow as respiratory
# and ventilation-load contributors; dust storms and community illness signals
# are weighted lightest since they compound indoor conditions rather than
# causing them directly.
SBS_WEIGHTS = {
    "co2": 0.25,
    "tvoc": 0.20,
    "pm25": 0.15,
    "occupancy": 0.15,
    "dust_risk": 0.10,
    "flu_intensity": 0.075,
    "sickness_index": 0.075,
}

_DUST_RISK_SCORE = {"Low": 0, "Medium": 50, "Severe": 100}


def _sbs_factor_contributions(co2: float, tvoc: float, pm25: float, occupancy: float, dust_risk: str, flu_intensity: float, sickness_index: float) -> dict:
    """Each factor normalized to 0-100 risk, then multiplied by its SBS weight."""
    normalized = {
        "co2": np.clip((co2 - 400) / (2000 - 400), 0, 1) * 100,
        "tvoc": min(tvoc / 1000, 1.0) * 100,
        "pm25": min(pm25 / 150, 1.0) * 100,
        "occupancy": min(occupancy / 150, 1.0) * 100,
        "dust_risk": _DUST_RISK_SCORE.get(dust_risk, 0),
        "flu_intensity": (flu_intensity / 10) * 100,
        "sickness_index": (sickness_index / 10) * 100,
    }
    return {factor: normalized[factor] * SBS_WEIGHTS[factor] for factor in SBS_WEIGHTS}


def calc_sbs_risk_score(co2: float, tvoc: float, pm25: float, occupancy: float, dust_risk: str, flu_intensity: float, sickness_index: float) -> float:
    """Composite 0-100 Sick Building Syndrome risk score (100 = highest risk)."""
    contributions = _sbs_factor_contributions(co2, tvoc, pm25, occupancy, dust_risk, flu_intensity, sickness_index)
    return float(np.clip(sum(contributions.values()), 0, 100))


SBS_FACTOR_LABELS = {
    "co2": "CO2",
    "tvoc": "TVOC",
    "pm25": "PM2.5",
    "occupancy": "Occupancy",
    "dust_risk": "Dust Storm Risk",
    "flu_intensity": "Flu Season Intensity",
    "sickness_index": "Sickness Index",
}


def sbs_top_contributors(co2: float, tvoc: float, pm25: float, occupancy: float, dust_risk: str, flu_intensity: float, sickness_index: float, top_n: int = 2) -> list:
    """Human-readable names of the factors driving the current SBS score, largest first."""
    contributions = _sbs_factor_contributions(co2, tvoc, pm25, occupancy, dust_risk, flu_intensity, sickness_index)
    ranked = sorted(contributions.items(), key=lambda item: item[1], reverse=True)
    return [SBS_FACTOR_LABELS[factor] for factor, _ in ranked[:top_n]]


# --------------------------------------------------------------------------
# Thresholds: the single source for every threshold the UI DISPLAYS (rule text, chart lines, tile
# colours, SBS bands) and for the alert release (hysteresis) levels. evaluate_alerts() keeps its own
# literals (it is the engine and is never edited); tests/test_state_machines.py evaluates it just
# below and just above every activation value here, so the two can never drift apart unnoticed.
# --------------------------------------------------------------------------
THRESHOLDS = {
    # HVAC flush: CO2 > co2_flush or BPI < bpi_flush; once on, held until CO2 < co2_flush_clear.
    "co2_flush": 900, "bpi_flush": 85, "co2_flush_clear": 870,
    "bpi_critical": 70,                       # BPI below this makes the flush critical (status Critical)
    "bpi_critical_clear": 71,                 # once critical, the flush stays critical until BPI >= this (CO2 about 1152)
    # Cleaning ticket: occupancy > occupancy_clean or TVOC > tvoc_clean; held until both are back at/below *_clear.
    "occupancy_clean": 50, "tvoc_clean": 300, "occupancy_clean_clear": 45, "tvoc_clean_clear": 270,
    "tvoc_critical": 600,                     # display only: TVOC tile / chart turns critical
    # HEPA filter: PM2.5 > pm25_hepa (or Severe dust and rising). "Rising" compares with the PM2.5 of
    # pm25_trend_window ticks ago (pm25_rise_reference). Release by what switched it on (hepa_alert_step):
    # the PM2.5 part holds until < pm25_hepa_clear; the dust part holds hepa_dust_dwell_ticks ticks at least,
    # then until the dust is below Severe or PM2.5 has not risen for hepa_dust_quiet_ticks ticks in a row.
    "pm25_hepa": 35, "pm25_hepa_clear": 32,
    "pm25_trend_window": 3, "hepa_dust_dwell_ticks": 3, "hepa_dust_quiet_ticks": 3,
    "pm25_critical": 75,                      # display only
    # Pandemic protocol: flu > 7 or sickness > 7; held until both are <= *_clear.
    "flu_pandemic": 7, "sickness_pandemic": 7, "flu_pandemic_clear": 6, "sickness_pandemic_clear": 6,
    # SBS: alert at sbs_alert (held until < sbs_alert_clear); band cut-offs Moderate / High / Severe.
    "sbs_alert": 65, "sbs_alert_clear": 60,
    "sbs_moderate": 40, "sbs_high": 65, "sbs_severe": 85,
    # Building Health Rating colours (display only).
    "health_ok": 70, "health_risk": 45,
}


def co2_for_bpi(target_bpi: float) -> float:
    """The highest CO2 (ppm) at which calc_bpi() is still >= `target_bpi` (any CO2 above it gives a
    lower BPI), found by bisection on calc_bpi itself, so it follows the engine's formula whatever
    it is (calc_bpi decreases with CO2)."""
    lo, hi = 0.0, 10_000.0
    for _ in range(100):
        mid = (lo + hi) / 2
        if calc_bpi(mid) >= target_bpi:
            lo = mid
        else:
            hi = mid
    return lo


# The CO2 at which the HVAC flush really fires (BPI < 85 comes before CO2 > 900: about 886 ppm), and
# the CO2 at which BPI < 70 makes the flush critical (about 1171 ppm). Chart lines and CO2 tile
# colours use these, so a tile turns red exactly when the status turns Critical.
CO2_FLUSH_EFFECTIVE = min(float(THRESHOLDS["co2_flush"]), co2_for_bpi(THRESHOLDS["bpi_flush"]))
CO2_CRITICAL_EFFECTIVE = co2_for_bpi(THRESHOLDS["bpi_critical"])

# (band, lower bound, upper bound) for the SBS score, lowest first.
# (warn, critical) colour breakpoints of the zone CO2 / TVOC / PM2.5 tiles.
CO2_TILE_LEVELS = (CO2_FLUSH_EFFECTIVE, CO2_CRITICAL_EFFECTIVE)
TVOC_TILE_LEVELS = (THRESHOLDS["tvoc_clean"], THRESHOLDS["tvoc_critical"])
PM25_TILE_LEVELS = (THRESHOLDS["pm25_hepa"], THRESHOLDS["pm25_critical"])

SBS_BAND_RANGES = (
    ("Low", 0, THRESHOLDS["sbs_moderate"]),
    ("Moderate", THRESHOLDS["sbs_moderate"], THRESHOLDS["sbs_high"]),
    ("High", THRESHOLDS["sbs_high"], THRESHOLDS["sbs_severe"]),
    ("Severe", THRESHOLDS["sbs_severe"], 100),
)


def sbs_risk_band(score: float) -> str:
    for band, lower, _ in reversed(SBS_BAND_RANGES):
        if score >= lower:
            return band
    return "Low"


def level_of(value: float, warn: float, crit: float) -> str:
    """'crit' above `crit`, 'warn' above `warn`, else 'ok' (higher = worse). Strictly above, like
    evaluate_alerts' rules (TVOC > 300, PM2.5 > 35, BPI < 85 i.e. CO2 > CO2_FLUSH_EFFECTIVE)."""
    if value > crit:
        return "crit"
    if value > warn:
        return "warn"
    return "ok"


ZONE_STATUS_COLOR = {
    "Low": T["emerald"],
    "Moderate": T["yellow"],
    "High": T["orange"],
    "Severe": T["rose"],
}

# 13 independently-sensed zones: 6 perimeter offices, 1 central loft (8 tables),
# 6 meeting rooms flanking a hallway (3 each side). Each future add-on (filter
# maintenance, cleaning dispatch, etc.) hooks off this same zone list so new
# per-zone features don't need their own separate data model.
ZONES = (
    [{"id": f"office_{i}", "name": f"Office {i}", "type": "office"} for i in range(1, 7)]
    + [{"id": "loft", "name": "The Loft", "type": "loft"}]
    + [{"id": f"meeting_room_{i}", "name": f"Meeting Room {i}", "type": "meeting_room"} for i in range(1, 7)]
)

# Plausible (min, max) per reading for each zone type, used to clip the
# per-rerun random-walk simulation and to seed initial values.
ZONE_TYPE_BOUNDS = {
    "office": {"co2": (450, 1200), "tvoc": (50, 400), "pm25": (5, 40), "occupancy": (0, 8)},
    "loft": {"co2": (500, 1400), "tvoc": (80, 500), "pm25": (10, 60), "occupancy": (0, 45)},
    "meeting_room": {"co2": (500, 1500), "tvoc": (80, 450), "pm25": (10, 50), "occupancy": (0, 12)},
}

ZONE_TYPE_BASELINE = {
    "office": {"co2": 600.0, "tvoc": 120.0, "pm25": 15.0, "occupancy": 3.0},
    "loft": {"co2": 700.0, "tvoc": 180.0, "pm25": 22.0, "occupancy": 18.0},
    "meeting_room": {"co2": 650.0, "tvoc": 150.0, "pm25": 18.0, "occupancy": 4.0},
}

# Occupancy at/above which a "Dispatch Cleaners" action becomes available for
# that zone type. Offices are small (≈6 desks), the loft is a large open area
# (8 tables), meeting rooms sit in between — tunable defaults for now.
ZONE_CLEANING_THRESHOLD = {"office": 6, "loft": 30, "meeting_room": 8}

_ZONE_STEP_SIGMA = {"co2": 15.0, "tvoc": 10.0, "pm25": 2.0, "occupancy": 1.5}

# --------------------------------------------------------------------------
# "Storm affects air quality": dust storm infiltration into the indoor PM2.5 (off by default)
# --------------------------------------------------------------------------
# One per-session value, storm_extra (µg/m³ at full exposure), eases toward a target set by the dust risk
# while the switch is on (to 0 while it is off or the dust is Low), one step per TICK. A zone's PM2.5 shown
# and scored is its own walk + storm_extra x its exposure (never written into the walk); the building PM2.5
# (alerts, SBS, KPIs, history) is the slider / simulation value + storm_extra x building_exposure.
STORM_COUPLING = {
    "target": {"Low": 0.0, "Medium": 10.0, "Severe": 30.0},  # µg/m³ infiltration the dust risk settles at
    "ease": 1 / 12,             # share of the gap closed per tick while the storm builds (about 60 s time constant)
    "ease_down": 1 / 6,         # ... and while it fades (about 30 s), so a passed storm is gone in about 90 s
    "min_step": 0.25,           # smallest move per tick, so the target is actually reached ...
    "snap": 0.25,               # ... and within this of the target it snaps onto it
    "building_exposure": 0.8,   # share of storm_extra the building (whole-floor) PM2.5 gets
    "zone_cap_factor": 3.0,     # a zone's storm-raised PM2.5 is clipped at this x its type's pm25 upper bound
    "show_min": 0.5,            # the "+N µg/m³ from dust storm" captions appear from this contribution on
}
STORM_EXTRA_MAX = max(STORM_COUPLING["target"].values())
# Exposure per zone, from the plan (the blueprint grid): the six offices line the outer walls (O1/O2 the
# north edge, O3/O4 the west/east walls, O5/O6 the south edge) and take the full infiltration; the Loft
# sits just inside the north offices, a large open area fed by the same air, 0.8; the six meeting rooms
# are interior rooms around the central hallway, 0.5.
STORM_EXPOSURE_BY_TYPE = {"office": 1.0, "loft": 0.8, "meeting_room": 0.5}
STORM_ZONE_EXPOSURE = {z["id"]: STORM_EXPOSURE_BY_TYPE[z["type"]] for z in ZONES}


def sanitize_storm_extra(value) -> float:
    """storm_extra repaired: a finite number clamped to [0, STORM_EXTRA_MAX]; anything else (a non-number,
    a bool, NaN, an infinity) is 0."""
    if type(value) not in (int, float) or not math.isfinite(value):
        return 0.0
    return float(min(max(value, 0.0), STORM_EXTRA_MAX))


def storm_target(dust_risk, coupled) -> float:
    """The infiltration storm_extra eases toward: the dust risk's STORM_COUPLING target while the switch is
    on (`coupled` is True), else 0 (also for an unknown dust risk)."""
    if coupled is not True or not isinstance(dust_risk, str):
        return 0.0
    return float(STORM_COUPLING["target"].get(dust_risk, 0.0))


def storm_step(extra, target) -> float:
    """One tick of storm_extra toward `target`: 1/12 of the gap rising, 1/6 falling, at least min_step, never
    past the target; within `snap` of it, exactly the target. Both inputs are repaired first (sanitize_storm_extra)."""
    extra, target = sanitize_storm_extra(extra), sanitize_storm_extra(target)
    gap = target - extra
    if abs(gap) <= STORM_COUPLING["snap"]:
        return target
    ease = STORM_COUPLING["ease"] if gap > 0 else STORM_COUPLING["ease_down"]
    step = min(max(abs(gap) * ease, STORM_COUPLING["min_step"]), abs(gap))
    return extra + math.copysign(step, gap)


def storm_building_add(extra) -> float:
    """What the dust storm adds to the building PM2.5 (µg/m³)."""
    return sanitize_storm_extra(extra) * STORM_COUPLING["building_exposure"]


def storm_zone_pm25(zone_id: str, zone_type: str, pm25, extra) -> float:
    """A zone's PM2.5 with the storm: its own value + storm_extra x its exposure, clipped at
    zone_cap_factor x its type's pm25 upper bound (a value already above that cap, e.g. a driven zone,
    is returned as it is). Without a storm contribution the value is returned unchanged."""
    add = sanitize_storm_extra(extra) * STORM_ZONE_EXPOSURE.get(zone_id, 0.0)
    if add <= 0:
        return pm25
    cap = STORM_COUPLING["zone_cap_factor"] * ZONE_TYPE_BOUNDS[zone_type]["pm25"][1]
    return float(min(float(pm25) + add, max(cap, float(pm25))))


def storm_zone_readings(zone_readings: dict, extra) -> dict:
    """The zone readings shown and scored: with storm_extra 0 the very same dict (nothing changes); else a
    copy whose pm25 values carry the storm (storm_zone_pm25). The input (the walk state) is never mutated."""
    if sanitize_storm_extra(extra) <= 0:
        return zone_readings
    types = {z["id"]: z["type"] for z in ZONES}
    out = {}
    for zid, r in zone_readings.items():
        out[zid] = dict(r)
        if zid in types and isinstance(r, dict) and "pm25" in r:
            out[zid]["pm25"] = storm_zone_pm25(zid, types[zid], r["pm25"], extra)
    return out


def storm_caption_value(add) -> str | None:
    """'+N' for a storm contribution of at least show_min µg/m³ (N rounded, at least 1), else None."""
    if type(add) not in (int, float) or not math.isfinite(add) or add < STORM_COUPLING["show_min"]:
        return None
    return f"+{max(1, round(add))}"


def simulate_zone_step(zone_type: str, prev: dict, rng: np.random.Generator) -> dict:
    """Small random-walk drift on a zone's 4 readings, clipped to that type's plausible bounds."""
    bounds = ZONE_TYPE_BOUNDS[zone_type]
    new_reading = {}
    for field in ("co2", "tvoc", "pm25", "occupancy"):
        lo, hi = bounds[field]
        drifted = prev[field] + rng.normal(0, _ZONE_STEP_SIGMA[field])
        new_reading[field] = float(np.clip(drifted, lo, hi))
    return new_reading


def evaluate_alerts(readings: dict, prev_pm25: float) -> dict:
    """Return {alert_key: bool} for whether each alert condition is currently true."""
    co2, tvoc, pm25, occupancy = readings["co2"], readings["tvoc"], readings["pm25"], readings["occupancy"]
    bpi = readings["bpi"]
    dust_risk = readings["dust_risk"]
    flu_intensity, sickness_index = readings["flu_intensity"], readings["sickness_index"]

    pm25_rising = pm25 > prev_pm25
    pm25_sustained_high = pm25 > 35

    return {
        "hvac_flush": co2 > 900 or bpi < 85,
        "cleaning_ticket": occupancy > 50 or tvoc > 300,
        "hepa_filter": (dust_risk == "Severe" and pm25_rising) or pm25_sustained_high,
        "pandemic_protocol": flu_intensity > 7 or sickness_index > 7,
        "sbs_risk": readings["sbs_risk_score"] >= 65,
    }


ALERT_META = {
    "hvac_flush": {
        "severity": "elevated",
        "label": "HVAC Flush / Fresh Air Intake Boost",
        "command": lambda r: f"BACnet/IP >> AHU-3: SET FreshAirDamper=80% (Trigger: CO2 {r['co2']:.0f}ppm, BPI {r['bpi']:.0f}%)",
    },
    "cleaning_ticket": {
        "severity": "info",
        "label": "Ad-Hoc Cleaning Ticket Generated",
        "command": lambda r: f"Facilio >> New Ticket: Zone Cleaning Dispatch (Trigger: Occupancy {r['occupancy']:.0f}, TVOC {r['tvoc']:.0f}µg/m³)",
    },
    "hepa_filter": {
        "severity": "elevated",
        "label": "Pre-Emptive HEPA Filter Replacement Required",
        "command": lambda r: f"BACnet/IP >> AHU-3: SET FilterReplacement=REQUESTED (Trigger: PM2.5 {r['pm25']:.0f}µg/m³, Dust Risk {r['dust_risk']})",
    },
    "pandemic_protocol": {
        "severity": "critical",
        "label": "Pandemic Mitigation Protocol Enabled",
        "command": lambda r: f"BACnet/IP >> Building-Wide: SET CO2Target=700ppm, ContinuousPurge=ON (Trigger: Flu {r['flu_intensity']:.0f}/10, Sickness {r['sickness_index']:.0f}/10)",
    },
    "sbs_risk": {
        "severity": "critical",
        "label": "Sick Building Syndrome Risk Elevated",
        "command": lambda r: (
            f"Facility Advisory >> SBS Risk Score {r['sbs_risk_score']:.0f}/100 ({sbs_risk_band(r['sbs_risk_score'])}) "
            f"— Primary drivers: {', '.join(sbs_top_contributors(r['co2'], r['tvoc'], r['pm25'], r['occupancy'], r['dust_risk'], r['flu_intensity'], r['sickness_index']))}"
        ),
    },
}

# Human-readable restatement of evaluate_alerts() for the rules panel (display only).
ALERT_RULE_TEXT = {
    "hvac_flush": f"CO₂ > {THRESHOLDS['co2_flush']} ppm  ∨  BPI < {THRESHOLDS['bpi_flush']}%",
    "cleaning_ticket": f"Occupancy > {THRESHOLDS['occupancy_clean']}  ∨  TVOC > {THRESHOLDS['tvoc_clean']} µg/m³",
    "hepa_filter": f"(Dust = Severe ∧ PM2.5 rising)  ∨  PM2.5 > {THRESHOLDS['pm25_hepa']}",
    "pandemic_protocol": f"Flu > {THRESHOLDS['flu_pandemic']}  ∨  Sickness > {THRESHOLDS['sickness_pandemic']}",
    "sbs_risk": f"SBS Risk Score ≥ {THRESHOLDS['sbs_alert']}",
}

# Release (hysteresis) rule per alert, shown under its condition in the rules panel.
ALERT_HOLD_NOTE = {
    "hvac_flush": f"holds until CO₂ < {THRESHOLDS['co2_flush_clear']}",
    "cleaning_ticket": f"holds until Occupancy ≤ {THRESHOLDS['occupancy_clean_clear']} ∧ TVOC ≤ {THRESHOLDS['tvoc_clean_clear']}",
    "hepa_filter": f"holds until PM2.5 < {THRESHOLDS['pm25_hepa_clear']} (or dust trend ends)",
    "pandemic_protocol": f"holds until Flu ≤ {THRESHOLDS['flu_pandemic_clear']} ∧ Sickness ≤ {THRESHOLDS['sickness_pandemic_clear']}",
    "sbs_risk": f"holds until SBS < {THRESHOLDS['sbs_alert_clear']}",
}


def _alert_still_held(key: str, r: dict) -> bool:
    """Whether an alert that is already active stays on although its activation rule is false.
    (The building CO2, for one, drifts around the flush level; without this every wiggle across
    it would switch the flush off and on again and log it again.)"""
    th = THRESHOLDS
    if key == "hvac_flush":
        return not (r["co2"] < th["co2_flush_clear"] and r["bpi"] >= th["bpi_flush"])
    if key == "cleaning_ticket":
        return not (r["occupancy"] <= th["occupancy_clean_clear"] and r["tvoc"] <= th["tvoc_clean_clear"])
    if key == "hepa_filter":
        # The PM2.5-source rule. The app replaces the HEPA result with hepa_alert_step(), which knows
        # which condition switched the alert on and releases a dust-started alert by the dust rule.
        return r["pm25"] >= th["pm25_hepa_clear"]
    if key == "pandemic_protocol":
        return not (r["flu_intensity"] <= th["flu_pandemic_clear"] and r["sickness_index"] <= th["sickness_pandemic_clear"])
    if key == "sbs_risk":
        return r["sbs_risk_score"] >= th["sbs_alert_clear"]
    return False


def apply_alert_hysteresis(raw_states: dict, was_active_keys, readings: dict) -> dict:
    """evaluate_alerts() result plus release hysteresis: an alert in `was_active_keys` whose rule has
    just gone false stays on until its release level (ALERT_HOLD_NOTE) is reached. Never switches an
    alert on by itself, so activation is exactly evaluate_alerts'. The input is not mutated."""
    was = set(was_active_keys or ())
    states = dict(raw_states)
    for key, on in raw_states.items():
        if not on and key in was and _alert_still_held(key, readings):
            states[key] = True
    return states


# --------------------------------------------------------------------------
# HEPA alert: which of its two conditions fired, a real PM2.5 trend, and a release per condition
# --------------------------------------------------------------------------
HEPA_SOURCES = ("pm25", "dust", "both")


def hepa_sources(readings: dict, ref_pm25: float) -> tuple:
    """(pm_high, dust_trend): the two conditions evaluate_alerts() ORs for the HEPA alert, apart:
    PM2.5 above THRESHOLDS['pm25_hepa'], and Severe dust while PM2.5 is above the reference
    (`prev_pm25`). tests/test_hepa.py checks that their OR is the engine's result in every case."""
    pm25 = readings["pm25"]
    return pm25 > THRESHOLDS["pm25_hepa"], readings["dust_risk"] == "Severe" and pm25 > ref_pm25


def _hepa_source_of(pm_high: bool, dust_trend: bool):
    """"pm25" | "dust" | "both" for the conditions that are true, None for neither."""
    if pm_high and dust_trend:
        return "both"
    return "pm25" if pm_high else ("dust" if dust_trend else None)


def sanitize_pm25_window(value) -> list:
    """The PM2.5 of the last ticks (oldest first, at most THRESHOLDS['pm25_trend_window'] values), repaired:
    anything that is not a list/tuple of finite numbers becomes []."""
    if not isinstance(value, (list, tuple)):
        return []
    if not all(type(v) in (int, float) and math.isfinite(v) for v in value):
        return []
    return [float(v) for v in value][-THRESHOLDS["pm25_trend_window"]:]


def pm25_rise_reference(window) -> float:
    """The `prev_pm25` handed to evaluate_alerts() on a tick ("rising" is PM2.5 > this), from the PM2.5 of
    the previous ticks (sanitize_pm25_window): the oldest of them, i.e. the PM2.5 of
    THRESHOLDS['pm25_trend_window'] ticks ago (fewer while fewer ticks exist), provided the previous tick
    was already above it; otherwise +inf, so nothing counts as rising. A rise therefore has to show on two
    ticks in a row against the PM2.5 of 3 ticks ago: one tick of noise never makes a trend."""
    w = sanitize_pm25_window(window)
    if len(w) >= 2 and w[-1] > w[0]:
        return w[0]
    return math.inf


def hepa_alert_step(was_on: bool, source, dwell, quiet, readings: dict, ref_pm25: float, tick: bool) -> tuple:
    """One evaluation of the HEPA alert with a release that depends on what switched it on.
    Returns (on, source, dwell, quiet); keep the last three for the next evaluation.

    - Activation is exactly evaluate_alerts' (hepa_sources); `source` records which condition fired:
      "pm25", "dust" or "both". A condition that fires while the alert is on joins the source.
    - `dwell` counts the ticks since activation, `quiet` the ticks in a row on which PM2.5 did not rise
      (PM2.5 <= `ref_pm25`); both move only when `tick` is true.
    - Release, once neither condition holds: the PM2.5 part when PM2.5 < THRESHOLDS['pm25_hepa_clear'];
      the dust part after THRESHOLDS['hepa_dust_dwell_ticks'] ticks at least, when the dust is no longer
      Severe or `quiet` reached THRESHOLDS['hepa_dust_quiet_ticks']. "both" needs both releases.
    - A missing or corrupted source / counter of an active alert is recovered (from the conditions true
      now, else "pm25", the earlier behaviour; counters from 0), never raised."""
    th = THRESHOLDS
    pm_high, dust_trend = hepa_sources(readings, ref_pm25)
    if not was_on:
        if pm_high or dust_trend:
            return True, _hepa_source_of(pm_high, dust_trend), 0, 0
        return False, None, 0, 0
    if source not in HEPA_SOURCES:
        source = _hepa_source_of(pm_high, dust_trend) or "pm25"
    dwell = dwell if type(dwell) is int and dwell >= 0 else 0
    quiet = quiet if type(quiet) is int and quiet >= 0 else 0
    if tick:
        dwell = min(dwell + 1, 10_000)
        quiet = 0 if readings["pm25"] > ref_pm25 else min(quiet + 1, 10_000)
    has_pm = source in ("pm25", "both") or pm_high
    has_dust = source in ("dust", "both") or dust_trend
    source = _hepa_source_of(has_pm, has_dust)
    if pm_high or dust_trend:
        return True, source, dwell, quiet
    pm_released = readings["pm25"] < th["pm25_hepa_clear"]
    dust_released = dwell >= th["hepa_dust_dwell_ticks"] and (
        readings["dust_risk"] != "Severe" or quiet >= th["hepa_dust_quiet_ticks"])
    if (pm_released or not has_pm) and (dust_released or not has_dust):
        return False, None, 0, 0
    return True, source, dwell, quiet


def _num(value: float) -> str:
    """A reading with at most one decimal and no trailing ".0" (38 -> "38", 35.4 -> "35.4")."""
    text = f"{value:.1f}"
    return text[:-2] if text.endswith(".0") else text


def hepa_trigger_text(source, readings: dict) -> str:
    """What the activation log record of the HEPA alert appends: which condition fired."""
    pm = f"PM2.5 {_num(readings['pm25'])} > {THRESHOLDS['pm25_hepa']}"
    dust = "PM2.5 rising under Severe dust"
    return {"pm25": f"(Trigger: {pm})", "dust": f"(Trigger: {dust})",
            "both": f"(Trigger: {pm}; {dust})"}.get(source, "")


# The HEPA alert's release rule as the rules panel shows it while the alert is on, per source.
HEPA_HOLD_NOTE = {
    "pm25": f"holds until PM2.5 < {THRESHOLDS['pm25_hepa_clear']}",
    "dust": (f"holds {THRESHOLDS['hepa_dust_dwell_ticks']}+ ticks, until Dust < Severe or PM2.5 not rising "
             f"for {THRESHOLDS['hepa_dust_quiet_ticks']} ticks"),
    "both": (f"holds until PM2.5 < {THRESHOLDS['pm25_hepa_clear']} and the dust trend ends "
             f"({THRESHOLDS['hepa_dust_dwell_ticks']}+ ticks)"),
}


def hepa_hold_note(source) -> str:
    """The rules panel's HEPA release line: the active source's rule, else both rules briefly."""
    return HEPA_HOLD_NOTE[source] if source in HEPA_SOURCES else ALERT_HOLD_NOTE["hepa_filter"]


SEVERITY_ORDER = ("info", "elevated", "critical")


def effective_severity(key: str, readings: dict) -> str:
    """Severity of an active alert right now: ALERT_META's, except that the HVAC flush is critical
    once BPI has fallen below THRESHOLDS['bpi_critical']. Banners, chips, the status and the log
    all use this, so they never disagree."""
    severity = ALERT_META[key]["severity"]
    if key == "hvac_flush" and readings["bpi"] < THRESHOLDS["bpi_critical"]:
        return "critical"
    return severity


def _severity_still_held(key: str, severity: str, r: dict) -> bool:
    """Whether an active alert keeps a higher severity it already has although effective_severity()
    now gives a lower one (release hysteresis for severity, like _alert_still_held for the alert:
    without it a BPI wiggle across 70 would log an escalation and a de-escalation every time)."""
    if key == "hvac_flush" and severity == "critical":
        return r["bpi"] < THRESHOLDS["bpi_critical_clear"]
    return False


def alert_severities(states: dict, readings: dict, prev=None) -> dict:
    """{key: severity} for every active alert: effective_severity(), except that a severity the alert
    had at the previous evaluation (`prev`) is kept while _severity_still_held(). Raising is
    immediate. Inactive alerts are left out, so a cleared alert forgets its severity."""
    prev = prev if isinstance(prev, dict) else {}
    out = {}
    for key in ALERT_META:
        if not states.get(key):
            continue
        sev, held = effective_severity(key, readings), prev.get(key)
        if (held in SEVERITY_ORDER and SEVERITY_ORDER.index(held) > SEVERITY_ORDER.index(sev)
                and _severity_still_held(key, held, readings)):
            sev = held
        out[key] = sev
    return out


def _sev_of(key: str, readings: dict, sev_of) -> str:
    """The severity shown for an active alert: from `sev_of` (alert_severities) when it has the key."""
    sev = sev_of.get(key) if isinstance(sev_of, dict) else None
    return sev if sev in SEVERITY_ORDER else effective_severity(key, readings)


def overall_status(active_keys, readings: dict, sev_of=None) -> str:
    """'Critical' if any active alert is critical, 'Elevated' if any is elevated, else 'Normal'
    (info-only alerts, such as the cleaning ticket, leave the building Normal)."""
    severities = {_sev_of(k, readings, sev_of) for k in active_keys}
    if "critical" in severities:
        return "Critical"
    if "elevated" in severities:
        return "Elevated"
    return "Normal"


# Log record written when an alert switches off (never edits ALERT_META).
ALERT_CLEAR_META = {
    "hvac_flush": {
        "severity": "info",
        "label": f"{ALERT_META['hvac_flush']['label']} — Cleared",
        "command": lambda r: f"BACnet/IP >> AHU-3: SET FreshAirDamper=AUTO (Cleared: CO2 {r['co2']:.0f}ppm, BPI {r['bpi']:.0f}%)",
    },
    "cleaning_ticket": {
        "severity": "info",
        "label": f"{ALERT_META['cleaning_ticket']['label']} — Cleared",
        "command": lambda r: f"Facilio >> Close Ticket: Zone Cleaning Dispatch (Cleared: Occupancy {r['occupancy']:.0f}, TVOC {r['tvoc']:.0f}µg/m³)",
    },
    "hepa_filter": {
        "severity": "info",
        "label": f"{ALERT_META['hepa_filter']['label']} — Cleared",
        "command": lambda r: f"BACnet/IP >> AHU-3: SET FilterReplacement=NONE (Cleared: PM2.5 {r['pm25']:.0f}µg/m³, Dust Risk {r['dust_risk']})",
    },
    "pandemic_protocol": {
        "severity": "info",
        "label": f"{ALERT_META['pandemic_protocol']['label']} — Cleared",
        "command": lambda r: f"BACnet/IP >> Building-Wide: SET CO2Target=AUTO, ContinuousPurge=OFF (Cleared: Flu {r['flu_intensity']:.0f}/10, Sickness {r['sickness_index']:.0f}/10)",
    },
    "sbs_risk": {
        "severity": "info",
        "label": f"{ALERT_META['sbs_risk']['label']} — Cleared",
        "command": lambda r: f"Facility Advisory >> SBS Risk Score {r['sbs_risk_score']:.0f}/100 ({sbs_risk_band(r['sbs_risk_score'])}) — Cleared",
    },
}
SBS_BAND_ORDER = tuple(band for band, _, _ in SBS_BAND_RANGES)


def _change_record(now, subject: str, order: tuple, before: str, after: str, severity: str, command: str) -> dict:
    """An "Escalated" / "De-escalated" log record for an active alert whose level (an SBS band, a
    severity) moved from `before` to `after` along `order`: an escalation is logged at `severity`
    (the alert's severity now), a de-escalation as info."""
    up = order.index(after) > order.index(before)
    return {"timestamp": now, "severity": severity if up else "info",
            "label": f"{subject} {'Escalated' if up else 'De-escalated'} — {after.title()}", "command": command}


def alert_log_records(states: dict, was_active_keys, readings: dict, prev_sbs_band, now,
                      prev_severities=None, trigger_text=None) -> tuple:
    """Edge records for one evaluation: (records, active key set, SBS band to remember).

    - an alert switching on logs ALERT_META's record, at its severity at that moment;
    - an alert switching off logs its ALERT_CLEAR_META record (info);
    - while the SBS alert stays on, a change of SBS band logs an escalation (at the alert's
      severity) or a de-escalation (info), so the log always names the current band;
    - with `prev_severities` (alert_severities() of the previous evaluation), while an alert stays
      on, a change of its severity logs an escalation (at the new severity) or a de-escalation
      (info), so the log always carries the severity the status and banners show. The severities
      to remember for the next evaluation are alert_severities(states, readings, prev_severities).
    - `trigger_text` ({alert key: text}) is appended to that alert's activation command (the HEPA alert
      names the condition that fired, hepa_trigger_text); ALERT_META itself is never changed."""
    was = set(was_active_keys or ())
    track = isinstance(prev_severities, dict)
    sev_now = alert_severities(states, readings, prev_severities if track else None)
    records = []
    for key in ALERT_META:
        on, before = bool(states.get(key)), key in was
        if on and not before:
            meta = ALERT_META[key]
            command = meta["command"](readings)
            extra = trigger_text.get(key) if isinstance(trigger_text, dict) else None
            if isinstance(extra, str) and extra:
                command = f"{command} {extra}"
            records.append({"timestamp": now, "severity": sev_now[key],
                            "label": meta["label"], "command": command})
        elif before and not on:
            meta = ALERT_CLEAR_META[key]
            records.append({"timestamp": now, "severity": meta["severity"],
                            "label": meta["label"], "command": meta["command"](readings)})
        elif on and track and prev_severities.get(key) in SEVERITY_ORDER and prev_severities[key] != sev_now[key]:
            old, new = prev_severities[key], sev_now[key]
            records.append(_change_record(
                now, ALERT_META[key]["label"], SEVERITY_ORDER, old, new, new,
                f"{ALERT_META[key]['command'](readings)} — Severity {old.upper()} → {new.upper()}"))
    band = sbs_risk_band(readings["sbs_risk_score"]) if states.get("sbs_risk") else None
    if band and "sbs_risk" in was and prev_sbs_band in SBS_BAND_ORDER and band != prev_sbs_band:
        drivers = sbs_top_contributors(readings["co2"], readings["tvoc"], readings["pm25"], readings["occupancy"],
                                       readings["dust_risk"], readings["flu_intensity"], readings["sickness_index"])
        records.append(_change_record(
            now, "Sick Building Syndrome Risk", SBS_BAND_ORDER, prev_sbs_band, band, sev_now["sbs_risk"],
            f"Facility Advisory >> SBS Risk Score {readings['sbs_risk_score']:.0f}/100 "
            f"({prev_sbs_band} → {band}) — Primary drivers: {', '.join(drivers)}"))
    return records, {k for k in ALERT_META if states.get(k)}, band


# Automation log: at most this many entries are kept (the oldest are dropped).
ACTION_LOG_CAP = 500


def cap_action_log(log: list, seen: dict, cap: int = ACTION_LOG_CAP) -> tuple:
    """(log, seen) with the oldest entries beyond `cap` dropped. `seen` maps a view to the log length
    it last rendered (the NEW-badge boundary); each is shifted down by the number dropped, so the
    same entries stay NEW and log indexes stay valid."""
    drop = max(0, len(log) - max(0, int(cap)))
    if not drop:
        return log, dict(seen)
    return log[drop:], {view: max(0, n - drop) for view, n in seen.items()}


def sanitize_log_seen(value, log_len: int, views) -> dict:
    """Per-view NEW-badge boundaries, repaired: an old single int applies to every view; anything
    missing, corrupted or out of range becomes `log_len` (nothing NEW)."""
    if type(value) is int:
        value = {view: value for view in views}
    if not isinstance(value, dict):
        value = {}
    out = {}
    for view in views:
        n = value.get(view)
        out[view] = n if type(n) is int and 0 <= n <= log_len else log_len
    return out


# Baseline (simulation off) clock: one tick (history row, zone step) every BASE_TICK_SECONDS.
BASE_TICK_SECONDS = 5.0
BASE_TICK_TOLERANCE = 0.25


def tick_due(last_tick_time, now, interval: float = BASE_TICK_SECONDS, tolerance: float = BASE_TICK_TOLERANCE) -> tuple:
    """(due, new anchor) for the baseline tick clock, anchored like people_sim.advance:

    - no valid anchor yet: due now, the anchor starts at `now`;
    - due once `now` is within `tolerance` of anchor + interval; the anchor then moves on by exactly
      one interval, so the delay of the run that ticks is not added to the schedule;
    - after a long pause (two or more intervals) there is still only ONE tick and the anchor is reset
      to `now`: no catch-up burst;
    - a clock that went backwards restarts the anchor without ticking; a non-finite `now` does nothing."""
    try:
        now = float(now)
    except (TypeError, ValueError):
        return False, last_tick_time
    if not math.isfinite(now):
        return False, last_tick_time
    if type(last_tick_time) not in (int, float) or not math.isfinite(last_tick_time):
        return True, now
    if now < last_tick_time - tolerance:
        return False, now
    elapsed = now - last_tick_time
    if elapsed + tolerance < interval:
        return False, last_tick_time
    if elapsed + tolerance >= 2 * interval:
        return True, now
    return True, last_tick_time + interval


# --------------------------------------------------------------------------
# Sidebar drive: ONE zone, captured when the toggle is switched on
# --------------------------------------------------------------------------
_ZONE_FIELDS = ("co2", "tvoc", "pm25", "occupancy")
DRIVE_RELEASE_SIGMAS = 3.0  # a released zone moves back into its bounds by at most this many step sigmas per tick


def resolve_drive_zone(drive_on, prev_zone_id, selected_zone_id, zone_ids) -> str | None:
    """The zone the sidebar sliders drive. None while the toggle is off (that releases the zone). While it
    is on: the zone captured when it was switched on (`prev_zone_id`), so selecting other zones never
    moves the drive; on the run that switches it on (or if the remembered id is invalid), the zone
    selected at that moment."""
    if drive_on is not True:
        return None
    if prev_zone_id in zone_ids:
        return prev_zone_id
    return selected_zone_id if selected_zone_id in zone_ids else None


def driven_zone_reading(zone_type: str, co2, tvoc, pm25, occupancy) -> dict:
    """The driven zone's reading from the sidebar sliders. Occupancy is clamped to the zone type's
    occupancy bounds (a building-scale 150 never becomes "150 / 8" in one office); the air readings are
    taken as they are, so a spike can still be scripted."""
    lo, hi = ZONE_TYPE_BOUNDS[zone_type]["occupancy"]
    return {"co2": float(co2), "tvoc": float(tvoc), "pm25": float(pm25),
            "occupancy": float(min(max(float(occupancy), lo), hi))}


def ease_into_bounds(zone_type: str, reading: dict, sigmas: float = DRIVE_RELEASE_SIGMAS) -> dict:
    """`reading` with every value that lies outside its zone type's bounds moved toward the nearest bound
    by at most `sigmas` x _ZONE_STEP_SIGMA (never past the bound). Values inside are returned unchanged."""
    bounds = ZONE_TYPE_BOUNDS[zone_type]
    out = dict(reading)
    for field in _ZONE_FIELDS:
        lo, hi = bounds[field]
        value, step = float(reading[field]), sigmas * _ZONE_STEP_SIGMA[field]
        if value > hi:
            out[field] = max(hi, value - step)
        elif value < lo:
            out[field] = min(lo, value + step)
    return out


def step_zone(zone_type: str, prev: dict, rng: np.random.Generator) -> dict:
    """One auto-simulation tick for a zone: simulate_zone_step (unchanged, and always called, so the random
    draws of every other zone stay exactly as before). A reading that was outside its bounds (a zone just
    released from the sidebar drive) does not snap to the bound, which simulate_zone_step's clip would do:
    it eases back by at most DRIVE_RELEASE_SIGMAS step sigmas per tick (ease_into_bounds)."""
    stepped = simulate_zone_step(zone_type, prev, rng)
    eased = ease_into_bounds(zone_type, prev)
    bounds = ZONE_TYPE_BOUNDS[zone_type]
    for field in _ZONE_FIELDS:
        lo, hi = bounds[field]
        if not lo <= float(prev[field]) <= hi:
            stepped[field] = eased[field]
    return stepped


# --------------------------------------------------------------------------
# Manager tickets: one open ticket per zone and kind, issued and resolved by the same button
# --------------------------------------------------------------------------
TICKET_KINDS = ("filter", "recal", "clean")
TICKET_SPECS = {
    "filter": {"severity": "elevated", "label": "Maintenance Ticket", "work": "Air Filter Maintenance / Replacement"},
    "recal": {"severity": "info", "label": "Recalibration Ticket", "work": "Sensor Recalibration"},
    "clean": {"severity": "critical", "label": "Cleaning Dispatch", "work": "Wipe Tables & Vacuum"},
}


def ticket_id(number: int) -> str:
    return f"T-{int(number):04d}"


# A "Mark Resolved" click this soon after the ticket was issued is ignored: it is the second half of an
# accidental double click on "Issue", not a decision to close the ticket.
TICKET_RESOLVE_GUARD_S = 1.5


def sanitize_open_tickets(value, zone_ids) -> dict:
    """{zone_id: {kind: {"no": ticket number, "at": issue time}}} keeping only known zones / kinds, positive
    int numbers and finite times."""
    out = {}
    if isinstance(value, dict):
        for zid, kinds in value.items():
            if zid not in zone_ids or not isinstance(kinds, dict):
                continue
            good = {}
            for kind, t in kinds.items():
                if (kind in TICKET_KINDS and isinstance(t, dict) and type(t.get("no")) is int and t["no"] > 0
                        and type(t.get("at")) in (int, float) and math.isfinite(t["at"])):
                    good[kind] = {"no": t["no"], "at": float(t["at"])}
            if good:
                out[zid] = good
    return out


def sanitize_ticket_seq(value, open_tickets: dict) -> int:
    """The last ticket number issued: a non-negative int, never below an open ticket's number."""
    top = max((t["no"] for kinds in open_tickets.values() for t in kinds.values()), default=0)
    return max(value, top) if type(value) is int and value >= 0 else top


def open_ticket_no(open_tickets: dict, zone_id: str, kind: str):
    t = open_tickets.get(zone_id, {}).get(kind) if isinstance(open_tickets, dict) else None
    return t.get("no") if isinstance(t, dict) else None


def ticket_click(open_tickets: dict, seq: int, zone_id: str, kind: str, shown_no, now: float,
                 guard: float = TICKET_RESOLVE_GUARD_S) -> tuple:
    """Apply one click on a ticket button that was showing `shown_no` (None: "Issue", a number: "Mark
    resolved" for that open ticket). Returns (open_tickets, seq, event) with event ("issue", n),
    ("resolve", n) or None. A click whose button no longer matches the state (a repeated click that was
    already handled) changes nothing, so a burst of clicks issues at most one ticket; so does a resolve
    within `guard` seconds of the issue (a double click). Inputs are not mutated."""
    current = open_tickets.get(zone_id, {}).get(kind)
    if shown_no is None and current is None:
        number = seq + 1
        new = {z: dict(k) for z, k in open_tickets.items()}
        new.setdefault(zone_id, {})[kind] = {"no": number, "at": float(now)}
        return new, number, ("issue", number)
    if shown_no is not None and current is not None and current["no"] == shown_no and now - current["at"] >= guard:
        new = {z: dict(k) for z, k in open_tickets.items()}
        del new[zone_id][kind]
        if not new[zone_id]:
            del new[zone_id]
        return new, seq, ("resolve", shown_no)
    return open_tickets, seq, None


def ticket_log_record(kind: str, event: tuple, zone_name: str, detail: str, now) -> dict:
    """Automation-log entry for a ticket event. Issue: the kind's severity, label "<label> — <zone>";
    resolve: info, label "<label> — <zone> — Resolved"."""
    spec, (what, number) = TICKET_SPECS[kind], event
    tid = ticket_id(number)
    if what == "issue":
        return {"timestamp": now, "severity": spec["severity"], "label": f"{spec['label']} — {zone_name}",
                "command": f"Facilio >> New Ticket {tid}: {spec['work']} — {zone_name} ({detail})", "zone": zone_name}
    return {"timestamp": now, "severity": "info", "label": f"{spec['label']} — {zone_name} — Resolved",
            "command": f"Facilio >> Close Ticket {tid}: {spec['work']} — {zone_name} (Resolved by Facility Manager)",
            "zone": zone_name}


# Cleaning gate: armed at occupancy >= threshold; once armed it stays armed until occupancy falls below
# the release level, so a room hovering around the threshold does not flap the gate.
CLEAN_GATE_RELEASE = 0.8


def clean_gate_release_level(threshold: float) -> float:
    """0.8 x threshold, but never above threshold - 1, so a room one person short of a small threshold
    (simulation capacities are 2-3) keeps the gate armed; never below half the threshold."""
    t = float(threshold)
    return round(max(min(CLEAN_GATE_RELEASE * t, t - 1), 0.5 * t), 9)  # round: 0.8 x 6 is 4.800000000000001


def cleaning_gate(was_armed, occupancy, threshold) -> bool:
    try:
        occ, t = float(occupancy), float(threshold)
    except (TypeError, ValueError):
        return False
    if not (math.isfinite(occ) and math.isfinite(t)):
        return False
    if occ >= t:
        return True
    return was_armed is True and occ >= clean_gate_release_level(t)


# --------------------------------------------------------------------------
# Live dust feed: hold the last good reading (marked stale) while the feed is down
# --------------------------------------------------------------------------
DUST_STALE_MAX_S = 3600.0  # a held reading is used for at most this long after it was fetched
_DUST_LEVELS = ("Low", "Medium", "Severe")


def _coords_key(coords) -> tuple | None:
    try:
        lat, lon = float(coords[0]), float(coords[1])
    except (TypeError, ValueError, IndexError, KeyError):
        return None
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return None
    return round(lat, 4), round(lon, 4)


def sanitize_dust_memory(value) -> dict | None:
    """The remembered last good reading {"cond", "coords", "place"}, or None if it is missing or
    malformed (checked by shape, so a reloaded live_feed module does not invalidate it)."""
    if not isinstance(value, dict):
        return None
    cond, key, place = value.get("cond"), _coords_key(value.get("coords")), value.get("place")
    fetched = getattr(cond, "fetched_at", None)
    if (key is None or not isinstance(place, str) or getattr(cond, "level", None) not in _DUST_LEVELS
            or type(fetched) not in (int, float) or not math.isfinite(fetched)):
        return None
    return {"cond": cond, "coords": key, "place": place[:120]}


def resolve_live_dust(fresh, memory, coords, now, max_age: float = DUST_STALE_MAX_S) -> tuple:
    """(reading to use, status, age in seconds) for this run.

    status: "live" (the feed answered), "stale" (it did not, and the last good reading for these same
    coordinates is at most `max_age` old: it is used, marked stale), "expired" (that reading is older:
    the manual slider takes over) or "none" (no good reading for these coordinates ever)."""
    if fresh is not None:
        return fresh, "live", max(0.0, float(now) - float(fresh.fetched_at))
    memory = sanitize_dust_memory(memory)
    if memory is None or memory["coords"] != _coords_key(coords):
        return None, "none", None
    age = max(0.0, float(now) - float(memory["cond"].fetched_at))
    if age <= max_age:
        return memory["cond"], "stale", age
    return None, "expired", age


def view_query_value(view) -> str | None:
    """?view= value for a view: "zones" / "docs" for those views, none (parameter removed) for the overview."""
    return view if view in ("zones", "docs") else None


def age_text(seconds) -> str:
    minutes = int(max(0.0, float(seconds)) // 60)
    return "<1 min" if minutes < 1 else f"{minutes} min"

# ==========================================================================
# UI LAYER
# ==========================================================================

# --------------------------------------------------------------------------
# Global stylesheet (theme-agnostic: every color is a --ace-* / --term-* var)
# --------------------------------------------------------------------------

_GLOBAL_CSS = """
/* ---------- Canvas & Streamlit chrome ---------- */
:root { color-scheme: var(--ace-scheme); }
.stApp {
  background:
    radial-gradient(1100px 520px at 88% -8%, var(--ace-glow-a), transparent 60%),
    radial-gradient(900px 480px at -8% 108%, var(--ace-glow-b), transparent 60%),
    var(--ace-bg) !important;
  color: var(--ace-text);
}
header[data-testid="stHeader"] { background: transparent !important; pointer-events: none; }
header[data-testid="stHeader"] button,
header[data-testid="stHeader"] a,
header[data-testid="stHeader"] [role="button"] { pointer-events: auto; }
[data-testid="stAppDeployButton"], [data-testid="stDecoration"] { display: none !important; }
[data-testid="stMainBlockContainer"] { padding: 0 2rem 2.5rem !important; max-width: 1720px; }
[data-testid="stHeaderActionElements"] { display: none !important; }
/* Keep elements fully opaque while a rerun is in flight (no stale-fade flicker). */
[data-stale="true"] { opacity: 1 !important; transition: none !important; }
::selection { background: rgba(6,182,212,0.35); }
*::-webkit-scrollbar { width: 8px; height: 8px; }
*::-webkit-scrollbar-thumb { background: var(--ace-border-hi); }
*::-webkit-scrollbar-track { background: transparent; }

.ms {
  font-family: 'Material Symbols Rounded'; font-weight: normal; font-style: normal;
  font-size: 18px; line-height: 1; letter-spacing: normal; text-transform: none;
  display: inline-block; white-space: nowrap; direction: ltr; vertical-align: middle;
  -webkit-font-smoothing: antialiased; font-feature-settings: 'liga';
}

/* ---------- Sticky header ---------- */
/* Keyed containers are wrapped in a stLayoutWrapper exactly as tall as the
   container, so the sticky positioning has to live on that wrapper. */
[data-testid="stLayoutWrapper"]:has(> .st-key-ace_header) { position: sticky; top: 0; z-index: 990; }
.st-key-ace_header {
  position: relative;
  width: calc(100% + 4rem) !important; max-width: none !important;
  margin: 0 -2rem 0.6rem; padding: 0.85rem 2rem 0; gap: 0.35rem;
  background: var(--ace-header-bg);
  backdrop-filter: blur(14px) saturate(140%); -webkit-backdrop-filter: blur(14px) saturate(140%);
  border-bottom: 1px solid var(--ace-border);
  box-shadow: var(--ace-shadow-lg);
}
.st-key-ace_header::after {
  content: ""; position: absolute; left: 0; right: 0; bottom: -1px; height: 1px;
  background: linear-gradient(90deg, transparent, var(--ace-cyan) 30%, var(--ace-blue) 70%, transparent);
  opacity: 0.55;
}
.stApp:has([data-testid="stExpandSidebarButton"]) .st-key-ace_header { padding-left: 4rem; }
@media (max-width: 1100px) {
  .ace-brand .ace-brand-title { white-space: normal; text-overflow: clip; font-size: 1.15rem; }
}
/* When the header itself is narrow (sidebar open on a tablet), give the brand
   its own row and put status + logo on the row below. */
.st-key-ace_header { container: acehdr / inline-size; }
@container acehdr (max-width: 640px) {
  .st-key-ace_header [data-testid="stHorizontalBlock"] { flex-wrap: wrap !important; row-gap: 8px; }
  .st-key-ace_header [data-testid="stColumn"]:first-child { flex: 1 1 100% !important; width: 100% !important; min-width: 100% !important; }
  .ace-hstrip { justify-content: flex-start; }
}
@media (max-width: 640px) {
  [data-testid="stMainBlockContainer"] { padding: 0 1rem 2rem !important; }
  /* Columns stack on phones, so a pinned header would eat a quarter of the
     screen: let it scroll away, and drop the duplicate logo (sidebar has one). */
  [data-testid="stLayoutWrapper"]:has(> .st-key-ace_header) { position: static; }
  .st-key-ace_header { width: calc(100% + 2rem) !important; margin: 0 -1rem 0.6rem; padding: 0.6rem 1rem 0; }
  .st-key-ace_header [data-testid="stColumn"]:has(.ace-logo) { display: none; }
  .ace-hstrip { justify-content: flex-start; }
  .ace-brand-sub { display: none; }
}

.ace-brand { display: flex; align-items: center; gap: 14px; min-width: 0; }
.ace-brand-mark {
  width: 40px; height: 40px; flex-shrink: 0; display: grid; place-items: center; color: #fff;
  border-radius: var(--ace-r); background: linear-gradient(135deg, var(--ace-cyan), var(--ace-blue));
  box-shadow: inset 0 0 0 1px rgba(255,255,255,0.10), 0 6px 18px -6px rgba(6,182,212,0.7);
}
.ace-brand-mark .ms { font-size: 24px; }
.ace-brand-title {
  font-family: var(--ace-display); font-size: 1.3rem; font-weight: 700; letter-spacing: -0.01em;
  color: var(--ace-text); line-height: 1.15; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.ace-brand-title span {
  background: linear-gradient(90deg, var(--ace-cyan), var(--ace-blue));
  -webkit-background-clip: text; background-clip: text; color: transparent;
}
.ace-brand-sub {
  font-family: var(--ace-mono); font-size: 0.64rem; letter-spacing: 0.16em; text-transform: uppercase;
  color: var(--ace-text-faint); margin-top: 3px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}

.ace-hstrip { display: flex; justify-content: flex-end; align-items: stretch; gap: 0; flex-wrap: nowrap; }
.ace-status {
  display: flex; align-items: center; gap: 12px; padding: 6px 14px; margin-right: 6px;
  border: 1px solid color-mix(in srgb, var(--c) 45%, var(--ace-border));
  background: color-mix(in srgb, var(--c) 9%, transparent); border-radius: var(--ace-r);
}
.ace-status-label, .ace-hstat span {
  font-family: var(--ace-mono); font-size: 0.58rem; letter-spacing: 0.15em;
  color: var(--ace-text-faint); text-transform: uppercase; display: block; white-space: nowrap;
}
.ace-status-value {
  font-family: var(--ace-mono); font-weight: 700; font-size: 0.86rem; letter-spacing: 0.12em; color: var(--c);
  text-shadow: 0 0 12px color-mix(in srgb, var(--c) var(--ace-glow-pct), transparent);
}
.ace-dot {
  width: 9px; height: 9px; border-radius: 50%; background: var(--c); flex-shrink: 0; position: relative;
  box-shadow: 0 0 10px var(--c);
}
.ace-dot::after {
  content: ""; position: absolute; inset: -1px; border-radius: 50%; border: 2px solid var(--c);
  animation: acePing 1.6s cubic-bezier(0, 0, 0.2, 1) infinite;
}
@keyframes acePing { 0% { transform: scale(1); opacity: 0.9; } 80%, 100% { transform: scale(2.8); opacity: 0; } }
.ace-hstat { display: flex; flex-direction: column; justify-content: center; padding: 4px 14px; border-left: 1px solid var(--ace-border); }
.ace-hstat b { font-family: var(--ace-mono); font-size: 0.84rem; color: var(--ace-text); font-weight: 600; white-space: nowrap; }
@media (max-width: 1500px) { .ace-hstat.opt { display: none; } }
@media (max-width: 1150px) { .ace-hstat { display: none; } }
.ace-logo { display: flex; justify-content: flex-end; align-items: center; }
.ace-logo img { max-height: 34px; max-width: 100%; height: auto; width: auto; display: block; }

/* Nav row: tab bar (st.radio) left, theme switch (st.segmented_control) right */
.st-key-ace_navrow { gap: 4px 12px; flex-wrap: wrap !important; }
.st-key-nav [role="radiogroup"] { gap: 0 !important; flex-wrap: nowrap; }
.st-key-nav label[data-baseweb="radio"] {
  margin: 0 !important; padding: 9px 18px 10px; cursor: pointer;
  border-bottom: 2px solid transparent; transition: background 0.15s, border-color 0.15s;
}
.st-key-nav label[data-baseweb="radio"] > div:first-child { display: none; }
.st-key-nav label[data-baseweb="radio"]:hover { background: var(--ace-hover-bg); }
.st-key-nav label[data-baseweb="radio"]:has(input:checked) {
  border-bottom-color: var(--ace-cyan);
  background: linear-gradient(180deg, transparent, color-mix(in srgb, var(--ace-cyan) 12%, transparent));
}
.st-key-nav label[data-baseweb="radio"] p {
  font-family: var(--ace-mono); font-size: 0.74rem; letter-spacing: 0.12em; text-transform: uppercase;
  color: var(--ace-text-dim) !important; font-weight: 600; white-space: nowrap;
}
.st-key-nav label[data-baseweb="radio"]:has(input:checked) p { color: var(--ace-text) !important; }
.st-key-nav label[data-baseweb="radio"]:has(input:checked) [data-testid="stIconMaterial"] { color: var(--ace-cyan); }
@media (max-width: 640px) {
  .st-key-nav label[data-baseweb="radio"] { padding: 9px 10px 10px; }
  .st-key-nav label[data-baseweb="radio"] p { font-size: 0.66rem; letter-spacing: 0.06em; }
}
@media (max-width: 480px) {
  .st-key-nav [role="radiogroup"] { flex-wrap: wrap !important; }
  .st-key-nav label[data-baseweb="radio"] { padding: 9px 5px 10px; }
  .st-key-nav label[data-baseweb="radio"] p { font-size: 0.56rem; letter-spacing: 0.02em; }
  .st-key-nav label[data-baseweb="radio"] [data-testid="stIconMaterial"] { display: none; }
}
.st-key-theme { margin-bottom: 6px; }
.st-key-theme [data-testid="stButtonGroup"] { gap: 0; }
.st-key-theme button {
  min-height: 30px !important; padding: 2px 10px !important; border-radius: var(--ace-r) !important;
  background: var(--ace-well) !important; border: 1px solid var(--ace-border) !important; color: var(--ace-text-faint) !important;
  box-shadow: none !important;
}
/* Icon-only at every width: the label text is hidden, the ::before icon carries the meaning. */
.st-key-theme button p { font-size: 0 !important; letter-spacing: 0; }
.st-key-theme button p::before {
  font-family: 'Material Symbols Rounded'; font-size: 15px; font-weight: normal; letter-spacing: normal; text-transform: none;
  font-feature-settings: 'liga'; vertical-align: -3px; margin-right: 0; display: inline-block; line-height: 1;
}
.st-key-theme button:nth-of-type(1) p::before { content: "dark_mode"; }
.st-key-theme button:nth-of-type(2) p::before { content: "light_mode"; }
.st-key-theme button:hover { color: var(--ace-text) !important; border-color: var(--ace-border-hi) !important; }
.st-key-theme button[data-testid*="Active"] {
  color: var(--ace-cyan) !important; border-color: color-mix(in srgb, var(--ace-cyan) 55%, var(--ace-border)) !important;
  background: color-mix(in srgb, var(--ace-cyan) 12%, var(--ace-surface)) !important;
}

/* ---------- Section headers ---------- */
.ace-sec {
  display: flex; align-items: flex-end; justify-content: space-between; gap: 12px;
  margin-top: 8px; padding-bottom: 8px; border-bottom: 1px solid var(--ace-border);
}
.ace-sec-kicker { font-family: var(--ace-mono); font-size: 0.62rem; letter-spacing: 0.18em; text-transform: uppercase; color: var(--ace-cyan); }
.ace-sec-title { font-family: var(--ace-display); font-size: 1.12rem; font-weight: 600; color: var(--ace-text); margin-top: 2px; }
.ace-sec-aside {
  display: flex; gap: 6px; align-items: center; flex-wrap: wrap; justify-content: flex-end;
  font-family: var(--ace-mono); font-size: 0.66rem; color: var(--ace-text-faint); letter-spacing: 0.08em; text-transform: uppercase;
}
/* Narrow screens: the chips drop under the title instead of squeezing it onto two lines. */
@media (max-width: 640px) {
  .ace-sec { flex-wrap: wrap; align-items: flex-start; }
  .ace-sec-title { white-space: nowrap; }
  .ace-sec-aside { justify-content: flex-start; flex: 1 1 100%; }
}
.ace-chip-sm {
  font-family: var(--ace-mono); font-size: 0.62rem; letter-spacing: 0.12em; text-transform: uppercase; font-weight: 600;
  color: var(--c, var(--ace-text-dim)); border: 1px solid color-mix(in srgb, var(--c, var(--ace-text-faint)) 55%, transparent);
  background: color-mix(in srgb, var(--c, var(--ace-text-faint)) 10%, transparent); padding: 2px 7px; border-radius: var(--ace-r);
  white-space: nowrap;
}

/* ---------- KPI tiles (bento) ---------- */
/* Tiles sit in keyed containers laid out as CSS grids; every tile is also a click target. */
.st-key-bento_ov { display: grid !important; grid-template-columns: 1.15fr 1fr 1fr; grid-auto-rows: minmax(150px, auto); gap: 12px !important; }
.st-key-bento_ov > *:has(.ace-hero) { grid-row: span 2; }
.st-key-bento_zone { display: grid !important; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 10px !important; }
[class*="st-key-bento_"] > * { min-width: 0; height: 100%; }
@media (max-width: 1200px) { .st-key-bento_zone { grid-template-columns: repeat(3, minmax(0, 1fr)); } }
@media (max-width: 900px) {
  .st-key-bento_ov { grid-template-columns: 1fr 1fr; }
  .st-key-bento_ov > *:has(.ace-hero) { grid-column: span 2; grid-row: auto; }
}
@media (max-width: 560px) {
  .st-key-bento_ov { grid-template-columns: 1fr; }
  .st-key-bento_zone { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .st-key-bento_ov > *:has(.ace-hero) { grid-column: auto; }
}
.ace-tile {
  position: relative; overflow: hidden; display: flex; flex-direction: column; min-height: 150px; min-width: 0;
  padding: 14px 16px 12px; border-radius: var(--ace-r); border: 1px solid var(--ace-border);
  background:
    linear-gradient(155deg, color-mix(in srgb, var(--accent) var(--ace-tint), transparent) 0%, transparent 48%),
    linear-gradient(180deg, var(--ace-tile-a), var(--ace-tile-b));
  box-shadow: var(--ace-shadow); transition: border-color 0.2s;
}
.ace-tile { height: 100%; }
.ace-tile:hover { border-color: color-mix(in srgb, var(--accent) 50%, var(--ace-border)); }
/* Chart hint + active state for clickable tiles */
.ace-tile-value .open { position: absolute; right: 0; top: 50%; transform: translateY(-50%); display: inline-flex; color: var(--ace-text-faint); transition: color 0.2s; }
.ace-tile-value .open .ms { font-size: 19px; color: inherit; }
[class*="st-key-clk_"]:hover .ace-tile { border-color: color-mix(in srgb, var(--accent) 55%, var(--ace-border)); }
[class*="st-key-clk_"]:hover .ace-tile .open, .ace-tile.act .open { color: var(--accent); }
.ace-tile.act { border-color: var(--accent); box-shadow: 0 0 0 1px var(--accent), 0 0 22px -6px var(--accent), var(--ace-shadow); }
[class*="st-key-clk_"]:has(button:focus-visible) :is(.ace-tile, .ace-room) { outline: 2px solid var(--ace-cyan); outline-offset: 2px; }
.ace-tile::before {
  content: ""; position: absolute; left: 0; top: 0; right: 0; height: 2px;
  background: linear-gradient(90deg, var(--accent), transparent 75%);
}
.ace-tile-head { display: flex; align-items: center; gap: 8px; color: var(--ace-text-dim); position: relative; z-index: 1; min-width: 0; }
.ace-tile-head .ms { font-size: 17px; color: var(--accent); }
.ace-tile-label { font-size: 0.7rem; font-weight: 600; letter-spacing: 0.1em; text-transform: uppercase; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.ace-tile-tag {
  margin-left: auto; font-family: var(--ace-mono); font-size: 0.58rem; letter-spacing: 0.1em; color: var(--ace-text-faint);
  border: 1px solid var(--ace-border); padding: 1px 6px; border-radius: var(--ace-r); white-space: nowrap; flex-shrink: 0;
}
.ace-tile-tag.band { color: var(--accent); border-color: color-mix(in srgb, var(--accent) 55%, transparent); background: color-mix(in srgb, var(--accent) 12%, transparent); font-weight: 700; }
.ace-tile-value {
  font-family: var(--ace-mono); font-size: 2.1rem; font-weight: 600; color: var(--ace-text); white-space: nowrap;
  letter-spacing: -0.02em; line-height: 1.1; margin-top: 12px; position: relative; z-index: 1;
}
.ace-tile-value .u { font-size: 0.9rem; color: var(--ace-text-dim); font-weight: 500; margin-left: 4px; letter-spacing: 0; }
.st-key-bento_zone .ace-tile { min-height: 132px; padding: 12px 14px 10px; }
.st-key-bento_zone .ace-tile-value { font-size: 1.65rem; margin-top: 10px; }
.ace-tile-foot {
  display: flex; align-items: center; gap: 8px; margin-top: 6px; position: relative; z-index: 1;
  font-family: var(--ace-mono); font-size: 0.68rem; flex-wrap: wrap;
}
.ace-delta { font-weight: 700; padding: 1px 6px; border-radius: var(--ace-r); white-space: nowrap; }
.ace-delta.good { color: var(--ace-emerald); background: color-mix(in srgb, var(--ace-emerald) 13%, transparent); }
.ace-delta.bad { color: var(--ace-rose); background: color-mix(in srgb, var(--ace-rose) 13%, transparent); }
.ace-delta.neutral { color: var(--ace-cyan); background: color-mix(in srgb, var(--ace-cyan) 13%, transparent); }
.ace-delta.flat { color: var(--ace-text-faint); background: var(--ace-hover-bg); }
.ace-delta-note { color: var(--ace-text-faint); white-space: nowrap; }
.ace-spark { position: absolute; left: 0; right: 0; bottom: 0; height: 46px; pointer-events: none; }
.ace-spark img { display: block; width: 100%; height: 100%; }

.ace-hero { min-height: 312px; }
.ace-hero-status { display: flex; align-items: center; gap: 18px; margin-top: 20px; position: relative; z-index: 1; }
.ace-hero-ring {
  width: 66px; height: 66px; border-radius: 50%; flex-shrink: 0; display: grid; place-items: center; position: relative;
  border: 1px solid color-mix(in srgb, var(--accent) 55%, transparent);
  background: radial-gradient(circle, color-mix(in srgb, var(--accent) 28%, transparent), transparent 70%);
}
.ace-hero-ring::before, .ace-hero-ring::after {
  content: ""; position: absolute; inset: -1px; border-radius: 50%; border: 1px solid var(--accent);
  animation: aceRing 2.4s cubic-bezier(0, 0, 0.2, 1) infinite;
}
.ace-hero-ring::after { animation-delay: 1.2s; }
@keyframes aceRing { 0% { transform: scale(1); opacity: 0.7; } 100% { transform: scale(1.7); opacity: 0; } }
.ace-hero-core { width: 18px; height: 18px; border-radius: 50%; background: var(--accent); box-shadow: 0 0 20px var(--accent); }
.ace-hero-word {
  font-family: var(--ace-display); font-size: 2.05rem; font-weight: 700; color: var(--accent); letter-spacing: 0.04em;
  text-transform: uppercase; line-height: 1; text-shadow: 0 0 24px color-mix(in srgb, var(--accent) var(--ace-glow-pct), transparent);
}
.ace-hero-caption { font-family: var(--ace-mono); font-size: 0.7rem; color: var(--ace-text-dim); margin-top: 6px; letter-spacing: 0.04em; }
.ace-chips { display: flex; flex-direction: column; gap: 6px; margin-top: 18px; position: relative; z-index: 1; }
.ace-chip {
  display: flex; align-items: center; gap: 8px; font-size: 0.78rem; color: var(--ace-text);
  padding: 6px 10px; background: var(--ace-well); border: 1px solid var(--ace-border);
  border-left: 2px solid var(--c); border-radius: var(--ace-r); min-width: 0;
}
.ace-chip .ms { font-size: 16px; color: var(--c); flex-shrink: 0; }
.ace-chip .sev { margin-left: auto; font-family: var(--ace-mono); font-size: 0.58rem; font-weight: 700; letter-spacing: 0.14em; color: var(--c); padding-left: 8px; }
.ace-chip.ok { --c: var(--ace-emerald); color: var(--ace-text-dim); }
.ace-hero-stats { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; margin-top: auto; padding-top: 16px; position: relative; z-index: 1; }
.ace-hero-stats > div { padding: 8px 10px; background: var(--ace-well); border: 1px solid var(--ace-border); border-top: 2px solid var(--c); border-radius: var(--ace-r); min-width: 0; }
.ace-hero-stats span { display: block; font-family: var(--ace-mono); font-size: 0.56rem; letter-spacing: 0.14em; text-transform: uppercase; color: var(--ace-text-faint); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.ace-hero-stats b { display: block; font-family: var(--ace-mono); font-size: 1.15rem; font-weight: 600; color: var(--ace-text); margin-top: 2px; }
.ace-hero-stats b i { font-style: normal; font-size: 0.75rem; color: var(--ace-text-faint); margin-left: 2px; }
.ace-hero-foot {
  margin-top: 12px; padding-top: 12px; border-top: 1px dashed var(--ace-border); position: relative; z-index: 1;
  font-family: var(--ace-mono); font-size: 0.66rem; color: var(--ace-text-faint); letter-spacing: 0.05em;
}
.ace-hero-foot b { color: var(--ace-text-dim); font-weight: 600; }

/* ---------- Alert banners ---------- */
.ace-banners { display: flex; flex-direction: column; gap: 8px; }
.ace-banner {
  position: relative; display: flex; align-items: center; gap: 16px; padding: 12px 18px 12px 14px;
  border: 1px solid color-mix(in srgb, var(--c) 55%, transparent); border-left: 4px solid var(--c);
  border-radius: var(--ace-r);
  background:
    linear-gradient(90deg, color-mix(in srgb, var(--c) 15%, transparent), color-mix(in srgb, var(--c) 4%, transparent) 60%, transparent),
    var(--ace-banner-bg);
  animation: aceBannerGlow 2.2s ease-in-out infinite;
}
@keyframes aceBannerGlow {
  0%, 100% { box-shadow: var(--ace-shadow); }
  50% { box-shadow: 0 0 24px -2px color-mix(in srgb, var(--c) 50%, transparent), var(--ace-shadow); }
}
.ace-banner-icon {
  width: 42px; height: 42px; flex-shrink: 0; display: grid; place-items: center; color: var(--c); border-radius: var(--ace-r);
  background: color-mix(in srgb, var(--c) 16%, transparent); border: 1px solid color-mix(in srgb, var(--c) 50%, transparent);
}
.ace-banner-icon .ms { font-size: 25px; }
.ace-banner-kicker { font-family: var(--ace-mono); font-size: 0.6rem; letter-spacing: 0.18em; text-transform: uppercase; color: var(--c); font-weight: 700; }
.ace-banner-title { font-family: var(--ace-display); font-size: 1rem; font-weight: 700; color: var(--ace-text); margin-top: 1px; }
.ace-banner-text { font-size: 0.82rem; color: var(--ace-text-dim); margin-top: 2px; }
.ace-banner-meta { margin-left: auto; font-family: var(--ace-mono); font-size: 0.72rem; font-weight: 600; color: var(--c); white-space: nowrap; padding-left: 12px; text-align: right; }
@media (max-width: 760px) { .ace-banner-meta { display: none; } }

/* ---------- Cards (keyed st.containers) ---------- */
[class*="st-key-card_"] {
  background: linear-gradient(180deg, var(--ace-card-a), var(--ace-card-b)); border: 1px solid var(--ace-border);
  border-radius: var(--ace-r); box-shadow: var(--ace-shadow); padding: 14px 16px 8px; gap: 6px;
}
.ace-card-title { font-size: 0.7rem; font-weight: 600; letter-spacing: 0.1em; text-transform: uppercase; color: var(--ace-text-dim); }
.ace-card-kicker { font-family: var(--ace-mono); font-size: 0.6rem; letter-spacing: 0.18em; text-transform: uppercase; color: var(--ace-cyan); }
.ace-card-big { font-family: var(--ace-display); font-size: 1rem; font-weight: 600; color: var(--ace-text); margin-top: 2px; }
.ace-legend { display: flex; gap: 14px; margin-top: 6px; flex-wrap: wrap; }
.ace-legend-item { display: flex; align-items: center; gap: 6px; font-family: var(--ace-mono); font-size: 0.7rem; color: var(--ace-text-faint); white-space: nowrap; }
.ace-legend-item i { width: 12px; height: 2px; background: var(--c); display: inline-block; box-shadow: 0 0 6px var(--c); }
.ace-legend-item b { color: var(--ace-text); font-weight: 600; }

/* ---------- Click targets ----------
   A real (invisible) st.button is stretched over an HTML tile or room, so the whole box is
   a native, keyboard-focusable control while the visuals stay custom HTML. */
[class*="st-key-clk_"] { position: relative; gap: 0 !important; height: 100%; }
[class*="st-key-clk_"] [data-testid="stElementContainer"]:has(.ace-tile, .ace-room), [class*="st-key-clk_"] [data-testid="stHtml"] { height: 100%; }
[class*="st-key-clkbtn_"] { position: absolute !important; inset: 0; width: 100% !important; height: 100% !important; z-index: 8; margin: 0 !important; }
[class*="st-key-clkbtn_"] > div, [class*="st-key-clkbtn_"] [data-testid="stButton"] { width: 100% !important; height: 100% !important; }
[class*="st-key-clkbtn_"] button { width: 100% !important; height: 100% !important; min-height: 0 !important; padding: 0 !important; opacity: 0; cursor: pointer; border-radius: var(--ace-r) !important; }

/* ---------- Documentation view ---------- */
.ace-doc-steps { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; margin-bottom: 14px; }
.ace-doc-step, .ace-doc-card {
  background: linear-gradient(180deg, var(--ace-card-a), var(--ace-card-b)); border: 1px solid var(--ace-border);
  border-radius: var(--ace-r); box-shadow: var(--ace-shadow); padding: 14px 16px;
}
.ace-doc-step { display: flex; gap: 12px; align-items: flex-start; }
.ace-doc-step .n { font-family: var(--ace-mono); font-size: 1.1rem; font-weight: 700; color: var(--ace-cyan); line-height: 1.2; }
.ace-doc-step p { margin: 0; font-size: 0.85rem; line-height: 1.45; color: var(--ace-text-dim); }
.ace-doc-step p b { color: var(--ace-text); font-weight: 600; }
.ace-doc-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; align-items: stretch; }
.ace-doc-card { display: flex; flex-direction: column; gap: 10px; min-width: 0; }
.ace-doc-card h3 { margin: 2px 0 0; font-family: var(--ace-display); font-size: 1.05rem; font-weight: 600; color: var(--ace-text); }
.ace-doc-card .lead { margin: 0; font-size: 0.86rem; line-height: 1.45; color: var(--ace-text-dim); }
.ace-doc-card ul { margin: 0; padding: 0; list-style: none; display: flex; flex-direction: column; gap: 6px; }
.ace-doc-card li { font-size: 0.82rem; line-height: 1.45; color: var(--ace-text-dim); padding-left: 14px; position: relative; }
.ace-doc-card li::before { content: ""; position: absolute; left: 0; top: 0.6em; width: 5px; height: 5px; background: var(--ace-cyan); border-radius: 1px; }
.ace-doc-card li b { color: var(--ace-text); font-weight: 600; }
.ace-doc-use { margin-top: auto; border-top: 1px dashed var(--ace-border); padding-top: 10px; font-size: 0.82rem; line-height: 1.45; color: var(--ace-text-dim); }
.ace-doc-use span { display: block; font-family: var(--ace-mono); font-size: 0.6rem; letter-spacing: 0.18em; text-transform: uppercase; color: color-mix(in srgb, var(--ace-emerald) 60%, var(--ace-text)); margin-bottom: 3px; }
.ace-doc-card .ace-card-kicker { color: var(--ace-cyan-hi); }
.ace-doc-card.wide { grid-column: 1 / -1; }
.ace-doc-card code { font-family: var(--ace-mono); font-size: 0.78rem; color: var(--ace-text); background: var(--ace-hover-bg); padding: 1px 5px; border-radius: 2px; }
@media (max-width: 1100px) { .ace-doc-grid { grid-template-columns: minmax(0, 1fr); } .ace-doc-card.wide { grid-column: auto; } }
@media (max-width: 800px) { .ace-doc-steps { grid-template-columns: minmax(0, 1fr); } }

/* ---------- Metric detail panel (opens under the tiles) ---------- */
[class*="st-key-close_metric_"] { display: flex; justify-content: flex-end; }
[class*="st-key-close_metric_"] button {
  min-height: 30px !important; padding: 2px 12px !important; border-radius: var(--ace-r) !important; box-shadow: none !important;
  background: var(--ace-well) !important; border: 1px solid var(--ace-border) !important; color: var(--ace-text-dim) !important;
}
[class*="st-key-close_metric_"] button p { font-family: var(--ace-mono); font-size: 0.66rem; font-weight: 700; letter-spacing: 0.12em; text-transform: uppercase; }
[class*="st-key-close_metric_"] button:hover { color: var(--ace-text) !important; border-color: var(--ace-border-hi) !important; }
.ace-mhead { display: flex; flex-direction: column; gap: 4px; }
.ace-mtitle { font-family: var(--ace-display); font-size: 1.05rem; font-weight: 600; color: var(--ace-text); }
.ace-mstats { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px; }
.ace-mstat { min-width: 86px; padding: 6px 12px; border: 1px solid var(--ace-border); background: var(--ace-well); border-radius: var(--ace-r); font-family: var(--ace-mono); }
.ace-mstat span { display: block; font-size: 0.56rem; letter-spacing: 0.14em; text-transform: uppercase; color: var(--ace-text-faint); }
.ace-mstat b { font-size: 0.98rem; font-weight: 600; color: var(--c, var(--ace-text)); white-space: nowrap; }
.ace-mstat b i { font-style: normal; font-size: 0.7rem; font-weight: 500; color: var(--ace-text-dim); margin-left: 3px; }

/* ---------- Terminal log (dark console in both themes) ---------- */
.ace-term {
  border: 1px solid var(--term-border); border-radius: var(--ace-r); background: var(--term-bg); overflow: hidden;
  box-shadow: inset 0 2px 14px rgba(0,0,0,0.8), var(--ace-shadow);
}
.ace-term-bar {
  display: flex; align-items: center; gap: 12px; padding: 8px 12px; border-bottom: 1px solid var(--term-border);
  background: linear-gradient(180deg, var(--term-bar-a), var(--term-bar-b)); font-family: var(--ace-mono); font-size: 0.66rem; color: var(--term-faint);
}
.ace-term-dots { display: flex; gap: 6px; flex-shrink: 0; }
.ace-term-dots i { width: 9px; height: 9px; border-radius: 50%; display: block; }
.ace-term-dots i:nth-child(1) { background: rgba(244,63,94,0.7); }
.ace-term-dots i:nth-child(2) { background: rgba(245,158,11,0.7); }
.ace-term-dots i:nth-child(3) { background: rgba(16,185,129,0.7); }
.ace-term-title { color: var(--term-dim); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0; }
.ace-term-right { margin-left: auto; display: flex; gap: 12px; align-items: center; white-space: nowrap; letter-spacing: 0.08em; }
.ace-term-live { color: var(--term-emerald); display: flex; align-items: center; gap: 6px; font-weight: 700; }
.ace-term-live .ace-dot { --c: var(--term-emerald); width: 6px; height: 6px; }
.ace-term-body {
  overflow-y: auto; padding: 6px 0; font-family: var(--ace-mono); font-size: 0.76rem; line-height: 1.55;
  background-image: repeating-linear-gradient(0deg, rgba(255,255,255,0.014) 0 1px, transparent 1px 3px);
}
.ace-line { padding: 7px 14px 7px 12px; border-left: 2px solid transparent; }
.ace-line + .ace-line { border-top: 1px solid rgba(42,47,61,0.35); }
.ace-line:hover { background: rgba(255,255,255,0.025); }
.ace-line.sev-critical { border-left-color: var(--term-rose); }
.ace-line.sev-elevated { border-left-color: var(--term-amber); }
.ace-line.sev-info { border-left-color: var(--term-cyan); }
.ace-line-head { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; }
.ace-t { color: var(--term-faint); }
.ace-sev { font-size: 0.6rem; font-weight: 700; letter-spacing: 0.1em; padding: 0 5px; border: 1px solid currentColor; border-radius: 2px; }
.ace-sev.critical { color: var(--term-rose); }
.ace-sev.elevated { color: var(--term-amber); }
.ace-sev.info { color: var(--term-cyan); }
.ace-lbl { color: var(--term-label); font-weight: 600; }
.ace-new { font-size: 0.56rem; font-weight: 800; letter-spacing: 0.14em; color: #04121A; background: var(--term-label); padding: 0 5px; border-radius: 2px; }
.ace-payload { margin-top: 2px; word-break: break-word; color: var(--term-green); }
.ace-payload.pl-facilio { color: var(--term-yellow); }
.ace-payload .tree { color: var(--term-tree); }
.ace-payload .proto { font-weight: 700; }
.ace-payload .arrow { color: var(--term-faint); margin: 0 4px; }
.ace-line.is-new { animation: aceNewLine 2.8s ease-out 1; }
.ace-line.is-new .ace-lbl { text-shadow: 0 0 10px rgba(34,211,238,0.75); }
@keyframes aceNewLine {
  0% { background: rgba(6,182,212,0.24); box-shadow: inset 0 0 0 1px rgba(6,182,212,0.65), 0 0 22px rgba(6,182,212,0.35); }
  100% { background: transparent; box-shadow: none; }
}
.ace-cursor { padding: 8px 14px; color: var(--term-faint); }
.ace-cursor b { color: var(--term-emerald); font-weight: 600; }
.ace-caret { display: inline-block; width: 7px; height: 13px; background: var(--term-green); vertical-align: -2px; margin-left: 4px; animation: aceBlink 1s steps(1) infinite; }
@keyframes aceBlink { 50% { opacity: 0; } }
@media (max-width: 640px) { .ace-term-title { display: none; } }

/* Automation rules panel */
.ace-rules { display: flex; flex-direction: column; gap: 6px; margin-top: 8px; padding-bottom: 8px; }
.ace-rule {
  display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 3px 10px; padding: 9px 12px; border-radius: var(--ace-r);
  background: var(--ace-well); border: 1px solid var(--ace-border); border-left: 2px solid var(--c);
}
.ace-rule.off { --c: var(--ace-off); }
.ace-rule-name { font-size: 0.78rem; font-weight: 600; color: var(--ace-text); }
.ace-rule.off .ace-rule-name { color: var(--ace-text-dim); }
.ace-rule-state { font-family: var(--ace-mono); font-size: 0.6rem; letter-spacing: 0.14em; font-weight: 700; color: var(--c); display: flex; align-items: center; gap: 6px; }
.ace-rule.off .ace-rule-state { color: var(--ace-text-faint); }
.ace-rule-state .ace-dot { width: 6px; height: 6px; }
.ace-rule-cond { font-family: var(--ace-mono); font-size: 0.66rem; color: var(--ace-text-faint); }
.ace-rule-fired { font-family: var(--ace-mono); font-size: 0.62rem; color: var(--ace-text-faint); text-align: right; white-space: nowrap; }

/* ---------- Blueprint floor plan ---------- */
.st-key-bp { gap: 0 !important; border: 1px solid var(--ace-border); border-radius: var(--ace-r); background: var(--ace-bp-bg); box-shadow: var(--ace-shadow); }
.ace-bp-bar {
  display: flex; justify-content: space-between; align-items: center; gap: 10px; padding: 9px 14px;
  border-bottom: 1px solid var(--ace-border); background: linear-gradient(180deg, var(--ace-bp-bar-a), var(--ace-bp-bar-b));
  font-family: var(--ace-mono); font-size: 0.64rem; letter-spacing: 0.12em; text-transform: uppercase; color: var(--ace-text-faint);
}
.ace-bp-bar b { color: var(--ace-cyan); font-weight: 600; }
.st-key-bp_canvas {
  gap: 0 !important; position: relative; padding: 36px 30px 30px 40px; background-color: var(--ace-bp-canvas);
  background-image:
    linear-gradient(var(--ace-bp-grid-major) 1px, transparent 1px),
    linear-gradient(90deg, var(--ace-bp-grid-major) 1px, transparent 1px),
    linear-gradient(var(--ace-bp-grid-minor) 1px, transparent 1px),
    linear-gradient(90deg, var(--ace-bp-grid-minor) 1px, transparent 1px);
  background-size: 96px 96px, 96px 96px, 16px 16px, 16px 16px;
  background-position: -1px -1px;
}
/* The decorations are absolutely placed against the canvas, so their wrapper must not be a positioning context. */
.st-key-bp_canvas [data-testid="stElementContainer"]:has(.ace-bp-dim) { position: static !important; height: 0; min-height: 0; }
.ace-bp-dim { position: absolute; display: flex; align-items: center; gap: 8px; font-family: var(--ace-mono); font-size: 0.58rem; letter-spacing: 0.12em; color: var(--ace-bp-label); }
.ace-bp-dim i { flex: 1; background: var(--ace-bp-ink); opacity: 0.8; }
.ace-bp-dim.top { top: 12px; left: 40px; right: 30px; }
.ace-bp-dim.top i { height: 1px; }
.ace-bp-dim.side { left: 12px; top: 36px; bottom: 30px; flex-direction: column; }
.ace-bp-dim.side i { width: 1px; }
.ace-bp-dim.side span { writing-mode: vertical-rl; transform: rotate(180deg); }
.ace-bp-compass {
  position: absolute; right: 8px; top: 6px; font-family: var(--ace-mono); font-size: 0.6rem; font-weight: 700;
  color: var(--ace-bp-label); display: flex; flex-direction: column; align-items: center; line-height: 1;
}
.ace-bp-compass .ms { font-size: 16px; color: var(--ace-cyan); }
.st-key-bp_plan {
  font-size: calc(16px * var(--bp-z, 1)); /* zoom: every size inside the plan is in em */
  display: grid !important; gap: 6px !important; padding: 6px; position: relative;
  grid-template-columns: 1.3fr repeat(6, minmax(0, 1fr)) 1.3fr;
  grid-template-rows: calc(92px * var(--bp-z, 1)) calc(150px * var(--bp-z, 1)) calc(86px * var(--bp-z, 1)) calc(26px * var(--bp-z, 1)) calc(86px * var(--bp-z, 1)) calc(92px * var(--bp-z, 1));
  grid-template-areas:
    "o1 o1 o1 o1 o2 o2 o2 o2"
    "o3 lf lf lf lf lf lf o4"
    "o3 m1 m1 m2 m2 m3 m3 o4"
    "o3 hw hw hw hw hw hw o4"
    "o3 m4 m4 m5 m5 m6 m6 o4"
    "o5 o5 o5 o5 o6 o6 o6 o6";
  border: 2px solid var(--ace-bp-ink); outline: 1px solid var(--ace-bp-ink-faint); outline-offset: 5px;
  background: var(--ace-bp-plan-bg);
}
.st-key-bp_plan > * { min-width: 0; min-height: 0; height: 100%; }
.st-key-bp_plan > *:has(.ace-hall) { grid-area: hw; }
.ace-room {
  position: relative; min-width: 0; padding: 0.5em 0.625em; display: flex; flex-direction: column; justify-content: space-between;
  height: 100%; border-radius: var(--ace-r); cursor: pointer;
  background: linear-gradient(180deg, var(--ace-room-a), var(--ace-room-b));
  border: 1px solid color-mix(in srgb, var(--c) 50%, var(--ace-border));
  box-shadow:
    inset 0 0 0 1px var(--ace-room-edge),
    inset 0 0 24px color-mix(in srgb, var(--c) var(--ace-room-tint), transparent),
    0 0 12px -4px color-mix(in srgb, var(--c) 40%, transparent);
  transition: transform 0.18s ease, box-shadow 0.18s ease, border-color 0.18s ease;
}
/* The hovered room is raised as a whole (not the room div itself) so the click-target button always stays on top of it. */
.st-key-bp_plan [class*="st-key-clk_"]:hover { z-index: 30; }
[class*="st-key-clk_"]:hover .ace-room {
  transform: translateY(-3px); border-color: var(--c);
  box-shadow:
    inset 0 0 0 1px var(--ace-room-edge),
    inset 0 0 32px color-mix(in srgb, var(--c) calc(var(--ace-room-tint) * 2), transparent),
    0 16px 30px -10px var(--ace-room-lift),
    0 0 22px -2px color-mix(in srgb, var(--c) 55%, transparent);
}
.ace-room.sev { animation: aceRoomAlarm 1.8s ease-in-out infinite; }
@keyframes aceRoomAlarm {
  50% { box-shadow: inset 0 0 36px color-mix(in srgb, var(--c) 34%, transparent), 0 0 26px -2px color-mix(in srgb, var(--c) 75%, transparent); }
}
.ace-room.sel { outline: 1px dashed var(--ace-cyan); outline-offset: 3px; }
.ace-room.sel::after {
  content: "SELECTED"; position: absolute; top: -8px; right: 8px; padding: 1px 5px;
  font-family: var(--ace-mono); font-size: 0.5rem; font-weight: 800; letter-spacing: 0.14em;
  background: var(--ace-cyan); color: #FFFFFF;
}
.ace-room-top { display: flex; justify-content: space-between; align-items: center; gap: 0.375em; }
.ace-room-id { font-family: var(--ace-mono); font-size: 0.56em; letter-spacing: 0.12em; color: var(--ace-text-faint); }
.ace-room-led { width: 0.4375em; height: 0.4375em; background: var(--c); box-shadow: 0 0 8px var(--c); flex-shrink: 0; }
.ace-room-name { font-family: var(--ace-display); font-size: 0.82em; font-weight: 600; color: var(--ace-text); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.ace-room-meta { display: flex; flex-wrap: wrap; gap: 0 0.625em; max-height: 1.45em; font-family: var(--ace-mono); font-size: 0.66em; color: var(--ace-text-dim); white-space: nowrap; overflow: hidden; }
.ace-room-meta .ms { font-size: 1.2em; color: var(--ace-text-faint); margin-right: 0.2em; vertical-align: -0.15em; }
.ace-room-meta .b { color: var(--c); font-weight: 600; }
.ace-hall {
  height: 100%; display: flex; align-items: center; justify-content: center; gap: 0.875em; min-width: 0; overflow: hidden;
  border: 1px dashed var(--ace-bp-ink); font-family: var(--ace-mono); font-size: 0.56em; white-space: nowrap;
  letter-spacing: 0.34em; color: var(--ace-bp-label);
}
.ace-hall .ms { font-size: 0.875em; color: var(--ace-bp-label); }
.ace-loft { display: flex; align-items: center; gap: 1.375em; flex: 1; padding-top: 0.375em; min-width: 0; }
.ace-tables { display: grid; grid-template-columns: repeat(4, 2em); gap: 0.875em 1em; flex-shrink: 0; }
.ace-table { width: 2em; height: 0.9375em; border: 1px solid var(--ace-bp-ink); background: var(--ace-hover-bg); position: relative; }
.ace-table::before, .ace-table::after { content: ""; position: absolute; left: 0.4375em; right: 0.4375em; height: 0.1875em; border: 1px solid var(--ace-bp-ink); opacity: 0.75; }
.ace-table::before { top: -0.375em; }
.ace-table::after { bottom: -0.375em; }
.ace-loft-stats { flex: 1; display: flex; flex-direction: column; gap: 0.5em; min-width: 0; }
.ace-cap-label { font-family: var(--ace-mono); font-size: 0.58em; letter-spacing: 0.12em; color: var(--ace-text-faint); display: flex; justify-content: space-between; }
.ace-cap-bar { height: 0.25em; background: var(--ace-bg-inset); border: 1px solid var(--ace-border); margin-top: 0.25em; }
.ace-cap-bar i { display: block; height: 100%; background: var(--c); box-shadow: 0 0 8px var(--c); }
/* Blueprint responsiveness keys off the plan's own width (container queries),
   so it adapts identically whether the sidebar is open or collapsed. */
.st-key-bp { container-type: inline-size; }
@container (max-width: 900px) {
  .ace-tables { grid-template-columns: repeat(4, 1.25em); gap: 0.75em 0.625em; }
  .ace-table { width: 1.25em; }
  .ace-table::before, .ace-table::after { left: 0.25em; right: 0.25em; }
}
@container (max-width: 640px) {
  .st-key-bp_canvas { padding: 30px 14px 16px 30px; }
  .st-key-bp_plan { grid-template-columns: 1fr repeat(6, minmax(0, 1fr)) 1fr; grid-template-rows: calc(70px * var(--bp-z, 1)) calc(110px * var(--bp-z, 1)) calc(70px * var(--bp-z, 1)) calc(22px * var(--bp-z, 1)) calc(70px * var(--bp-z, 1)) calc(70px * var(--bp-z, 1)); }
  .ace-room { padding: 0.375em 0.4375em; }
  .ace-room-meta, .ace-tables, .ace-hall .ms { display: none; }
  .ace-loft .ace-room-meta { display: flex; }
  .ace-hall { letter-spacing: 0.2em; }
}
@container (max-width: 560px) {
  /* Room names would truncate ("Meeting R…"): promote the room code instead. */
  .ace-room:not(:has(.ace-loft)) .ace-room-name { display: none; }
  .ace-room-id { font-size: 0.66em; font-weight: 700; color: var(--ace-text); letter-spacing: 0.06em; }
  .ace-hall span.t { display: none; }
  .ace-bp-legend .hint { display: none; }
  /* The middle-right meeting rooms open their (hidden until hover) cards leftward too, so no card
     reaches past the plan's right edge and widens the page. */
  .st-key-clk_room_meeting_room_2 .ace-tip, .st-key-clk_room_meeting_room_5 .ace-tip { left: auto; right: 6px; }
}
@container (max-width: 440px) {
  /* Phone widths: every column may shrink below its content's min width (no grid overflow), the frame
     gives the rooms a little more room, zooming in no longer enlarges the text (only the row heights),
     and a narrow room puts its status LED under the code instead of pushing it out of the room. */
  .st-key-bp_canvas { padding: 30px 8px 14px 28px; }
  .st-key-bp_plan {
    font-size: calc(16px * min(var(--bp-z, 1), 1)); gap: 4px !important; padding: 4px;
    grid-template-columns: minmax(0, 1.3fr) repeat(6, minmax(0, 1fr)) minmax(0, 1.3fr);
  }
  .ace-room { padding: 0.375em 0.25em; }
  .ace-room-top { flex-wrap: wrap; row-gap: 0.25em; }
  .ace-room-id { letter-spacing: 0.02em; }
}
.ace-tip {
  position: absolute; left: 6px; bottom: calc(100% + 10px); min-width: 214px; padding: 10px 12px; z-index: 40;
  background: var(--ace-tip-bg); border: 1px solid color-mix(in srgb, var(--c) 70%, transparent); border-radius: var(--ace-r);
  box-shadow: 0 18px 40px -12px var(--ace-tip-shadow), 0 0 18px -6px var(--c);
  opacity: 0; visibility: hidden; transform: translateY(4px); pointer-events: none;
  transition: opacity 0.14s ease, transform 0.14s ease, visibility 0.14s;
}
[class*="st-key-clk_"]:hover .ace-room .ace-tip { opacity: 1; visibility: visible; transform: translateY(0); }
.ace-room.tip-down .ace-tip { bottom: auto; top: calc(100% + 10px); transform: translateY(-4px); }
[class*="st-key-clk_"]:hover .ace-room.tip-down .ace-tip { transform: translateY(0); }
.ace-room.tip-right .ace-tip { left: auto; right: 6px; }
.ace-tip-head { display: flex; justify-content: space-between; align-items: center; gap: 10px; padding-bottom: 6px; margin-bottom: 6px; border-bottom: 1px solid var(--ace-border); }
.ace-tip-name { font-family: var(--ace-display); font-weight: 600; font-size: 0.84rem; color: var(--ace-text); white-space: nowrap; }
.ace-tip-band { font-family: var(--ace-mono); font-size: 0.58rem; font-weight: 700; letter-spacing: 0.12em; color: var(--c); border: 1px solid var(--c); padding: 0 5px; white-space: nowrap; }
.ace-tip-row { display: flex; justify-content: space-between; gap: 18px; font-family: var(--ace-mono); font-size: 0.72rem; color: var(--ace-text-faint); line-height: 1.75; white-space: nowrap; }
.ace-tip-row b { color: var(--ace-text); font-weight: 600; }
.ace-bp-legend {
  display: flex; flex-wrap: wrap; gap: 8px 16px; align-items: center; padding: 10px 14px; border-top: 1px solid var(--ace-border);
  font-family: var(--ace-mono); font-size: 0.64rem; color: var(--ace-text-faint); letter-spacing: 0.08em; text-transform: uppercase;
}
.ace-bp-legend span { display: flex; align-items: center; gap: 6px; }
.ace-bp-legend i { width: 9px; height: 9px; background: var(--c); box-shadow: 0 0 6px var(--c); }
.ace-bp-legend .hint { margin-left: auto; text-transform: none; letter-spacing: 0.02em; }

/* ---------- Floor-plan resizer: width handle + zoom (state lives in two CSS variables set by the controller) ---------- */
.st-key-bp { position: relative; }
.st-key-bp [data-testid="stElementContainer"]:has(.ace-bp-bar) { position: static !important; }
@media (min-width: 1101px) {
  .st-key-zone_layout [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:first-child {
    flex: 0 0 var(--bp-w, 71.5%) !important; width: var(--bp-w, 71.5%) !important; max-width: 100%; min-width: 0 !important;
  }
  .st-key-zone_layout [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:last-child {
    flex: 1 1 12rem !important; width: auto !important; min-width: 12rem !important;
  }
}
.ace-bp-handle {
  position: absolute; z-index: 20; top: 0; bottom: 0; right: -17px; width: 22px; display: flex; align-items: center; justify-content: center;
  cursor: col-resize; touch-action: none; outline: none;
}
.ace-bp-handle i {
  width: 4px; height: 56px; border-radius: 2px; background: var(--ace-border-hi);
  background-image: radial-gradient(circle, var(--ace-text-faint) 1px, transparent 1.5px); background-size: 4px 8px; background-position: center;
  transition: background-color 0.15s, box-shadow 0.15s, height 0.15s;
}
.ace-bp-handle:hover i, .ace-bp-handle:focus-visible i, body.ace-bp-dragging .ace-bp-handle i {
  height: 84px; background-color: var(--ace-cyan); box-shadow: 0 0 12px -1px var(--ace-cyan);
}
@media (max-width: 1100px) { .ace-bp-handle { display: none; } }
body.ace-bp-dragging, body.ace-bp-dragging * { cursor: col-resize !important; user-select: none !important; }
body.ace-bp-dragging .st-key-bp_plan { pointer-events: none; }
body.ace-bp-dragging .ace-room { transition: none !important; }
.ace-bp-bar .tools { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; justify-content: flex-end; }
.ace-bp-bar .tools button {
  width: 24px; height: 22px; padding: 0; display: inline-flex; align-items: center; justify-content: center; cursor: pointer;
  border: 1px solid var(--ace-border); background: var(--ace-well); color: var(--ace-text-dim); border-radius: var(--ace-r);
  font-family: var(--ace-mono); font-size: 0.8rem; line-height: 1; transition: color 0.15s, border-color 0.15s;
}
.ace-bp-bar .tools button.wide { width: auto; padding: 0 8px; font-size: 0.6rem; letter-spacing: 0.12em; text-transform: uppercase; }
.ace-bp-bar .tools button:hover { color: var(--ace-cyan); border-color: var(--ace-cyan); }
.ace-bp-bar .tools button:focus-visible { outline: 2px solid var(--ace-cyan); outline-offset: 1px; }
.ace-bp-bar .tools .lbl { min-width: 34px; text-align: center; color: var(--ace-text); font-weight: 600; letter-spacing: 0.04em; }
.ace-bp-bar input[type="range"] { width: 88px; height: 18px; margin: 0; accent-color: var(--ace-cyan); cursor: pointer; background: transparent; }
.ace-bp-bar .sep { width: 1px; height: 14px; background: var(--ace-border); margin: 0 4px; }

/* Zone layout: the control panel stacks under the blueprint on tablet widths. */
@media (max-width: 1100px) {
  .st-key-zone_layout [data-testid="stHorizontalBlock"] { flex-wrap: wrap !important; }
  .st-key-zone_layout [data-testid="stColumn"] { flex: 1 1 100% !important; width: 100% !important; min-width: 100% !important; }
}

/* Zone summary panel */
.ace-dist { display: flex; height: 8px; gap: 2px; margin: 10px 0 10px; }
.ace-dist i { background: var(--c); box-shadow: 0 0 8px -2px var(--c); }
.ace-dist-legend { display: grid; grid-template-columns: 1fr 1fr; gap: 5px 14px; font-family: var(--ace-mono); font-size: 0.68rem; color: var(--ace-text-faint); }
.ace-dist-legend span { display: flex; align-items: center; gap: 6px; min-width: 0; }
.ace-dist-legend i { width: 8px; height: 8px; background: var(--c); }
.ace-dist-legend b { margin-left: auto; color: var(--ace-text); font-weight: 600; }
.ace-hot { margin-top: 12px; padding-top: 10px; border-top: 1px solid var(--ace-border); }
.ace-hot-title { font-family: var(--ace-mono); font-size: 0.6rem; letter-spacing: 0.16em; color: var(--ace-text-faint); text-transform: uppercase; margin-bottom: 8px; }
.ace-hot-row { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 3px 8px; font-size: 0.76rem; color: var(--ace-text); margin-bottom: 9px; }
.ace-hot-row .s { font-family: var(--ace-mono); color: var(--c); font-weight: 600; font-size: 0.72rem; }
.ace-hot-bar { grid-column: 1 / -1; height: 3px; background: var(--ace-bg-inset); }
.ace-hot-bar i { display: block; height: 100%; background: var(--c); box-shadow: 0 0 6px var(--c); }

/* ---------- Industrial control modules ---------- */
[class*="st-key-ctl_"] {
  position: relative; padding: 14px; gap: 12px; border-radius: var(--ace-r);
  background: linear-gradient(180deg, var(--ace-card-a), var(--ace-card-b)); border: 1px solid var(--ace-border); box-shadow: var(--ace-shadow);
}
[class*="st-key-ctl_"]::before {
  content: ""; position: absolute; top: 0; left: 0; right: 0; height: 2px;
  background: linear-gradient(90deg, var(--accent), transparent 70%);
}
.st-key-ctl_filter { --accent: var(--ace-amber); }
.st-key-ctl_recal { --accent: var(--ace-cyan); }
.st-key-ctl_clean { --accent: var(--ace-rose); }
.ace-ctl { display: flex; gap: 12px; align-items: flex-start; min-width: 0; }
.ace-ctl-icon {
  width: 40px; height: 40px; flex-shrink: 0; display: grid; place-items: center; color: var(--accent); border-radius: var(--ace-r);
  border: 1px solid color-mix(in srgb, var(--accent) 45%, var(--ace-border)); background: color-mix(in srgb, var(--accent) 12%, transparent);
}
.ace-ctl-icon .ms { font-size: 22px; }
.ace-ctl-title { font-weight: 600; font-size: 0.9rem; color: var(--ace-text); }
.ace-ctl-sub { font-size: 0.74rem; color: var(--ace-text-faint); margin-top: 2px; }
.ace-led { margin-left: auto; display: flex; align-items: center; gap: 6px; font-family: var(--ace-mono); font-size: 0.58rem; font-weight: 700; letter-spacing: 0.14em; color: var(--lc); white-space: nowrap; }
.ace-led i { width: 7px; height: 7px; background: var(--lc); box-shadow: 0 0 8px var(--lc); }
.ace-led.off { --lc: var(--ace-led-off); color: var(--ace-text-faint); }
.ace-led.off i { box-shadow: none; }
.ace-ctl-gauge { margin-top: 12px; font-family: var(--ace-mono); font-size: 0.66rem; color: var(--ace-text-faint); display: flex; justify-content: space-between; gap: 8px; letter-spacing: 0.06em; }
.ace-ctl-gauge span { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.ace-ctl-gauge b { color: var(--ace-text); }
.ace-ctl-bar { height: 5px; background: var(--ace-bg-inset); border: 1px solid var(--ace-border); margin-top: 5px; position: relative; }
.ace-ctl-bar i { display: block; height: 100%; background: var(--accent); box-shadow: 0 0 8px var(--accent); }
.ace-ctl-bar.off i { background: var(--ace-off); box-shadow: none; }

[class*="st-key-ctl_"] button {
  min-height: 48px; border-radius: var(--ace-r) !important; color: var(--ace-btn-text) !important;
  background: linear-gradient(180deg, var(--ace-btn-a) 0%, var(--ace-btn-b) 46%, var(--ace-btn-c) 54%, var(--ace-btn-d) 100%) !important;
  border: 1px solid var(--ace-btn-border) !important; border-top-color: var(--ace-btn-border-top) !important; border-bottom-color: var(--ace-btn-border-bottom) !important;
  box-shadow: inset 0 1px 0 var(--ace-btn-hi), inset 0 -2px 0 rgba(0,0,0,0.12), var(--ace-shadow) !important;
  transition: border-color 0.15s, box-shadow 0.15s, transform 0.06s, color 0.15s;
}
[class*="st-key-ctl_"] button p {
  font-family: var(--ace-mono); font-size: 0.74rem; font-weight: 700; letter-spacing: 0.12em; text-transform: uppercase;
}
[class*="st-key-ctl_"] button [data-testid="stIconMaterial"] { color: var(--accent); }
[class*="st-key-ctl_"] button:hover:not(:disabled) {
  color: var(--ace-btn-hover-text) !important; border-color: var(--accent) !important;
  box-shadow:
    inset 0 1px 0 var(--ace-btn-hi), inset 0 -2px 0 rgba(0,0,0,0.12),
    0 0 0 1px color-mix(in srgb, var(--accent) 35%, transparent),
    0 0 22px -4px color-mix(in srgb, var(--accent) 70%, transparent) !important;
}
[class*="st-key-ctl_"] button:active:not(:disabled) {
  transform: translateY(1px); background: linear-gradient(180deg, var(--ace-btn-press-a), var(--ace-btn-press-b)) !important;
  box-shadow: inset 0 3px 8px var(--ace-btn-press-shadow) !important;
}
[class*="st-key-ctl_"] button:focus-visible { outline: 1px solid var(--accent); outline-offset: 2px; }
[class*="st-key-ctl_"] button:disabled {
  color: var(--ace-btn-dis-text) !important; cursor: not-allowed; border-color: var(--ace-btn-dis-border) !important;
  background: repeating-linear-gradient(-45deg, var(--ace-btn-dis-a) 0 6px, var(--ace-btn-dis-b) 6px 12px) !important;
  box-shadow: inset 0 1px 6px rgba(0,0,0,0.12) !important;
}
[class*="st-key-ctl_"] button:disabled [data-testid="stIconMaterial"] { color: var(--ace-btn-dis-text); }

/* ---------- Native widgets, re-skinned so both themes are consistent ---------- */
[data-testid="stWidgetLabel"] p { font-size: 0.78rem; font-weight: 500; color: var(--ace-label) !important; }
[data-testid="stWidgetLabel"] [data-testid="stIconMaterial"] { color: var(--ace-cyan); }
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p { color: var(--ace-text-faint) !important; opacity: 1 !important; }
[data-baseweb="select"] > div {
  background-color: var(--ace-input-bg) !important; border-color: var(--ace-border) !important;
  font-family: var(--ace-mono); font-size: 0.82rem; color: var(--ace-text) !important;
}
[data-baseweb="select"] div, [data-baseweb="select"] input { color: var(--ace-text) !important; }
[data-baseweb="select"] svg { color: var(--ace-text-dim) !important; }
/* Select dropdown (virtualized list in a portal). Scoped with :has() so help
   tooltips, which also render in baseweb popovers, keep their native styling. */
[data-baseweb="popover"]:has([data-testid="stSelectboxVirtualDropdown"]),
[data-baseweb="popover"]:has([data-testid="stSelectboxVirtualDropdown"]) > div,
[data-testid="stSelectboxVirtualDropdown"] {
  background: var(--ace-surface) !important; color: var(--ace-text) !important;
}
[data-baseweb="popover"]:has([data-testid="stSelectboxVirtualDropdown"]) {
  border: 1px solid var(--ace-border); box-shadow: var(--ace-shadow-lg); border-radius: var(--ace-r);
}
[data-testid="stSelectboxVirtualDropdown"] li[role="option"] { color: var(--ace-text) !important; font-family: var(--ace-mono); font-size: 0.8rem; }
[data-testid="stSelectboxVirtualDropdown"] li[role="option"]:hover,
[data-testid="stSelectboxVirtualDropdown"] li[aria-selected="true"] { background: var(--ace-hover-bg) !important; }
[data-testid="stCheckbox"] p { color: var(--ace-label) !important; font-size: 0.8rem; }
/* st.toggle: track = label's first div, knob = its child. */
.st-key-drive_with_sidebar label > div:first-child { background-color: var(--ace-border-hi) !important; }
.st-key-drive_with_sidebar label:has(input:checked) > div:first-child { background-color: var(--ace-cyan) !important; }
.st-key-drive_with_sidebar label > div:first-child > div { background-color: #FFFFFF !important; box-shadow: 0 1px 3px rgba(0,0,0,0.3); }
[data-testid="stTooltipIcon"], [data-testid="stTooltipHoverTarget"] svg { color: var(--ace-text-faint) !important; }
[data-testid="stSidebarCollapseButton"] button, [data-testid="stExpandSidebarButton"],
[data-testid="stSidebarCollapseButton"] button *, [data-testid="stExpandSidebarButton"] * { color: var(--ace-text-dim) !important; opacity: 1 !important; }

/* ---------- Sidebar ---------- */
section[data-testid="stSidebar"] { background: linear-gradient(180deg, var(--ace-sidebar-a) 0%, var(--ace-sidebar-b) 100%) !important; border-right: 1px solid var(--ace-border); }
section[data-testid="stSidebar"] > div { background: transparent !important; }
[data-testid="stSidebarUserContent"] { padding-top: 0 !important; }
[data-testid="stSidebar"] [data-testid="stExpander"] details {
  border: 1px solid var(--ace-border) !important; border-radius: var(--ace-r); box-shadow: var(--ace-shadow);
  background: linear-gradient(180deg, var(--ace-exp-a), var(--ace-exp-b)) !important;
}
[data-testid="stSidebar"] [data-testid="stExpander"] summary { color: var(--ace-text) !important; background: transparent !important; }
[data-testid="stSidebar"] [data-testid="stExpander"] summary:hover { background: var(--ace-hover-bg); }
[data-testid="stSidebar"] [data-testid="stExpander"] summary p {
  font-family: var(--ace-mono); font-size: 0.7rem; font-weight: 700; letter-spacing: 0.12em; text-transform: uppercase; color: var(--ace-text) !important;
}
[data-testid="stSidebar"] [data-testid="stExpander"] summary [data-testid="stIconMaterial"] { color: var(--ace-cyan) !important; }
[data-testid="stSidebar"] [data-testid="stExpander"] summary svg { color: var(--ace-text-dim) !important; }
[data-testid="stSidebar"] [data-testid="stExpanderDetails"] { border-top: 1px solid var(--ace-border); background: transparent !important; }
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] { font-family: var(--ace-mono); font-size: 0.7rem; letter-spacing: 0.04em; }
[data-testid="stSlider"] [role="slider"] {
  background: var(--ace-surface) !important; border: 2px solid var(--ace-cyan) !important; border-radius: 2px !important;
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--ace-cyan) 16%, transparent), 0 0 12px color-mix(in srgb, var(--ace-cyan) 50%, transparent) !important;
}
[data-testid="stSliderThumbValue"] { font-family: var(--ace-mono); font-weight: 600; color: var(--ace-cyan-hi) !important; }
[data-testid="stSliderTickBar"], [data-testid="stSliderTickBar"] p { font-family: var(--ace-mono); font-size: 0.62rem; color: var(--ace-text-faint) !important; }

/* Sidebar top: the built-in header strip only holds the collapse arrow, so let it float
   in the corner and start the sidebar content at the very top. The label is centred on the
   header's title row and the panels follow closely beneath it. */
[data-testid="stSidebarHeader"] { height: 0 !important; min-height: 0 !important; padding: 0 !important; overflow: visible !important; }
[data-testid="stSidebarCollapseButton"] { position: absolute !important; top: 14px; right: 12px; z-index: 3; }
[data-testid="stSidebarUserContent"] { padding-top: 0 !important; }
.ace-sb-brand { box-sizing: border-box; height: 72px; margin: -14px 0 -4px; display: flex; align-items: center; border-bottom: 1px solid var(--ace-border); }
.ace-sb-sub { font-family: var(--ace-mono); font-size: 0.64rem; font-weight: 600; letter-spacing: 0.16em; color: var(--ace-text-dim); text-transform: uppercase; }
.ace-live { border: 1px solid var(--ace-border); background: var(--ace-well); padding: 10px 12px; margin: 2px 0 14px; border-radius: var(--ace-r); font-family: var(--ace-mono); font-size: 0.66rem; --c: var(--ace-emerald); }
.ace-live.warn { --c: var(--ace-amber); }
.ace-live .h { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 6px; color: var(--ace-text-faint); letter-spacing: 0.16em; font-size: 0.58rem; text-transform: uppercase; }
.ace-live .st { display: flex; align-items: center; gap: 6px; color: var(--c); font-weight: 700; letter-spacing: 0.1em; }
.ace-live .st i { width: 6px; height: 6px; background: var(--c); box-shadow: 0 0 6px var(--c); flex-shrink: 0; }
.ace-live .row { display: flex; justify-content: space-between; gap: 8px; color: var(--ace-text-dim); line-height: 1.9; }
.ace-live .row b { color: var(--ace-text); font-weight: 600; text-align: right; overflow-wrap: anywhere; min-width: 0; }
.ace-live .h span:last-child { flex-shrink: 0; }
.ace-live .why { margin-top: 6px; padding-top: 6px; border-top: 1px solid var(--ace-border); color: var(--ace-text-dim); line-height: 1.5; }
.ace-sb-links { border: 1px solid var(--ace-border); background: var(--ace-well); padding: 10px 12px; border-radius: var(--ace-r); font-family: var(--ace-mono); font-size: 0.66rem; }
.ace-sb-links .h { color: var(--ace-text-faint); letter-spacing: 0.16em; font-size: 0.58rem; margin-bottom: 6px; }
.ace-sb-links .row { display: flex; justify-content: space-between; align-items: center; color: var(--ace-text-dim); line-height: 1.95; }
.ace-sb-links .ok { color: var(--ace-emerald); display: flex; align-items: center; gap: 6px; font-weight: 600; }
.ace-sb-links .ok i { width: 6px; height: 6px; background: var(--ace-emerald); box-shadow: 0 0 6px var(--ace-emerald); }

/* ---------- Live simulation (every rule below matches nothing while the simulation is off,
   except the sidebar switch panel) ---------- */
.st-key-sb_sim {
  gap: 6px !important; padding: 10px 12px 8px; margin-top: 2px; border-radius: var(--ace-r);
  border: 1px solid var(--ace-border); box-shadow: var(--ace-shadow);
  background: linear-gradient(180deg, var(--ace-exp-a), var(--ace-exp-b));
  transition: border-color 0.2s;
}
.st-key-sb_sim:has(.st-key-sim_on input:checked) { border-color: color-mix(in srgb, var(--ace-cyan) 50%, var(--ace-border)); }
.st-key-sim_on label > div:first-child { background-color: var(--ace-border-hi) !important; }
.st-key-sim_on label:has(input:checked) > div:first-child { background-color: var(--ace-cyan) !important; }
.st-key-sim_on label > div:first-child > div { background-color: #FFFFFF !important; box-shadow: 0 1px 3px rgba(0,0,0,0.3); }
.st-key-sim_on [data-testid="stWidgetLabel"] p { font-weight: 600; color: var(--ace-text) !important; }
.ace-sim-st {
  display: flex; justify-content: space-between; align-items: center; gap: 8px;
  font-family: var(--ace-mono); font-size: 0.58rem; letter-spacing: 0.14em; text-transform: uppercase; color: var(--ace-text-faint);
  --c: var(--ace-led-off);
}
.ace-sim-st.on { --c: var(--ace-cyan); }
.ace-sim-st:not(.on) .st { color: var(--ace-text-faint); }
.ace-sim-st .st { display: flex; align-items: center; gap: 6px; color: var(--c); font-weight: 700; white-space: nowrap; }
.ace-sim-st .st i { width: 6px; height: 6px; background: var(--c); flex-shrink: 0; }
.ace-sim-st.on .st i { box-shadow: 0 0 6px var(--c); }
.ace-sim-st > span:last-child { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0; }
.ace-sim-st b { color: var(--ace-text); font-weight: 600; }
.ace-sim-err { margin-top: 6px; font-family: var(--ace-mono); font-size: 0.6rem; color: var(--ace-rose); letter-spacing: 0.06em; overflow-wrap: anywhere; }

/* Read-only Layer 1 readout shown in place of the four sliders while the simulation drives them. */
.ace-mr { padding: 4px 0 2px; }
.ace-mirror-note {
  display: flex; align-items: center; gap: 6px; margin-bottom: 12px; font-family: var(--ace-mono); font-size: 0.58rem; font-weight: 700;
  letter-spacing: 0.14em; text-transform: uppercase; color: var(--ace-cyan);
}
.ace-mirror-note i { width: 6px; height: 6px; background: var(--ace-cyan); box-shadow: 0 0 6px var(--ace-cyan); flex-shrink: 0; }
.ace-mr-h { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; }
.ace-mr-h span { font-size: 0.78rem; font-weight: 500; color: var(--ace-label); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0; }
.ace-mr-h .ms { font-size: 17px; color: var(--ace-cyan); margin-right: 6px; vertical-align: -4px; }
.ace-mr-h b { font-family: var(--ace-mono); font-size: 0.84rem; font-weight: 600; color: var(--ace-cyan-hi); white-space: nowrap; font-variant-numeric: tabular-nums; }
.ace-mr-h b i { font-style: normal; font-size: 0.66rem; font-weight: 500; color: var(--ace-text-faint); margin-left: 4px; }
.ace-mr-bar { height: 4px; margin-top: 8px; background: var(--ace-bg-inset); border: 1px solid var(--ace-border); border-radius: var(--ace-r); overflow: hidden; }
.ace-mr-bar i { display: block; height: 100%; background: var(--ace-cyan); opacity: 0.85; transition: width 0.6s ease; }
.ace-mr-ends { display: flex; justify-content: space-between; margin-top: 3px; font-family: var(--ace-mono); font-size: 0.58rem; color: var(--ace-text-faint); }

/* Population control (zone-control card). Inherits the control-module look from st-key-ctl_*. */
.st-key-ctl_people { --accent: var(--ace-cyan); padding: 12px; gap: 10px; background: var(--ace-well); box-shadow: none; margin-top: 4px; }
.st-key-ctl_people .ace-ctl-gauge { margin-top: 10px; }
.st-key-sim_pop_row { gap: 8px !important; align-items: center; flex-wrap: nowrap !important; }
.st-key-sim_pop_row > * { min-width: 0; }
.st-key-sim_pop_minus, .st-key-sim_pop_plus { flex: 0 0 auto; width: auto !important; }
.st-key-ctl_people .st-key-sim_pop_minus button, .st-key-ctl_people .st-key-sim_pop_plus button {
  min-height: 38px !important; width: 44px; padding: 0 !important; justify-content: center;
}
.st-key-ctl_people .st-key-sim_pop_minus button [data-testid="stIconMaterial"],
.st-key-ctl_people .st-key-sim_pop_plus button [data-testid="stIconMaterial"] { font-size: 20px; margin: 0; }
/* The text label stays for screen readers only. */
.st-key-sim_pop_minus button [data-testid="stMarkdownContainer"], .st-key-sim_pop_plus button [data-testid="stMarkdownContainer"] {
  position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap;
}
.st-key-sim_pop_row [data-testid="stElementContainer"]:has(.ace-pop) { flex: 1 1 auto; }
.ace-pop {
  height: 38px; display: flex; align-items: center; justify-content: center; gap: 6px; box-sizing: border-box;
  border: 1px solid var(--ace-border); background: var(--ace-bg-inset); border-radius: var(--ace-r);
  font-family: var(--ace-mono); white-space: nowrap;
}
.ace-pop b { font-size: 1.15rem; font-weight: 600; color: var(--ace-text); font-variant-numeric: tabular-nums; }
.ace-pop span { font-size: 0.7rem; color: var(--ace-text-faint); letter-spacing: 0.04em; }

/* Air cue: a faint haze whose strength (--air, 0..1) follows the room's CO2. Drawn as a background
   layer, so it always sits under the room's text. */
.ace-room.air {
  background:
    radial-gradient(140% 100% at 50% 100%, color-mix(in srgb, var(--ace-amber) calc(var(--air, 0) * var(--ace-air-max)), transparent), transparent 78%),
    linear-gradient(180deg, var(--ace-room-a), var(--ace-room-b));
}

/* The people layer's own element is empty (its script draws inside the plan): take it out of the flow. */
.st-key-people_layer { display: none !important; }
.st-key-dust_layer { display: none !important; }   /* the dust view draws inside the plan, too */
.st-key-hover_keeper, .st-key-_ui_echo { display: none !important; }

/* ---------- Footer ---------- */
.ace-footer {
  display: flex; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-top: 18px; padding-top: 12px;
  border-top: 1px solid var(--ace-border); font-family: var(--ace-mono); font-size: 0.6rem; letter-spacing: 0.14em;
  color: var(--ace-text-faint); text-transform: uppercase;
}
"""


def inject_global_css() -> None:
    """Active palette + terminal palette as CSS custom properties, then the stylesheet."""
    ace_vars = "\n".join(f"  --ace-{key.replace('_', '-')}: {value};" for key, value in T.items())
    term_vars = "\n".join(f"  --term-{key.replace('_', '-')}: {value};" for key, value in TERM.items())
    # Each room's click-target wrapper takes its slot in the blueprint grid.
    room_areas = "".join(
        f".st-key-bp_plan > *:has(.st-key-clk_room_{zid}) {{ grid-area: {area}; }}\n" for zid, area in _BLUEPRINT_AREA.items()
    )
    st.html(
        "<style>\n:root {\n"
        f"{ace_vars}\n{term_vars}\n"
        "  --ace-r: 2px;\n  --bp-w: 71.5%;\n  --bp-z: 1;\n"
        "  --ace-mono: 'JetBrains Mono', 'Roboto Mono', ui-monospace, monospace;\n"
        "  --ace-display: 'Space Grotesk', 'Inter', sans-serif;\n"
        "}\n"
        f"{room_areas}{_GLOBAL_CSS}</style>"
    )


# --------------------------------------------------------------------------
# Small HTML helpers
# --------------------------------------------------------------------------


def _rgba(hex_color: str, alpha: float) -> str:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r},{g},{b},{alpha})"


def _esc(value) -> str:
    return html.escape(str(value))


def _floor_text(value: float) -> str:
    """Integer display for scores/indices. Floors (not rounds) so a shown number
    always agrees with the band/threshold it sits in: every boundary in the app
    is "x >= N" or "x < N", and floor preserves both (39.6 shows 39 · Low, not 40 · Low)."""
    return str(int(np.floor(value)))


def _icon(name: str) -> str:
    return f'<span class="ms">{name}</span>'


def _level_color(value: float, warn: float, crit: float) -> str:
    """Cyan when nominal, amber above `warn`, rose above `crit` (higher = worse)."""
    return {"crit": T["rose"], "warn": T["amber"], "ok": T["cyan"]}[level_of(value, warn, crit)]


def _bpi_color(bpi: float) -> str:
    return (T["emerald"] if bpi >= THRESHOLDS["bpi_flush"]
            else T["amber"] if bpi >= THRESHOLDS["bpi_critical"] else T["rose"])


def _health_color(rating: float) -> str:
    return (T["emerald"] if rating >= THRESHOLDS["health_ok"]
            else T["amber"] if rating >= THRESHOLDS["health_risk"] else T["rose"])


def _zone_code(zone: dict) -> str:
    if zone["type"] == "loft":
        return "LF-01"
    prefix = "OF" if zone["type"] == "office" else "MR"
    return f"{prefix}-{zone['id'].rsplit('_', 1)[-1].zfill(2)}"


@st.cache_data(show_spinner=False)
def load_logo_b64(path_str: str, mtime: float, for_dark_bg: bool) -> str:
    """Medad logo as base64 PNG. On dark backgrounds the navy wordmark is
    recolored to off-white (teal swoosh kept); on light backgrounds the
    original artwork is used untouched.

    `mtime` is only part of the cache key so a replaced logo file is picked up.
    """
    if not for_dark_bg:
        return base64.b64encode(Path(path_str).read_bytes()).decode()
    img = Image.open(path_str).convert("RGBA")
    px = np.array(img).astype(np.int16)
    r, g, b, a = px[..., 0], px[..., 1], px[..., 2], px[..., 3]
    is_teal = ((g - r) > 40) & ((b - r) > 40)
    wordmark = (a > 0) & ~is_teal
    px[wordmark, 0], px[wordmark, 1], px[wordmark, 2] = 236, 240, 247
    buf = io.BytesIO()
    Image.fromarray(px.astype(np.uint8), "RGBA").save(buf, format="PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode()


def _smooth_path(points: list) -> str:
    """Catmull-Rom -> cubic Bézier path through the given (x, y) points."""
    d = f"M{points[0][0]:.2f},{points[0][1]:.2f}"
    for i in range(len(points) - 1):
        p0 = points[i - 1] if i > 0 else points[i]
        p1, p2 = points[i], points[i + 1]
        p3 = points[i + 2] if i + 2 < len(points) else p2
        c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        d += f" C{c1[0]:.2f},{c1[1]:.2f} {c2[0]:.2f},{c2[1]:.2f} {p2[0]:.2f},{p2[1]:.2f}"
    return d


def sparkline_svg(values, color: str, uid: str, fill_alpha: float = 0.34) -> str:
    """Sparkline with a gradient area fading to transparent, as a data-URI <img>.

    st.html sanitizes inline <svg>, so the SVG is shipped as an image instead —
    which also keeps each sparkline's gradient id isolated in its own document.
    Non-finite samples are dropped so a bad reading can never break the path.
    """
    vals = [float(v) for v in values if v is not None and np.isfinite(v)] or [0.0]
    if len(vals) == 1:
        vals = vals * 2
    lo, hi = min(vals), max(vals)
    if hi - lo < 1e-9:
        lo, hi = lo - 1, hi + 1
    w, h, pad = 100.0, 32.0, 4.0
    step = w / (len(vals) - 1)
    pts = [(i * step, pad + (hi - v) / (hi - lo) * (h - 2 * pad)) for i, v in enumerate(vals)]
    line = _smooth_path(pts)
    area = f"{line} L{w:.2f},{h:.2f} L0,{h:.2f} Z"
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w:.0f} {h:.0f}" preserveAspectRatio="none">'
        f'<defs><linearGradient id="{uid}" x1="0" y1="0" x2="0" y2="1">'
        f'<stop offset="0%" stop-color="{color}" stop-opacity="{fill_alpha}"/>'
        f'<stop offset="100%" stop-color="{color}" stop-opacity="0"/></linearGradient></defs>'
        f'<path d="{area}" fill="url(#{uid})"/>'
        f'<path d="{line}" fill="none" stroke="{color}" stroke-width="1.6" stroke-linejoin="round" '
        f'stroke-linecap="round" vector-effect="non-scaling-stroke"/></svg>'
    )
    return f'<img alt="" src="data:image/svg+xml;base64,{base64.b64encode(svg.encode()).decode()}"/>'


def _delta_html(cur: float, prev: float, unit: str = "", better: str | None = None, decimals: int = 0) -> str:
    """Delta pill vs the previous tick. `better` is 'up', 'down' or None (neutral)."""
    diff = cur - prev
    if not np.isfinite(diff) or abs(diff) < 0.5 * 10 ** (-decimals):
        return '<span class="ace-delta flat">● steady</span><span class="ace-delta-note">vs last tick</span>'
    arrow = "▲" if diff > 0 else "▼"
    if better is None:
        cls = "neutral"
    else:
        cls = "good" if (diff > 0) == (better == "up") else "bad"
    pct = f"{diff / prev * 100:+.1f}% " if abs(prev) > 1e-9 else ""
    return (
        f'<span class="ace-delta {cls}">{arrow} {abs(diff):.{decimals}f}{unit}</span>'
        f'<span class="ace-delta-note">{pct}vs last tick</span>'
    )


def kpi_tile_html(*, label: str, icon: str, value: str, unit: str, accent: str, spark_values, spark_uid: str,
                  delta_html: str, tag: str = "", tag_is_band: bool = False, chart: str | None = None,
                  active_chart: str | None = None) -> str:
    """`chart` marks the tile as clickable (it opens that metric's chart); `active_chart` is the open one."""
    tag_html = f'<span class="ace-tile-tag{" band" if tag_is_band else ""}">{_esc(tag)}</span>' if tag else ""
    open_html = f'<span class="open">{_icon("monitoring")}</span>' if chart is not None else ""
    act = " act" if chart is not None and chart == active_chart else ""
    return (
        f'<div class="ace-tile{act}" style="--accent:{accent}">'
        f'<div class="ace-tile-head">{_icon(icon)}<span class="ace-tile-label">{_esc(label)}</span>{tag_html}</div>'
        f'<div class="ace-tile-value">{value}<span class="u">{_esc(unit)}</span>{open_html}</div>'
        f'<div class="ace-tile-foot">{delta_html}</div>'
        f'<div class="ace-spark">{sparkline_svg(spark_values, accent, spark_uid)}</div>'
        "</div>"
    )


def section_header(kicker: str, title: str, aside_html: str = "") -> None:
    st.html(
        f'<div class="ace-sec"><div><div class="ace-sec-kicker">{_esc(kicker)}</div>'
        f'<div class="ace-sec-title">{_esc(title)}</div></div>'
        f'<div class="ace-sec-aside">{aside_html}</div></div>'
    )


def _chip(text: str, color: str | None = None) -> str:
    style = f' style="--c:{color}"' if color else ""
    return f'<span class="ace-chip-sm"{style}>{_esc(text)}</span>'


def _storm_chip(add, prefix: str = "") -> str:
    """An amber "+N µg/m³ from dust storm" chip for a storm contribution of at least show_min, else "". The
    unit keeps its case (the chip is upper-cased, which would turn µg into a Greek capital, read as "MG")."""
    txt = storm_caption_value(add)
    if not txt:
        return ""
    return (f'<span class="ace-chip-sm" style="--c:{T["amber"]}">{_esc(prefix + txt)} '
            '<span style="text-transform:none">µg/m³</span> FROM DUST STORM</span>')


# --------------------------------------------------------------------------
# Header, navigation, sidebar
# --------------------------------------------------------------------------

_BRAND_HTML = (
    '<div class="ace-brand"><div class="ace-brand-mark"><span class="ms">sensors</span></div>'
    '<div style="min-width:0"><div class="ace-brand-title">ACE Analytics <span>Control Center</span></div>'
    '<div class="ace-brand-sub">Air · Capacity · Efficiency — Facility Intelligence</div></div></div>'
)


def render_header(risk_status: str, active_alert_count: int, tick: int, now: datetime, logo_b64: str | None) -> tuple:
    """Sticky header (brand, global status, logo) + nav row. Returns (view, theme)."""
    color = RISK_STATUS_COLOR[risk_status]
    with st.container(key="ace_header"):
        brand_col, status_col, logo_col = st.columns([1.45, 1.75, 0.5], vertical_alignment="center")
        # Brand and logo strings don't change between reruns, so React leaves
        # those DOM nodes alone — only the status strip re-renders each tick.
        with brand_col:
            st.html(_BRAND_HTML)
        with status_col:
            st.html(
                '<div class="ace-hstrip">'
                f'<div class="ace-status" style="--c:{color}"><span class="ace-dot"></span>'
                f'<div><span class="ace-status-label">System Status</span>'
                f'<div class="ace-status-value">{risk_status.upper()}</div></div></div>'
                f'<div class="ace-hstat"><span>Active Alerts</span><b>{active_alert_count}</b></div>'
                f'<div class="ace-hstat opt"><span>Zones Online</span><b>{len(ZONES)}/{len(ZONES)}</b></div>'
                f'<div class="ace-hstat opt"><span>Tick</span><b>#{tick:05d}</b></div>'
                f'<div class="ace-hstat"><span>Last Sync</span><b>{now:%H:%M:%S}</b></div>'
                "</div>"
            )
        with logo_col:
            if logo_b64:
                st.html(f'<div class="ace-logo"><img src="data:image/png;base64,{logo_b64}" alt="Medad Technology"/></div>')
        with st.container(key="ace_navrow", horizontal=True, horizontal_alignment="distribute", vertical_alignment="bottom"):
            view = st.radio(
                "View",
                list(NAV_LABELS),
                key="nav",
                horizontal=True,
                label_visibility="collapsed",
                format_func=NAV_LABELS.get,
            )
            # No format_func here on purpose: query-param binding serializes the
            # *formatted* label, so plain "dark"/"light" options keep ?theme=light
            # working. Icons and casing come from CSS (.st-key-theme).
            theme = st.segmented_control(
                "Theme",
                list(THEME_PALETTES),
                key="theme",
                default="dark",
                required=True,
                label_visibility="collapsed",
                bind="query-params",
            )
    return view, theme


LIVE_DUST_DESC = (
    "Reads real-time dust, PM10, wind gusts and visibility for a location from Open-Meteo and "
    "sets Wind / Dust Storm Risk automatically: Medium from 100 µg/m³ of dust, Severe from 300. "
    "Refreshes every 10 minutes. If the feed drops, the last good reading is held (marked stale) for up "
    "to 60 minutes; after that, or if there never was one, the manual slider takes over."
)


def get_live_dust(lat: float, lon: float) -> tuple["live_feed.DustConditions | None", str | None]:
    """(conditions, None) on success, (None, message) when the feed is unavailable. Never raises.
    A reading is reused for live_feed.REFRESH_S (10 min) and then fetched again; after a failure the
    feed is not asked again for live_feed.RETRY_AFTER_FAILURE_S (60 s)."""
    if not live_feed.valid_coords(lat, lon):
        return None, "invalid coordinates"
    lat, lon = round(float(lat), 4), round(float(lon), 4)
    blocked = live_feed.recent_failure(lat, lon)
    if blocked:
        return None, blocked
    try:
        return live_feed.cached_conditions(lat, lon), None
    except Exception as exc:  # any failure degrades to the held reading or the manual slider
        message = str(exc) if isinstance(exc, live_feed.LiveFeedError) else f"feed error ({type(exc).__name__})"
        live_feed.note_failure(lat, lon, message)
        return None, message


def live_dust_panel_html(place: str, coords: tuple | None, cond: "live_feed.DustConditions | None", error: str | None,
                         status: str = "live", age_s: float | None = None) -> str:
    """Readout under the live toggle: the readings behind the rating (live, or held and marked stale while
    the feed is down), or why the manual slider is in use."""
    if cond is None:
        where = f"{_esc(place)}: " if place else ""
        held = ""
        if status == "expired" and age_s is not None:
            held = (f" The last good reading is {_esc(age_text(age_s))} old (held for at most "
                    f"{DUST_STALE_MAX_S / 60:.0f} min).")
        return (
            '<div class="ace-live warn"><div class="h"><span class="st"><i></i>FEED UNAVAILABLE</span></div>'
            f'<div class="why">{where}{_esc(error or "no data")} —{held} using the manual slider below.</div></div>'
        )

    def fmt(value, unit, scale=1.0, digits=0):
        return "—" if value is None else f"{value * scale:.{digits}f} {unit}"

    age_min = max(0, int((datetime.now().timestamp() - cond.fetched_at) // 60))
    obs = cond.observed.replace("T", " ")[-5:] if cond.observed else "—"
    rows = [("Site", place)]
    if coords:
        rows.append(("Coordinates", f"{coords[0]:.4f}, {coords[1]:.4f}"))
    rows += [
        ("Dust", fmt(cond.dust, "µg/m³")), ("PM10", fmt(cond.pm10, "µg/m³")),
        ("Wind / gusts", f"{'—' if cond.wind_kmh is None else format(cond.wind_kmh, '.0f')} / {fmt(cond.gust_kmh, 'km/h')}"),
        ("Visibility", fmt(cond.visibility_m, "km", 0.001, 1)),
    ]
    if status == "stale":
        head = f'<span class="st"><i></i>STALE · {_esc(age_text(age_s if age_s is not None else 0))}</span>'
        why = (f'{_esc(cond.level.upper())} — {_esc(cond.reason)}. Feed down ({_esc(error or "no data")}): '
               f"holding this reading for up to {DUST_STALE_MAX_S / 60:.0f} min.")
        cls = "ace-live warn"
    else:
        head = '<span class="st"><i></i>LIVE</span>'
        why = f"{_esc(cond.level.upper())} — {_esc(cond.reason)}"
        cls = "ace-live"
    return (
        f'<div class="{cls}"><div class="h">{head}'
        f"<span>OBS {_esc(obs)} · {age_min}m ago</span></div>"
        + "".join(f'<div class="row"><span>{k}</span><b>{_esc(v)}</b></div>' for k, v in rows)
        + f'<div class="why">{why}</div></div>'
    )


# Layer 1 slider defaults (the baseline app's values). While the simulation is off the sliders are
# created with these, or with the positions the user had when the simulation was last switched on.
L1_SLIDER_DEFAULTS = {"co2": 650, "tvoc": 150, "pm25": 20, "occupancy": 25}
# (key, icon, label, unit, slider min, slider max) for the read-only readout that replaces the sliders.
_L1_MIRROR_ROWS = (
    ("co2", "co2", "CO₂", "ppm", 400, 2000),
    ("tvoc", "airwave", "TVOC", "µg/m³", 0, 1000),
    ("pm25", "grain", "PM2.5", "µg/m³", 0, 150),
    ("occupancy", "groups", "Occupancy", "persons", 0, 150),
)
STORM_TOGGLE_HELP = (
    "When on, a Medium or Severe dust risk slowly raises the indoor PM2.5 (building and rooms, outer-wall "
    "rooms most) and it settles back once the storm ends; off, the dust risk changes no reading."
)
SIM_TOGGLE_HELP = (
    "Animated people walk between the rooms. Each room's CO₂, TVOC and PM2.5 follow its headcount, and the "
    "building readings are the occupancy-weighted mean of the rooms, so the Layer 1 sliders become a live, "
    "read-only readout. Add or remove people and drag them between rooms on the Floor Plan & Zones view. "
    "Switch off to return to the manual sliders."
)


def sim_status_html(view: dict | None) -> str:
    """One status line under the simulation switch (plus a visible note if the roster check ever failed)."""
    if view is None:
        return '<div class="ace-sim-st"><span class="st"><i></i>OFF</span><span>Sliders drive the building</span></div>'
    err = ""
    if view["failures"]:
        err = f'<div class="ace-sim-err">Roster check failed ×{view["failures"]}: {_esc(view["last_error"])}</div>'
    return (
        '<div class="ace-sim-st on"><span class="st"><i></i>LIVE</span>'
        f'<span>Step <b>#{view["step"]:04d}</b> · <b>{view["occupancy"]}</b> / {view["max"]} people</span></div>{err}'
    )


def sim_mirror_html(view: dict, row: int) -> str:
    """One read-only Layer 1 readout row (row 0..3) for the slot of the matching slider, while the
    simulation drives the building. One element per slider slot, so switching replaces each slider
    in place instead of pushing stale sliders down while the rerun completes."""
    key, icon, label, unit, lo, hi = _L1_MIRROR_ROWS[row]
    value = view[key]
    text = f"{value:.0f}" if key != "occupancy" else str(int(value))
    pct = min(max((float(value) - lo) / (hi - lo), 0.0), 1.0) * 100
    note = '<div class="ace-mirror-note"><i></i>Live · driven by the simulation</div>' if row == 0 else ""
    return (
        f'<div class="ace-mr{" first" if row == 0 else ""}">{note}'
        f'<div class="ace-mr-h"><span>{_icon(icon)}{_esc(label)}</span><b>{text}<i>{_esc(unit)}</i></b></div>'
        f'<div class="ace-mr-bar"><i style="width:{pct:.1f}%"></i></div>'
        f'<div class="ace-mr-ends"><span>{lo}</span><span>{hi}</span></div></div>'
    )


def render_sidebar(logo_b64: str | None, sim_view: dict | None = None, slider_values: dict | None = None) -> dict:
    """Layer 1/2 mock inputs grouped into collapsible instrument panels.

    `sim_view` is None while the live simulation is off; then the Layer 1 sliders are exactly the
    baseline's (created with `slider_values`, the defaults unless restored after a simulation run).
    While it is on, the four sliders are replaced by a read-only readout of `sim_view`.
    """
    sim_on = sim_view is not None
    p = slider_values or L1_SLIDER_DEFAULTS
    with st.sidebar:
        st.html('<div class="ace-sb-brand"><div class="ace-sb-sub">Simulation Console · PoC</div></div>')

        with st.container(key="sb_sim"):
            st.toggle(":material/directions_walk: Live simulation", key="sim_on", help=SIM_TOGGLE_HELP)
            st.html(sim_status_html(sim_view))

        with st.expander("Layer 1 · Sensing", expanded=True, icon=":material/sensors:"):
            st.caption("Milesight AM319 / VS133 ToF — mock live telemetry")
            if sim_on:
                for row in range(len(_L1_MIRROR_ROWS)):
                    st.html(sim_mirror_html(sim_view, row))
                co2, tvoc, pm25, occupancy = sim_view["co2"], sim_view["tvoc"], sim_view["pm25"], sim_view["occupancy"]
            else:
                co2 = st.slider(":material/co2: CO₂ (ppm)", 400, 2000, p["co2"], step=10)
                tvoc = st.slider(":material/airwave: TVOC (µg/m³)", 0, 1000, p["tvoc"], step=10)
                pm25 = st.slider(":material/grain: PM2.5 (µg/m³)", 0, 150, p["pm25"], step=1)
                occupancy = st.slider(":material/groups: Occupancy (persons)", 0, 150, p["occupancy"], step=1)

        with st.expander("Layer 2 · External Signals", expanded=True, icon=":material/satellite_alt:"):
            st.caption("Regional risk feeds ingested alongside sensor data")
            live_on = st.toggle(":material/sensors: Live dust & wind feed", key="live_dust_on")  # on by default (see state guard)
            st.caption(LIVE_DUST_DESC)
            live, live_err, live_status = None, None, "none"
            if live_on:
                place = st.selectbox("Location", [*live_feed.LOCATIONS, live_feed.CUSTOM], key="live_loc")
                coords = None
                if place == live_feed.CUSTOM:
                    site = st.text_input("Site / company name", key="live_name", max_chars=60, placeholder="e.g. Medad Tech HQ")
                    raw = st.text_input(
                        "Coordinates", key="live_coords", max_chars=120, placeholder="25.2048, 55.2708",
                        help="Paste latitude, longitude — e.g. from Google Maps (right-click the map and click the numbers to copy).",
                    )
                    place = site.strip() or "Custom site"
                    try:
                        coords = live_feed.parse_coordinates(raw)
                    except live_feed.LiveFeedError as exc:
                        live_err = str(exc)
                else:
                    coords = live_feed.LOCATIONS[place]
                live_age = None
                if coords is not None:
                    fresh, live_err = get_live_dust(*coords)
                    if fresh is not None:
                        # The last good reading, held (marked stale) if the feed drops later.
                        st.session_state["live_dust_last"] = {"cond": fresh, "coords": _coords_key(coords), "place": place}
                    live, live_status, live_age = resolve_live_dust(
                        fresh, st.session_state.get("live_dust_last"), coords, time.time())
                st.html(live_dust_panel_html(place, coords, live, live_err, live_status, live_age))
            dust_label = ":material/storm: Wind / Dust Storm Risk"
            dust_options = ["Low", "Medium", "Severe"]
            if live is not None:
                # Keyed by level so a changed reading always renders a fresh, read-only slider.
                dust_risk = st.select_slider(
                    dust_label, options=dust_options, value=live.level, disabled=True, key=f"dust_risk_live_{live.level}"
                )
            else:
                dust_risk = st.select_slider(dust_label, options=dust_options, key="dust_risk_manual")
            flu_intensity = st.slider(":material/coronavirus: Regional Flu Intensity", 1, 10, 3)
            sickness_index = st.slider(":material/sick: Sickness / Outbreak Index", 1, 10, 3)

        st.html(
            '<div class="ace-sb-links"><div class="h">INTEGRATION LINKS · SIMULATED</div>'
            + "".join(
                f'<div class="row"><span>{name}</span><span class="ok"><i></i>ONLINE</span></div>'
                for name in ("BACnet/IP", "Niagara 4", "ThingsBoard", "Facilio CMMS")
            )
            + "</div>"
        )

    return {
        "co2": co2,
        "tvoc": tvoc,
        "pm25": pm25,
        "occupancy": occupancy,
        "dust_risk": dust_risk,
        "dust_live": live is not None,
        "dust_status": live_status if live is not None else "manual",  # "live" | "stale" | "manual"
        "flu_intensity": flu_intensity,
        "sickness_index": sickness_index,
    }


# --------------------------------------------------------------------------
# Building Overview components
# --------------------------------------------------------------------------


def _alert_banner_specs(alert_states: dict, r: dict, sev_of=None) -> list:
    """Banner content for every active warning/critical alert, critical first. `sev_of`: the
    alert_severities() of this evaluation (without it, effective_severity())."""
    band = sbs_risk_band(r["sbs_risk_score"])
    word = {"critical": "Critical", "elevated": "Warning", "info": "Notice"}
    specs = []
    if alert_states["pandemic_protocol"]:
        sev = _sev_of("pandemic_protocol", r, sev_of)
        specs.append({
            "sev": sev, "icon": "coronavirus", "kicker": f"{word[sev]} · Building-wide protocol",
            "title": "Pandemic Mitigation Protocol Active",
            "text": "CO₂ target override to 700 ppm, continuous fresh-air purge cycles engaged building-wide.",
            "meta": f"FLU {r['flu_intensity']:.0f}/10 · SICKNESS {r['sickness_index']:.0f}/10",
        })
    if alert_states["sbs_risk"]:
        drivers = sbs_top_contributors(r["co2"], r["tvoc"], r["pm25"], r["occupancy"], r["dust_risk"], r["flu_intensity"], r["sickness_index"])
        sev = _sev_of("sbs_risk", r, sev_of)
        specs.append({
            "sev": sev, "icon": "sick",
            "kicker": f"{word[sev]} · Occupant health",
            "title": f"Sick Building Syndrome Risk: {band}",
            "text": f"Composite SBS score {_floor_text(r['sbs_risk_score'])}/100 — primary drivers: {', '.join(drivers)}.",
            "meta": f"SBS {_floor_text(r['sbs_risk_score'])}/100",
        })
    if alert_states["hvac_flush"]:
        sev = _sev_of("hvac_flush", r, sev_of)
        specs.append({
            "sev": sev, "icon": "mode_fan", "kicker": f"{word[sev]} · HVAC automation",
            "title": "HVAC Flush — Fresh-Air Intake Boost Engaged",
            "text": "AHU-3 fresh-air damper commanded to 80% to restore cognitive air quality.",
            "meta": f"CO₂ {r['co2']:.0f} PPM · BPI {_floor_text(r['bpi'])}%",
        })
    if alert_states["hepa_filter"]:
        sev = _sev_of("hepa_filter", r, sev_of)
        specs.append({
            "sev": sev, "icon": "filter_alt", "kicker": f"{word[sev]} · Filtration",
            "title": "Pre-Emptive HEPA Filter Replacement Required",
            "text": "Particulate load on AHU-3 filters is trending above safe limits — replacement requested.",
            "meta": f"PM2.5 {r['pm25']:.0f} µG/M³ · DUST {r['dust_risk'].upper()}",
        })
    specs.sort(key=lambda s: s["sev"] != "critical")
    return specs


def render_alert_banners(alert_states: dict, readings: dict, sev_of=None) -> None:
    specs = _alert_banner_specs(alert_states, readings, sev_of)
    if not specs:
        return
    st.html(
        '<div class="ace-banners">'
        + "".join(
            f'<div class="ace-banner" style="--c:{SEVERITY_COLOR[s["sev"]]}">'
            f'<div class="ace-banner-icon">{_icon(s["icon"])}</div>'
            f'<div><div class="ace-banner-kicker">{_esc(s["kicker"])}</div>'
            f'<div class="ace-banner-title">{_esc(s["title"])}</div>'
            f'<div class="ace-banner-text">{_esc(s["text"])}</div></div>'
            f'<div class="ace-banner-meta">{_esc(s["meta"])}</div></div>'
            for s in specs
        )
        + "</div>"
    )


def render_kpi_metrics(history: pd.DataFrame, readings: dict, health_rating: float, risk_status: str,
                       alert_states: dict, zones_in_alarm: int, events_logged: int, sev_of=None) -> None:
    """Bento grid: tall overall-risk hero tile + 4 metric tiles with sparklines."""
    cur, prev = history.iloc[-1], history.iloc[-2]
    recent = history.tail(20)
    bpi, sbs = readings["bpi"], readings["sbs_risk_score"]
    band = sbs_risk_band(sbs)

    active_keys = [k for k, on in alert_states.items() if on]
    sev_of = {k: _sev_of(k, readings, sev_of) for k in active_keys}
    active_keys.sort(key=lambda k: -SEVERITY_ORDER.index(sev_of[k]))
    if active_keys:
        chips = "".join(
            f'<div class="ace-chip" style="--c:{SEVERITY_COLOR[sev_of[k]]}">'
            f'{_icon("bolt")}{_esc(ALERT_META[k]["label"])}'
            f'<span class="sev">{SEVERITY_TAG[sev_of[k]]}</span></div>'
            for k in active_keys
        )
    else:
        chips = f'<div class="ace-chip ok">{_icon("verified")}All systems nominal — no active automations</div>'
    drivers = sbs_top_contributors(readings["co2"], readings["tvoc"], readings["pm25"], readings["occupancy"],
                                   readings["dust_risk"], readings["flu_intensity"], readings["sickness_index"])
    n_active = len(active_keys)
    hero = (
        f'<div class="ace-tile ace-hero" style="--accent:{RISK_STATUS_COLOR[risk_status]}">'
        f'<div class="ace-tile-head">{_icon("shield")}<span class="ace-tile-label">Overall Risk Status</span>'
        '<span class="ace-tile-tag">LAYER 1</span></div>'
        '<div class="ace-hero-status"><div class="ace-hero-ring"><div class="ace-hero-core"></div></div>'
        f'<div><div class="ace-hero-word">{risk_status}</div>'
        f'<div class="ace-hero-caption">{n_active} active automation{"s" if n_active != 1 else ""} · '
        f'{len(ALERT_META) - n_active} on standby</div></div></div>'
        f'<div class="ace-chips">{chips}</div>'
        '<div class="ace-hero-stats">'
        f'<div style="--c:{T["rose"] if zones_in_alarm else T["emerald"]}"><span>Zones in alarm</span><b>{zones_in_alarm}<i>/{len(ZONES)}</i></b></div>'
        f'<div style="--c:{T["cyan"]}"><span>Events logged</span><b>{events_logged}</b></div>'
        f'<div style="--c:{T["amber"] if readings["dust_risk"] != "Low" else T["emerald"]}"><span>Dust risk</span><b>{_esc(readings["dust_risk"])}</b></div>'
        "</div>"
        f'<div class="ace-hero-foot">PRIMARY SBS DRIVERS · <b>{_esc(" · ".join(drivers))}</b></div>'
        "</div>"
    )

    occ_color = T["amber"] if readings["occupancy"] > THRESHOLDS["occupancy_clean"] else T["cyan"]
    focus = st.session_state.get("metric_focus_overview")
    tiles = [
        ("bpi", "Brain Power Index", kpi_tile_html(
            label="Brain Power Index", icon="psychology", value=_floor_text(bpi), unit="%", accent=_bpi_color(bpi),
            spark_values=recent["bpi"], spark_uid="sp-bpi", tag="BPI", chart="bpi", active_chart=focus,
            delta_html=_delta_html(cur["bpi"], prev["bpi"], " pts", better="up", decimals=1),
        )),
        ("health", "Building Health Rating", kpi_tile_html(
            label="Building Health Rating", icon="health_and_safety", value=_floor_text(health_rating), unit="/100",
            accent=_health_color(health_rating), spark_values=recent["health_rating"], spark_uid="sp-health", tag="BHR",
            chart="health", active_chart=focus,
            delta_html=_delta_html(cur["health_rating"], prev["health_rating"], better="up", decimals=1),
        )),
        ("sbs", "SBS Risk Score", kpi_tile_html(
            label="SBS Risk Score", icon="coronavirus", value=_floor_text(sbs), unit="/100", accent=ZONE_STATUS_COLOR[band],
            spark_values=recent["sbs_risk_score"], spark_uid="sp-sbs", tag=band.upper(), tag_is_band=True,
            chart="sbs", active_chart=focus,
            delta_html=_delta_html(cur["sbs_risk_score"], prev["sbs_risk_score"], better="down", decimals=1),
        )),
        ("occupancy", "Active Occupancy", kpi_tile_html(
            label="Active Occupancy", icon="groups", value=f"{readings['occupancy']:.0f}", unit="persons",
            accent=occ_color, spark_values=recent["occupancy"], spark_uid="sp-occ", tag="VS133 TOF",
            chart="occupancy", active_chart=focus,
            delta_html=_delta_html(cur["occupancy"], prev["occupancy"]),
        )),
    ]
    with st.container(key="bento_ov"):
        st.html(hero)
        for metric, label, tile in tiles:
            clickable(f"tile_ov_{metric}", tile, on_click=_toggle_metric, args=("overview", metric), label=f"Chart {label}")


# ---- Plotly trend charts ----

_PLOT_FONT = "JetBrains Mono, Roboto Mono, monospace"
_PLOTLY_CONFIG = {"displayModeBar": False, "responsive": True}
TREND_WINDOW = 90


def _base_layout(height: int = 230) -> dict:
    axis_common = dict(
        zeroline=False, ticks="", tickfont=dict(size=9, color=T["text_faint"]), title=None, fixedrange=True, automargin=True
    )
    return dict(
        height=height,
        margin=dict(l=6, r=6, t=8, b=6),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family=_PLOT_FONT, size=10, color=T["text_faint"]),
        showlegend=False,
        hovermode="x unified",
        hoverlabel=dict(bgcolor=T["tip_bg"], bordercolor=T["border_hi"], font=dict(family=_PLOT_FONT, size=11, color=T["text"])),
        xaxis=dict(
            **axis_common, showgrid=False, showline=True, linecolor=T["border"], nticks=6,
            showspikes=True, spikemode="across", spikethickness=1, spikedash="dot", spikecolor=T["border_hi"],
        ),
        yaxis=dict(**axis_common, showgrid=True, gridcolor=T["plot_grid"], gridwidth=1, nticks=5),
        uirevision="ace",
    )


def _secondary_axis(range_: list) -> dict:
    return dict(
        overlaying="y", side="right", range=range_, showgrid=False, zeroline=False, ticks="", title=None,
        tickfont=dict(size=9, color=T["text_faint"]), fixedrange=True, nticks=5, automargin=True,
    )


def _area_trace(x, y, color: str, name: str, unit: str, *, yaxis: str = "y", lo: float = 0.0, hi: float | None = None, alpha: float = 0.36, fmt: str = ".0f") -> go.Scatter:
    """Spline line with a vertical gradient fill fading out toward the x-axis."""
    stop = hi if hi is not None else float(np.nanmax(y))
    if not np.isfinite(stop) or stop <= lo:
        stop = lo + 1.0  # flat-at-floor series (e.g. TVOC held at 0): keep the gradient well-defined
    return go.Scatter(
        x=x, y=y, name=name, yaxis=yaxis, mode="lines",
        line=dict(color=color, width=2, shape="spline", smoothing=0.9),
        fill="tozeroy",
        fillgradient=dict(
            type="vertical",
            colorscale=[[0.0, _rgba(color, 0.0)], [1.0, _rgba(color, alpha)]],
            start=lo,
            stop=stop,
        ),
        hovertemplate=f"{name} <b>%{{y:{fmt}}}</b> {unit}<extra></extra>",
    )


def _threshold(fig: go.Figure, y: float, yref: str, color: str, text: str, right: bool = False) -> None:
    fig.add_shape(type="line", xref="paper", x0=0, x1=1, yref=yref, y0=y, y1=y, line=dict(color=_rgba(color, 0.55), width=1, dash="dot"))
    fig.add_annotation(
        xref="paper", x=1 if right else 0, xanchor="right" if right else "left", yref=yref, y=y, yanchor="bottom",
        text=text, showarrow=False, font=dict(size=8, color=_rgba(color, 0.9), family=_PLOT_FONT),
    )


def _x_range(x: pd.Series) -> list:
    lo, hi = int(x.min()), int(x.max())
    return [lo, hi if hi > lo else lo + 1]


def build_co2_bpi_figure(hist: pd.DataFrame) -> go.Figure:
    x = hist["tick"]
    co2_hi = max(1100.0, float(hist["co2"].max()) * 1.08)
    fig = go.Figure([
        _area_trace(x, hist["bpi"], T["emerald"], "BPI", "%", yaxis="y2", lo=0, hi=100, alpha=0.07, fmt=".1f"),
        _area_trace(x, hist["co2"], T["cyan"], "CO₂", "ppm", lo=400, alpha=0.40),
    ])
    layout = _base_layout()
    layout["yaxis"]["range"] = [400, co2_hi]
    layout["yaxis2"] = _secondary_axis([0, 105])
    layout["xaxis"]["range"] = _x_range(x)
    fig.update_layout(**layout)
    _threshold(fig, CO2_FLUSH_EFFECTIVE, "y", T["amber"],
               f"HVAC FLUSH · {CO2_FLUSH_EFFECTIVE:.0f} PPM (BPI < {THRESHOLDS['bpi_flush']})")
    return fig


def build_tvoc_pm25_figure(hist: pd.DataFrame) -> go.Figure:
    x = hist["tick"]
    tvoc_hi = max(450.0, float(hist["tvoc"].max()) * 1.15)
    pm_hi = max(60.0, float(hist["pm25"].max()) * 1.15)
    fig = go.Figure([
        _area_trace(x, hist["pm25"], T["violet"], "PM2.5", "µg/m³", yaxis="y2", lo=0, alpha=0.14),
        _area_trace(x, hist["tvoc"], T["blue"], "TVOC", "µg/m³", lo=0, alpha=0.40),
    ])
    layout = _base_layout()
    layout["yaxis"]["range"] = [0, tvoc_hi]
    layout["yaxis2"] = _secondary_axis([0, pm_hi])
    layout["xaxis"]["range"] = _x_range(x)
    fig.update_layout(**layout)
    _threshold(fig, THRESHOLDS["tvoc_clean"], "y", T["blue"], f"TVOC {THRESHOLDS['tvoc_clean']}")
    _threshold(fig, THRESHOLDS["pm25_hepa"], "y2", T["violet"], f"PM2.5 {THRESHOLDS['pm25_hepa']}", right=True)
    return fig


def _add_sbs_bands(fig: go.Figure) -> None:
    """Faint SBS band backgrounds plus a labelled line at each band's lower bound (SBS_BAND_RANGES)."""
    for band, b_lo, b_hi in SBS_BAND_RANGES:
        fig.add_shape(type="rect", xref="paper", x0=0, x1=1, yref="y", y0=b_lo, y1=b_hi,
                      fillcolor=_rgba(ZONE_STATUS_COLOR[band], 0.05), line_width=0, layer="below")
    for band, b_lo, _ in SBS_BAND_RANGES[1:]:
        _threshold(fig, b_lo, "y", ZONE_STATUS_COLOR[band], f"{band.upper()} {b_lo}", right=True)


def build_sbs_figure(hist: pd.DataFrame) -> go.Figure:
    x = hist["tick"]
    current_band = sbs_risk_band(float(hist["sbs_risk_score"].iloc[-1]))
    color = ZONE_STATUS_COLOR[current_band]
    fig = go.Figure([_area_trace(x, hist["sbs_risk_score"], color, "SBS", "/100", lo=0, hi=100, alpha=0.38, fmt=".1f")])
    layout = _base_layout()
    layout["yaxis"]["range"] = [0, 100]
    layout["yaxis"]["showgrid"] = False
    layout["xaxis"]["range"] = _x_range(x)
    fig.update_layout(**layout)
    _add_sbs_bands(fig)
    return fig


# Building a Plotly figure costs ~20-30 ms (property validation), and most reruns are clicks between two
# ticks, when a chart's data has not changed. The figures are therefore built once per distinct input and
# reused. The theme is part of the key because the builders read the palette T. st.plotly_chart copies a
# figure (to_dict) before serialising it and never modifies it, so sharing the cached object is safe.
_TREND_BUILDERS = {"co2": "build_co2_bpi_figure", "voc": "build_tvoc_pm25_figure", "sbs": "build_sbs_figure"}


@st.cache_resource(max_entries=24, show_spinner=False)
def _cached_trend_figure(kind: str, theme_mode: str, hist: pd.DataFrame) -> go.Figure:
    return globals()[_TREND_BUILDERS[kind]](hist)


@st.cache_resource(max_entries=24, show_spinner=False)
def _cached_metric_figure(theme_mode: str, metric: str, times: tuple, values: np.ndarray,
                          zone_threshold: int | None, scope: str) -> go.Figure:
    return build_metric_figure(metric, list(times), values, zone_threshold=zone_threshold, scope=scope)


def render_chart_card(key: str, title: str, legend: list, fig: go.Figure) -> None:
    legend_html = "".join(
        f'<span class="ace-legend-item" style="--c:{color}"><i></i>{_esc(name)} <b>{_esc(value)}</b></span>'
        for name, value, color in legend
    )
    with st.container(key=f"card_{key}"):
        st.html(f'<div class="ace-card-title">{_esc(title)}</div><div class="ace-legend">{legend_html}</div>')
        st.plotly_chart(fig, key=f"chart_{key}", theme=None, config=_PLOTLY_CONFIG)


def render_trend_charts(history: pd.DataFrame) -> None:
    hist = history.tail(TREND_WINDOW)
    last = hist.iloc[-1]
    sbs_color = ZONE_STATUS_COLOR[sbs_risk_band(float(last["sbs_risk_score"]))]
    c1, c2, c3 = st.columns(3)
    with c1:
        render_chart_card(
            "co2", "CO₂ & Brain Power Index",
            [("CO₂", f"{last['co2']:.0f} ppm", T["cyan"]), ("BPI", f"{_floor_text(last['bpi'])}%", T["emerald"])],
            _cached_trend_figure("co2", THEME_MODE, hist),
        )
    with c2:
        render_chart_card(
            "voc", "TVOC & Particulate Matter",
            [("TVOC", f"{last['tvoc']:.0f} µg/m³", T["blue"]), ("PM2.5", f"{last['pm25']:.0f} µg/m³", T["violet"])],
            _cached_trend_figure("voc", THEME_MODE, hist),
        )
    with c3:
        render_chart_card(
            "sbs", "Sick Building Syndrome Risk",
            [("SBS", f"{_floor_text(last['sbs_risk_score'])}/100", sbs_color)],
            _cached_trend_figure("sbs", THEME_MODE, hist),
        )


# ---- Click targets & metric detail charts ----

OVERVIEW_METRICS = ("bpi", "health", "sbs", "occupancy")
ZONE_METRICS = ("co2", "tvoc", "pm25", "occupancy", "bpi", "sbs")
# Chart spec per metric: y-axis label parts, floor/ceiling of the nominal range, colour token, number format and
# reference lines (value, label, colour token). "score" metrics are drawn on a fixed 0-100 axis.
METRIC_SPECS = {
    "co2": dict(label="CO₂", unit="ppm", color="cyan", lo=400, hi=1100, fmt=".0f", score=False,
                marks=[(CO2_FLUSH_EFFECTIVE, f"HVAC FLUSH · {CO2_FLUSH_EFFECTIVE:.0f} (BPI {THRESHOLDS['bpi_flush']})", "amber"),
                       (CO2_CRITICAL_EFFECTIVE, f"CRITICAL · {CO2_CRITICAL_EFFECTIVE:.0f} (BPI {THRESHOLDS['bpi_critical']})", "rose")]),
    "tvoc": dict(label="TVOC", unit="µg/m³", color="blue", lo=0, hi=450, fmt=".0f", score=False,
                 marks=[(THRESHOLDS["tvoc_clean"], f"ALERT · {THRESHOLDS['tvoc_clean']}", "amber"),
                        (THRESHOLDS["tvoc_critical"], f"CRITICAL · {THRESHOLDS['tvoc_critical']}", "rose")]),
    "pm25": dict(label="PM2.5", unit="µg/m³", color="violet", lo=0, hi=60, fmt=".0f", score=False,
                 marks=[(THRESHOLDS["pm25_hepa"], f"ALERT · {THRESHOLDS['pm25_hepa']}", "amber"),
                        (THRESHOLDS["pm25_critical"], f"CRITICAL · {THRESHOLDS['pm25_critical']}", "rose")]),
    "occupancy": dict(label="Occupancy", unit="persons", color="cyan", lo=0, hi=10, fmt=".0f", score=False, marks=[]),
    "bpi": dict(label="Brain Power Index", unit="%", color="emerald", lo=0, hi=100, fmt=".1f", score=True,
                marks=[(THRESHOLDS["bpi_flush"], f"OPTIMAL · {THRESHOLDS['bpi_flush']}", "emerald"),
                       (THRESHOLDS["bpi_critical"], f"CRITICAL · {THRESHOLDS['bpi_critical']}", "rose")]),
    "health": dict(label="Building Health Rating", unit="/100", color="emerald", lo=0, hi=100, fmt=".1f", score=True,
                   marks=[(THRESHOLDS["health_ok"], f"HEALTHY · {THRESHOLDS['health_ok']}", "emerald"),
                          (THRESHOLDS["health_risk"], f"AT RISK · {THRESHOLDS['health_risk']}", "amber")]),
    "sbs": dict(label="SBS Risk Score", unit="/100", color="emerald", lo=0, hi=100, fmt=".1f", score=True, marks=[]),
}


def clickable(key: str, body_html: str, *, on_click, args: tuple = (), label: str) -> None:
    """HTML body with an invisible native button stretched over it (see "Click targets" CSS).

    The button is a real, keyboard-focusable Streamlit widget, so a click is an ordinary
    callback — the visuals stay custom HTML.
    """
    with st.container(key=f"clk_{key}"):
        st.html(body_html)
        st.button(label, key=f"clkbtn_{key}", on_click=on_click, args=args)


def _toggle_metric(scope: str, metric: str) -> None:
    """on_click: open this metric's chart, or close it if it is already the open one."""
    allowed = OVERVIEW_METRICS if scope == "overview" else ZONE_METRICS
    if metric not in allowed:
        return
    key = f"metric_focus_{scope}"
    st.session_state[key] = None if st.session_state.get(key) == metric else metric


def _close_metric(scope: str) -> None:
    st.session_state[f"metric_focus_{scope}"] = None


def _select_zone(zone_name: str) -> None:
    """on_click for a blueprint room. Runs before the next script pass, so the selector
    and every zone panel already see the new choice."""
    if zone_name in _ZONE_NAMES:
        st.session_state["selected_zone_name"] = zone_name
        st.session_state["_zone_sel"] = zone_name  # the server's own choice (resolve_stale_widget_value)


# Runs whose selector value is remembered for resolve_stale_widget_value() (_ui_shown).
UI_ECHO_KEEP = 64


def parse_ui_echo(value) -> int | None:
    """The run number the UI echo widget reported (see the end of the script), or None."""
    return int(value) if isinstance(value, str) and value.isdigit() and len(value) < 12 else None


def resolve_stale_widget_value(value, server_value, echo, last_run: int, shown: dict):
    """The value to keep for a widget the server also sets (the zone selector, set by a room click).

    The browser sends every widget's value with every request, including requests it sends while a run
    is still on its way to it (a click a moment later, the clock's timer). Such a request carries the
    selector's value from before that run, and Streamlit would take it as a pick. `echo` is the number
    of the last run the browser had drawn when it sent the request, `shown[n]` the value the selector
    showed in run n and `last_run` the newest run's number: a value that differs from `server_value`
    only because the browser is behind (it equals what run `echo` showed) is stale, and `server_value`
    stays. With a browser that is up to date, or a value the selector did not show in run `echo` (the
    user picked it), the value is taken as it is. `server_value` is the value at the end of the last
    run, or the room just clicked (the click's callback sets both), so a click is never undone."""
    if server_value is None or value == server_value:
        return value
    if echo is not None and echo != last_run and shown.get(echo) == value:
        return server_value
    return value


def _metric_color(metric: str, values: np.ndarray, zone_threshold: int | None) -> str:
    spec = METRIC_SPECS[metric]
    last = values[np.isfinite(values)][-1] if np.isfinite(values).any() else 0.0
    if metric == "sbs":
        return ZONE_STATUS_COLOR[sbs_risk_band(float(last))]
    if metric == "bpi":
        return _bpi_color(float(last))
    if metric == "health":
        return _health_color(float(last))
    return T[spec["color"]]


def _align_times(times: list, n: int) -> list:
    """Exactly n labels: pad the front with "—" when the time log is shorter than the data."""
    times = [str(t) for t in times][-n:]
    return ["—"] * (n - len(times)) + times


def build_metric_figure(metric: str, times: list, values, *, zone_threshold: int | None = None, scope: str = "overview") -> go.Figure:
    """One metric over time: clock time on x, the metric's unit on y, both axes titled."""
    spec = METRIC_SPECS[metric]
    y = np.array([float(v) if v is not None and np.isfinite(v) else np.nan for v in values], dtype=float)
    n = len(y)
    times = _align_times(times, n)
    color = _metric_color(metric, y, zone_threshold)
    finite = y[np.isfinite(y)]
    lo = float(spec["lo"])
    top = float(spec["hi"]) if spec["score"] else max(float(spec["hi"]), (float(finite.max()) * 1.12) if finite.size else 0.0)
    if metric == "occupancy" and zone_threshold:
        top = max(top, zone_threshold * 1.15)
    x = list(range(n))

    trace = _area_trace(x, y, color, spec["label"], spec["unit"], lo=lo, hi=top, alpha=0.40, fmt=spec["fmt"])
    trace.customdata = times
    trace.hovertemplate = f"%{{customdata}}<br><b>%{{y:{spec['fmt']}}}</b> {spec['unit']}<extra></extra>"
    trace.connectgaps = False
    fig = go.Figure([trace])

    label_font = dict(size=10, color=T["text_dim"], family=_PLOT_FONT)
    layout = _base_layout(height=300)
    layout["hovermode"] = "x"
    layout["uirevision"] = f"{scope}-{metric}"
    layout["yaxis"].update(range=[lo, top], title=dict(text=f"{spec['label']} ({spec['unit']})", font=label_font, standoff=8))
    if metric == "sbs":
        layout["yaxis"]["showgrid"] = False
    # Label the points where the clock time changes (at most 6, spread across the window), so every
    # label is distinct even while the first points were all recorded within the same second.
    change = [i for i, t in enumerate(times) if t != "—" and (i == 0 or t != times[i - 1])]
    if len(change) > 6:
        change = [change[int(round(v))] for v in np.linspace(0, len(change) - 1, 6)]
    idx = sorted(set(change))
    ticktext = [times[i] for i in idx]
    layout["xaxis"].update(
        range=[0, max(n - 1, 1)], tickmode="array", tickvals=idx, ticktext=ticktext,
        title=dict(text="Time (HH:MM:SS) · one point per refresh", font=label_font, standoff=8),
    )
    fig.update_layout(**layout)

    if metric == "sbs":
        _add_sbs_bands(fig)
    marks = list(spec["marks"])
    if metric == "occupancy":
        _occ = THRESHOLDS["occupancy_clean"]
        marks = [(zone_threshold, f"CLEANING DISPATCH · {zone_threshold}", "amber")] if zone_threshold else [(_occ, f"HIGH · {_occ}", "amber")]
    for yv, text, token in marks:
        if lo <= yv <= top:
            _threshold(fig, yv, "y", T[token], text, right=(token == "rose" or yv < 60 and metric == "health"))
    return fig


def _score_text(value: float, score: bool, fmt: str) -> str:
    return _floor_text(value) if score else format(value, fmt)


def render_metric_panel(scope: str, metric: str | None, times: list, values, *, heading: str, zone_threshold: int | None = None) -> None:
    """Chart panel for the clicked tile, rendered under the tile grid. No-op when nothing is open."""
    allowed = OVERVIEW_METRICS if scope == "overview" else ZONE_METRICS
    if metric not in allowed:
        return
    spec = METRIC_SPECS[metric]
    y = np.array([float(v) if v is not None and np.isfinite(v) else np.nan for v in values], dtype=float)
    finite = y[np.isfinite(y)]
    fig = _cached_metric_figure(THEME_MODE, metric, tuple(str(t) for t in times), y, zone_threshold, scope)
    color = _metric_color(metric, y, zone_threshold)
    if finite.size:
        stats = (("Now", finite[-1]), ("Min", finite.min()), ("Avg", finite.mean()), ("Max", finite.max()))
        stat_html = "".join(
            f'<div class="ace-mstat"{f" style=\"--c:{color}\"" if name == "Now" else ""}><span>{name}</span>'
            f'<b>{_esc(_score_text(v, spec["score"], spec["fmt"]))}<i>{_esc(spec["unit"])}</i></b></div>'
            for name, v in stats
        ) + f'<div class="ace-mstat"><span>Samples</span><b>{finite.size}</b></div>'
    else:
        stat_html = ""
    with st.container(key=f"card_metric_{scope}"):
        head_col, close_col = st.columns([6, 1], vertical_alignment="top")
        with head_col:
            st.html(
                '<div class="ace-mhead"><div class="ace-card-kicker">Metric detail · click the tile again to close</div>'
                f'<div class="ace-mtitle">{_esc(heading)} — {_esc(spec["label"])} over time</div>'
                f'<div class="ace-mstats">{stat_html}</div></div>'
            )
        with close_col:
            st.button("Close", key=f"close_metric_{scope}", icon=":material/close:", on_click=_close_metric, args=(scope,))
        st.plotly_chart(fig, key=f"chart_metric_{scope}", theme=None, config=_PLOTLY_CONFIG)


def overview_metric_series(history: pd.DataFrame) -> tuple:
    """(times, {metric: values}) over the trend window of the building history."""
    h = history.tail(TREND_WINDOW)
    times = pd.to_datetime(h["timestamp"]).dt.strftime("%H:%M:%S").tolist()
    return times, {
        "bpi": h["bpi"].to_numpy(), "health": h["health_rating"].to_numpy(), "sbs": h["sbs_risk_score"].to_numpy(),
        "occupancy": h["occupancy"].to_numpy(),
    }


# ---- Terminal log ----


def _terminal_line_html(entry: dict, is_new: bool) -> str:
    sev = entry["severity"]
    proto, sep, body = entry["command"].partition(" >> ")
    if not sep:
        proto, body = "", entry["command"]
    payload_cls = "pl-bacnet" if proto.startswith("BACnet") else "pl-facilio"
    proto_html = f'<span class="proto">{_esc(proto)}</span><span class="arrow">▸</span>' if proto else ""
    new_tag = '<span class="ace-new">NEW</span>' if is_new else ""
    return (
        f'<div class="ace-line sev-{sev}{" is-new" if is_new else ""}">'
        f'<div class="ace-line-head"><span class="ace-t">[{entry["timestamp"]:%H:%M:%S}]</span>'
        f'<span class="ace-sev {sev}">{SEVERITY_TAG[sev]}</span>'
        f'<span class="ace-lbl">{_esc(entry["label"])}</span>{new_tag}</div>'
        f'<div class="ace-payload {payload_cls}"><span class="tree">└─ </span>{proto_html}{_esc(body)}</div>'
        "</div>"
    )


def render_terminal_log(indexed_entries: list, *, title: str, new_from: int, empty_hint: str,
                        max_entries: int = 30, height: int = 360, prompt: str = "ace@niagara4") -> None:
    """Newest-first terminal feed. `indexed_entries` is [(log_index, entry), ...];
    entries with log_index >= `new_from` arrived this rerun and get the glow treatment."""
    shown = list(reversed(indexed_entries[-max_entries:]))
    if shown:
        body = "".join(_terminal_line_html(entry, idx >= new_from) for idx, entry in shown)
    else:
        body = f'<div class="ace-cursor"><b>{_esc(prompt)}</b>:~$ {_esc(empty_hint)}</div>'
    body += f'<div class="ace-cursor"><b>{_esc(prompt)}</b>:~$<span class="ace-caret"></span></div>'
    st.html(
        '<div class="ace-term"><div class="ace-term-bar">'
        '<span class="ace-term-dots"><i></i><i></i><i></i></span>'
        f'<span class="ace-term-title">{_esc(title)}</span>'
        f'<span class="ace-term-right"><span>{len(shown)}/{len(indexed_entries)} EVENTS</span>'
        '<span class="ace-term-live"><span class="ace-dot"></span>LIVE</span></span></div>'
        f'<div class="ace-term-body" style="max-height:{height}px">{body}</div></div>'
    )


def render_rules_panel(alert_states: dict, action_log: list, notes: dict | None = None,
                       readings: dict | None = None, sev_of=None) -> None:
    """`notes` adds a short line under a rule's condition (its release rule). With `readings` an
    active rule takes its effective severity's colour, like its banner and chip."""
    fired = {key: sum(1 for e in action_log if e["label"] == meta["label"]) for key, meta in ALERT_META.items()}
    rows = []
    for key, meta in ALERT_META.items():
        active = alert_states[key]
        sev = _sev_of(key, readings, sev_of) if (active and readings is not None) else meta["severity"]
        color = SEVERITY_COLOR[sev]
        state = '<span class="ace-dot"></span>ACTIVE' if active else "STANDBY"
        note = (notes or {}).get(key)
        rows.append(
            f'<div class="ace-rule{"" if active else " off"}" style="--c:{color}">'
            f'<div class="ace-rule-name">{_esc(meta["label"])}</div>'
            f'<div class="ace-rule-state">{state}</div>'
            f'<div class="ace-rule-cond">{_esc(ALERT_RULE_TEXT[key])}'
            + (f'<br>{_esc(note)}' if note else "") + '</div>'
            f'<div class="ace-rule-fired">FIRED ×{fired[key]}</div></div>'
        )
    with st.container(key="card_rules"):
        st.html(
            '<div class="ace-card-kicker">Edge-triggered</div><div class="ace-card-big">Automation Rules</div>'
            f'<div class="ace-rules">{"".join(rows)}</div>'
        )


# --------------------------------------------------------------------------
# Floor Plan & Zones components
# --------------------------------------------------------------------------

_BLUEPRINT_AREA = {
    "office_1": "o1", "office_2": "o2", "office_3": "o3", "office_4": "o4", "office_5": "o5", "office_6": "o6",
    "loft": "lf",
    "meeting_room_1": "m1", "meeting_room_2": "m2", "meeting_room_3": "m3",
    "meeting_room_4": "m4", "meeting_room_5": "m5", "meeting_room_6": "m6",
}
# Tooltip placement so hover cards never clip at the plan's top or right edge.
_TIP_PLACEMENT = {
    "office_1": "tip-down", "office_2": "tip-down tip-right", "office_4": "tip-right",
    "office_6": "tip-right", "meeting_room_3": "tip-right", "meeting_room_6": "tip-right",
}


def compute_zone_metrics(zone_readings: dict, dust_risk: str, flu_intensity: float, sickness_index: float,
                         sim_caps: dict | None = None) -> dict:
    """Per-zone SBS score, band and BPI using the same pure functions as the building view.

    The SBS occupancy factor is scaled for a 0-150 person building, so a zone's headcount is
    first expressed as the same fraction of the zone's own capacity (a full room = 150). The
    capacity is the simulation capacity while the live simulation runs (`sim_caps`), otherwise
    the top of the zone type's occupancy bounds."""
    metrics = {}
    for zone in ZONES:
        r = zone_readings[zone["id"]]
        cap = sim_caps[zone["id"]] if sim_caps else ZONE_TYPE_BOUNDS[zone["type"]]["occupancy"][1]
        occ = min(max(r["occupancy"], 0) / cap, 1.0) * 150
        score = calc_sbs_risk_score(r["co2"], r["tvoc"], r["pm25"], occ, dust_risk, flu_intensity, sickness_index)
        metrics[zone["id"]] = {"score": score, "band": sbs_risk_band(score), "bpi": calc_bpi(r["co2"])}
    return metrics


def air_level(zone_type: str, co2: float) -> float:
    """Air-cue strength 0..1: where the room's CO2 sits between its type's baseline and upper bound."""
    base = ZONE_TYPE_BASELINE[zone_type]["co2"]
    hi = ZONE_TYPE_BOUNDS[zone_type]["co2"][1]
    try:
        level = (float(co2) - base) / (hi - base)
    except (TypeError, ValueError):
        return 0.0
    return float(min(max(level, 0.0), 1.0)) if np.isfinite(level) else 0.0


def _room_html(zone: dict, reading: dict, m: dict, selected: bool, cap: int | None = None, air: float | None = None) -> str:
    """One blueprint room. `cap` (simulation capacity) and `air` (air-cue strength) are only passed
    while the live simulation runs; with both None the markup is exactly the baseline's."""
    zid, band = zone["id"], m["band"]
    classes = ["ace-room", _TIP_PLACEMENT.get(zid, "")]
    if band == "Severe":
        classes.append("sev")
    if selected:
        classes.append("sel")
    if air is not None:
        classes.append("air")
    room_cap = cap if cap is not None else ZONE_TYPE_BOUNDS[zone["type"]]["occupancy"][1]

    tip = (
        '<div class="ace-tip">'
        f'<div class="ace-tip-head"><span class="ace-tip-name">{_esc(zone["name"])}</span>'
        f'<span class="ace-tip-band">{band.upper()} · {_floor_text(m["score"])}</span></div>'
        f'<div class="ace-tip-row"><span>CO₂</span><b>{reading["co2"]:.0f} ppm</b></div>'
        f'<div class="ace-tip-row"><span>TVOC</span><b>{reading["tvoc"]:.0f} µg/m³</b></div>'
        f'<div class="ace-tip-row"><span>PM2.5</span><b>{reading["pm25"]:.0f} µg/m³</b></div>'
        f'<div class="ace-tip-row"><span>Occupancy</span><b>{reading["occupancy"]:.0f} / {room_cap}</b></div>'
        f'<div class="ace-tip-row"><span>BPI</span><b>{_floor_text(m["bpi"])}%</b></div>'
        "</div>"
    )
    meta = (
        '<div class="ace-room-meta">'
        f'<span>{_icon("co2")}{reading["co2"]:.0f}</span>'
        f'<span>{_icon("person")}{reading["occupancy"]:.0f}</span>'
        f'<span class="b">{band.upper()}</span></div>'
    )
    if zone["type"] == "loft":
        cap_max = room_cap
        cap_pct = min(max(reading["occupancy"], 0) / cap_max, 1.0) * 100
        tables = '<div class="ace-table"></div>' * 8
        body = (
            f'<div class="ace-loft"><div class="ace-tables">{tables}</div><div class="ace-loft-stats">{meta}'
            f'<div><div class="ace-cap-label"><span>CAPACITY</span><span>{reading["occupancy"]:.0f}/{cap_max}</span></div>'
            f'<div class="ace-cap-bar"><i style="width:{cap_pct:.0f}%"></i></div></div></div></div>'
        )
        name = f'{_esc(zone["name"])} · 8 Tables'
    else:
        body, name = meta, _esc(zone["name"])

    air_style = f";--air:{air:.2f}" if air is not None else ""
    return (
        f'<div class="{" ".join(c for c in classes if c)}" style="--c:{ZONE_STATUS_COLOR[band]}{air_style}">'
        f'<div><div class="ace-room-top"><span class="ace-room-id">{_zone_code(zone)}</span><span class="ace-room-led"></span></div>'
        f'<div class="ace-room-name">{name}</div></div>{body}{tip}</div>'
    )


# Client-side controller for the floor-plan resizer. It runs in the browser, so dragging and zooming
# never trigger a Streamlit rerun: it just sets two CSS variables (--bp-w, --bp-z) and remembers them
# in localStorage. Static code only; it never receives user input.
_BP_JS = r'''(function () {
  var VERSION = 2;
  if (window.__aceBp && window.__aceBp.v === VERSION) { window.__aceBp.sync(); return; }
  if (window.__aceBp) window.__aceBp.destroy();

  // WMIN 55: at a 1366 px window with the sidebar open, the narrowest room (OF-03) is then ~56 px wide.
  var KEY = 'ace.bp.v1', W0 = 71.5, WMIN = 55, WMAX = 100, ZMIN = 0.7, ZMAX = 1.3, ZSTEP = 0.1;
  var root = document.documentElement;
  var clamp = function (v, a, b) { return Math.min(b, Math.max(a, v)); };
  var st = { w: W0, z: 1 };
  try {
    var saved = JSON.parse(localStorage.getItem(KEY) || '{}');
    if (typeof saved.w === 'number' && isFinite(saved.w)) st.w = saved.w;
    if (typeof saved.z === 'number' && isFinite(saved.z)) st.z = saved.z;
  } catch (e) {}
  st.w = clamp(st.w, WMIN, WMAX);
  st.z = clamp(st.z, ZMIN, ZMAX);

  var raf = 0, drag = null;
  function save() { try { localStorage.setItem(KEY, JSON.stringify(st)); } catch (e) {} }
  function paint() {
    raf = 0;
    root.style.setProperty('--bp-w', st.w.toFixed(2) + '%');
    root.style.setProperty('--bp-z', st.z.toFixed(3));
  }
  function schedule() { if (!raf) raf = requestAnimationFrame(paint); }
  function setText(el, t) { if (el.textContent !== t) el.textContent = t; }

  // Re-sync the (server-rendered) controls with the stored size; cheap and idempotent.
  function sync() {
    var pct = Math.round(st.z * 100), now = Math.round(st.w);
    document.querySelectorAll('.ace-bp-zoom').forEach(function (el) { if (+el.value !== pct) el.value = pct; });
    document.querySelectorAll('.ace-bp-zoomlbl').forEach(function (el) { setText(el, pct + '%'); });
    document.querySelectorAll('.ace-bp-handle').forEach(function (el) {
      if (el.getAttribute('aria-valuenow') !== String(now)) el.setAttribute('aria-valuenow', String(now));
    });
  }
  function change(patch, persist) {
    if (patch.w !== undefined) st.w = clamp(patch.w, WMIN, WMAX);
    if (patch.z !== undefined) st.z = clamp(Math.round(patch.z * 100) / 100, ZMIN, ZMAX);
    schedule(); sync();
    if (persist) save();
  }
  function endDrag() {
    if (!drag) return;
    drag = null;
    document.body.classList.remove('ace-bp-dragging');
    save(); sync();
  }

  var on = [];
  function listen(type, fn, opts) { document.addEventListener(type, fn, opts); on.push([type, fn, opts]); }

  listen('pointerdown', function (e) {
    var h = e.target.closest && e.target.closest('.ace-bp-handle');
    if (!h || (e.button !== undefined && e.button !== 0)) return;
    var box = h.closest('.st-key-zone_layout');
    if (!box) return;
    drag = { box: box, id: e.pointerId };
    // preventDefault below also stops the browser from focusing the handle, so focus it here: the arrow
    // keys then resize the plan instead of going to whatever had focus before (e.g. the view switch).
    try { h.focus({ preventScroll: true }); } catch (err) {}
    try { h.setPointerCapture(e.pointerId); } catch (err) {}
    document.body.classList.add('ace-bp-dragging');
    e.preventDefault();
  });
  listen('pointermove', function (e) {
    if (!drag || e.pointerId !== drag.id) return;
    var r = drag.box.getBoundingClientRect();
    if (r.width > 0) change({ w: (e.clientX - r.left) / r.width * 100 }, false);
  });
  listen('pointerup', function (e) { if (drag && e.pointerId === drag.id) endDrag(); });
  listen('pointercancel', function (e) { if (drag && e.pointerId === drag.id) endDrag(); });
  listen('lostpointercapture', function (e) { if (drag && e.pointerId === drag.id) endDrag(); });
  listen('keydown', function (e) {
    // Only while the handle itself has focus; handled keys go nowhere else.
    var h = document.activeElement;
    if (!h || !h.classList || !h.classList.contains('ace-bp-handle') || e.target !== h) return;
    if (e.altKey || e.ctrlKey || e.metaKey) return;
    var step = e.shiftKey ? 10 : 2, w = null;
    if (e.key === 'ArrowLeft') w = st.w - step;
    else if (e.key === 'ArrowRight') w = st.w + step;
    else if (e.key === 'Home') w = WMIN;
    else if (e.key === 'End') w = WMAX;
    if (w === null) return;
    e.preventDefault();
    e.stopPropagation();
    change({ w: w }, true);
  });
  listen('dblclick', function (e) {
    if (e.target.closest && e.target.closest('.ace-bp-handle')) change({ w: W0 }, true);
  });
  listen('input', function (e) {
    var el = e.target;
    if (el.classList && el.classList.contains('ace-bp-zoom')) change({ z: (+el.value) / 100 }, false);
  });
  listen('change', function (e) {
    if (e.target.classList && e.target.classList.contains('ace-bp-zoom')) save();
  });
  listen('click', function (e) {
    var b = e.target.closest && e.target.closest('[data-bp-act]');
    if (!b) return;
    var act = b.getAttribute('data-bp-act');
    if (act === 'zoom-in') change({ z: st.z + ZSTEP }, true);
    else if (act === 'zoom-out') change({ z: st.z - ZSTEP }, true);
    else if (act === 'reset') change({ w: W0, z: 1 }, true);
  });

  // The server re-renders the toolbar on every refresh; restore its state before the next paint.
  var mo = new MutationObserver(sync);
  mo.observe(document.body, { childList: true, subtree: true });

  paint(); sync();
  window.__aceBp = {
    v: VERSION, sync: sync,
    get: function () { return { w: st.w, z: st.z }; },
    destroy: function () {
      on.forEach(function (x) { document.removeEventListener(x[0], x[1], x[2]); });
      mo.disconnect(); if (raf) cancelAnimationFrame(raf);
      document.body.classList.remove('ace-bp-dragging');
    }
  };
})();'''


def _bp_bar_html(n_alarm: int) -> str:
    return (
        '<div class="ace-bp-bar"><span>Level 01 · <b>Blueprint View</b></span>'
        '<div class="tools" role="group" aria-label="Floor plan size">'
        f'<span>13 zones · {n_alarm} in alarm · live</span><i class="sep"></i>'
        '<button type="button" data-bp-act="zoom-out" aria-label="Zoom out" title="Zoom out">−</button>'
        '<input class="ace-bp-zoom" type="range" min="70" max="130" step="5" value="100" aria-label="Zoom">'
        '<button type="button" data-bp-act="zoom-in" aria-label="Zoom in" title="Zoom in">+</button>'
        '<span class="lbl ace-bp-zoomlbl">100%</span>'
        '<button type="button" class="wide" data-bp-act="reset" title="Reset size">Reset</button></div></div>'
        '<div class="ace-bp-handle" role="separator" aria-orientation="vertical" aria-label="Drag to resize the floor plan" '
        'aria-valuemin="55" aria-valuemax="100" aria-valuenow="72" tabindex="0" title="Drag to resize · double-click to reset"><i></i></div>'
        f"<script>{_BP_JS}</script>"
    )


def render_floor_plan(zone_readings: dict, zone_metrics: dict, selected_zone_id: str | None = None,
                      sim_caps: dict | None = None) -> None:
    """13-zone architectural blueprint on a CSS grid. Each room is a click target that selects
    the zone, with a hover tooltip of its live telemetry.

    `sim_caps` (zone id -> simulation capacity) is passed only while the live simulation runs: the
    rooms then compare occupancy with that capacity and carry the CO2 air cue."""
    def room(z: dict) -> str:
        reading = zone_readings[z["id"]]
        if sim_caps is None:
            return _room_html(z, reading, zone_metrics[z["id"]], z["id"] == selected_zone_id)
        return _room_html(z, reading, zone_metrics[z["id"]], z["id"] == selected_zone_id,
                          cap=sim_caps[z["id"]], air=air_level(z["type"], reading["co2"]))

    hallway = f'<div class="ace-hall">{_icon("arrow_back")}<span>HALLWAY</span><span class="t">· CORRIDOR C-1</span>{_icon("arrow_forward")}</div>'
    legend = "".join(f'<span style="--c:{ZONE_STATUS_COLOR[b]}"><i></i>{b}</span>' for b in ZONE_STATUS_COLOR)
    n_alarm = sum(1 for m in zone_metrics.values() if m["band"] in ("High", "Severe"))
    with st.container(key="bp"):
        st.html(_bp_bar_html(n_alarm), unsafe_allow_javascript=True)
        with st.container(key="bp_canvas"):
            st.html(
                '<div class="ace-bp-dim top"><i></i><span>42.0 M</span><i></i></div>'
                '<div class="ace-bp-dim side"><i></i><span>28.5 M</span><i></i></div>'
                f'<div class="ace-bp-compass">{_icon("navigation")}N</div>'
            )
            with st.container(key="bp_plan"):
                for z in ZONES:
                    clickable(
                        f"room_{z['id']}",
                        room(z),
                        on_click=_select_zone, args=(z["name"],), label=f"Select {z['name']}",
                    )
                st.html(hallway)
        st.html(f'<div class="ace-bp-legend">SBS band {legend}<span class="hint">Hover a zone for live telemetry · click to select it</span></div>')


def build_zone_summary_html(zone_metrics: dict) -> str:
    bands = list(ZONE_STATUS_COLOR)
    counts = {b: sum(1 for m in zone_metrics.values() if m["band"] == b) for b in bands}
    dist = "".join(f'<i style="flex:{n};--c:{ZONE_STATUS_COLOR[b]}"></i>' for b, n in counts.items() if n)
    legend = "".join(f'<span style="--c:{ZONE_STATUS_COLOR[b]}"><i></i>{b}<b>{counts[b]}</b></span>' for b in bands)
    names = {z["id"]: z["name"] for z in ZONES}
    hottest = sorted(zone_metrics.items(), key=lambda kv: kv[1]["score"], reverse=True)[:4]
    hot_rows = "".join(
        f'<div class="ace-hot-row" style="--c:{ZONE_STATUS_COLOR[m["band"]]}"><span>{_esc(names[zid])}</span>'
        f'<span class="s">{_floor_text(m["score"])}</span><div class="ace-hot-bar"><i style="width:{min(m["score"], 100):.0f}%"></i></div></div>'
        for zid, m in hottest
    )
    return (
        '<div class="ace-card-title" style="margin-top:6px">Floor SBS Distribution</div>'
        f'<div class="ace-dist">{dist}</div><div class="ace-dist-legend">{legend}</div>'
        f'<div class="ace-hot"><div class="ace-hot-title">Hotspots · highest SBS risk</div>{hot_rows}</div>'
    )


def render_zone_kpis(zone: dict, zone_hist: list, metrics: dict, sim_cap: int | None = None) -> None:
    """Six bento tiles for the selected zone, each with its own sparkline + delta; click one to chart it.

    While the live simulation runs, `sim_cap` is the room's simulation capacity and replaces the
    cleaning threshold on the occupancy tile."""
    cur = zone_hist[-1]
    prev = zone_hist[-2] if len(zone_hist) > 1 else cur
    recent = zone_hist[-20:]
    series = {k: [h[k] for h in recent] for k in cur}
    threshold = ZONE_CLEANING_THRESHOLD[zone["type"]] if sim_cap is None else sim_cap
    occ_unit = f"/ {threshold} thr" if sim_cap is None else f"/ {sim_cap} cap"
    band = metrics["band"]
    focus = st.session_state.get("metric_focus_zone")
    tiles = [
        ("co2", "CO₂", kpi_tile_html(label="CO₂", icon="co2", value=f"{cur['co2']:.0f}", unit="ppm",
                      accent=_level_color(cur["co2"], *CO2_TILE_LEVELS), spark_values=series["co2"], spark_uid="zs-co2",
                      chart="co2", active_chart=focus,
                      delta_html=_delta_html(cur["co2"], prev["co2"], better="down"))),
        ("tvoc", "TVOC", kpi_tile_html(label="TVOC", icon="airwave", value=f"{cur['tvoc']:.0f}", unit="µg/m³",
                      accent=_level_color(cur["tvoc"], *TVOC_TILE_LEVELS), spark_values=series["tvoc"], spark_uid="zs-tvoc",
                      chart="tvoc", active_chart=focus,
                      delta_html=_delta_html(cur["tvoc"], prev["tvoc"], better="down"))),
        ("pm25", "PM2.5", kpi_tile_html(label="PM2.5", icon="grain", value=f"{cur['pm25']:.0f}", unit="µg/m³",
                      accent=_level_color(cur["pm25"], *PM25_TILE_LEVELS), spark_values=series["pm25"], spark_uid="zs-pm25",
                      chart="pm25", active_chart=focus,
                      delta_html=_delta_html(cur["pm25"], prev["pm25"], better="down"))),
        ("occupancy", "Occupancy", kpi_tile_html(label="Occupancy", icon="groups", value=f"{cur['occupancy']:.0f}", unit=occ_unit,
                      accent=T["amber"] if cur["occupancy"] >= threshold else T["cyan"],
                      spark_values=series["occupancy"], spark_uid="zs-occ",
                      chart="occupancy", active_chart=focus,
                      delta_html=_delta_html(cur["occupancy"], prev["occupancy"]))),
        ("bpi", "Brain Power", kpi_tile_html(label="Brain Power", icon="psychology", value=_floor_text(cur["bpi"]), unit="%",
                      accent=_bpi_color(cur["bpi"]), spark_values=series["bpi"], spark_uid="zs-bpi", tag="BPI",
                      chart="bpi", active_chart=focus,
                      delta_html=_delta_html(cur["bpi"], prev["bpi"], better="up", decimals=1))),
        ("sbs", "SBS Risk", kpi_tile_html(label="SBS Risk", icon="coronavirus", value=_floor_text(cur["sbs"]), unit="/100",
                      accent=ZONE_STATUS_COLOR[band], spark_values=series["sbs"], spark_uid="zs-sbs",
                      tag=band.upper(), tag_is_band=True, chart="sbs", active_chart=focus,
                      delta_html=_delta_html(cur["sbs"], prev["sbs"], better="down", decimals=1))),
    ]
    with st.container(key="bento_zone"):
        for metric, label, tile in tiles:
            clickable(f"tile_zone_{metric}", tile, on_click=_toggle_metric, args=("zone", metric), label=f"Chart {label}")


def render_zone_metric_panel(zone: dict, zone_hist: list, times: list, sim_cap: int | None = None) -> None:
    """Chart for the open zone tile (no-op when none is open)."""
    metric = st.session_state.get("metric_focus_zone")
    if metric not in ZONE_METRICS or not zone_hist:
        return
    threshold = ZONE_CLEANING_THRESHOLD[zone["type"]] if sim_cap is None else sim_cap
    render_metric_panel(
        "zone", metric, times, [h[metric] for h in zone_hist], heading=zone["name"],
        zone_threshold=threshold if metric == "occupancy" else None,
    )


def _log_manager_action(severity: str, label: str, command: str, zone_name: str) -> None:
    """on_click callback: runs *before* the next script pass, so every view
    rendered in that pass already sees the new log entry."""
    if not isinstance(st.session_state.get("action_log"), list):
        st.session_state["action_log"] = []
    st.session_state.action_log.append(
        {"timestamp": datetime.now(), "severity": severity, "label": label, "command": command, "zone": zone_name}
    )


def _control_head_html(icon: str, title: str, sub: str, led_text: str, led_on: bool, led_color: str) -> str:
    return (
        f'<div class="ace-ctl"><div class="ace-ctl-icon">{_icon(icon)}</div>'
        f'<div style="min-width:0"><div class="ace-ctl-title">{_esc(title)}</div><div class="ace-ctl-sub">{_esc(sub)}</div></div>'
        f'<div class="ace-led{"" if led_on else " off"}" style="--lc:{led_color}"><i></i>{_esc(led_text)}</div></div>'
    )


def _ticket_action(zone_id: str, kind: str, shown_no, zone_name: str, detail: str) -> None:
    """on_click of a ticket button: issue a ticket, or resolve the open one (ticket_click). The button's
    state when it was drawn (`shown_no`) is passed along, so a repeated click that was already handled
    does nothing instead of issuing a second ticket."""
    tickets = sanitize_open_tickets(st.session_state.get("open_tickets"), _SIM_ZONE_IDS)
    seq = sanitize_ticket_seq(st.session_state.get("ticket_seq"), tickets)
    tickets, seq, event = ticket_click(tickets, seq, zone_id, kind, shown_no, time.time())
    st.session_state["open_tickets"], st.session_state["ticket_seq"] = tickets, seq
    if event is not None:
        rec = ticket_log_record(kind, event, zone_name, detail, datetime.now())
        _log_manager_action(rec["severity"], rec["label"], rec["command"], zone_name)


def _ticket_button(label: str, key: str, icon: str, zone: dict, kind: str, detail: str, *, armed: bool = True,
                   help_text: str | None = None) -> None:
    """The control module's one button: "<label>" while no ticket of this kind is open for the zone,
    "Mark Resolved · T-nnnn" while one is (resolving is always allowed; issuing needs `armed`)."""
    open_no = open_ticket_no(st.session_state.get("open_tickets", {}), zone["id"], kind)
    if open_no is None:
        st.button(label, key=key, icon=icon, width="stretch", disabled=not armed, help=help_text,
                  on_click=_ticket_action, args=(zone["id"], kind, None, zone["name"], detail))
    else:
        st.button(f"Mark Resolved · {ticket_id(open_no)}", key=key, icon=":material/task_alt:", width="stretch",
                  help=f"Ticket {ticket_id(open_no)} is open for {zone['name']}. Click once the work is done to close it.",
                  on_click=_ticket_action, args=(zone["id"], kind, open_no, zone["name"], detail))


def render_manager_actions(zone: dict, reading: dict, sim_cap: int | None = None) -> None:
    """Three industrial control modules, each holding at most one open ticket per zone. Cleaning dispatch
    is disabled below the occupancy threshold (while the live simulation runs: until the room is full,
    i.e. at its simulation capacity `sim_cap`); once armed, the gate stays armed until occupancy falls
    below clean_gate_release_level (hysteresis, state in clean_gate_armed)."""
    threshold = ZONE_CLEANING_THRESHOLD[zone["type"]] if sim_cap is None else sim_cap
    occ = reading["occupancy"]
    armed = zone["id"] in st.session_state.get("clean_gate_armed", set())
    release = clean_gate_release_level(threshold)
    tickets = st.session_state.get("open_tickets", {}).get(zone["id"], {})
    c1, c2, c3 = st.columns(3)

    # Each module carries a gauge row so the three buttons line up horizontally.
    pm_limit = THRESHOLDS["pm25_hepa"]  # same PM2.5 level evaluate_alerts() treats as sustained-high
    pm_over = reading["pm25"] > pm_limit
    def led(kind: str, text: str) -> str:
        return f"OPEN · {ticket_id(tickets[kind]['no'])}" if kind in tickets else text

    with c1, st.container(key="ctl_filter"):
        st.html(
            _control_head_html("air", "Air Filter Maintenance", "Facilio ticket · inspection / replacement",
                               led("filter", "SERVICE ADVISED" if pm_over else "READY"), True,
                               T["rose"] if pm_over else T["amber"])
            + f'<div class="ace-ctl-gauge"><span>PARTICULATE LOAD · PM2.5</span>'
            f'<span><b>{reading["pm25"]:.0f}</b> / {pm_limit} µg/m³</span></div>'
            f'<div class="ace-ctl-bar"><i style="width:{min(max(reading["pm25"], 0) / pm_limit, 1.0) * 100:.0f}%"></i></div>'
        )
        _ticket_button("Issue Filter Ticket", "btn_air_filter", ":material/confirmation_number:", zone, "filter",
                       "Requested by Facility Manager")

    with c2, st.container(key="ctl_recal"):
        st.html(
            _control_head_html("tune", "Sensor Recalibration", "Facilio ticket · AM319 / VS133 sensor suite",
                               led("recal", "READY"), True, T["cyan"])
            + '<div class="ace-ctl-gauge"><span>CO₂ · TVOC · PM2.5 · TOF</span><span><b>4</b> / 4 channels</span></div>'
            '<div class="ace-ctl-bar"><i style="width:100%"></i></div>'
        )
        _ticket_button("Issue Recalibration", "btn_recalibrate", ":material/precision_manufacturing:", zone, "recal",
                       "Requested by Facility Manager")

    with c3, st.container(key="ctl_clean"):
        pct = min(max(occ, 0) / threshold, 1.0) * 100 if threshold else 100
        st.html(
            _control_head_html("cleaning_services", "Cleaning Dispatch", "Wipe tables & vacuum · occupancy-gated",
                               led("clean", "ARMED" if armed else "STANDBY"), armed or "clean" in tickets, T["rose"])
            + f'<div class="ace-ctl-gauge"><span>OCCUPANCY GATE</span><span><b>{occ:.0f}</b> / {threshold}</span></div>'
            f'<div class="ace-ctl-bar{"" if armed else " off"}"><i style="width:{pct:.0f}%"></i></div>'
        )
        if armed:
            gate_help = f"Armed at occupancy ≥ {threshold}; stays armed until occupancy drops below {release:g}."
        elif sim_cap is None:
            gate_help = f"Unlocks at occupancy ≥ {threshold} (currently {occ:.0f})."
        else:
            gate_help = f"Unlocks when the room is full: occupancy ≥ {threshold} (currently {occ:.0f})."
        _ticket_button("Dispatch Cleaners", "btn_dispatch_cleaners", ":material/cleaning_services:", zone, "clean",
                       f"Trigger: Occupancy {occ:.0f} >= {threshold}", armed=armed, help_text=gate_help)


# --------------------------------------------------------------------------
# Live simulation: people roster (Python owns it), browser people layer, clock
# --------------------------------------------------------------------------

SIM_KEY = "people_sim"        # the session's one SimState
SIM_SEED = 20261116           # fixed: the same session actions always give the same roster
_SIM_ZONE_IDS = [zone["id"] for zone in ZONES]

# Registered once per script run at module level (re-registering an identical definition is
# silent). Registration is server-side only; nothing reaches the browser until it is mounted,
# which happens only on the Zones view while the simulation is on.
_PPL_DIR = Path(__file__).parent / "people_layer"
try:
    _people_layer = st.components.v2.component(
        "ace_people",
        js=(_PPL_DIR / "people_layer.js").read_text(encoding="utf-8"),
        css=(_PPL_DIR / "people_layer.css").read_text(encoding="utf-8"),
        isolate_styles=False,
    )
except Exception:  # missing files: the simulation still runs, just without figures
    _people_layer = None

# Chart hover keeper (mounted only while the simulation is on). Streamlit gives a plotly chart a new
# element id whenever its figure changes, so on every simulation tick each chart is replaced by a
# new DOM node and a hover label under a still cursor vanishes until the mouse moves. This script
# remembers where the mouse is and, when a chart below it has just been replaced, sends that new
# chart one mousemove at the same spot, so the label is redrawn for the new data straight away.
# It changes nothing else: the chart shows exactly what this run sent. Touch input is ignored.
_HOVER_KEEPER_JS = r"""
export default function (component) {
  const host = component.parentElement;
  let k = window.__aceHoverKeeper;
  if (!k) {
    k = window.__aceHoverKeeper = { owners: new Set(), pos: null, raf: 0 };
    k.onMove = (e) => { k.pos = e.pointerType === "mouse" ? { x: e.clientX, y: e.clientY } : null; };
    k.onOut = (e) => { if (!e.relatedTarget) k.pos = null; };
    k.onBlur = () => { k.pos = null; };
    // A new chart is laid out and filled over a few frames, so the mousemove is repeated each frame
    // until the label is there, for up to about half a second.
    k.rehover = () => {
      k.raf = 0;
      const p = k.pos;
      if (!p || ++k.tries > 30) return;
      const hit = document.elementFromPoint(p.x, p.y);
      if (!hit || !hit.closest(".stPlotlyChart")) return;
      const gd = hit.closest(".js-plotly-plot");
      if (gd && gd.querySelector(".hoverlayer > *")) return;
      if (gd && hit.classList.contains("nsewdrag")) {
        hit.dispatchEvent(new MouseEvent("mousemove", { clientX: p.x, clientY: p.y, bubbles: true, cancelable: true, view: window }));
      }
      k.raf = requestAnimationFrame(k.rehover);
    };
    k.observer = new MutationObserver((records) => {
      if (!k.pos || k.raf) return;
      for (const r of records) {
        for (const n of r.addedNodes) {
          if (n.nodeType === 1 && (n.classList.contains("nsewdrag") || n.querySelector(".nsewdrag"))) {
            k.tries = 0;
            k.raf = requestAnimationFrame(k.rehover);
            return;
          }
        }
      }
    });
    k.observer.observe(document.body, { childList: true, subtree: true });
    document.addEventListener("pointermove", k.onMove, { capture: true, passive: true });
    document.addEventListener("mouseout", k.onOut, { capture: true, passive: true });
    window.addEventListener("blur", k.onBlur);
    k.uninstall = () => {
      k.observer.disconnect();
      if (k.raf) cancelAnimationFrame(k.raf);
      document.removeEventListener("pointermove", k.onMove, { capture: true });
      document.removeEventListener("mouseout", k.onOut, { capture: true });
      window.removeEventListener("blur", k.onBlur);
      delete window.__aceHoverKeeper;
    };
  }
  k.owners.add(host);
  return () => {
    k.owners.delete(host);
    // Uninstall a moment later, and only if no new instance took over: a layout change above the
    // keeper remounts it, and that should not forget where the mouse is.
    setTimeout(() => {
      for (const h of [...k.owners]) if (!h.isConnected) k.owners.delete(h);
      if (k.owners.size === 0 && window.__aceHoverKeeper === k) k.uninstall();
    }, 300);
  };
}
"""
try:
    _hover_keeper = st.components.v2.component("ace_hover_keeper", js=_HOVER_KEEPER_JS, isolate_styles=False)
except Exception:  # the charts work without it; only the hover label is not kept across ticks
    _hover_keeper = None

# Dust storm view (display only; changes no number): wind-blown dust drawn on a canvas over the floor
# plan. Registered like the people layer; mounted only on the Zones view while its toggle is on.
_DUST_DIR = Path(__file__).parent / "dust_layer"
try:
    _dust_layer = st.components.v2.component(
        "ace_dust",
        js=(_DUST_DIR / "dust_layer.js").read_text(encoding="utf-8"),
        css=(_DUST_DIR / "dust_layer.css").read_text(encoding="utf-8"),
        isolate_styles=False,
    )
except Exception:  # missing files: the toggle then simply shows nothing
    _dust_layer = None

DUST_VIEW_LEVEL = {"Low": 0.2, "Medium": 0.6, "Severe": 1.0}


def dust_view_payload(dust_risk, zone_readings, theme) -> dict:
    """The dust storm view's data (dust_layer/README.md): the dust level (0.2 / 0.6 / 1 for dust_risk
    Low / Medium / Severe, anything else 0), the wind direction, every zone's PM2.5 normalised 0..1 over
    its type's ZONE_TYPE_BOUNDS pm25 range (3 decimals; a missing or bad reading 0) and the theme
    ("dark" unless "light"). Pure: never raises, whatever it is given."""
    level = DUST_VIEW_LEVEL.get(dust_risk, 0.0) if isinstance(dust_risk, str) else 0.0
    zr = zone_readings if isinstance(zone_readings, dict) else {}
    rooms = {}
    for z in ZONES:
        lo, hi = ZONE_TYPE_BOUNDS[z["type"]]["pm25"]
        r = zr.get(z["id"])
        v = r.get("pm25") if isinstance(r, dict) else None
        ok = isinstance(v, (int, float, np.integer, np.floating)) and not isinstance(v, (bool, np.bool_))
        v = float(v) if ok else math.nan
        norm = (v - lo) / (hi - lo) if math.isfinite(v) and hi > lo else 0.0
        rooms[z["id"]] = round(min(1.0, max(0.0, norm)), 3)
    return {"v": 1, "level": level, "wind": "north", "rooms": rooms,
            "theme": theme if theme in ("dark", "light") else "dark"}


def _sim_state_ok(obj) -> bool:
    """A usable SimState for this app's zones. Duck-typed on purpose: a reloaded people_sim module
    would make isinstance() fail for a perfectly good roster."""
    if type(obj).__name__ != "SimState":
        return False
    try:
        if list(obj.zone_ids) != _SIM_ZONE_IDS:
            return False
        ps.check_invariant(obj)
    except Exception:
        return False
    return True


def get_sim():
    """The session's roster, created empty (population 0) the first time it is needed."""
    sim = st.session_state.get(SIM_KEY)
    if not _sim_state_ok(sim):
        sim = ps.new_state(ZONES, seed=SIM_SEED)
        st.session_state[SIM_KEY] = sim
    return sim


def _sim_callback_target():
    """The roster, but only while the simulation is on (callbacks from a stale page do nothing)."""
    if not st.session_state.get("sim_on"):
        return None
    sim = st.session_state.get(SIM_KEY)
    return sim if _sim_state_ok(sim) else None


def _sim_add_person() -> None:
    """on_click for +: runs before the script body, so every panel already sees the new person."""
    sim = _sim_callback_target()
    if sim is not None:
        try:
            ps.add_person(sim)        # False at the maximum: nothing happens
        except Exception:
            pass


def _sim_remove_person() -> None:
    sim = _sim_callback_target()
    if sim is not None:
        try:
            ps.remove_person(sim)     # False at 0
        except Exception:
            pass


def _on_people_event() -> None:
    """on_event_change for the people layer: one drag-and-drop. Never raises.

    ps.apply_event validates the event and drops a repeated (cid, seq), so the callback firing
    twice for one event is harmless. The outcome is kept for troubleshooting."""
    try:
        sim = _sim_callback_target()
        value = st.session_state.get("people_layer")
        event = value.get("event") if hasattr(value, "get") else None
        if sim is None or event is None:
            return
        ok, reason = ps.apply_event(sim, event)
        log = st.session_state.get("sim_event_log")
        log = log if isinstance(log, list) else []
        summary = {k: (event.get(k), type(event.get(k)).__name__) for k in ("id", "to", "seq")} if hasattr(event, "get") else {}
        st.session_state["sim_event_log"] = (log + [{"ok": ok, "reason": reason, "event": summary}])[-20:]
    except Exception:
        pass


def sim_check(sim, building_occupancy) -> str | None:
    """The run's roster invariant (contract section 2, rule 6, plus the building figure).
    Returns None when it holds, else the reason. Never raises."""
    try:
        ps.check_invariant(sim)
        occ = ps.occupancy(sim)
        rooms, corridor, pop = sum(occ.values()), ps.corridor_count(sim), ps.population(sim)
        if set(occ) != set(_SIM_ZONE_IDS):
            return "occupancy does not list the 13 zones"
        if rooms + corridor != pop:
            return f"{rooms} in rooms + {corridor} in corridor != population {pop}"
        if building_occupancy != pop:
            return f"building occupancy {building_occupancy} != population {pop}"
        where = [p.zone for p in sim.people.values()]
        if any(z != ps.CORRIDOR and z not in occ for z in where):
            return "a person is in an unknown place"
    except Exception as exc:
        return f"{type(exc).__name__}: {exc}"
    return None


def render_population_control(sim) -> None:
    """− n / 33 + headcount control, plus where everybody is (rooms + walking = population)."""
    pop, top = ps.population(sim), ps.max_population(sim)
    walking = ps.corridor_count(sim)
    in_rooms = pop - walking
    with st.container(key="ctl_people"):
        st.html(
            _control_head_html("groups", "People on the floor", "Add, remove or drag figures",
                               "LIVE", True, T["cyan"])
            + f'<div class="ace-ctl-gauge"><span>IN ROOMS <b>{in_rooms}</b> · WALKING <b>{walking}</b></span>'
            f'<span>{(pop / top * 100) if top else 0:.0f}% FULL</span></div>'
            f'<div class="ace-ctl-bar"><i style="width:{(pop / top * 100) if top else 0:.0f}%"></i></div>'
        )
        with st.container(key="sim_pop_row", horizontal=True, vertical_alignment="center"):
            st.button("Remove a person", key="sim_pop_minus", icon=":material/remove:", disabled=pop <= 0,
                      on_click=_sim_remove_person)
            st.html(f'<div class="ace-pop" aria-live="polite"><b>{pop}</b><span>/ {top} people</span></div>')
            st.button("Add a person", key="sim_pop_plus", icon=":material/add:", disabled=pop >= top,
                      on_click=_sim_add_person)


def render_documentation() -> None:
    """Documentation tab: what each tab and sidebar area does, and one use for it. Static; figures
    come from THRESHOLDS / the engine so the text cannot drift from the app."""
    th = THRESHOLDS
    section_header("Reference", "Documentation", _chip("Proof of concept"))

    steps = (
        ("1", "<b>Pick a tab.</b> Overview for the whole building, Floor Plan for one room."),
        ("2", "<b>Set inputs in the sidebar.</b> Turn on Live simulation, or move the sliders."),
        ("3", "<b>Click to drill in.</b> Any tile shows its chart. Any room opens its telemetry."),
    )
    steps_html = "".join(f'<div class="ace-doc-step"><span class="n">{n}</span><p>{t}</p></div>' for n, t in steps)

    def card(title, lead, items, use, wide=False):
        lis = "".join(f"<li>{i}</li>" for i in items)
        return (
            f'<div class="ace-doc-card{" wide" if wide else ""}"><div><div class="ace-card-kicker">{_esc(title[0])}</div>'
            f"<h3>{_esc(title[1])}</h3></div>"
            f'<p class="lead">{lead}</p><ul>{lis}</ul>'
            f'<div class="ace-doc-use"><span>Use case</span>{use}</div></div>'
        )

    bpi_step = round(calc_bpi(600) - calc_bpi(700))
    cards = [
        card(("Tab", "Building Overview"), "Whole-building health at a glance.", [
            "<b>Building Vitals:</b> Brain Power Index, Building Health, SBS risk and occupancy. Click a tile to chart it.",
            "<b>Live Telemetry Trends:</b> CO₂, TVOC, PM2.5 and risk over the recent ticks.",
            "<b>Automation Log:</b> every action the rules dispatched, with a panel showing which rules are active.",
        ], "Start-of-day check. See which automation fired, and why."),
        card(("Tab", "Floor Plan & Zones"), "Thirteen rooms, each monitored on its own.", [
            "<b>Blueprint:</b> click a room to select it. Drag the edge handle to resize; zoom 70–130%.",
            "<b>Zone telemetry:</b> CO₂, TVOC, PM2.5, occupancy, BPI and SBS for the selected room.",
            "<b>Manager Actions:</b> raise and resolve Facilio tickets. Every action lands in the room's audit trail.",
        ], "Find the room with the worst air, open a ticket, mark it resolved."),
        card(("Sidebar", "Live simulation"), "Animated people move between rooms.", [
            "Each room's CO₂, TVOC and PM2.5 follow its headcount.",
            "Building readings are the occupancy-weighted mean of the rooms.",
            "Add, remove or drag people on the Floor Plan view. The Layer 1 sliders become a read-only readout.",
        ], "Demo how a crowded meeting room degrades its own air."),
        card(("Sidebar", "Layer 1 · Sensing"), "Manual building telemetry.", [
            "Sliders for CO₂, TVOC, PM2.5 and occupancy.",
            "On the Floor Plan view, <b>Drive with sidebar Layer 1 sliders</b> applies them to the selected room only.",
        ], "Script a scenario, such as CO₂ at 1,200 ppm, and watch the rules respond."),
        card(("Sidebar", "Layer 2 · External signals"), "Outside conditions that raise indoor risk.", [
            "<b>Live dust &amp; wind feed:</b> real readings from Open-Meteo for a preset city, or pasted coordinates. Falls back to the manual dust slider if the feed is down.",
            "<b>Flu intensity</b> and <b>sickness index</b> (1–10) feed the risk scores.",
            "<b>Dust storm view</b> draws the storm over the plan. <b>Storm affects air quality</b> adds it to indoor PM2.5.",
        ], "See how a regional dust event pushes PM2.5, and the HEPA rule, up."),
        card(("Engine", "Automation rules"), "Edge-triggered: each fires once, then holds until the reading clears.", [
            f"<b>HVAC flush:</b> CO₂ above {th['co2_flush']} ppm, or BPI below {th['bpi_flush']}.",
            f"<b>Cleaning ticket:</b> occupancy above {th['occupancy_clean']}, or TVOC above {th['tvoc_clean']} µg/m³.",
            f"<b>HEPA filter:</b> PM2.5 above {th['pm25_hepa']} µg/m³, or Severe dust and rising.",
            f"<b>Pandemic protocol:</b> flu intensity or sickness index above {th['flu_pandemic']}.",
        ], "Know what to expect before changing an input, instead of finding out after."),
        card(("Reference", "Glossary"), "Terms used across the dashboard.", [
            f"<b>BPI (Brain Power Index):</b> estimated cognitive performance, 100 at 600 ppm CO₂ or lower, about {bpi_step} points lost per 100 ppm.",
            "<b>Building Health:</b> 0–100, higher is healthier. Weights: TVOC 30%, PM2.5 30%, flu 20%, sickness 20%.",
            f"<b>SBS (Sick Building Syndrome) risk:</b> 0–100, higher is worse. Bands: Low below {th['sbs_moderate']}, "
            f"Moderate to {th['sbs_high']}, High to {th['sbs_severe']}, Severe above.",
            "<b>Dust risk:</b> Low, Medium or Severe, from dust, PM10, visibility and gusts.",
        ], "Check what a number means before acting on it."),
        card(("Display", "Theme & links"), "Dark by default, light on request.", [
            "Switch themes with the sun and moon buttons, top right.",
            "<code>?view=zones</code> or <code>?view=docs</code> opens that tab directly. <code>?theme=light</code> opens light mode.",
            "Floor plan width and zoom are remembered in your browser.",
        ], "Share a link that opens a colleague on the right tab and theme.", wide=True),
    ]
    st.html(f'<div class="ace-doc-steps">{steps_html}</div><div class="ace-doc-grid">{"".join(cards)}</div>')


def render_footer() -> None:
    st.html(
        '<div class="ace-footer"><span>Medad Technology · ACE Analytics Control Center</span>'
        "<span>Proof of concept · all telemetry simulated</span></div>"
    )


# ==========================================================================
# SCRIPT FLOW
# ==========================================================================

inject_global_css()

# --------------------------------------------------------------------------
# Session state bootstrap
# --------------------------------------------------------------------------

if "history" not in st.session_state:
    rng = np.random.default_rng(42)
    warmup_rows = []
    for i in range(10):
        co2 = 650 + rng.normal(0, 15)
        tvoc = 150 + rng.normal(0, 10)
        pm25 = 20 + rng.normal(0, 3)
        occupancy = max(0, 25 + rng.normal(0, 5))
        bpi = calc_bpi(co2)
        health = calc_bio_hazard_score(tvoc, pm25, 3, 3)
        sbs_score = calc_sbs_risk_score(co2, tvoc, pm25, occupancy, "Low", 3, 3)
        warmup_rows.append(
            {
                "tick": i,
                "timestamp": datetime.now(),
                "co2": co2,
                "tvoc": tvoc,
                "pm25": pm25,
                "occupancy": occupancy,
                "bpi": bpi,
                "health_rating": health,
                "sbs_risk_score": sbs_score,
            }
        )
    st.session_state.history = pd.DataFrame(warmup_rows)
    st.session_state.tick = 9  # the last warm-up tick; the first live tick (this very run) is #10
    st.session_state.action_log = []
    st.session_state.active_alerts = set()
    st.session_state.prev_pm25 = warmup_rows[-1]["pm25"]
    st.session_state.pm25_window = [row["pm25"] for row in warmup_rows][-THRESHOLDS["pm25_trend_window"]:]
    st.session_state.zone_readings = {zone["id"]: dict(ZONE_TYPE_BASELINE[zone["type"]]) for zone in ZONES}

# UI-only state. The zone selector and "drive" toggle live on the Zones view,
# which isn't rendered while Overview is showing; re-assigning their keys every
# run stops Streamlit's widget cleanup from discarding them in the meantime.
# Values are validated so a stale or corrupted entry can never break a rerun.
_ZONE_NAMES = [zone["name"] for zone in ZONES]
_ZONE_ID_BY_NAME = {zone["name"]: zone["id"] for zone in ZONES}
_ZONE_NAME_BY_ID = {zone["id"]: zone["name"] for zone in ZONES}
_sel = st.session_state.get("selected_zone_name")
_sel = _sel if _sel in _ZONE_NAMES else _ZONE_NAMES[0]
# Stale selector values (see "UI echo" at the end of the script): a request the browser sent before it
# had drawn the run in which a room click changed the zone carries the selector's old value; taken as
# a pick, it would put the selection back on an earlier room. Such a value is ignored.
_v = st.session_state.get("_ui_run")      # number of the last run that drew the echo widget
st.session_state["_ui_run"] = _v if type(_v) is int and _v >= 0 else 0
_v = st.session_state.get("_ui_shown")    # {run number: zone the selector showed in that run}, recent runs
st.session_state["_ui_shown"] = ({n: z for n, z in _v.items() if type(n) is int and z in _ZONE_NAMES}
                                 if isinstance(_v, dict) else {})
_v = st.session_state.get("_zone_sel")    # the selection at the end of the last run
st.session_state["_zone_sel"] = _v if _v in _ZONE_NAMES else None
_sel = resolve_stale_widget_value(_sel, st.session_state["_zone_sel"],
                                  parse_ui_echo(st.session_state.get("_ui_echo")),
                                  st.session_state["_ui_run"], st.session_state["_ui_shown"])
st.session_state["selected_zone_name"] = st.session_state["_zone_sel"] = _sel
st.session_state["drive_with_sidebar"] = bool(st.session_state.get("drive_with_sidebar", False))
_v = st.session_state.get("dust_storm_on")  # "Dust storm view" toggle (display only), off by default
st.session_state["dust_storm_on"] = _v if type(_v) is bool else False
_v = st.session_state.get("storm_couples_on")  # "Storm affects air quality" toggle, off by default
st.session_state["storm_couples_on"] = _v if type(_v) is bool else False
# The storm infiltration (µg/m³ at full exposure, storm_step): repaired to a finite value in [0, max].
st.session_state["storm_extra"] = sanitize_storm_extra(st.session_state.get("storm_extra"))
# Same cleanup guard for the live-feed controls, which only exist while the toggle is on
# (and the manual dust slider, which is hidden while a live reading drives the risk).
# Initial values live in session state (not as widget defaults) so re-assigning them
# every run never conflicts with a widget default.
# Which tile's chart is open on each page. Plain state, validated every run.
for _scope, _ids in (("overview", OVERVIEW_METRICS), ("zone", ZONE_METRICS)):
    if st.session_state.get(f"metric_focus_{_scope}") not in _ids:
        st.session_state[f"metric_focus_{_scope}"] = None

# Assigned unconditionally: re-assigning a widget's key each run stops Streamlit's
# cleanup from discarding it while its widget isn't on screen.
st.session_state["live_dust_on"] = bool(st.session_state.get("live_dust_on", True))
_v = st.session_state.get("dust_risk_manual")
st.session_state["dust_risk_manual"] = _v if _v in ("Low", "Medium", "Severe") else "Low"
_v = st.session_state.get("live_loc")
st.session_state["live_loc"] = _v if _v in (*live_feed.LOCATIONS, live_feed.CUSTOM) else next(iter(live_feed.LOCATIONS))
for _k, _default in (("live_name", ""), ("live_coords", "25.2048, 55.2708")):
    _v = st.session_state.get(_k)
    st.session_state[_k] = _v[:120] if isinstance(_v, str) else _default
if "zone_history" not in st.session_state:
    st.session_state.zone_history = {zone["id"]: [] for zone in ZONES}

# Tick / alert / log state, validated every run so a stale or corrupted value never breaks a rerun.
_v = st.session_state.get("tick")
st.session_state["tick"] = _v if type(_v) is int and _v >= 0 else 9
_v = st.session_state.get("_tick_anchor")  # wall time (time.time()) of the tick schedule's anchor
st.session_state["_tick_anchor"] = float(_v) if type(_v) in (int, float) and math.isfinite(_v) else None
# PM2.5 of the last ticks (oldest first): the HEPA "rising" reference comes from it on each tick.
_w = sanitize_pm25_window(st.session_state.get("pm25_window"))
if not _w:
    try:
        _w = sanitize_pm25_window([float(v) for v in st.session_state.history["pm25"].tail(THRESHOLDS["pm25_trend_window"])])
    except Exception:
        _w = []
st.session_state["pm25_window"] = _w
_v = st.session_state.get("prev_pm25")  # PM2.5 the "rising" test compares with (pm25_rise_reference; +inf: none)
st.session_state["prev_pm25"] = float(_v) if type(_v) in (int, float) and not math.isnan(_v) else pm25_rise_reference(_w)
# The HEPA alert's source and release counters (hepa_alert_step), repaired there when they disagree.
_v = st.session_state.get("hepa_source")
st.session_state["hepa_source"] = _v if _v in HEPA_SOURCES else None
for _k in ("hepa_dwell", "hepa_quiet"):
    _v = st.session_state.get(_k)
    st.session_state[_k] = _v if type(_v) is int and _v >= 0 else 0
_v = st.session_state.get("active_alerts")
st.session_state["active_alerts"] = {k for k in _v if k in ALERT_META} if isinstance(_v, (set, list, tuple)) else set()
_v = st.session_state.get("sbs_alert_band")  # SBS band at the last evaluation while the SBS alert was on
st.session_state["sbs_alert_band"] = _v if _v in SBS_BAND_ORDER else None
_v = st.session_state.get("alert_severity")  # {active alert: severity} at the last evaluation (log + display)
st.session_state["alert_severity"] = ({k: s for k, s in _v.items() if k in st.session_state["active_alerts"]
                                       and s in SEVERITY_ORDER} if isinstance(_v, dict) else {})
_v = st.session_state.get("action_log")
_log_ok = isinstance(_v, list)
_log = [e for e in _v if isinstance(e, dict) and e.get("severity") in SEVERITY_TAG and isinstance(e.get("label"), str)
        and isinstance(e.get("command"), str) and isinstance(e.get("timestamp"), datetime)] if _log_ok else []
_log_ok = _log_ok and len(_log) == len(_v)
st.session_state["action_log"] = _log
# Per-view NEW-badge boundary: the action_log length each view showed at the end of its last render.
_LOG_VIEWS = (NAV_OVERVIEW, NAV_ZONES, NAV_DOCS)
st.session_state["log_seen"] = sanitize_log_seen(st.session_state.get("log_seen", 0) if _log_ok else None,
                                                 len(_log), _LOG_VIEWS)

# Live simulation switch. Its toggle is in the sidebar (rendered on every run); the value is
# validated and re-assigned like the other keys. Everything simulation-related below is gated
# on it, so with it off the run is the baseline app's.
st.session_state["sim_on"] = bool(st.session_state.get("sim_on", False))
sim_on = st.session_state["sim_on"]
_sim_was_on = bool(st.session_state.get("_sim_was_on", False))
if sim_on and not _sim_was_on:
    # Switched on: remember the user's manual Layer 1 slider positions (the sliders are not rendered
    # while on, so Streamlit drops their state) and park the "drive" toggle, which has no effect while on.
    _last = st.session_state.get("_sim_l1_last")
    st.session_state["_sim_l1_param"] = dict(_last) if isinstance(_last, dict) else dict(L1_SLIDER_DEFAULTS)
    st.session_state["_sim_drive_saved"] = st.session_state["drive_with_sidebar"]
    st.session_state["_sim_drive_zone_saved"] = st.session_state.get("drive_zone_id")
elif not sim_on and _sim_was_on:
    st.session_state["drive_with_sidebar"] = bool(st.session_state.pop("_sim_drive_saved", False))
    st.session_state["drive_zone_id"] = st.session_state.pop("_sim_drive_zone_saved", None)
if sim_on:
    st.session_state["drive_with_sidebar"] = False
st.session_state["_sim_was_on"] = sim_on

# The one zone the sidebar sliders drive (None while the toggle is off): captured on the run the toggle
# is switched on, kept while the user selects other zones, released when it is switched off.
st.session_state["drive_zone_id"] = resolve_drive_zone(
    st.session_state["drive_with_sidebar"], st.session_state.get("drive_zone_id"),
    _ZONE_ID_BY_NAME[st.session_state["selected_zone_name"]], _SIM_ZONE_IDS)

# Manager tickets (one open ticket per zone and kind) and the cleaning gates' armed zones.
st.session_state["open_tickets"] = sanitize_open_tickets(st.session_state.get("open_tickets"), _SIM_ZONE_IDS)
st.session_state["ticket_seq"] = sanitize_ticket_seq(st.session_state.get("ticket_seq"), st.session_state["open_tickets"])
_v = st.session_state.get("clean_gate_armed")
st.session_state["clean_gate_armed"] = {z for z in _v if z in _SIM_ZONE_IDS} if isinstance(_v, (set, list, tuple)) else set()
# The live dust feed's last good reading (held, marked stale, while the feed is down).
st.session_state["live_dust_last"] = sanitize_dust_memory(st.session_state.get("live_dust_last"))
_v = st.session_state.get("_sim_l1_param")
if _v is not None and not (isinstance(_v, dict) and all(
        type(_v.get(k)) is int and lo <= _v[k] <= hi for k, _, _, _, lo, hi in _L1_MIRROR_ROWS)):
    st.session_state.pop("_sim_l1_param", None)
if SIM_KEY in st.session_state and not _sim_state_ok(st.session_state[SIM_KEY]):
    del st.session_state[SIM_KEY]  # a corrupted roster is replaced by a fresh, empty one when next needed
for _k in ("sim_invariant_failures",):
    _v = st.session_state.get(_k, 0)
    st.session_state[_k] = _v if type(_v) is int and _v >= 0 else 0


def _sim_note_failure(message: str) -> None:
    """Record a failed roster check visibly (sidebar status line) and keep rendering."""
    st.session_state["sim_invariant_failures"] += 1
    st.session_state["sim_invariant_last"] = message


logo_b64 = (
    load_logo_b64(str(LOGO_PATH), LOGO_PATH.stat().st_mtime, THEME_MODE == "dark") if LOGO_PATH.exists() else None
)

# --------------------------------------------------------------------------
# Live simulation step (only while on): wall-clock sim steps, zone air coupled to headcount
# --------------------------------------------------------------------------
# Add / remove / drop were already applied by their callbacks before this point.

sim = None
sim_view = None
n_steps = 0
if sim_on:
    sim = get_sim()
    if not _sim_was_on:
        sim.last_step_time = None  # restart the clock: the first advance() only starts it
    zr = st.session_state.zone_readings
    try:
        n_steps = ps.advance(sim, time.time())  # 0..3 steps, by wall time; widget reruns run 0
    except Exception as exc:  # an engine fault must not take the page down
        n_steps = 0
        _sim_note_failure(f"advance: {type(exc).__name__}: {exc}")
    occ = ps.occupancy(sim)
    for k in range(n_steps):
        rng = np.random.default_rng([abs(sim.seed), sim.tick - (n_steps - 1 - k)])
        for z in ZONES:
            zr[z["id"]] = ps.coupled_zone_step(z["type"], zr[z["id"]], occ[z["id"]], sim.caps[z["id"]], rng,
                                               ZONE_TYPE_BOUNDS[z["type"]], ZONE_TYPE_BASELINE[z["type"]])
    for zid in zr:
        zr[zid]["occupancy"] = float(occ[zid])  # always, also when no step ran (add/remove/drop)
    agg = ps.building_aggregate(zr, occ)
    sim_population = ps.population(sim)
    _err = sim_check(sim, sim_population)
    if _err:
        _sim_note_failure(_err)
    sim_view = {
        "co2": agg["co2"], "tvoc": agg["tvoc"], "pm25": agg["pm25"], "occupancy": sim_population,
        "step": sim.tick, "max": ps.max_population(sim),
        "failures": st.session_state["sim_invariant_failures"],
        "last_error": st.session_state.get("sim_invariant_last", ""),
    }

# --------------------------------------------------------------------------
# Sidebar — Layer 1/2 mock inputs
# --------------------------------------------------------------------------

inputs = render_sidebar(logo_b64, sim_view, st.session_state.get("_sim_l1_param"))
if not sim_on:
    st.session_state["_sim_l1_last"] = {k: inputs[k] for k in L1_SLIDER_DEFAULTS}
co2, tvoc, pm25, occupancy = inputs["co2"], inputs["tvoc"], inputs["pm25"], inputs["occupancy"]
dust_risk, flu_intensity, sickness_index = inputs["dust_risk"], inputs["flu_intensity"], inputs["sickness_index"]
dust_live = inputs["dust_live"]
dust_status = inputs["dust_status"]  # "live" | "stale" | "manual"

# --------------------------------------------------------------------------
# Tick or not: every rerun evaluates and renders the current inputs, but only a due tick
# appends a history row, steps the zones, eases the storm infiltration and moves the PM2.5
# "rising" reference
# --------------------------------------------------------------------------
# A widget click (theme, view, tile, zone) is a rerun but not a tick. Ticks come from the clock:
# with the simulation off every BASE_TICK_SECONDS of wall time (tick_due); with it on, exactly on
# the runs where ps.advance ran a simulation step. The _sim_clock fragment below reruns the app
# when the next one is due, so the page stays live while idle.

now = datetime.now()
_now_ts = time.time()
if sim_on:
    tick_now = n_steps > 0
    if tick_now:
        st.session_state["_tick_anchor"] = _now_ts  # switching the simulation off continues from here
else:
    tick_now, st.session_state["_tick_anchor"] = tick_due(st.session_state["_tick_anchor"], _now_ts)

# "Storm affects air quality": on a tick, the infiltration eases toward the dust risk's target (0 while the
# switch is off: a storm already let in decays smoothly). Off with nothing let in, nothing changes at all.
if tick_now:
    st.session_state["storm_extra"] = storm_step(
        st.session_state["storm_extra"], storm_target(dust_risk, st.session_state["storm_couples_on"]))
storm_extra = st.session_state["storm_extra"]
storm_add = storm_building_add(storm_extra)  # µg/m³ the storm adds to the building PM2.5
pm25_own = pm25                               # the slider's (or the simulation's) own PM2.5
if storm_add > 0:
    pm25 = float(pm25_own) + storm_add

# --------------------------------------------------------------------------
# Compute this tick's readings (PM2.5 with the storm contribution, upstream of alerts, SBS, KPIs, history)
# --------------------------------------------------------------------------

bpi = calc_bpi(co2)
health_rating = calc_bio_hazard_score(tvoc, pm25, flu_intensity, sickness_index)
sbs_risk_score = calc_sbs_risk_score(co2, tvoc, pm25, occupancy, dust_risk, flu_intensity, sickness_index)

readings = {
    "co2": co2,
    "tvoc": tvoc,
    "pm25": pm25,
    "occupancy": occupancy,
    "bpi": bpi,
    "dust_risk": dust_risk,
    "flu_intensity": flu_intensity,
    "sickness_index": sickness_index,
    "sbs_risk_score": sbs_risk_score,
}

if tick_now:
    # "PM2.5 rising" compares this tick's sample with the PM2.5 of 3 ticks ago, once the previous tick
    # was above it too (pm25_rise_reference); between ticks the same reference is kept, so a click never
    # flips the HEPA alert's dust-and-rising part.
    st.session_state.prev_pm25 = pm25_rise_reference(st.session_state.pm25_window)

raw_alert_states = evaluate_alerts(readings, st.session_state.prev_pm25)
# Release hysteresis (both modes): an active alert stays on until its release level is reached.
current_alert_states = apply_alert_hysteresis(raw_alert_states, st.session_state.active_alerts, readings)
# The HEPA alert's release depends on which condition switched it on (activation is the engine's).
(current_alert_states["hepa_filter"], st.session_state.hepa_source, st.session_state.hepa_dwell,
 st.session_state.hepa_quiet) = hepa_alert_step(
    "hepa_filter" in st.session_state.active_alerts, st.session_state.hepa_source, st.session_state.hepa_dwell,
    st.session_state.hepa_quiet, readings, st.session_state.prev_pm25, tick_now)

# Edge-triggered log: activations, clears and SBS band changes, so holding sliders steady never
# repeats an entry.
# Severities: an active alert's severity changing is logged too (escalated / de-escalated), and
# every view shows the severity the log carries (alert_severities: with a small release hysteresis).
_prev_sev = st.session_state.alert_severity
_records, st.session_state.active_alerts, st.session_state.sbs_alert_band = alert_log_records(
    current_alert_states, st.session_state.active_alerts, readings, st.session_state.sbs_alert_band, now,
    prev_severities=_prev_sev,
    trigger_text={"hepa_filter": hepa_trigger_text(st.session_state.hepa_source, readings)})
alert_sev = alert_severities(current_alert_states, readings, _prev_sev)
st.session_state.alert_severity = alert_sev
st.session_state.action_log.extend(_records)
st.session_state.action_log, st.session_state.log_seen = cap_action_log(st.session_state.action_log,
                                                                        st.session_state.log_seen)

if tick_now:
    st.session_state.tick += 1
    st.session_state.pm25_window = (st.session_state.pm25_window + [float(pm25)])[-THRESHOLDS["pm25_trend_window"]:]
    new_row = pd.DataFrame(
        [
            {
                "tick": st.session_state.tick,
                "timestamp": now,
                "co2": co2,
                "tvoc": tvoc,
                "pm25": pm25,
                "occupancy": occupancy,
                "bpi": bpi,
                "health_rating": health_rating,
                "sbs_risk_score": sbs_risk_score,
            }
        ]
    )
    st.session_state.history = pd.concat([st.session_state.history, new_row], ignore_index=True).tail(200)

# Time of the last tick: the header's "Last Sync" and the overview's "Updated" show this.
try:
    tick_time = pd.Timestamp(st.session_state.history["timestamp"].iloc[-1]).to_pydatetime()
except Exception:
    tick_time = now

# --------------------------------------------------------------------------
# Overall risk status (from the effective severities of the active alerts)
# --------------------------------------------------------------------------

risk_status = overall_status([k for k, on in current_alert_states.items() if on], readings, alert_sev)

# --------------------------------------------------------------------------
# Zone simulation — steps on each tick regardless of which view is visible
# --------------------------------------------------------------------------

selected_zone = next(zone for zone in ZONES if zone["name"] == st.session_state["selected_zone_name"])
drive_with_sidebar = st.session_state["drive_with_sidebar"]
drive_zone_id = st.session_state["drive_zone_id"]  # the one driven zone (None: drive off)

# The driven zone (captured when the drive was switched on, whichever zone is selected now) takes the
# live sidebar values directly on every run (so it follows the sliders at once); on a tick everything
# else drifts on its own, and a zone just released from the drive eases back into its bounds (step_zone).
# (While the live simulation is on, the zones were already stepped by it above.)
if not sim_on:
    _zone_rng = np.random.default_rng(st.session_state.tick)
    for zone in ZONES:
        zid = zone["id"]
        if zid == drive_zone_id:
            st.session_state.zone_readings[zid] = driven_zone_reading(zone["type"], co2, tvoc, pm25_own, occupancy)
        elif tick_now:
            st.session_state.zone_readings[zid] = step_zone(zone["type"], st.session_state.zone_readings[zid], _zone_rng)
else:
    # One source of truth: the building headcount is the roster, and every zone's is its count.
    _occ = ps.occupancy(sim)
    if readings["occupancy"] != ps.population(sim) or any(
        st.session_state.zone_readings[zid]["occupancy"] != _occ[zid] for zid in _SIM_ZONE_IDS
    ):
        _sim_note_failure("building or zone occupancy differs from the roster")

# The zone readings shown and scored: each zone's own walk plus the dust storm's share (storm_zone_readings;
# the very same dict while storm_extra is 0). The walk state in session_state.zone_readings never takes it.
zone_view = storm_zone_readings(st.session_state.zone_readings, storm_extra)
zone_metrics = compute_zone_metrics(zone_view, dust_risk, flu_intensity, sickness_index,
                                   sim_caps=sim.caps if sim_on else None)

# Cleaning gates, every zone every run (hysteresis): armed at the threshold (the simulation capacity
# while the simulation runs), disarmed only below clean_gate_release_level.
st.session_state["clean_gate_armed"] = {
    zone["id"] for zone in ZONES
    if cleaning_gate(zone["id"] in st.session_state["clean_gate_armed"],
                     st.session_state.zone_readings[zone["id"]]["occupancy"],
                     sim.caps[zone["id"]] if sim_on else ZONE_CLEANING_THRESHOLD[zone["type"]])
}

# Per-zone rolling history (UI-only) feeds the zone tiles' sparklines and deltas: one point per tick.
# Between ticks the tiles show the current reading as the newest point (display only), so a driven
# zone and the flu/sickness sliders still show at once.
_zone_now = {}
for zone in ZONES:
    zid = zone["id"]
    snapshot = dict(zone_view[zid])
    snapshot.update(bpi=zone_metrics[zid]["bpi"], sbs=zone_metrics[zid]["score"])
    _zone_now[zid] = snapshot
    if tick_now:
        st.session_state.zone_history[zid] = (st.session_state.zone_history[zid] + [snapshot])[-40:]
if tick_now:
    st.session_state.zone_history_t = (st.session_state.get("zone_history_t", []) + [now.strftime("%H:%M:%S")])[-40:]


def zone_display_history(zid: str) -> list:
    """The zone's tick history with its newest point replaced by the current reading."""
    hist = st.session_state.zone_history[zid]
    return (hist[:-1] if hist else []) + [_zone_now[zid]]


# --------------------------------------------------------------------------
# Render
# --------------------------------------------------------------------------
# Views are switched by a radio, so only the active view renders. Manager
# actions write to action_log via on_click callbacks, which Streamlit runs
# *before* the script — so the log is complete before any view reads it, the
# same guarantee the old "process Zones tab first" ordering provided.

# The view is kept in the URL (?view=zones; the default overview has none), so a reload or a shared link
# opens the same view. The nav radio is not bound to the URL (binding would serialise its formatted,
# icon-carrying label); the parameter is read once when a session starts and written when the view changes.
_vq = st.query_params.get("view")
if "nav" not in st.session_state and _vq in _LOG_VIEWS:
    st.session_state["nav"] = _vq
elif "nav" in st.session_state and st.session_state["nav"] not in _LOG_VIEWS:
    st.session_state["nav"] = NAV_OVERVIEW  # a corrupted value (None too) would leave the radio with nothing selected

view, theme_choice = render_header(risk_status, sum(current_alert_states.values()), st.session_state.tick, tick_time,
                                   logo_b64)
if view not in _LOG_VIEWS:
    view = NAV_OVERVIEW
_vq_want = view_query_value(view)
if st.query_params.get("view") != _vq_want:
    try:
        if _vq_want is None:
            del st.query_params["view"]
        else:
            st.query_params["view"] = _vq_want
    except Exception:
        pass
# Entries logged since this view was last rendered get the NEW badge (each view keeps its own
# boundary, so an alert that fired while the other view was showing is still NEW here).
log_new_from = st.session_state.log_seen[view]

# Safety net: the palette was resolved before the theme control rendered. They
# agree by construction, but if they ever diverge, redraw once with the control's value.
if theme_choice in THEME_PALETTES and theme_choice != THEME_MODE:
    st.rerun()
# An empty or unknown ?theme= on the first load leaves the control with no value for that one run
# (it reads the URL the session started with). _repair_theme_state dropped the bad value; one more
# run shows the control on its default, highlighted. At most once in a row, so it can never loop.
_theme_reran = st.session_state.get("_theme_reran") is True
st.session_state["_theme_reran"] = theme_choice not in THEME_PALETTES and not _theme_reran
if st.session_state["_theme_reran"]:
    st.rerun()

if view == NAV_DOCS:
    render_documentation()
elif view == NAV_ZONES:
    n_alarm = sum(1 for m in zone_metrics.values() if m["band"] in ("High", "Severe"))
    section_header(
        "Layer 1 · Sensing — 13 independently monitored zones",
        "Floor Plan & Zone Management",
        _chip(f"{n_alarm} zones in alarm", T["rose"] if n_alarm else T["emerald"])
        + _chip(f"Dust {dust_risk}{' · ' + dust_status if dust_live else ''}", T["amber"] if dust_risk != "Low" else None),
    )

    with st.container(key="zone_layout"):
        plan_col, panel_col = st.columns([2.6, 1], gap="medium")
    sel_cap = sim.caps[selected_zone["id"]] if sim_on else None
    with plan_col:
        render_floor_plan(zone_view, zone_metrics, selected_zone["id"],
                          sim_caps=sim.caps if sim_on else None)
        if sim_on and _people_layer is not None:
            # Outside bp_plan on purpose (everything inside the plan is a grid item): the layer's
            # script finds .st-key-bp_plan itself and appends its one root node there.
            _people_layer(data=ps.to_client(sim), key="people_layer", on_event_change=_on_people_event)
        if st.session_state["dust_storm_on"] and _dust_layer is not None:
            # Like the people layer: its script appends one canvas to .st-key-bp_plan. Off: not mounted at all.
            _dust_layer(data=dust_view_payload(dust_risk, zone_view, THEME_MODE), key="dust_layer")
    with panel_col:
        with st.container(key="card_zone_ctl"):
            st.html('<div class="ace-card-kicker">Zone control</div><div class="ace-card-big">Focus a zone</div>')
            st.selectbox("Select Zone", _ZONE_NAMES, key="selected_zone_name")
            _driven_name = _ZONE_NAME_BY_ID.get(drive_zone_id)
            st.toggle(
                "Drive with sidebar Layer 1 sliders",
                key="drive_with_sidebar",
                disabled=sim_on,
                help=(
                    "Unavailable during the live simulation: every room's readings follow the people in it. "
                    "Switch the simulation off in the sidebar to drive a zone with the sliders again."
                    if sim_on else
                    f"Driving {_driven_name}: its CO2/TVOC/PM2.5/Occupancy readings are taken directly from the "
                    "sidebar sliders (occupancy capped at the room's capacity). Selecting another zone does not "
                    "move the drive; switch this off to release the room, which then drifts back on its own."
                    if _driven_name else
                    "When on, the zone selected now takes its readings directly from the CO2/TVOC/PM2.5/Occupancy "
                    "sliders in the sidebar instead of auto-simulating, so you can script a scenario for one room. "
                    "The drive stays on that room while you look at others."
                ),
            )
            if _driven_name and not sim_on:
                st.caption(f":material/link: Driving **{_driven_name}** with the sidebar sliders")
            if sim_on:
                render_population_control(sim)
            st.toggle("Dust storm view", key="dust_storm_on",
                      help="Shows the dust conditions blowing across the floor plan. Display only: no reading changes.")
            st.toggle("Storm affects air quality", key="storm_couples_on", help=STORM_TOGGLE_HELP)
            _storm_txt = storm_caption_value(storm_add)
            if _storm_txt:
                st.caption(f":material/storm: **{_storm_txt} µg/m³** building PM2.5 from dust storm")
            st.html(build_zone_summary_html(zone_metrics))

    sel_metrics = zone_metrics[selected_zone["id"]]
    if sim_on:
        _mode_chip = _chip("Live simulation", T["cyan"])
    else:
        _sel_driven = drive_zone_id == selected_zone["id"]
        _mode_chip = _chip("Sidebar-driven" if _sel_driven else "Auto-simulated", T["cyan"] if _sel_driven else None)
    section_header(
        f"Zone telemetry · {_zone_code(selected_zone)}",
        selected_zone["name"],
        _chip(selected_zone["type"].replace("_", " "))
        + _chip(f"SBS {sel_metrics['band']} · {_floor_text(sel_metrics['score'])}", ZONE_STATUS_COLOR[sel_metrics["band"]])
        + _mode_chip
        + _storm_chip(zone_view[selected_zone["id"]]["pm25"] - st.session_state.zone_readings[selected_zone["id"]]["pm25"])
        + _chip("Click a tile to chart it", T["cyan"]),
    )
    _sel_hist = zone_display_history(selected_zone["id"])
    render_zone_kpis(selected_zone, _sel_hist, sel_metrics, sim_cap=sel_cap)
    render_zone_metric_panel(selected_zone, _sel_hist, st.session_state.get("zone_history_t", []), sim_cap=sel_cap)

    section_header("Layer 2 · Integration / Middleware", "Manager Actions", _chip("Facilio CMMS"))
    render_manager_actions(selected_zone, zone_view[selected_zone["id"]], sim_cap=sel_cap)

    zone_entries = [(i, e) for i, e in enumerate(st.session_state.action_log) if e.get("zone") == selected_zone["name"]]
    section_header("Audit trail", f"Recent Actions — {selected_zone['name']}")
    render_terminal_log(
        zone_entries,
        title=f"ace-ops@facilio : ~/zones/{selected_zone['id']} — tail -f tickets.log",
        new_from=log_new_from,
        empty_hint="no manager actions logged for this zone yet",
        max_entries=10,
        height=280,
        prompt="ace@facilio",
    )
else:
    render_alert_banners(current_alert_states, readings, alert_sev)

    section_header("Layer 1 · Intelligence", "Building Vitals",
                   _storm_chip(storm_add, "PM2.5 ") + _chip("Click a tile to chart it", T["cyan"])
                   + _chip(f"Updated {tick_time:%H:%M:%S}"))
    render_kpi_metrics(
        st.session_state.history, readings, health_rating, risk_status, current_alert_states,
        zones_in_alarm=sum(1 for m in zone_metrics.values() if m["band"] in ("High", "Severe")),
        events_logged=len(st.session_state.action_log), sev_of=alert_sev,
    )
    _ov_times, _ov_series = overview_metric_series(st.session_state.history)
    _ov_focus = st.session_state.get("metric_focus_overview")
    if _ov_focus in _ov_series:
        render_metric_panel("overview", _ov_focus, _ov_times, _ov_series[_ov_focus], heading="Building")

    section_header(
        "Layer 2 · Network / Model",
        "Live Telemetry Trends",
        _storm_chip(storm_add, "PM2.5 ") + _chip(f"Last {min(TREND_WINDOW, len(st.session_state.history))} ticks"),
    )
    render_trend_charts(st.session_state.history)

    section_header(
        "Layer 3 · Integration / Middleware",
        "Facility Management Automation Log",
        _chip("BACnet/IP", T["proto_bacnet"]) + _chip("Facilio", T["proto_facilio"]),
    )
    log_col, rules_col = st.columns([2.3, 1], gap="medium")
    with log_col:
        render_terminal_log(
            list(enumerate(st.session_state.action_log)),
            title="ace-ops@niagara4 : ~/automation — tail -f bacnet_dispatch.log",
            new_from=log_new_from,
            empty_hint="awaiting events — adjust the sidebar telemetry to trigger a scenario",
            height=420,
        )
    with rules_col:
        render_rules_panel(current_alert_states, st.session_state.action_log,
                           {**ALERT_HOLD_NOTE, "hepa_filter": hepa_hold_note(st.session_state.hepa_source)},
                           readings, alert_sev)

render_footer()
st.session_state.log_seen = {**st.session_state.log_seen, view: len(st.session_state.action_log)}

# Clock: a fragment timer that turns into one full-app rerun when the next tick is due, so the page
# stays live while idle (simulation off: every BASE_TICK_SECONDS, tick_due; on: every STEP_SECONDS,
# ps.advance). The body does nothing on the invocation inside a normal run; it reruns the app only
# on its own timer-driven runs, and only when a tick is due. (Streamlit 1.58's frontend can leak an
# auto-rerun interval when a new run starts right after the one that declared it; the due check
# stops such a stray timer from multiplying full reruns.)
if _hover_keeper is not None:
    _hover_keeper(key="hover_keeper")

# UI echo: a hidden text input the server sets to this run's number as the last element of every full
# run, so each request the browser sends carries the number of the last run it has fully drawn. With
# _ui_shown (what the zone selector showed in each run), resolve_stale_widget_value() above can tell a
# stale selector value from a real pick.
_ui_n = st.session_state["_ui_run"] + 1
st.session_state["_ui_run"] = _ui_n
st.session_state["_ui_shown"] = {**{n: z for n, z in st.session_state["_ui_shown"].items() if n > _ui_n - UI_ECHO_KEEP},
                                 _ui_n: st.session_state["selected_zone_name"]}
st.session_state["_ui_echo"] = str(_ui_n)
st.text_input("UI echo", key="_ui_echo", label_visibility="collapsed")

# The browser restarts the timer each time a run declares it, so a fixed period would fire late by
# the time the run took, every tick. Instead the period is the time left until the next tick is due
# on the anchored schedule, so the clock keeps its period on average.
if sim_on:
    _anchor, _clock_full = getattr(sim, "last_step_time", None), ps.STEP_SECONDS
else:
    _anchor, _clock_full = st.session_state.get("_tick_anchor"), BASE_TICK_SECONDS
_clock_period = _clock_full
if type(_anchor) in (int, float) and math.isfinite(_anchor):
    _clock_period = min(_clock_full, max(0.3, _anchor + _clock_full - time.time()))


@st.fragment(run_every=_clock_period)
def _sim_clock() -> None:
    ctx = get_script_run_ctx()
    if ctx is None or not ctx.fragment_ids_this_run:
        return  # the invocation inside a normal run
    if st.session_state.get("sim_on"):
        roster = st.session_state.get(SIM_KEY)
        last = getattr(roster, "last_step_time", None)
        due = not isinstance(last, (int, float)) or time.time() - last + ps.STEP_TOLERANCE >= ps.STEP_SECONDS
    else:
        due, _ = tick_due(st.session_state.get("_tick_anchor"), time.time())
    if due:
        st.rerun()  # timer-driven and a tick is due: one full-app rerun


_sim_clock()
