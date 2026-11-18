"""Whole-app checks with Streamlit's AppTest: a click is a rerun but not a tick, wall time ticks,
per-view NEW badges, the log cap, corrupted state, and random interactions with the live
simulation off and on.

Set ACE_STRESS_N to change the number of random interactions per mode (default 200).
"""

import os
import random
import sys
import time
import unittest
import warnings
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from streamlit.testing.v1 import AppTest  # noqa: E402

import live_feed  # noqa: E402

# app.py reloads live_feed when the module is not marked as loaded; in this shared test process that
# would replace classes other test modules hold (test_fixes' LiveFeedError). Mark it loaded.
live_feed._loaded_mtime = Path(live_feed.__file__).stat().st_mtime

STRESS_N = int(os.environ.get("ACE_STRESS_N", "200"))
warnings.filterwarnings("ignore")


def new_app() -> AppTest:
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    at.run()
    assert not at.exception, at.exception
    return at


def html_bodies(at) -> str:
    out = []

    def walk(node):
        for child in (getattr(node, "children", None) or {}).values():
            if getattr(child, "type", "") == "html":
                out.append(child.proto.body)
            walk(child)
    walk(at._tree)
    return "\n".join(out)


def rows(at) -> int:
    return len(at.session_state["history"])


def elapse(at, seconds: float) -> None:
    """Pretend `seconds` of wall time passed since the last tick (baseline and simulation clocks)."""
    a = at.session_state["_tick_anchor"]
    if isinstance(a, float):
        at.session_state["_tick_anchor"] = a - seconds
    if "people_sim" in at.session_state:
        sim = at.session_state["people_sim"]
        if isinstance(getattr(sim, "last_step_time", None), float):
            sim.last_step_time -= seconds


def fresh(at) -> None:
    """Pretend the last tick happened just now (baseline and simulation clocks)."""
    at.session_state["_tick_anchor"] = time.time()
    if "people_sim" in at.session_state:
        sim = at.session_state["people_sim"]
        if isinstance(getattr(sim, "last_step_time", None), float):
            sim.last_step_time = time.time()


def check_invariants(tc, at):
    tc.assertFalse(at.exception, at.exception)
    ss = at.session_state
    hist = ss["history"]
    ticks = list(hist["tick"])
    tc.assertEqual(ticks, sorted(set(ticks)), "history ticks strictly increasing")
    tc.assertEqual(ss["tick"], ticks[-1], "header tick is the last history row's")
    tc.assertLessEqual(len(ss["action_log"]), 500)
    for view, n in ss["log_seen"].items():
        tc.assertTrue(0 <= n <= len(ss["action_log"]), (view, n))


class FrozenClockCase(unittest.TestCase):
    """time.time() only moves when a test moves it (elapse/fresh shift the stored anchors instead). On a
    slow or busy machine a real 5 s tick could otherwise fire in the middle of a test and add a row."""

    def setUp(self):
        t = time.time()
        patcher = mock.patch("time.time", lambda: t)
        patcher.start()
        self.addCleanup(patcher.stop)


class TestTicks(FrozenClockCase):
    def test_first_run_ticks_ten(self):
        at = new_app()
        self.assertEqual(list(at.session_state["history"]["tick"]), list(range(11)))
        self.assertEqual(at.session_state["tick"], 10)
        self.assertIn("#00010", html_bodies(at))

    def test_clicks_do_not_tick(self):
        at = new_app()
        n, tick = rows(at), at.session_state["tick"]
        zones_before = {k: dict(v) for k, v in at.session_state["zone_readings"].items()}
        at.button_group(key="theme").set_value("light").run()
        at.radio(key="nav").set_value("zones").run()
        at.radio(key="nav").set_value("overview").run()
        at.button(key="clkbtn_tile_ov_bpi").click().run()
        at.button_group(key="theme").set_value("dark").run()
        self.assertFalse(at.exception)
        self.assertEqual(rows(at), n)
        self.assertEqual(at.session_state["tick"], tick)
        self.assertEqual(at.session_state["zone_readings"], zones_before, "zones did not step")

    def test_elapsed_interval_ticks_once(self):
        at = new_app()
        n, tick = rows(at), at.session_state["tick"]
        elapse(at, 5.0)
        at.run()
        self.assertEqual((rows(at), at.session_state["tick"]), (n + 1, tick + 1))
        at.run()
        self.assertEqual(rows(at), n + 1, "an immediate rerun does not tick again")
        elapse(at, 600.0)                      # a long pause: one tick, no burst
        at.run()
        self.assertEqual(rows(at), n + 2)
        at.run()
        self.assertEqual(rows(at), n + 2)

    def test_sliders_show_at_once_without_a_tick(self):
        at = new_app()
        n = rows(at)
        at.sidebar.slider[0].set_value(1300).run()          # CO2: BPI below 70 -> critical flush
        self.assertEqual(rows(at), n)
        self.assertIn("hvac_flush", at.session_state["active_alerts"])
        body = html_bodies(at)
        self.assertIn("CRITICAL", body)                      # header status
        self.assertIn("Critical · HVAC automation", body)    # banner uses the effective severity
        log = at.session_state["action_log"]
        self.assertEqual(log[-1]["severity"], "critical")
        at.sidebar.slider[0].set_value(600).run()
        self.assertEqual(at.session_state["action_log"][-1]["label"],
                         "HVAC Flush / Fresh Air Intake Boost — Cleared")
        self.assertIn("Cleared: CO2 600ppm", html_bodies(at))

    def test_severity_changes_are_logged_once_each_way(self):
        """CO2 1000 -> 1300 -> 1000 ppm with the flush on: one escalation at the BPI-70 crossing, one
        de-escalation below the release level, nothing for wiggles; header, banner and log agree."""
        hvac = "HVAC Flush / Fresh Air Intake Boost"
        at = new_app()
        slider = lambda: at.sidebar.slider[0]  # noqa: E731

        def go(co2):
            fresh(at)
            slider().set_value(co2).run()
            self.assertFalse(at.exception, at.exception)
            body = html_bodies(at)
            sev = at.session_state["alert_severity"]["hvac_flush"]
            word = {"critical": "Critical", "elevated": "Warning"}[sev]
            self.assertIn(f"{word} · HVAC automation", body, co2)
            self.assertEqual("CRITICAL" in body.split("ace-status-value", 1)[1][:40], sev == "critical", co2)
            recs = [e for e in at.session_state["action_log"] if e["label"].startswith(hvac)]
            last = recs[-1]
            logged = (last["label"].rsplit(" — ", 1)[1].lower() if " De-escalated — " in last["label"]
                      else last["severity"])
            self.assertEqual(logged, sev, co2)
            return recs

        start = len(go(1000))
        for co2 in list(range(1010, 1301, 10)) + list(range(1290, 1159, -10)):
            recs = go(co2)
        for co2 in [1180, 1160] * 4:                      # wiggle across the 1171 ppm crossing
            recs = go(co2)
        for co2 in range(1150, 999, -10):
            recs = go(co2)
        new = [(e["label"], e["severity"]) for e in recs[start:]]
        self.assertEqual(new, [(f"{hvac} Escalated — Critical", "critical"),
                               (f"{hvac} De-escalated — Elevated", "info")])
        fresh(at)
        slider().set_value(600).run()                     # cleared: the remembered severity goes too
        self.assertNotIn("hvac_flush", at.session_state["alert_severity"])
        self.assertEqual(at.session_state["action_log"][-1]["label"], f"{hvac} — Cleared")

    def test_stale_selector_value_never_undoes_a_room_click(self):
        """The browser's request can carry the zone selector's value from before the run in which a room
        click moved the selection (a click a moment later, the clock's timer). The UI echo tells such a
        value from a real pick: the stale one is ignored, real picks always win."""
        at = new_app()
        at.radio(key="nav").set_value("zones").run()
        fresh(at)
        at.run()
        sel = lambda: at.session_state["selected_zone_name"]  # noqa: E731
        self.assertEqual(sel(), "Office 1")
        echo_before = at.text_input(key="_ui_echo").value     # the browser has drawn this run
        at.button(key="clkbtn_room_office_3").click().run()
        self.assertEqual(sel(), "Office 3")
        # a request sent before the browser drew the click's run: old selector value, old echo
        at.selectbox(key="selected_zone_name").set_value("Office 1")
        at.text_input(key="_ui_echo").set_value(echo_before)
        at.run()
        self.assertFalse(at.exception, at.exception)
        self.assertEqual(sel(), "Office 3")
        self.assertEqual(at.selectbox(key="selected_zone_name").value, "Office 3")
        # clicking back to the earlier room before the browser drew the first click's run: the click wins
        at.button(key="clkbtn_room_office_1").click()
        at.text_input(key="_ui_echo").set_value(echo_before)
        at.run()
        self.assertEqual(sel(), "Office 1")
        at.button(key="clkbtn_room_office_3").click().run()
        self.assertEqual(sel(), "Office 3")
        # a real pick from an up-to-date browser
        at.selectbox(key="selected_zone_name").set_value("Office 1").run()
        self.assertEqual(sel(), "Office 1")
        # a real pick sent while a run was still on its way (value the old run never showed)
        echo_old = at.text_input(key="_ui_echo").value
        at.button(key="clkbtn_room_meeting_room_2").click().run()
        at.selectbox(key="selected_zone_name").set_value("Office 5")
        at.text_input(key="_ui_echo").set_value(echo_old)
        at.run()
        self.assertEqual(sel(), "Office 5")
        # the echo input is hidden, and corrupted echo state never breaks a run
        self.assertIn(".st-key-_ui_echo", html_bodies(at))
        for key, value in (("_ui_run", "x"), ("_ui_shown", [1]), ("_zone_sel", 4), ("_ui_echo", None)):
            at.session_state[key] = value
            at.run()
            self.assertFalse(at.exception, (key, at.exception))
            self.assertIn(sel(), [z for z in at.selectbox(key="selected_zone_name").options])

    def test_driven_zone_follows_sliders_and_records_on_tick(self):
        at = new_app()
        at.radio(key="nav").set_value("zones").run()
        at.toggle(key="drive_with_sidebar").set_value(True).run()
        at.sidebar.slider[0].set_value(1500).run()
        zid = "office_1"
        self.assertEqual(at.session_state["zone_readings"][zid]["co2"], 1500)
        self.assertIn(">1500<", html_bodies(at))              # the zone CO2 tile shows it now
        self.assertNotEqual(at.session_state["zone_history"][zid][-1]["co2"], 1500, "not recorded before a tick")
        elapse(at, 5.0)
        at.run()
        self.assertEqual(at.session_state["zone_history"][zid][-1]["co2"], 1500)

    def test_alert_fired_on_the_other_view_is_new(self):
        at = new_app()
        at.radio(key="nav").set_value("zones").run()
        at.sidebar.slider[0].set_value(1300).run()           # fires while the zones view shows
        at.radio(key="nav").set_value("overview").run()
        self.assertIn('class="ace-new"', html_bodies(at))
        at.run()
        self.assertNotIn('class="ace-new"', html_bodies(at), "seen once the overview has shown it")

    def test_log_cap_keeps_new_badges(self):
        at = new_app()
        at.run()
        from datetime import datetime
        entry = {"timestamp": datetime.now(), "severity": "info", "label": "x", "command": "Facilio >> y"}
        at.session_state["action_log"] = [dict(entry, label=f"old {i}") for i in range(499)]
        at.session_state["log_seen"] = {"overview": 499, "zones": 499}
        at.sidebar.slider[0].set_value(1300).run()           # + HVAC activation: 500
        self.assertIn('class="ace-new"', html_bodies(at))
        at.sidebar.slider[2].set_value(60).run()             # + HEPA: 501 -> the oldest is dropped
        log = at.session_state["action_log"]
        self.assertEqual(len(log), 500)
        self.assertEqual(log[0]["label"], "old 1")
        self.assertEqual(log[-1]["label"], "Pre-Emptive HEPA Filter Replacement Required")
        self.assertEqual(at.session_state["log_seen"]["overview"], 500)
        self.assertEqual(at.session_state["log_seen"]["zones"], 498, "shifted by the one dropped entry")
        body = html_bodies(at)
        self.assertEqual(body.count('class="ace-new"'), 1, "only the HEPA entry is NEW on the overview")
        at.radio(key="nav").set_value("zones").run()
        self.assertEqual(at.session_state["log_seen"]["zones"], 500)
        check_invariants(self, at)

    def test_corrupted_state_never_breaks_a_run(self):
        bad = {"log_seen": "x", "active_alerts": 5, "_tick_anchor": "bad", "sbs_alert_band": 3,
               "prev_pm25": None, "action_log": "junk", "alert_severity": ["x"], "tick": -4, "_theme_reran": "yes", "theme": "purple"}
        for key, value in bad.items():
            at = new_app()
            at.session_state[key] = value
            at.run()
            self.assertFalse(at.exception, (key, at.exception))
            at.run()
            self.assertFalse(at.exception, (key, at.exception))

    def test_empty_theme_query_param_selects_dark(self):
        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
        at.query_params["theme"] = ""
        at.run()
        self.assertFalse(at.exception)
        self.assertEqual(at.button_group(key="theme").value, "dark")


class TestRandomInteractions(FrozenClockCase):
    def _stress(self, sim_on: bool, seed: int):
        rnd = random.Random(seed)
        at = new_app()
        if sim_on:
            at.toggle(key="sim_on").set_value(True).run()
            self.assertFalse(at.exception)
        last_rows = rows(at)
        long_waits = 0  # elapses of a whole tick interval or more: each of them must tick
        for i in range(STRESS_N):
            nav = at.radio(key="nav").value
            action = rnd.choice(["theme", "nav", "slider", "slider", "elapse", "elapse", "tile", "zone",
                                 "drive", "people", "rerun", "flu"])
            if action != "elapse":
                fresh(at)          # as if a tick just happened: this click must then not tick
            before_tick = at.session_state["tick"]
            try:
                if action == "theme":
                    at.button_group(key="theme").set_value(rnd.choice(["dark", "light"])).run()
                elif action == "nav":
                    at.radio(key="nav").set_value(rnd.choice(["overview", "zones"])).run()
                elif action == "slider" and not sim_on:
                    s = at.sidebar.slider[rnd.randrange(4)]
                    s.set_value(rnd.randint(int(s.min), int(s.max))).run()
                elif action == "flu":
                    s = next(x for x in at.sidebar.slider if "Flu" in x.label or "Sickness" in x.label)
                    s.set_value(rnd.randint(1, 10)).run()
                elif action == "elapse":
                    seconds = rnd.choice([0.5, 2.0, 5.0, 5.0, 30.0])
                    long_waits += seconds >= 5.0
                    elapse(at, seconds)
                    at.run()
                elif action == "tile":
                    keys = [b.key for b in at.button if b.key and b.key.startswith("clkbtn_tile_")]
                    if keys:
                        at.button(key=rnd.choice(keys)).click().run()
                    else:
                        at.run()
                elif action == "zone" and nav == "zones":
                    at.selectbox(key="selected_zone_name").set_value(
                        rnd.choice(at.selectbox(key="selected_zone_name").options)).run()
                elif action == "drive" and nav == "zones" and not sim_on:
                    at.toggle(key="drive_with_sidebar").set_value(rnd.random() < 0.5).run()
                elif action == "people" and nav == "zones" and sim_on:
                    key = rnd.choice(["sim_pop_plus", "sim_pop_plus", "sim_pop_minus"])
                    if not at.button(key=key).disabled:
                        at.button(key=key).click().run()
                    else:
                        at.run()
                else:
                    at.run()
            except Exception as exc:  # pragma: no cover - reported with context
                self.fail(f"step {i} {action}: {type(exc).__name__}: {exc}")
            check_invariants(self, at)
            if action == "elapse":
                self.assertLessEqual(at.session_state["tick"] - before_tick, 1, f"step {i}: at most one tick")
            else:
                self.assertEqual(at.session_state["tick"], before_tick, f"step {i}: a {action} click must not tick")
            last_rows = rows(at)
        self.assertGreaterEqual(last_rows, 11)
        # (A short run, e.g. ACE_STRESS_N=30, may contain no full-interval wait at all.)
        if long_waits:
            self.assertGreater(at.session_state["tick"], 10, "the clock did tick during the run")
        self.assertGreaterEqual(at.session_state["tick"], 10 + min(long_waits, STRESS_N // 40))

    def test_random_interactions_sim_off(self):
        self._stress(False, 1)

    def test_random_interactions_sim_on(self):
        self._stress(True, 2)


if __name__ == "__main__":
    unittest.main()
