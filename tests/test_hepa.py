"""The HEPA alert's exact release (app.py): which of evaluate_alerts' two HEPA conditions switched the alert
on (hepa_sources), a PM2.5 "rising" reference taken from the PM2.5 of 3 ticks ago (pm25_rise_reference),
and a release per source (hepa_alert_step), plus the activation log record naming the condition.

app.py is never imported; the pure pieces are lifted out with ``ast`` like tests/test_fixes.py does. The
last class drives the whole app with AppTest (live dust feed off: the manual slider decides the dust).
"""

import ast
import html
import math
import sys
import time
import unittest
import warnings
from datetime import datetime
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_NAMES = {
    "calc_bpi", "THRESHOLDS", "SBS_BAND_RANGES", "sbs_risk_band", "SBS_WEIGHTS", "_DUST_RISK_SCORE",
    "_sbs_factor_contributions", "calc_sbs_risk_score", "SBS_FACTOR_LABELS", "sbs_top_contributors",
    "evaluate_alerts", "ALERT_META", "ALERT_HOLD_NOTE", "ALERT_RULE_TEXT", "_alert_still_held",
    "apply_alert_hysteresis", "SEVERITY_ORDER", "effective_severity", "_severity_still_held", "alert_severities",
    "ALERT_CLEAR_META", "SBS_BAND_ORDER", "_change_record", "alert_log_records",
    "HEPA_SOURCES", "hepa_sources", "_hepa_source_of", "sanitize_pm25_window", "pm25_rise_reference",
    "hepa_alert_step", "_num", "hepa_trigger_text", "HEPA_HOLD_NOTE", "hepa_hold_note",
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
HEPA_LABEL = APP["ALERT_META"]["hepa_filter"]["label"]
HEPA_CLEARED = APP["ALERT_CLEAR_META"]["hepa_filter"]["label"]
step = APP["hepa_alert_step"]


def rd(pm25, dust="Low"):
    """Readings with every alert but (maybe) the HEPA one off."""
    return {"co2": 600.0, "tvoc": 100.0, "pm25": float(pm25), "occupancy": 10.0, "bpi": APP["calc_bpi"](600.0),
            "dust_risk": dust, "flu_intensity": 3, "sickness_index": 3, "sbs_risk_score": 10.0}


class Ticks:
    """The app's per-tick loop for the HEPA alert, exactly as app.py runs it on a tick: the reference
    from the PM2.5 window, evaluate_alerts, hysteresis, hepa_alert_step, the log records, then the
    window takes this tick's PM2.5."""

    def __init__(self, window=(20.0, 20.0, 20.0)):
        self.window = list(window)
        self.active, self.band, self.sev, self.log = set(), None, {}, []
        self.hepa = (None, 0, 0)
        self.on = []

    def tick(self, pm25, dust="Low"):
        r = rd(pm25, dust)
        ref = APP["pm25_rise_reference"](self.window)
        raw = APP["evaluate_alerts"](r, ref)
        states = APP["apply_alert_hysteresis"](raw, self.active, r)
        on, *hepa = step("hepa_filter" in self.active, *self.hepa, r, ref, True)
        states["hepa_filter"] = on
        self.hepa = tuple(hepa)
        recs, self.active, self.band = APP["alert_log_records"](
            states, self.active, r, self.band, NOW, prev_severities=self.sev,
            trigger_text={"hepa_filter": APP["hepa_trigger_text"](self.hepa[0], r)})
        self.sev = APP["alert_severities"](states, r, self.sev)
        self.log.extend(recs)
        self.window = (self.window + [float(pm25)])[-TH["pm25_trend_window"]:]
        self.on.append(on)
        return on

    def run(self, seq, dust="Low"):
        return [self.tick(p, dust) for p in seq]

    def labels(self):
        return [e["label"] for e in self.log]

    def activations(self):
        return [e for e in self.log if e["label"] == HEPA_LABEL]


# --------------------------------------------------------------------------- the two conditions

class TestSourcesMatchTheEngine(unittest.TestCase):
    def test_or_of_sources_is_evaluate_alerts_for_every_combination(self):
        pms = [0.0, 20.0, 31.9, 32.0, 34.9, 35.0, 35.0001, 36.0, 80.0]
        refs = [-1.0, 0.0, 20.0, 34.0, 35.0, 36.0, 1000.0, math.inf, -math.inf]
        dusts = ["Low", "Medium", "Severe", "severe", "", None]
        n = 0
        for pm in pms:
            for ref in refs:
                for dust in dusts:
                    r = rd(pm, dust)
                    pm_high, trend = APP["hepa_sources"](r, ref)
                    self.assertIs(type(pm_high), bool)
                    self.assertEqual(pm_high or trend, APP["evaluate_alerts"](r, ref)["hepa_filter"], (pm, ref, dust))
                    # each part on its own, too
                    self.assertEqual(pm_high, pm > 35)
                    self.assertEqual(trend, dust == "Severe" and pm > ref)
                    n += 1
        self.assertEqual(n, len(pms) * len(refs) * len(dusts))

    def test_source_names(self):
        f = APP["_hepa_source_of"]
        self.assertEqual([f(True, True), f(True, False), f(False, True), f(False, False)], ["both", "pm25", "dust", None])


# --------------------------------------------------------------------------- the rising reference

class TestRisingReference(unittest.TestCase):
    def test_reference_is_the_value_from_three_ticks_ago_once_the_rise_shows_twice(self):
        ref = APP["pm25_rise_reference"]
        self.assertEqual(TH["pm25_trend_window"], 3)
        self.assertEqual(ref([23.0, 25.0, 27.0]), 23.0)   # previous tick above 3-ago: reference is 3-ago
        self.assertEqual(ref([30.0, 30.0, 31.0]), 30.0)
        self.assertEqual(ref([30.0, 31.0, 30.0]), math.inf)   # previous tick not above: no trend
        self.assertEqual(ref([30.0, 30.0, 30.0]), math.inf)
        self.assertEqual(ref([20.0, 22.0]), 20.0)          # fewer than 3 ticks: the oldest available
        self.assertEqual(ref([20.0]), math.inf)
        self.assertEqual(ref([]), math.inf)
        self.assertEqual(ref([1.0, 2.0, 3.0, 4.0, 5.0]), 3.0)   # only the last 3 count

    def test_one_tick_noise_bump_never_triggers(self):
        for bump in (1.0, 0.5, 3.0):
            t = Ticks(window=(30.0, 30.0, 30.0))
            t.run([30.0] * 4 + [30.0 + bump] + [30.0] * 6, dust="Severe")
            self.assertFalse(any(t.on), bump)
            self.assertEqual(t.log, [])
        # control: the same bump held for two ticks is a trend and does trigger
        t = Ticks(window=(33.0, 33.0, 33.0))
        t.run([33.0] * 4 + [34.0, 34.0] + [33.0] * 2, dust="Severe")
        self.assertTrue(any(t.on))

    def test_reference_moves_only_on_ticks_in_the_app_loop(self):
        # app.py sets prev_pm25 from the window only when tick_now; hepa_alert_step's counters only move on ticks
        on, src, dwell, quiet = step(True, "dust", 1, 1, rd(30.0, "Severe"), math.inf, False)
        self.assertEqual((dwell, quiet), (1, 1))
        on, src, dwell, quiet = step(True, "dust", 1, 1, rd(30.0, "Severe"), math.inf, True)
        self.assertEqual((dwell, quiet), (2, 2))


# --------------------------------------------------------------------------- release truth table

class TestReleaseTruthTable(unittest.TestCase):
    """Rows (source, PM2.5, dust, dwell, quiet) with both activation conditions false (reference +inf,
    PM2.5 <= 35), evaluated without a tick, so the counters are what the row says."""

    ROWS = [
        # source, pm25, dust,     dwell, quiet, stays on
        ("pm25", 32.0, "Low", 0, 0, True),          # at the release level: held
        ("pm25", 31.99, "Low", 0, 0, False),        # below: released
        ("pm25", 34.0, "Medium", 9, 9, True),       # the dust rule does not release a PM2.5 alert
        ("pm25", 31.0, "Severe", 0, 0, False),
        ("dust", 34.0, "Medium", 2, 0, True),       # dwell not reached
        ("dust", 34.0, "Medium", 3, 0, False),      # dwell reached, dust below Severe: released above 32
        ("dust", 20.0, "Medium", 2, 9, True),       # dwell rules even far below 32
        ("dust", 34.0, "Severe", 3, 2, True),       # still Severe, PM2.5 quiet for 2 ticks only
        ("dust", 34.0, "Severe", 3, 3, False),      # quiet for 3 ticks: released
        ("dust", 34.0, "Severe", 9, 2, True),
        ("dust", 34.0, "Low", 3, 0, False),
        ("both", 31.99, "Medium", 3, 0, False),     # both rules released
        ("both", 32.0, "Medium", 3, 0, True),       # PM2.5 rule holds
        ("both", 31.0, "Medium", 2, 0, True),       # dust dwell holds
        ("both", 31.0, "Severe", 3, 2, True),       # dust trend not over
        ("both", 31.0, "Severe", 3, 3, False),
    ]

    def test_rows(self):
        for source, pm, dust, dwell, quiet, want in self.ROWS:
            with self.subTest(source=source, pm=pm, dust=dust, dwell=dwell, quiet=quiet):
                on, src, d, q = step(True, source, dwell, quiet, rd(pm, dust), math.inf, False)
                self.assertEqual(on, want)
                if want:
                    self.assertEqual((src, d, q), (source, dwell, quiet))
                else:
                    self.assertEqual((src, d, q), (None, 0, 0), "a cleared alert forgets its source")

    def test_active_condition_always_keeps_it_on_and_joins_the_source(self):
        on, src, _, _ = step(True, "dust", 5, 5, rd(36.0, "Medium"), math.inf, False)
        self.assertEqual((on, src), (True, "both"))
        on, src, _, _ = step(True, "pm25", 0, 0, rd(30.0, "Severe"), 20.0, False)
        self.assertEqual((on, src), (True, "both"))

    def test_never_activates_by_itself(self):
        rng = np.random.default_rng(5)
        for _ in range(2000):
            pm, ref = float(rng.uniform(0, 60)), float(rng.choice([rng.uniform(0, 60), math.inf]))
            dust = str(rng.choice(["Low", "Medium", "Severe"]))
            r = rd(pm, dust)
            raw = APP["evaluate_alerts"](r, ref)["hepa_filter"]
            on, src, d, q = step(False, str(rng.choice(["pm25", "dust", "both", "x"])), 7, 7, r, ref, bool(rng.integers(2)))
            self.assertEqual(on, raw)
            self.assertEqual((d, q), (0, 0))
            self.assertEqual(src is not None, raw)
            if raw:   # and an active alert whose rule holds stays on, whatever its counters say
                self.assertTrue(step(True, "pm25", 0, 0, r, ref, True)[0])


# --------------------------------------------------------------------------- scenarios through the tick loop

class TestScenarios(unittest.TestCase):
    def test_pm25_source_wiggle_holds_one_activation_and_clears_below_32(self):
        t = Ticks()
        t.run([36.0, 32.0, 36.0, 33.0, 36.0, 32.0] * 5 + [31.0, 31.0])
        self.assertEqual(t.on[:-2], [True] * 30)
        self.assertEqual(t.on[-2:], [False, False])
        self.assertEqual(t.labels(), [HEPA_LABEL, HEPA_CLEARED])
        self.assertTrue(t.log[0]["command"].endswith("(Trigger: PM2.5 36 > 35)"), t.log[0]["command"])
        self.assertIn("Cleared: PM2.5 31", t.log[1]["command"])
        self.assertNotIn("Trigger: PM2.5 rising", t.log[1]["command"], "the Cleared record is unchanged")

    def _dust_rise(self):
        """PM2.5 23 -> 33 under Severe dust (stays at or below 35, so only the dust condition fires)."""
        t = Ticks(window=(23.0, 23.0, 23.0))
        t.run([23.0, 25.0, 27.0, 29.0, 31.0, 33.0], dust="Severe")
        first = t.on.index(True)
        self.assertEqual(first, 2, "fires on the second tick of the rise (one-tick moves are not a trend)")
        self.assertEqual(t.hepa[0], "dust")
        self.assertEqual(t.activations()[0]["command"].rsplit(" (Trigger: ", 1)[1], "PM2.5 rising under Severe dust)")
        return t

    def test_dust_source_releases_when_dust_drops_to_medium_above_32(self):
        t = self._dust_rise()
        n = len(t.on)
        t.run([34.0, 33.0, 35.0], dust="Medium")
        self.assertEqual(t.on[n:], [False, False, False])
        self.assertEqual(t.labels(), [HEPA_LABEL, HEPA_CLEARED])
        self.assertIn("Cleared: PM2.5 34", t.log[-1]["command"], "released at 34, not only below 32")

    def test_dust_source_releases_when_pm25_stops_rising_for_three_ticks(self):
        t = self._dust_rise()
        n = len(t.on)
        t.run([34.0, 33.0, 35.0, 34.0, 33.0, 34.0, 33.0, 33.0, 33.0], dust="Severe")
        on = t.on[n:]
        self.assertIn(False, on)
        released_at = n + on.index(False)
        pm_seq = [23.0, 25.0, 27.0, 29.0, 31.0, 33.0, 34.0, 33.0, 35.0, 34.0, 33.0, 34.0, 33.0, 33.0, 33.0]
        self.assertGreaterEqual(pm_seq[released_at], 33.0, "released while PM2.5 is still at or above 33")
        self.assertEqual(t.labels(), [HEPA_LABEL, HEPA_CLEARED])
        self.assertFalse(any(t.on[released_at:]), "and stays off while PM2.5 hovers without a trend")

    def test_old_rule_would_have_held_until_below_32(self):
        """The old hold (PM2.5 >= 32) on the same dust scenario never releases here: the new one does."""
        t = self._dust_rise()
        r = rd(34.0, "Severe")
        self.assertTrue(APP["_alert_still_held"]("hepa_filter", r))
        t.run([34.0, 33.0, 34.0, 33.0, 33.0], dust="Severe")
        self.assertFalse(t.on[-1])

    def test_dwell_minimum(self):
        t = Ticks(window=(20.0, 21.0, 22.0))
        t.tick(23.0, "Severe")                                # rising: on (dust)
        t.run([20.0, 20.0, 20.0, 20.0], dust="Low")         # dust gone at once
        self.assertEqual(t.on, [True, True, True, False, False], "held exactly the dwell (3 ticks), then released")
        self.assertEqual(TH["hepa_dust_dwell_ticks"], 3)

    def test_both_sources(self):
        t = Ticks(window=(30.0, 32.0, 34.0))
        t.tick(38.0, "Severe")                               # > 35 and rising under Severe dust
        self.assertEqual(t.hepa[0], "both")
        self.assertTrue(t.log[0]["command"].endswith("(Trigger: PM2.5 38 > 35; PM2.5 rising under Severe dust)"))
        # PM2.5 falls below 32 at once, dust still Severe, not rising: the dust part still holds it 3 ticks
        t.run([31.0, 31.0, 31.0, 31.0], dust="Severe")
        self.assertEqual(t.on, [True, True, True, False, False])
        # dust released first (Medium after the dwell), PM2.5 still above 32: held until PM2.5 < 32
        t = Ticks(window=(30.0, 32.0, 34.0))
        t.tick(38.0, "Severe")
        t.run([34.0, 34.0, 34.0, 33.0, 31.9], dust="Medium")
        self.assertEqual(t.on, [True, True, True, True, True, False])
        self.assertEqual(t.labels(), [HEPA_LABEL, HEPA_CLEARED])

    def test_trigger_and_hold_texts(self):
        tt = APP["hepa_trigger_text"]
        self.assertEqual(tt("pm25", rd(35.4)), "(Trigger: PM2.5 35.4 > 35)")
        self.assertEqual(tt("dust", rd(30.0)), "(Trigger: PM2.5 rising under Severe dust)")
        self.assertEqual(tt(None, rd(30.0)), "")
        note = APP["hepa_hold_note"]
        self.assertEqual(APP["ALERT_HOLD_NOTE"]["hepa_filter"], "holds until PM2.5 < 32 (or dust trend ends)")
        self.assertEqual(note("pm25"), "holds until PM2.5 < 32")
        self.assertIn("Dust < Severe", note("dust"))
        self.assertNotIn("< 32", note("dust"), "a dust-started alert does not wait for PM2.5 < 32")
        self.assertIn("< 32", note("both"))
        self.assertEqual(note(None), APP["ALERT_HOLD_NOTE"]["hepa_filter"])
        self.assertEqual(note("junk"), APP["ALERT_HOLD_NOTE"]["hepa_filter"])


# --------------------------------------------------------------------------- corrupted values

class TestCorrupted(unittest.TestCase):
    def test_window_sanitizer(self):
        s = APP["sanitize_pm25_window"]
        for bad in (None, "abc", 5, {"a": 1}, [1.0, "x"], [float("nan")], [math.inf, 1.0], [True, 1.0], [None]):
            self.assertEqual(s(bad), [], bad)
            self.assertEqual(APP["pm25_rise_reference"](bad), math.inf)
        self.assertEqual(s((1, 2.5)), [1.0, 2.5])
        self.assertEqual(s([1, 2, 3, 4]), [2.0, 3.0, 4.0])

    def test_step_recovers_corrupted_source_and_counters(self):
        for src in ("junk", None, 3, ["dust"]):
            for dwell, quiet in (("x", None), (-1, -5), (1.5, 2.5), (True, False)):
                with self.subTest(src=src, dwell=dwell, quiet=quiet):
                    on, s, d, q = step(True, src, dwell, quiet, rd(33.0, "Severe"), math.inf, True)
                    self.assertTrue(on, "unknown source falls back to the PM2.5 rule: 33 >= 32 holds")
                    self.assertIn(s, APP["HEPA_SOURCES"])
                    self.assertIs(type(d), int)
                    self.assertIs(type(q), int)
                    on, s, d, q = step(True, src, dwell, quiet, rd(10.0, "Low"), math.inf, True)
                    self.assertEqual((on, s, d, q), (False, None, 0, 0))


# --------------------------------------------------------------------------- the whole app

class TestInTheApp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        warnings.filterwarnings("ignore")
        import live_feed
        live_feed._loaded_mtime = Path(live_feed.__file__).stat().st_mtime  # see test_app_ticks
        from streamlit.testing.v1 import AppTest
        cls.AppTest = AppTest

    def new_app(self):
        at = self.AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
        at.session_state["live_dust_on"] = False      # manual dust slider; no network
        at.run()
        self.assertFalse(at.exception, at.exception)
        return at

    @staticmethod
    def html(at) -> str:
        out = []

        def walk(node):
            for child in (getattr(node, "children", None) or {}).values():
                if getattr(child, "type", "") == "html":
                    out.append(child.proto.body)
                walk(child)
        walk(at._tree)
        return "\n".join(out)

    @staticmethod
    def tick(at):
        a = at.session_state["_tick_anchor"]
        at.session_state["_tick_anchor"] = a - 5.0
        at.run()

    @staticmethod
    def fresh(at):
        at.session_state["_tick_anchor"] = time.time()

    def test_dust_started_alert_releases_above_32_in_the_app(self):
        at = self.new_app()
        at.select_slider(key="dust_risk_manual").set_value("Severe").run()
        pm = at.sidebar.slider[2]
        for v in (23, 25, 27, 29, 31, 33):
            self.fresh(at)
            at.sidebar.slider[2].set_value(v).run()     # a slider move is a rerun, not a tick
            self.tick(at)
        ss = at.session_state
        self.assertIn("hepa_filter", ss["active_alerts"])
        self.assertEqual(ss["hepa_source"], "dust")
        hepa = [e for e in ss["action_log"] if e["label"] == HEPA_LABEL]
        self.assertEqual(len(hepa), 1)
        self.assertTrue(hepa[0]["command"].endswith("(Trigger: PM2.5 rising under Severe dust)"), hepa[0]["command"])
        self.assertEqual(len(ss["pm25_window"]), 3)
        # PM2.5 stays at 33 (>= 32): the old rule would hold it forever; the dust rule releases it once the
        # trend is over: 2 ticks for the 3-ticks-ago reference to reach the plateau, then 3 quiet ticks.
        for _ in range(4):
            self.tick(at)
        self.assertIn("hepa_filter", at.session_state["active_alerts"])
        self.assertEqual(at.session_state["hepa_quiet"], 2)
        self.tick(at)
        self.assertNotIn("hepa_filter", at.session_state["active_alerts"])
        self.assertIsNone(at.session_state["hepa_source"])
        self.assertEqual(at.session_state["action_log"][-1]["label"], HEPA_CLEARED)
        self.assertIsNotNone(pm)

    def test_pm25_source_in_the_app_and_rules_panel_note(self):
        at = self.new_app()
        at.sidebar.slider[2].set_value(38).run()
        ss = at.session_state
        self.assertEqual(ss["hepa_source"], "pm25")
        self.assertTrue(ss["action_log"][-1]["command"].endswith("(Trigger: PM2.5 38 > 35)"))
        self.assertIn("<br>holds until PM2.5 &lt; 32</div>", self.html(at), "the PM2.5 source's own hold text")
        at.sidebar.slider[2].set_value(33).run()
        for _ in range(5):
            self.tick(at)
        self.assertIn("hepa_filter", at.session_state["active_alerts"], "PM2.5 source holds at 33")
        at.sidebar.slider[2].set_value(31).run()
        self.assertNotIn("hepa_filter", at.session_state["active_alerts"])

    def test_corrupted_hepa_state_recovers(self):
        bad = {"hepa_source": "zzz", "pm25_window": "junk", "hepa_dwell": -3, "hepa_quiet": 1.5,
               "prev_pm25": float("nan")}
        for key, value in bad.items():
            at = self.new_app()
            at.sidebar.slider[2].set_value(38).run()
            at.session_state[key] = value
            self.tick(at)
            self.assertFalse(at.exception, (key, at.exception))
            self.tick(at)
            self.assertFalse(at.exception, (key, at.exception))
            ss = at.session_state
            self.assertIn(ss["hepa_source"], (None, "pm25", "dust", "both"))
            self.assertTrue(1 <= len(ss["pm25_window"]) <= 3)
            self.assertFalse(math.isnan(ss["prev_pm25"]))
        # all at once
        at = self.new_app()
        for key, value in bad.items():
            at.session_state[key] = value
        at.session_state["active_alerts"] = {"hepa_filter"}
        self.tick(at)
        self.assertFalse(at.exception, at.exception)


if __name__ == "__main__":
    unittest.main()
