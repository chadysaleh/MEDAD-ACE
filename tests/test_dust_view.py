"""The "Dust storm view" toggle (display only): the payload builder (dust_view_payload, lifted out of
app.py with ``ast``), and whole-app checks with AppTest: the toggle on and off with the live simulation
off and on, a corrupted toggle value, nothing mounted while off or on the Overview, numbers unchanged by
the view, and a random-interaction fuzz that includes the toggle.

The live dust feed is mocked (no network). ACE_DUST_FUZZ_N sets the fuzz length (default 200, split
evenly between simulation off and on).
"""

import ast
import json
import math
import os
import random
import sys
import time
import unittest
import warnings
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from streamlit.testing.v1 import AppTest  # noqa: E402

import live_feed  # noqa: E402

live_feed._loaded_mtime = Path(live_feed.__file__).stat().st_mtime  # see test_app_ticks
warnings.filterwarnings("ignore")
FUZZ_N = int(os.environ.get("ACE_DUST_FUZZ_N", "200"))

_NAMES = {"ZONES", "ZONE_TYPE_BOUNDS", "DUST_VIEW_LEVEL", "dust_view_payload"}


def _load() -> dict:
    tree = ast.parse((ROOT / "app.py").read_text(encoding="utf-8"))
    keep = [n for n in tree.body
            if (isinstance(n, ast.FunctionDef) and n.name in _NAMES)
            or (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id in _NAMES for t in n.targets))]
    ns = {"np": np, "math": math}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "app_extract", "exec"), ns)
    assert _NAMES <= set(ns), _NAMES - set(ns)
    return ns


APP = _load()
payload = APP["dust_view_payload"]
ZONE_IDS = [z["id"] for z in APP["ZONES"]]
TYPE = {z["id"]: z["type"] for z in APP["ZONES"]}


def readings(pm_of):
    return {zid: {"co2": 600.0, "tvoc": 100.0, "pm25": pm_of(zid), "occupancy": 1.0} for zid in ZONE_IDS}


class TestPayload(unittest.TestCase):
    def test_level_mapping(self):
        zr = readings(lambda z: 20.0)
        self.assertEqual(payload("Low", zr, "dark")["level"], 0.2)
        self.assertEqual(payload("Medium", zr, "dark")["level"], 0.6)
        self.assertEqual(payload("Severe", zr, "dark")["level"], 1)
        for bad in ("severe", "", "High", None, 3, 1.0, ["Severe"], {"x": 1}, float("nan")):
            self.assertEqual(payload(bad, zr, "dark")["level"], 0, bad)

    def test_shape_and_fixed_fields(self):
        p = payload("Medium", readings(lambda z: 20.0), "light")
        self.assertEqual(set(p), {"v", "level", "wind", "rooms", "theme"})
        self.assertEqual((p["v"], p["wind"], p["theme"]), (1, "north", "light"))
        self.assertEqual(list(p["rooms"]), ZONE_IDS)
        json.dumps(p, allow_nan=False)    # plain JSON, no NaN / inf

    def test_rooms_normalised_by_their_type_bounds(self):
        bounds = APP["ZONE_TYPE_BOUNDS"]
        lo_p = payload("Low", readings(lambda z: bounds[TYPE[z]]["pm25"][0]), "dark")["rooms"]
        hi_p = payload("Low", readings(lambda z: bounds[TYPE[z]]["pm25"][1]), "dark")["rooms"]
        mid = payload("Low", readings(lambda z: sum(bounds[TYPE[z]]["pm25"]) / 2), "dark")["rooms"]
        for z in ZONE_IDS:
            self.assertEqual((lo_p[z], hi_p[z], mid[z]), (0.0, 1.0, 0.5), z)
        # the same PM2.5 is a different share of an office's range (5..40) and the loft's (10..60)
        same = payload("Low", readings(lambda z: 25.0), "dark")["rooms"]
        self.assertEqual(same["office_1"], round((25 - 5) / 35, 3))
        self.assertEqual(same["loft"], round((25 - 10) / 50, 3))
        self.assertNotEqual(same["office_1"], same["loft"])

    def test_clamping_and_bad_values(self):
        p = payload("Severe", readings(lambda z: 10_000.0), "dark")["rooms"]
        self.assertTrue(all(v == 1.0 for v in p.values()))
        p = payload("Severe", readings(lambda z: -50.0), "dark")["rooms"]
        self.assertTrue(all(v == 0.0 for v in p.values()))
        for bad in (float("nan"), float("inf"), -float("inf"), None, "30", True, [1], np.float64("nan")):
            p = payload("Severe", readings(lambda z: bad), "dark")
            self.assertTrue(all(v == 0.0 for v in p["rooms"].values()) or bad == float("inf"), bad)
            self.assertTrue(all(0.0 <= v <= 1.0 for v in p["rooms"].values()), bad)
            json.dumps(p, allow_nan=False)
        self.assertEqual(payload("Low", readings(lambda z: np.float32(22.5)), "dark")["rooms"]["office_1"],
                         round((22.5 - 5) / 35, 3), "numpy readings are fine")
        for zr in (None, "x", 5, [], {"office_1": "junk"}, {"office_1": {"pm25": 30.0}}):
            p = payload("Medium", zr, "dark")
            self.assertEqual(list(p["rooms"]), ZONE_IDS)
            self.assertTrue(all(0.0 <= v <= 1.0 for v in p["rooms"].values()))
        self.assertEqual(payload("Low", {"office_1": {"pm25": 40.0}}, "dark")["rooms"]["office_1"], 1.0)

    def test_theme_validated(self):
        zr = readings(lambda z: 20.0)
        for bad in ("purple", None, "", 1, ["dark"]):
            self.assertEqual(payload("Low", zr, bad)["theme"], "dark", bad)
        self.assertEqual(payload("Low", zr, "light")["theme"], "light")

    def test_equal_inputs_give_equal_payloads(self):
        zr = readings(lambda z: 21.23456)
        self.assertEqual(json.dumps(payload("Severe", zr, "dark")), json.dumps(payload("Severe", zr, "dark")))
        self.assertEqual(payload("Low", zr, "dark")["rooms"]["office_1"], round((21.23456 - 5) / 35, 3))


# --------------------------------------------------------------------------- the app

class Feed:
    def __init__(self):
        self.level = "Severe"

    def __call__(self, lat, lon):
        return live_feed.DustConditions(
            level=self.level, reason="test", dust=400.0, pm10=600.0, visibility_m=900.0, wind_kmh=30.0,
            gust_kmh=60.0, observed="2026-11-17T10:00", fetched_at=time.time())


class AppCase(unittest.TestCase):
    def setUp(self):
        self._fetch = live_feed.fetch_conditions
        live_feed.fetch_conditions = self.feed = Feed()
        live_feed._cache.clear()
        live_feed._failed_until.clear()

    def tearDown(self):
        live_feed.fetch_conditions = self._fetch
        live_feed._cache.clear()
        live_feed._failed_until.clear()

    def new_app(self, sim_on=False, live=True):
        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
        if not live:
            at.session_state["live_dust_on"] = False
        at.run()
        self.assertFalse(at.exception, at.exception)
        if sim_on:
            at.toggle(key="sim_on").set_value(True).run()
        at.radio(key="nav").set_value("zones").run()
        self.assertFalse(at.exception, at.exception)
        return at

    @staticmethod
    def dust_components(at):
        return [e for e in at.get("bidi_component") if e.proto.component_name == "ace_dust"]

    def dust_payload(self, at):
        comps = self.dust_components(at)
        self.assertEqual(len(comps), 1)
        return json.loads(comps[0].proto.json)

    @staticmethod
    def numbers(at):
        ss = at.session_state
        return (json.dumps(ss["zone_readings"], sort_keys=True), ss["tick"], len(ss["history"]),
                sorted(ss["active_alerts"]), [e["label"] for e in ss["action_log"]])


class TestToggleInTheApp(AppCase):
    def test_off_by_default_and_nothing_mounted(self):
        at = self.new_app()
        self.assertIs(at.toggle(key="dust_storm_on").value, False)
        self.assertIs(at.session_state["dust_storm_on"], False)
        self.assertEqual(self.dust_components(at), [])

    def _on_off(self, sim_on):
        at = self.new_app(sim_on=sim_on)
        before = self.numbers(at)
        at.toggle(key="dust_storm_on").set_value(True).run()
        self.assertFalse(at.exception, at.exception)
        self.assertEqual(self.numbers(at), before, "the view changes no number (a toggle is not a tick)")
        p = self.dust_payload(at)
        self.assertEqual(p["level"], 1.0)                    # the (mocked) live feed says Severe
        self.assertEqual(p["theme"], "dark")
        zr = at.session_state["zone_readings"]
        bounds = APP["ZONE_TYPE_BOUNDS"]
        for z in ZONE_IDS:
            lo, hi = bounds[TYPE[z]]["pm25"]
            self.assertAlmostEqual(p["rooms"][z], round(min(1, max(0, (zr[z]["pm25"] - lo) / (hi - lo))), 3), places=6)
        # people layer still mounted beside it while the simulation runs
        names = sorted(e.proto.component_name for e in at.get("bidi_component"))
        self.assertEqual("ace_people" in names, sim_on)
        # overview: unmounted; back to zones: mounted again (toggle remembered)
        at.radio(key="nav").set_value("overview").run()
        self.assertEqual(self.dust_components(at), [])
        self.assertIs(at.session_state["dust_storm_on"], True)
        at.radio(key="nav").set_value("zones").run()
        self.assertEqual(len(self.dust_components(at)), 1)
        at.toggle(key="dust_storm_on").set_value(False).run()
        self.assertFalse(at.exception, at.exception)
        self.assertEqual(self.dust_components(at), [])

    def test_on_off_sim_off(self):
        self._on_off(False)

    def test_on_off_sim_on(self):
        self._on_off(True)

    def test_manual_dust_drives_the_level(self):
        at = self.new_app(live=False)
        at.toggle(key="dust_storm_on").set_value(True).run()
        for level, want in (("Low", 0.2), ("Medium", 0.6), ("Severe", 1.0), ("Low", 0.2)):
            at.select_slider(key="dust_risk_manual").set_value(level).run()
            self.assertFalse(at.exception, at.exception)
            self.assertEqual(self.dust_payload(at)["level"], want, level)

    def test_light_theme_payload(self):
        at = self.new_app()
        at.toggle(key="dust_storm_on").set_value(True).run()
        at.button_group(key="theme").set_value("light").run()
        self.assertFalse(at.exception, at.exception)
        self.assertEqual(self.dust_payload(at)["theme"], "light")

    def test_corrupted_value_recovers(self):
        # Set while the Overview shows: AppTest cannot hold a wrong-typed value for a widget on screen.
        for bad in ("yes", 1, None, [True], {"on": True}, 0.0):
            at = self.new_app()
            at.radio(key="nav").set_value("overview").run()
            at.session_state["dust_storm_on"] = bad
            at.run()
            self.assertFalse(at.exception, (bad, at.exception))
            self.assertIs(at.session_state["dust_storm_on"], False, bad)
            at.radio(key="nav").set_value("zones").run()
            self.assertFalse(at.exception, (bad, at.exception))
            self.assertIs(at.toggle(key="dust_storm_on").value, False, bad)
            self.assertEqual(self.dust_components(at), [], bad)
            at.toggle(key="dust_storm_on").set_value(True).run()
            self.assertFalse(at.exception, (bad, at.exception))
            self.assertEqual(len(self.dust_components(at)), 1)

    def test_kept_while_the_overview_shows(self):
        at = self.new_app()
        at.toggle(key="dust_storm_on").set_value(True).run()
        at.radio(key="nav").set_value("overview").run()
        for _ in range(3):
            at.session_state["_tick_anchor"] -= 5.0
            at.run()
        self.assertIs(at.session_state["dust_storm_on"], True, "not dropped by the widget cleanup")


class TestFuzzWithDustView(AppCase):
    def _fuzz(self, sim_on, seed, n):
        rnd = random.Random(seed)
        at = self.new_app(sim_on=sim_on)
        for i in range(n):
            nav = at.radio(key="nav").value
            action = rnd.choice(["dust", "dust", "zone", "slider", "elapse", "nav", "feed", "theme", "rerun", "people"])
            try:
                if action == "dust" and nav == "zones":
                    at.toggle(key="dust_storm_on").set_value(not at.toggle(key="dust_storm_on").value).run()
                elif action == "zone" and nav == "zones":
                    sb = at.selectbox(key="selected_zone_name")
                    sb.set_value(rnd.choice(sb.options)).run()
                elif action == "slider" and not sim_on:
                    s = at.sidebar.slider[rnd.randrange(4)]
                    s.set_value(rnd.randint(int(s.min), int(s.max))).run()
                elif action == "elapse":
                    at.session_state["_tick_anchor"] -= rnd.choice([2.0, 5.0, 700.0])
                    if sim_on and "people_sim" in at.session_state:
                        at.session_state["people_sim"].last_step_time -= 3.0
                    at.run()
                elif action == "nav":
                    at.radio(key="nav").set_value(rnd.choice(["overview", "zones", "zones"])).run()
                elif action == "feed":
                    self.feed.level = rnd.choice(["Low", "Medium", "Severe"])
                    live_feed._cache.clear()
                    at.run()
                elif action == "theme":
                    at.button_group(key="theme").set_value(rnd.choice(["dark", "light"])).run()
                elif action == "people" and sim_on and nav == "zones":
                    keys = [b.key for b in at.button if b.key in ("sim_pop_plus", "sim_pop_minus")]
                    if keys:
                        b = at.button(key=rnd.choice(keys))
                        (b.click() if not b.disabled else b).run()
                    else:
                        at.run()
                else:
                    at.run()
            except Exception as exc:  # pragma: no cover - reported with context
                self.fail(f"step {i} {action}: {type(exc).__name__}: {exc}")
            self.assertFalse(at.exception, f"step {i} {action}: {at.exception}")
            on = at.session_state["dust_storm_on"]
            self.assertIs(type(on), bool)
            comps = self.dust_components(at)
            view = at.radio(key="nav").value
            self.assertEqual(len(comps), 1 if (on and view == "zones") else 0, f"step {i} {action}")
            if comps:
                p = json.loads(comps[0].proto.json)
                self.assertIn(p["level"], (0.2, 0.6, 1.0))
                self.assertTrue(all(0.0 <= v <= 1.0 for v in p["rooms"].values()))

    def test_fuzz_sim_off(self):
        self._fuzz(False, 21, FUZZ_N // 2)

    def test_fuzz_sim_on(self):
        self._fuzz(True, 22, FUZZ_N - FUZZ_N // 2)


if __name__ == "__main__":
    unittest.main()
