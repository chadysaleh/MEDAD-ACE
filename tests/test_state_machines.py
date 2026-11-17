"""State machines in app.py: alert hysteresis and log records, severity / status, the thresholds
table against the engine, the action-log cap with per-view NEW boundaries, and the tick clock.

app.py is never imported (it is a Streamlit script); the pure pieces are lifted out of it with
``ast`` like tests/test_fixes.py does.
"""

import ast
import html
import math
import unittest
from datetime import datetime
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
_NAMES = {
    "calc_bpi", "THRESHOLDS", "co2_for_bpi", "CO2_FLUSH_EFFECTIVE", "CO2_CRITICAL_EFFECTIVE",
    "CO2_TILE_LEVELS", "TVOC_TILE_LEVELS", "PM25_TILE_LEVELS", "SBS_BAND_RANGES", "sbs_risk_band", "level_of",
    "SBS_WEIGHTS", "_DUST_RISK_SCORE", "_sbs_factor_contributions", "calc_sbs_risk_score", "SBS_FACTOR_LABELS",
    "sbs_top_contributors", "evaluate_alerts", "ALERT_META", "ALERT_RULE_TEXT", "ALERT_HOLD_NOTE",
    "_alert_still_held", "apply_alert_hysteresis", "SEVERITY_ORDER", "effective_severity", "overall_status",
    "ALERT_CLEAR_META", "SBS_BAND_ORDER", "alert_log_records", "_change_record", "_severity_still_held",
    "alert_severities", "_sev_of", "UI_ECHO_KEEP", "parse_ui_echo", "resolve_stale_widget_value", "ACTION_LOG_CAP", "cap_action_log",
    "sanitize_log_seen", "BASE_TICK_SECONDS", "BASE_TICK_TOLERANCE", "tick_due",
    "_alert_banner_specs", "_floor_text", "_esc", "SEVERITY_TAG", "_terminal_line_html",
    "HEPA_SOURCES", "hepa_sources", "_hepa_source_of", "hepa_alert_step", "_num", "hepa_trigger_text",
}


def _load() -> dict:
    tree = ast.parse((ROOT / "app.py").read_text(encoding="utf-8"))
    keep = [n for n in tree.body
            if (isinstance(n, ast.FunctionDef) and n.name in _NAMES)
            or (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id in _NAMES for t in n.targets))]
    ns = {"np": np, "math": math, "html": html, "datetime": datetime}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "app_extract", "exec"), ns)
    missing = _NAMES - set(ns)
    assert not missing, missing
    return ns


APP = _load()
TH = APP["THRESHOLDS"]
NOW = datetime(2026, 1, 1, 12, 0, 0)


def quiet(**over):
    """Readings with every alert off; keyword overrides. bpi follows co2 unless given."""
    r = {"co2": 600.0, "tvoc": 100.0, "pm25": 10.0, "occupancy": 10.0, "dust_risk": "Low",
         "flu_intensity": 3, "sickness_index": 3, "sbs_risk_score": 10.0}
    r.update(over)
    r.setdefault("bpi", APP["calc_bpi"](r["co2"]))
    return r


def raw(r, prev_pm25=None):
    return APP["evaluate_alerts"](r, r["pm25"] if prev_pm25 is None else prev_pm25)


class Machine:
    """The app's per-evaluation loop: evaluate, hysteresis (with the HEPA alert's source-aware step, as
    the app does), log records. Every step is a tick."""

    def __init__(self):
        self.active, self.band, self.log, self.sev = set(), None, [], {}
        self.hepa = (None, 0, 0)

    def step(self, r, prev_pm25=None):
        ref = r["pm25"] if prev_pm25 is None else prev_pm25
        states = APP["apply_alert_hysteresis"](raw(r, prev_pm25), self.active, r)
        states["hepa_filter"], *hepa = APP["hepa_alert_step"]("hepa_filter" in self.active, *self.hepa, r, ref, True)
        self.hepa = tuple(hepa)
        recs, self.active, self.band = APP["alert_log_records"](
            states, self.active, r, self.band, NOW, prev_severities=self.sev,
            trigger_text={"hepa_filter": APP["hepa_trigger_text"](self.hepa[0], r)})
        self.sev = APP["alert_severities"](states, r, self.sev)
        self.log.extend(recs)
        return states, recs

    def status(self, r):
        return APP["overall_status"](sorted(self.active), r, self.sev)

    def last_severity(self, label_prefix):
        """The alert severity the log says now: the newest record whose label starts with `label_prefix`
        gives its severity, except that a de-escalation (logged as info) names the new one."""
        e = next((e for e in reversed(self.log) if e["label"].startswith(label_prefix)), None)
        if e is None:
            return None
        if " De-escalated — " in e["label"]:
            return e["label"].rsplit(" — ", 1)[1].lower()
        return e["severity"]


# --------------------------------------------------------------------------- F: thresholds table

class TestThresholdTableMatchesEngine(unittest.TestCase):
    """Evaluate the (never edited) engine just below / just above every activation value in THRESHOLDS."""

    EPS = 1e-6

    def assertEdge(self, key, below, above, prev_pm25=None):
        self.assertFalse(raw(below, prev_pm25)[key], f"{key} should be off just below the table value")
        self.assertTrue(raw(above, prev_pm25)[key], f"{key} should be on just above the table value")

    def test_hvac_co2_literal(self):
        c = TH["co2_flush"]  # with BPI held high, only the CO2 > 900 part decides
        self.assertEdge("hvac_flush", quiet(co2=c, bpi=100.0), quiet(co2=c + self.EPS * 1000, bpi=100.0))

    def test_hvac_bpi(self):
        b = TH["bpi_flush"]
        self.assertEdge("hvac_flush", quiet(co2=500.0, bpi=b), quiet(co2=500.0, bpi=b - self.EPS))

    def test_hvac_effective_co2_is_where_it_really_fires(self):
        c = APP["CO2_FLUSH_EFFECTIVE"]
        self.assertAlmostEqual(c, 600 + 15 * 400 / 21, 6)        # about 885.7 ppm, below the literal 900
        self.assertLess(c, TH["co2_flush"])
        self.assertEdge("hvac_flush", quiet(co2=c - 1e-3), quiet(co2=c + 1e-3))
        self.assertAlmostEqual(APP["CO2_CRITICAL_EFFECTIVE"], 600 + 30 * 400 / 21, 6)   # about 1171.4 ppm
        self.assertGreaterEqual(APP["calc_bpi"](APP["CO2_CRITICAL_EFFECTIVE"] - 1e-3), TH["bpi_critical"])
        self.assertLess(APP["calc_bpi"](APP["CO2_CRITICAL_EFFECTIVE"] + 1e-3), TH["bpi_critical"])

    def test_cleaning(self):
        o, t = TH["occupancy_clean"], TH["tvoc_clean"]
        self.assertEdge("cleaning_ticket", quiet(occupancy=o), quiet(occupancy=o + self.EPS))
        self.assertEdge("cleaning_ticket", quiet(tvoc=t), quiet(tvoc=t + self.EPS))

    def test_hepa_sustained(self):
        p = TH["pm25_hepa"]  # prev PM2.5 above, so "rising" is false
        self.assertEdge("hepa_filter", quiet(pm25=p), quiet(pm25=p + self.EPS), prev_pm25=100.0)

    def test_pandemic(self):
        self.assertEdge("pandemic_protocol", quiet(flu_intensity=TH["flu_pandemic"]),
                        quiet(flu_intensity=TH["flu_pandemic"] + self.EPS))
        self.assertEdge("pandemic_protocol", quiet(sickness_index=TH["sickness_pandemic"]),
                        quiet(sickness_index=TH["sickness_pandemic"] + self.EPS))

    def test_sbs_alert_and_bands(self):
        s = TH["sbs_alert"]
        self.assertEdge("sbs_risk", quiet(sbs_risk_score=s - self.EPS), quiet(sbs_risk_score=s))
        self.assertEqual(TH["sbs_alert"], TH["sbs_high"], "the SBS alert fires exactly at the High band")
        band = APP["sbs_risk_band"]
        for name, lower, _ in APP["SBS_BAND_RANGES"]:
            self.assertEqual(band(lower), name)
            if lower > 0:
                self.assertNotEqual(band(lower - self.EPS), name)
        self.assertEqual([b for b, _, _ in APP["SBS_BAND_RANGES"]], ["Low", "Moderate", "High", "Severe"])
        self.assertEqual(band(0), "Low")
        self.assertEqual(band(100), "Severe")

    def test_release_levels_sit_below_activation(self):
        self.assertLess(TH["co2_flush_clear"], APP["CO2_FLUSH_EFFECTIVE"])
        self.assertLess(TH["occupancy_clean_clear"], TH["occupancy_clean"])
        self.assertLess(TH["tvoc_clean_clear"], TH["tvoc_clean"])
        self.assertLess(TH["pm25_hepa_clear"], TH["pm25_hepa"])
        self.assertLess(TH["flu_pandemic_clear"], TH["flu_pandemic"])
        self.assertLess(TH["sickness_pandemic_clear"], TH["sickness_pandemic"])
        self.assertLess(TH["sbs_alert_clear"], TH["sbs_alert"])

    def test_rule_text_comes_from_the_table(self):
        text = APP["ALERT_RULE_TEXT"]
        self.assertEqual(text["hvac_flush"], "CO₂ > 900 ppm  ∨  BPI < 85%")
        self.assertEqual(text["cleaning_ticket"], "Occupancy > 50  ∨  TVOC > 300 µg/m³")
        self.assertEqual(text["hepa_filter"], "(Dust = Severe ∧ PM2.5 rising)  ∨  PM2.5 > 35")
        self.assertEqual(text["pandemic_protocol"], "Flu > 7  ∨  Sickness > 7")
        self.assertEqual(text["sbs_risk"], "SBS Risk Score ≥ 65")
        self.assertEqual(set(APP["ALERT_HOLD_NOTE"]), set(APP["ALERT_META"]))

    def test_tile_levels_match_the_engine(self):
        """TVOC / PM2.5 tiles turn amber exactly when the alert fires (strictly above)."""
        lv = APP["level_of"]
        self.assertEqual(lv(TH["tvoc_clean"], *APP["TVOC_TILE_LEVELS"]), "ok")
        self.assertEqual(lv(TH["tvoc_clean"] + 1, *APP["TVOC_TILE_LEVELS"]), "warn")
        self.assertEqual(lv(TH["pm25_hepa"], *APP["PM25_TILE_LEVELS"]), "ok")
        self.assertEqual(lv(TH["pm25_hepa"] + 1, *APP["PM25_TILE_LEVELS"]), "warn")


# --------------------------------------------------------------------------- D: hysteresis + log records

class TestHysteresis(unittest.TestCase):
    def run_seq(self, seq, prev_pm25=None):
        m = Machine()
        states = [m.step(r, prev_pm25)[0] for r in seq]
        return m, states

    def labels(self, m):
        return [e["label"] for e in m.log]

    def test_hvac_880_890_wiggle_logs_one_activation_and_one_clear(self):
        seq = [quiet(co2=880.0)] + [quiet(co2=c) for c in [890.0, 880.0] * 20] + [quiet(co2=869.0), quiet(co2=869.0)]
        m, states = self.run_seq(seq)
        on = [s["hvac_flush"] for s in states]
        self.assertFalse(on[0])
        self.assertTrue(all(on[1:-2]), "held on through every dip to 880")
        self.assertFalse(on[-1])
        label = APP["ALERT_META"]["hvac_flush"]["label"]
        self.assertEqual(self.labels(m), [label, f"{label} — Cleared"])
        self.assertEqual(m.log[1]["severity"], "info")
        self.assertIn("FreshAirDamper=AUTO", m.log[1]["command"])
        self.assertIn("Cleared: CO2 869ppm", m.log[1]["command"])

    def test_hvac_holds_at_870_and_clears_below(self):
        m, states = self.run_seq([quiet(co2=950.0), quiet(co2=870.0), quiet(co2=869.9)])
        self.assertEqual([s["hvac_flush"] for s in states], [True, True, False])

    def test_cleaning(self):
        seq = [quiet(occupancy=51.0), quiet(occupancy=46.0), quiet(occupancy=45.0, tvoc=280.0),
               quiet(occupancy=45.0, tvoc=270.0)]
        m, states = self.run_seq(seq)
        self.assertEqual([s["cleaning_ticket"] for s in states], [True, True, True, False])
        m, states = self.run_seq([quiet(tvoc=301.0), quiet(tvoc=271.0), quiet(tvoc=270.0)])
        self.assertEqual([s["cleaning_ticket"] for s in states], [True, True, False])
        self.assertEqual(len(m.log), 2)

    def test_hepa_sustained_part_is_held(self):
        seq = [quiet(pm25=36.0), quiet(pm25=33.0), quiet(pm25=32.0), quiet(pm25=31.9)]
        m, states = self.run_seq(seq, prev_pm25=200.0)          # never "rising"
        self.assertEqual([s["hepa_filter"] for s in states], [True, True, True, False])

    def test_hepa_dust_rising_part_holds_its_dwell_then_releases(self):
        # Changed deliberately (exact HEPA release): a dust-started alert used to drop on the first tick
        # PM2.5 stopped rising (or, at PM2.5 >= 32, hold until PM2.5 < 32). It now holds
        # hepa_dust_dwell_ticks ticks and releases when PM2.5 has not risen for hepa_dust_quiet_ticks ticks.
        m = Machine()
        s1, _ = m.step(quiet(pm25=20.0, dust_risk="Severe"), prev_pm25=18.0)   # rising
        flat = [m.step(quiet(pm25=20.0, dust_risk="Severe"), prev_pm25=20.0)[0] for _ in range(3)]
        self.assertTrue(s1["hepa_filter"])
        self.assertEqual([s["hepa_filter"] for s in flat], [True, True, False])
        self.assertEqual(TH["hepa_dust_dwell_ticks"], 3)
        self.assertEqual(TH["hepa_dust_quiet_ticks"], 3)

    def test_pandemic(self):
        seq = [quiet(flu_intensity=8), quiet(flu_intensity=7), quiet(flu_intensity=6, sickness_index=7),
               quiet(flu_intensity=6, sickness_index=6)]
        m, states = self.run_seq(seq)
        self.assertEqual([s["pandemic_protocol"] for s in states], [True, True, True, False])

    def test_sbs(self):
        m, states = self.run_seq([quiet(sbs_risk_score=66.0), quiet(sbs_risk_score=60.0),
                                  quiet(sbs_risk_score=59.9)])
        self.assertEqual([s["sbs_risk"] for s in states], [True, True, False])

    def test_never_activates_by_itself(self):
        rng = np.random.default_rng(7)
        for _ in range(500):
            r = quiet(co2=float(rng.uniform(400, 2000)), tvoc=float(rng.uniform(0, 1000)),
                      pm25=float(rng.uniform(0, 150)), occupancy=float(rng.uniform(0, 150)),
                      flu_intensity=int(rng.integers(1, 11)), sickness_index=int(rng.integers(1, 11)),
                      sbs_risk_score=float(rng.uniform(0, 100)))
            r_states = raw(r, float(rng.uniform(0, 150)))
            self.assertEqual(APP["apply_alert_hysteresis"](r_states, set(), r), r_states)
            held = APP["apply_alert_hysteresis"](r_states, set(APP["ALERT_META"]), r)
            for k, v in r_states.items():
                if v:
                    self.assertTrue(held[k])

    def test_every_alert_logs_a_clear_record(self):
        on = quiet(co2=1000.0, occupancy=60.0, pm25=50.0, flu_intensity=9, sbs_risk_score=70.0)
        m = Machine()
        m.step(on, prev_pm25=100.0)
        self.assertEqual(m.active, set(APP["ALERT_META"]))
        _, recs = m.step(quiet(), prev_pm25=100.0)
        self.assertEqual({e["label"] for e in recs}, {meta["label"] for meta in APP["ALERT_CLEAR_META"].values()})
        for e in recs:
            self.assertEqual(e["severity"], "info")
            self.assertTrue(e["label"].endswith(" — Cleared"))
            self.assertIn(" >> ", e["command"])
        self.assertEqual(m.active, set())
        self.assertIsNone(m.band)


class TestSbsEscalation(unittest.TestCase):
    def test_band_changes_while_active_are_logged(self):
        m = Machine()
        _, r1 = m.step(quiet(sbs_risk_score=70.0))
        self.assertEqual([e["label"] for e in r1], [APP["ALERT_META"]["sbs_risk"]["label"]])
        self.assertIn("(High)", r1[0]["command"])
        _, r2 = m.step(quiet(sbs_risk_score=90.0))
        self.assertEqual(len(r2), 1)
        self.assertEqual(r2[0]["label"], "Sick Building Syndrome Risk Escalated — Severe")
        self.assertEqual(r2[0]["severity"], "critical")
        self.assertIn("High → Severe", r2[0]["command"])
        _, r3 = m.step(quiet(sbs_risk_score=91.0))
        self.assertEqual(r3, [], "same band: nothing")
        _, r4 = m.step(quiet(sbs_risk_score=70.0))
        self.assertEqual(r4[0]["label"], "Sick Building Syndrome Risk De-escalated — High")
        self.assertEqual(r4[0]["severity"], "info")
        _, r5 = m.step(quiet(sbs_risk_score=62.0))       # held by hysteresis, now Moderate
        self.assertEqual(r5[0]["label"], "Sick Building Syndrome Risk De-escalated — Moderate")
        _, r6 = m.step(quiet(sbs_risk_score=50.0))
        self.assertEqual([e["label"] for e in r6], [APP["ALERT_CLEAR_META"]["sbs_risk"]["label"]])

    def test_activation_straight_into_severe_names_severe(self):
        m = Machine()
        _, recs = m.step(quiet(sbs_risk_score=95.0))
        self.assertEqual(len(recs), 1)
        self.assertIn("(Severe)", recs[0]["command"])
        self.assertEqual(m.band, "Severe")

    def test_corrupted_remembered_band_is_ignored(self):
        recs, active, band = APP["alert_log_records"](raw(quiet(sbs_risk_score=90.0)), {"sbs_risk"},
                                                      quiet(sbs_risk_score=90.0), "bogus", NOW)
        self.assertEqual(recs, [])
        self.assertEqual(band, "Severe")

    def test_log_renderer_shows_every_record_kind(self):
        m = Machine()
        for s in (70.0, 90.0, 70.0, 50.0):
            m.step(quiet(sbs_risk_score=s))
        for e in m.log:
            out = APP["_terminal_line_html"](e, True)
            self.assertIn(APP["SEVERITY_TAG"][e["severity"]], out)
            self.assertIn(html.escape(e["label"]), out)
            self.assertIn(f"sev-{e['severity']}", out)



HVAC = "HVAC Flush / Fresh Air Intake Boost"


class TestSeverityChangeRecords(unittest.TestCase):
    """While an alert stays on, a change of its severity is logged (escalated / de-escalated), with a
    small release hysteresis (THRESHOLDS['bpi_critical_clear']) so a wiggle across BPI 70 logs once."""

    def changes(self, m):
        return [e for e in m.log if " Escalated — " in e["label"] or " De-escalated — " in e["label"]]

    def test_release_level_sits_just_below_the_crossing(self):
        clear = APP["co2_for_bpi"](TH["bpi_critical_clear"])
        self.assertGreater(TH["bpi_critical_clear"], TH["bpi_critical"])
        self.assertTrue(10 <= APP["CO2_CRITICAL_EFFECTIVE"] - clear <= 25, clear)   # about 19 ppm

    def test_sweep_1000_1300_1000_logs_one_escalation_and_one_deescalation(self):
        m = Machine()
        seq = list(range(1000, 1301)) + list(range(1300, 999, -1))
        logged_at = []
        for c in seq:
            _, recs = m.step(quiet(co2=float(c)))
            logged_at += [(c, e) for e in recs]
        self.assertEqual(len(logged_at), 3, [(c, e["label"]) for c, e in logged_at])
        (c0, act), (c1, up), (c2, down) = logged_at
        self.assertEqual((c0, act["label"], act["severity"]), (1000, HVAC, "elevated"))
        self.assertEqual(c1, math.floor(APP["CO2_CRITICAL_EFFECTIVE"]) + 1)          # 1172: first BPI < 70
        self.assertEqual(up["label"], f"{HVAC} Escalated — Critical")
        self.assertEqual(up["severity"], "critical")
        self.assertIn("Severity ELEVATED → CRITICAL", up["command"])
        self.assertIn("CO2 1172ppm", up["command"])
        self.assertEqual(c2, math.floor(APP["co2_for_bpi"](TH["bpi_critical_clear"])))  # 1152: BPI >= 71
        self.assertEqual(down["label"], f"{HVAC} De-escalated — Elevated")
        self.assertEqual(down["severity"], "info")
        self.assertIn("Severity CRITICAL → ELEVATED", down["command"])
        self.assertEqual(m.sev, {"hvac_flush": "elevated"})

    def test_wiggles_around_the_crossing_log_nothing_more(self):
        m = Machine()
        m.step(quiet(co2=1000.0))
        for c in [1165.0, 1178.0] * 20 + [1155.0, 1190.0] * 20:
            m.step(quiet(co2=c))
            self.assertEqual(m.status(quiet(co2=c)) == "Critical", m.sev["hvac_flush"] == "critical")
        self.assertEqual([e["label"] for e in self.changes(m)], [f"{HVAC} Escalated — Critical"])
        m.step(quiet(co2=1150.0))
        self.assertEqual([e["label"] for e in self.changes(m)][-1], f"{HVAC} De-escalated — Elevated")
        self.assertEqual(len(self.changes(m)), 2)

    def test_held_severity_is_what_status_banner_and_log_show(self):
        m = Machine()
        m.step(quiet(co2=1000.0))
        m.step(quiet(co2=1200.0))
        r = quiet(co2=1160.0)                    # BPI about 70.6: not critical by itself, but held
        states, recs = m.step(r)
        self.assertEqual(recs, [])
        self.assertEqual(APP["effective_severity"]("hvac_flush", r), "elevated")
        self.assertEqual(m.sev["hvac_flush"], "critical")
        self.assertEqual(m.status(r), "Critical")
        self.assertEqual(APP["_alert_banner_specs"](states, r, m.sev)[0]["sev"], "critical")
        self.assertEqual(m.last_severity(HVAC), "critical")

    def test_clear_forgets_the_severity(self):
        m = Machine()
        m.step(quiet(co2=1300.0))                 # straight in at critical: one activation record
        self.assertEqual([(e["label"], e["severity"]) for e in m.log], [(HVAC, "critical")])
        _, recs = m.step(quiet(co2=600.0))
        self.assertEqual([e["label"] for e in recs], [f"{HVAC} — Cleared"])
        self.assertEqual(m.sev, {})
        _, recs = m.step(quiet(co2=1000.0))
        self.assertEqual([(e["label"], e["severity"]) for e in recs], [(HVAC, "elevated")])

    def test_untracked_or_corrupted_previous_severity_logs_nothing(self):
        r = quiet(co2=1300.0)
        states = raw(r)
        for prev in (None, {}, {"hvac_flush": "bogus"}, {"hvac_flush": 3}):
            recs, _, _ = APP["alert_log_records"](states, {"hvac_flush"}, r, None, NOW, prev_severities=prev)
            self.assertEqual(recs, [], prev)
        recs, _, _ = APP["alert_log_records"](states, {"hvac_flush"}, r, None, NOW,
                                              prev_severities={"hvac_flush": "elevated"})
        self.assertEqual([e["label"] for e in recs], [f"{HVAC} Escalated — Critical"])

    def test_severities_never_lower_than_effective_and_only_for_active_alerts(self):
        rng = np.random.default_rng(5)
        for _ in range(500):
            r = quiet(co2=float(rng.uniform(400, 2000)), occupancy=float(rng.uniform(0, 150)),
                      sbs_risk_score=float(rng.uniform(0, 100)))
            states = raw(r)
            prev = {k: str(rng.choice(APP["SEVERITY_ORDER"])) for k in APP["ALERT_META"] if rng.random() < 0.5}
            sev = APP["alert_severities"](states, r, prev)
            self.assertEqual(set(sev), {k for k, on in states.items() if on})
            for k, v in sev.items():
                order = APP["SEVERITY_ORDER"]
                self.assertGreaterEqual(order.index(v), order.index(APP["effective_severity"](k, r)))

# --------------------------------------------------------------------------- E: severity / status

class TestSeverityAndStatus(unittest.TestCase):
    def status(self, keys, r):
        return APP["overall_status"](keys, r)

    def test_truth_table(self):
        sev, st = APP["effective_severity"], self.status
        r = quiet()
        self.assertEqual(st([], r), "Normal")
        self.assertEqual(st(["cleaning_ticket"], r), "Normal", "info-only stays Normal")
        self.assertEqual(st(["hepa_filter"], r), "Elevated")
        self.assertEqual(st(["cleaning_ticket", "hepa_filter"], r), "Elevated")
        self.assertEqual(st(["pandemic_protocol"], r), "Critical")
        self.assertEqual(st(["sbs_risk"], r), "Critical")
        self.assertEqual(sev("sbs_risk", quiet(sbs_risk_score=66.0)), "critical")
        self.assertEqual(sev("hvac_flush", quiet(co2=1000.0)), "elevated")       # BPI about 79
        self.assertEqual(sev("hvac_flush", quiet(co2=1180.0)), "critical")       # BPI about 69.5
        self.assertEqual(st(["hvac_flush"], quiet(co2=1000.0)), "Elevated")
        self.assertEqual(st(["hvac_flush"], quiet(co2=1180.0)), "Critical")
        for key, meta in APP["ALERT_META"].items():
            if key != "hvac_flush":
                self.assertEqual(sev(key, quiet(co2=1500.0)), meta["severity"])

    def test_co2_tile_status_and_banner_agree_over_the_whole_slider(self):
        """CO2 alone from 400 to 2000 ppm: the CO2 tile colour, the status and the HVAC banner agree."""
        level = {"ok": "Normal", "warn": "Elevated", "crit": "Critical"}
        for co2 in range(400, 2001):
            r = quiet(co2=float(co2))
            states = raw(r)
            active = [k for k, on in states.items() if on]
            status = self.status(active, r)
            self.assertEqual(level[APP["level_of"](co2, *APP["CO2_TILE_LEVELS"])], status, co2)
            banners = APP["_alert_banner_specs"](states, r)
            if status == "Normal":
                self.assertEqual(banners, [])
            else:
                self.assertEqual(banners[0]["sev"], status.lower() if status == "Critical" else "elevated")
        self.assertEqual(self.status(["hvac_flush"], quiet(co2=1180.0)), "Critical")
        self.assertEqual(APP["level_of"](1180.0, *APP["CO2_TILE_LEVELS"]), "crit")

    def test_co2_sweep_status_banner_and_log_agree_both_ways(self):
        """CO2 alone 400 -> 2000 -> 400 ppm, evaluated in order like the app: the status, the HVAC banner
        and the newest HVAC log record always carry the same severity; the CO2 tile agrees too except
        inside the two release bands on the way down (flush release, critical release)."""
        m = Machine()
        flush_band = (TH["co2_flush_clear"], APP["CO2_FLUSH_EFFECTIVE"])
        crit_band = (APP["co2_for_bpi"](TH["bpi_critical_clear"]), APP["CO2_CRITICAL_EFFECTIVE"])
        level = {"ok": "Normal", "warn": "Elevated", "crit": "Critical"}
        for direction, sweep in (("up", range(400, 2001)), ("down", range(2000, 399, -1))):
            for co2 in sweep:
                r = quiet(co2=float(co2))
                states, _ = m.step(r)
                status = m.status(r)
                banners = APP["_alert_banner_specs"](states, r, m.sev)
                log_sev = m.last_severity(HVAC)
                if states["hvac_flush"]:
                    self.assertEqual(banners[0]["sev"], status.lower(), (direction, co2))
                    self.assertEqual(log_sev, status.lower(), (direction, co2))
                    self.assertEqual(m.sev["hvac_flush"], status.lower())
                else:
                    self.assertEqual((status, banners), ("Normal", []), (direction, co2))
                    self.assertIn(log_sev, (None, "info"), (direction, co2))
                in_band = direction == "down" and any(lo <= co2 <= hi for lo, hi in (flush_band, crit_band))
                if not in_band:
                    self.assertEqual(level[APP["level_of"](co2, *APP["CO2_TILE_LEVELS"])], status, (direction, co2))
        labels = [e["label"] for e in m.log]
        self.assertEqual(labels, [HVAC, f"{HVAC} Escalated — Critical", f"{HVAC} De-escalated — Elevated",
                                  f"{HVAC} — Cleared"])

    def test_banners_chips_and_status_never_disagree(self):
        rng = np.random.default_rng(11)
        for _ in range(400):
            r = quiet(co2=float(rng.uniform(400, 2000)), tvoc=float(rng.uniform(0, 1000)),
                      pm25=float(rng.uniform(0, 150)), occupancy=float(rng.uniform(0, 150)),
                      flu_intensity=int(rng.integers(1, 11)), sickness_index=int(rng.integers(1, 11)),
                      dust_risk=str(rng.choice(["Low", "Medium", "Severe"])))
            r["sbs_risk_score"] = APP["calc_sbs_risk_score"](r["co2"], r["tvoc"], r["pm25"], r["occupancy"],
                                                            r["dust_risk"], r["flu_intensity"], r["sickness_index"])
            states = raw(r, float(rng.uniform(0, 150)))
            active = [k for k, on in states.items() if on]
            status = self.status(active, r)
            banner_sevs = {b["sev"] for b in APP["_alert_banner_specs"](states, r)}
            for b in APP["_alert_banner_specs"](states, r):
                self.assertTrue(b["kicker"].startswith("Critical" if b["sev"] == "critical" else "Warning"))
            if status == "Critical":
                self.assertIn("critical", banner_sevs)
            else:
                self.assertNotIn("critical", banner_sevs)
            if status == "Normal":
                self.assertEqual(banner_sevs, set())
            # log records written at trigger time carry the same effective severity
            recs, _, _ = APP["alert_log_records"](states, set(), r, None, NOW)
            for key, e in zip([k for k in APP["ALERT_META"] if states[k]], recs):
                self.assertEqual(e["severity"], APP["effective_severity"](key, r))



# --------------------------------------------------------------------------- stale selector values

class TestStaleSelectorValue(unittest.TestCase):
    """A request the browser sent before it had drawn the run where a room click moved the zone
    carries the selector's old value; it must not put the selection back."""

    def resolve(self, value, server, echo, last, shown):
        return APP["resolve_stale_widget_value"](value, server, echo, last, shown)

    def test_stale_value_is_ignored(self):
        shown = {7: "Office 1", 8: "Office 3"}
        # browser has drawn run 7 (selector "Office 1"); run 8 (click -> Office 3) is still on its way
        self.assertEqual(self.resolve("Office 1", "Office 3", 7, 8, shown), "Office 3")

    def test_up_to_date_browser_is_a_real_pick(self):
        shown = {7: "Office 1", 8: "Office 3"}
        self.assertEqual(self.resolve("Office 1", "Office 3", 8, 8, shown), "Office 1")
        # up to date, even where the last drawn run showed that value (a click moved the server since)
        self.assertEqual(self.resolve("Office 1", "Office 3", 8, 8, {8: "Office 1"}), "Office 1")

    def test_value_not_shown_at_the_echo_is_a_real_pick(self):
        shown = {7: "Office 1", 8: "Office 3"}
        self.assertEqual(self.resolve("Office 5", "Office 3", 7, 8, shown), "Office 5")

    def test_unchanged_unknown_or_missing_state_takes_the_value(self):
        shown = {7: "Office 1"}
        self.assertEqual(self.resolve("Office 3", "Office 3", 7, 8, shown), "Office 3")
        self.assertEqual(self.resolve("Office 1", None, 7, 8, shown), "Office 1")
        self.assertEqual(self.resolve("Office 1", "Office 3", None, 8, shown), "Office 1")
        self.assertEqual(self.resolve("Office 1", "Office 3", 3, 8, shown), "Office 1", "run 3 forgotten")

    def test_parse_ui_echo(self):
        p = APP["parse_ui_echo"]
        self.assertEqual(p("12"), 12)
        self.assertEqual(p("0"), 0)
        for bad in (None, "", "-1", "1.5", "x", 12, "9" * 20, ["1"]):
            self.assertIsNone(p(bad), bad)
        self.assertGreaterEqual(APP["UI_ECHO_KEEP"], 16)

# --------------------------------------------------------------------------- M: log cap + per-view NEW

class TestLogCap(unittest.TestCase):
    def test_cap_drops_oldest_and_shifts_seen(self):
        log = [{"n": i} for i in range(510)]
        seen = {"overview": 505, "zones": 300}
        new_log, new_seen = APP["cap_action_log"](log, seen)
        self.assertEqual(len(new_log), APP["ACTION_LOG_CAP"])
        self.assertEqual(APP["ACTION_LOG_CAP"], 500)
        self.assertEqual(new_log[0], {"n": 10})
        self.assertEqual(new_seen, {"overview": 495, "zones": 290})
        # the same entries are NEW before and after (index >= boundary)
        for view in seen:
            before = [e["n"] for i, e in enumerate(log) if i >= seen[view]]
            after = [e["n"] for i, e in enumerate(new_log) if i >= new_seen[view]]
            self.assertEqual(before, after)
        self.assertEqual(seen, {"overview": 505, "zones": 300}, "input not mutated")

    def test_seen_older_than_the_dropped_part_clamps_to_zero(self):
        _, seen = APP["cap_action_log"]([0] * 600, {"overview": 20, "zones": 600})
        self.assertEqual(seen, {"overview": 0, "zones": 500})

    def test_under_cap_is_unchanged(self):
        log = list(range(10))
        out, seen = APP["cap_action_log"](log, {"overview": 3})
        self.assertIs(out, log)
        self.assertEqual(seen, {"overview": 3})

    def test_sanitize_seen(self):
        views = ("overview", "zones")
        s = APP["sanitize_log_seen"]
        self.assertEqual(s(4, 10, views), {"overview": 4, "zones": 4})          # the old single int
        self.assertEqual(s({"overview": 2, "zones": 7}, 10, views), {"overview": 2, "zones": 7})
        for bad in (None, "x", 3.5, True, {"overview": -1, "zones": 11}, {"overview": True}, [1, 2], 99, -3):
            out = s(bad, 10, views)
            self.assertEqual(set(out), set(views))
            for v in out.values():
                self.assertTrue(type(v) is int and 0 <= v <= 10)
        self.assertEqual(s({"overview": 99}, 10, views), {"overview": 10, "zones": 10})

    def test_per_view_boundaries(self):
        """An alert that fires while the zones view is showing is still NEW on the overview."""
        log, seen = [], {"overview": 0, "zones": 0}
        log.append("alert")                       # fires during a zones-view run
        seen = {**seen, "zones": len(log)}        # end of that run
        self.assertEqual([i for i in range(len(log)) if i >= seen["overview"]], [0])   # NEW on overview
        self.assertEqual([i for i in range(len(log)) if i >= seen["zones"]], [])


# --------------------------------------------------------------------------- C: tick clock

class TestTickDue(unittest.TestCase):
    def setUp(self):
        self.due = APP["tick_due"]
        self.I, self.TOL = APP["BASE_TICK_SECONDS"], APP["BASE_TICK_TOLERANCE"]
        self.assertEqual(self.I, 5.0)
        self.assertEqual(self.TOL, 0.25)

    def test_first_call_ticks_and_starts_the_anchor(self):
        for bad in (None, float("nan"), float("inf"), "x", True, [1]):
            self.assertEqual(self.due(bad, 100.0), (True, 100.0))

    def test_interval_and_tolerance(self):
        self.assertEqual(self.due(100.0, 104.7), (False, 100.0))
        self.assertEqual(self.due(100.0, 104.75), (True, 105.0))      # 0.25 s early still ticks
        self.assertEqual(self.due(100.0, 105.4), (True, 105.0))       # late: the anchor stays on schedule
        self.assertEqual(self.due(100.0, 100.0), (False, 100.0))

    def test_no_catch_up_after_a_long_pause(self):
        due, anchor = self.due(100.0, 1000.0)
        self.assertEqual((due, anchor), (True, 1000.0))
        self.assertEqual(self.due(anchor, 1000.0), (False, 1000.0))
        self.assertEqual(self.due(anchor, 1003.0), (False, 1000.0))
        self.assertEqual(self.due(anchor, 1004.8), (True, 1005.0))
        self.assertEqual(self.due(100.0, 109.75), (True, 109.75), "two intervals due: one tick, anchor reset")

    def test_clock_backwards_and_bad_now(self):
        self.assertEqual(self.due(100.0, 99.0), (False, 99.0))
        self.assertEqual(self.due(100.0, 99.8), (False, 100.0))
        self.assertEqual(self.due(100.0, float("nan")), (False, 100.0))
        self.assertEqual(self.due(100.0, "x"), (False, 100.0))

    def test_jittery_timer_keeps_the_rate(self):
        rng = np.random.default_rng(5)
        anchor, now, ticks = None, 0.0, 0
        while now < 1000.0:
            # a timer that fires up to 0.6 s late, plus clicks in between that must never tick early
            now += float(rng.uniform(0.05, 1.0))
            due, anchor = self.due(anchor, now)
            ticks += due
        self.assertAlmostEqual(ticks, 1000.0 / self.I, delta=3)

    def test_clicks_alone_never_tick_early(self):
        due, anchor = self.due(None, 0.0)
        for t in np.arange(0.1, 4.75, 0.1):
            self.assertFalse(self.due(anchor, float(t))[0], t)


if __name__ == "__main__":
    unittest.main()
