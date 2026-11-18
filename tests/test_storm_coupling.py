"""The "Storm affects air quality" switch: the pure infiltration model (lifted out of app.py with ``ast``:
target mapping, easing per tick, snapping, exposure factors, repair of corrupted values) and whole-app
checks with AppTest: a Severe storm raises the building PM2.5 tick by tick and the HEPA alert follows it
on and off exactly once, a Medium storm crosses PM2.5 35 (source "pm25"), clicks never advance it, the
slider keeps the user's value, switching off decays smoothly, corrupted state recovers, with the switch
off every reading / alert / log entry is the one of the app before this feature (HEAD 7de8969, run from
git when available), and a random-interaction fuzz with the switch, the dust slider, a failing feed,
tickets, theme and view switches (simulation off and on).

The live dust feed is mocked (no network). ACE_STORM_FUZZ_N sets the fuzz length per mode (default 200).
"""

import ast
import math
import os
import random
from unittest import mock
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from streamlit.testing.v1 import AppTest  # noqa: E402

import live_feed  # noqa: E402

live_feed._loaded_mtime = Path(live_feed.__file__).stat().st_mtime  # see test_app_ticks
warnings.filterwarnings("ignore")
FUZZ_N = int(os.environ.get("ACE_STORM_FUZZ_N", "200"))
HEAD_REV = "7de8969"  # the app before this feature

_NAMES = {"ZONES", "ZONE_TYPE_BOUNDS", "STORM_COUPLING", "STORM_EXTRA_MAX", "STORM_EXPOSURE_BY_TYPE",
          "STORM_ZONE_EXPOSURE", "sanitize_storm_extra", "storm_target", "storm_step", "storm_building_add",
          "storm_zone_pm25", "storm_zone_readings", "storm_caption_value"}


def _load() -> dict:
    tree = ast.parse((ROOT / "app.py").read_text(encoding="utf-8"))
    keep = [n for n in tree.body
            if (isinstance(n, ast.FunctionDef) and n.name in _NAMES)
            or (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id in _NAMES for t in n.targets))]
    ns = {"math": math}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "app_extract", "exec"), ns)
    assert _NAMES <= set(ns), _NAMES - set(ns)
    return ns


M = _load()
ZONE_TYPE = {z["id"]: z["type"] for z in M["ZONES"]}


def run_to(extra, target, n):
    seq = [extra]
    for _ in range(n):
        seq.append(M["storm_step"](seq[-1], target))
    return seq


# --------------------------------------------------------------------------- pure model

class TestModel(unittest.TestCase):
    def test_target_mapping(self):
        t = M["storm_target"]
        self.assertEqual((t("Low", True), t("Medium", True), t("Severe", True)), (0.0, 10.0, 30.0))
        for dust in ("Low", "Medium", "Severe"):
            self.assertEqual(t(dust, False), 0.0, "switch off: target 0")
        for bad in (None, "severe", 3, ["Severe"]):
            self.assertEqual(t(bad, True), 0.0)
        for not_true in (1, "yes", None):
            self.assertEqual(t("Severe", not_true), 0.0, "only a real True switches it on")

    def test_first_steps_close_a_twelfth_of_the_gap_rising_a_sixth_falling(self):
        s = M["storm_step"]
        self.assertAlmostEqual(s(0.0, 30.0), 2.5)
        self.assertAlmostEqual(s(2.5, 30.0), 2.5 + 27.5 / 12)
        self.assertAlmostEqual(s(30.0, 0.0), 25.0, msg="a passing storm fades twice as fast as it builds")
        self.assertAlmostEqual(s(30.0, 10.0), 30.0 - 20.0 / 6)

    def test_a_passed_storm_fades_from_view_in_about_two_minutes(self):
        seq = run_to(30.0, 0.0, 60)
        ticks_to_hide = next(i for i, v in enumerate(seq) if M["storm_building_add"](v) < M["STORM_COUPLING"]["show_min"])
        self.assertLessEqual(ticks_to_hide * 5, 120, "the caption chip is gone within 2 minutes of Low")
        self.assertEqual(seq[-1], 0.0)

    def test_rise_reaches_severe_target_bounded_no_overshoot(self):
        seq = run_to(0.0, 30.0, 200)
        self.assertTrue(all(b >= a for a, b in zip(seq, seq[1:])), "monotonic")
        self.assertTrue(all(v <= 30.0 for v in seq), "never overshoots")
        reached = seq.index(30.0)
        self.assertLessEqual(reached, 45, "reaches the Severe target within 45 ticks")
        self.assertGreaterEqual(reached, 25, "slowly (not a jump)")
        self.assertTrue(all(v == 30.0 for v in seq[reached:]), "stays")

    def test_decay_back_to_zero(self):
        seq = run_to(30.0, 0.0, 200)
        self.assertTrue(all(b <= a for a, b in zip(seq, seq[1:])))
        self.assertTrue(all(v >= 0.0 for v in seq))
        self.assertLessEqual(seq.index(0.0), 45)
        med = run_to(30.0, 10.0, 200)                  # Severe -> Medium settles on Medium from above
        self.assertTrue(all(v >= 10.0 for v in med))
        self.assertEqual(med[-1], 10.0)

    def test_snap_and_min_step(self):
        s = M["storm_step"]
        self.assertEqual(s(29.8, 30.0), 30.0)
        self.assertEqual(s(29.75, 30.0), 30.0)
        self.assertEqual(s(0.2, 0.0), 0.0)
        self.assertAlmostEqual(s(29.7, 30.0), 29.95, msg="min step 0.25 when 1/12 of the gap is smaller")
        self.assertAlmostEqual(s(1.0, 0.0), 0.75)
        self.assertEqual(s(0.0, 0.0), 0.0, "off with nothing let in: nothing changes")

    def test_exposure_factors(self):
        exp = M["STORM_ZONE_EXPOSURE"]
        self.assertEqual(set(exp), set(ZONE_TYPE))
        for zid, f in exp.items():
            self.assertEqual(f, {"office": 1.0, "loft": 0.8, "meeting_room": 0.5}[ZONE_TYPE[zid]], zid)
        self.assertEqual(M["STORM_COUPLING"]["building_exposure"], 0.8)
        self.assertAlmostEqual(M["storm_building_add"](30.0), 24.0)
        self.assertEqual(M["storm_building_add"](float("nan")), 0.0)

    def test_corrupted_values_are_repaired(self):
        san = M["sanitize_storm_extra"]
        for bad in (None, "5", True, False, float("nan"), float("inf"), -float("inf"), [3], {}):
            self.assertEqual(san(bad), 0.0, repr(bad))
        self.assertEqual(san(-3), 0.0)
        self.assertEqual(san(1e9), 30.0)
        self.assertEqual(san(12), 12.0)
        self.assertIs(type(san(12)), float)
        self.assertAlmostEqual(M["storm_step"](float("nan"), 30.0), 2.5)
        self.assertAlmostEqual(M["storm_step"](99.0, 30.0), 30.0)

    def test_zone_pm25(self):
        z = M["storm_zone_pm25"]
        self.assertAlmostEqual(z("office_1", "office", 15.0, 30.0), 45.0)
        self.assertAlmostEqual(z("loft", "loft", 22.0, 30.0), 46.0)
        self.assertAlmostEqual(z("meeting_room_4", "meeting_room", 18.0, 30.0), 33.0)
        self.assertEqual(z("office_1", "office", 110.0, 30.0), 120.0, "clipped at 3 x the office bound 40")
        self.assertEqual(z("office_1", "office", 150, 30.0), 150.0, "a value above the cap is kept")
        v = 17
        self.assertIs(z("office_1", "office", v, 0.0), v, "no storm: the value itself")

    def test_zone_readings_never_mutate_the_walk(self):
        zr = {zid: {"co2": 600.0, "tvoc": 100.0, "pm25": 15.0, "occupancy": 1.0} for zid in ZONE_TYPE}
        self.assertIs(M["storm_zone_readings"](zr, 0.0), zr)
        self.assertIs(M["storm_zone_readings"](zr, "bad"), zr)
        out = M["storm_zone_readings"](zr, 10.0)
        self.assertTrue(all(r["pm25"] == 15.0 for r in zr.values()), "input untouched")
        self.assertAlmostEqual(out["office_3"]["pm25"], 25.0)
        self.assertAlmostEqual(out["meeting_room_1"]["pm25"], 20.0)
        self.assertEqual(out["loft"]["co2"], 600.0)

    def test_caption_value(self):
        c = M["storm_caption_value"]
        self.assertIsNone(c(0.0))
        self.assertIsNone(c(0.49))
        self.assertEqual(c(0.5), "+1")
        self.assertEqual(c(17.6), "+18")
        self.assertEqual(c(24.0), "+24")
        self.assertIsNone(c(float("nan")))
        self.assertIsNone(c("3"))


# --------------------------------------------------------------------------- AppTest helpers

def severe_feed():
    return live_feed.DustConditions(
        level="Severe", reason="dust 400 µg/m³ ≥ 300", dust=400.0, pm10=600.0, visibility_m=900.0, wind_kmh=30.0,
        gust_kmh=60.0, observed="2026-11-17T10:00", fetched_at=time.time())


class Feed:
    def __init__(self):
        self.calls, self.fail = 0, False

    def __call__(self, lat, lon):
        self.calls += 1
        if self.fail:
            raise live_feed.LiveFeedError("feed unreachable (test)")
        return severe_feed()


class MockedFeed(unittest.TestCase):
    def setUp(self):
        # time.time() only moves when a test moves it (tick() shifts the stored anchors), so a slow machine
        # cannot let a real 5 s tick fire in the middle of a "clicks do not tick" step.
        _t = time.time()
        _p = mock.patch("time.time", lambda: _t)
        _p.start()
        self.addCleanup(_p.stop)
        self._fetch = live_feed.fetch_conditions
        self.feed = Feed()
        live_feed.fetch_conditions = self.feed
        live_feed._cache.clear()
        live_feed._failed_until.clear()

    def tearDown(self):
        live_feed.fetch_conditions = self._fetch
        live_feed._cache.clear()
        live_feed._failed_until.clear()


def new_app(path=None, live=False) -> AppTest:
    at = AppTest.from_file(str(path or ROOT / "app.py"), default_timeout=60)
    at.session_state["live_dust_on"] = live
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


def elapse(at, seconds: float) -> None:
    a = at.session_state["_tick_anchor"]
    if isinstance(a, float):
        at.session_state["_tick_anchor"] = a - seconds
    if "people_sim" in at.session_state:
        sim = at.session_state["people_sim"]
        if isinstance(getattr(sim, "last_step_time", None), float):
            sim.last_step_time -= seconds


def fresh(at) -> None:
    at.session_state["_tick_anchor"] = time.time()
    if "people_sim" in at.session_state:
        sim = at.session_state["people_sim"]
        if isinstance(getattr(sim, "last_step_time", None), float):
            sim.last_step_time = time.time()


def tick(at):
    elapse(at, 5.0)
    at.run()
    assert not at.exception, at.exception


def zones_view(at):
    at.radio(key="nav").set_value("zones").run()
    assert not at.exception, at.exception


def slider(at, label_part):
    return next(s for s in at.sidebar.slider if label_part in s.label)


def storm_chip(text: str) -> str:
    return f'{text} <span style="text-transform:none">µg/m³</span> FROM DUST STORM</span>'


def building_pm(at) -> float:
    return float(at.session_state["history"]["pm25"].iloc[-1])


def hepa_records(at):
    log = at.session_state["action_log"]
    on = [e for e in log if e["label"] == "Pre-Emptive HEPA Filter Replacement Required"]
    off = [e for e in log if e["label"] == "Pre-Emptive HEPA Filter Replacement Required — Cleared"]
    return on, off


def storm_on(at, dust="Severe"):
    zones_view(at)
    at.sidebar.select_slider(key="dust_risk_manual").set_value(dust).run()
    at.toggle(key="storm_couples_on").set_value(True).run()
    assert not at.exception, at.exception


# --------------------------------------------------------------------------- scenarios

class TestStormInTheApp(MockedFeed):
    def test_severe_storm_raises_pm25_and_hepa_follows_once(self):
        at = new_app()
        storm_on(at, "Severe")
        self.assertEqual(at.session_state["storm_extra"], 0.0, "switching on is a click, not a tick")
        seen, hepa_on = [building_pm(at)], []
        for i in range(45):
            tick(at)
            seen.append(building_pm(at))
            hepa_on.append("hepa_filter" in at.session_state["active_alerts"])
            self.assertEqual(slider(at, "PM2.5").value, 20, "the slider keeps the user's value")
            if i == 20:                                   # clicks between ticks never advance it
                extra, n = at.session_state["storm_extra"], len(at.session_state["history"])
                at.button_group(key="theme").set_value("light").run()
                at.radio(key="nav").set_value("overview").run()
                at.button(key="clkbtn_tile_ov_sbs").click().run()
                at.radio(key="nav").set_value("zones").run()
                at.selectbox(key="selected_zone_name").set_value("The Loft").run()
                at.button_group(key="theme").set_value("dark").run()
                self.assertEqual(at.session_state["storm_extra"], extra)
                self.assertEqual(len(at.session_state["history"]), n)
                self.assertTrue(at.toggle(key="storm_couples_on").value, "persists across views")
        self.assertTrue(all(b >= a for a, b in zip(seen, seen[1:])), seen)
        self.assertAlmostEqual(seen[-1], 44.0, msg="20 + 0.8 x 30")
        on, off = hepa_records(at)
        self.assertEqual(len(on), 1, "one activation, no flapping")
        self.assertEqual(off, [])
        first = hepa_on.index(True)
        self.assertTrue(all(hepa_on[first:]), "stays on")
        self.assertIn("(Trigger: PM2.5 rising under Severe dust)", on[0]["command"])
        self.assertEqual(at.session_state["hepa_source"], "both", "PM2.5 > 35 joined the dust trend")
        self.assertIn("+24 µg/m³", " ".join(c.value for c in at.main.caption))
        self.assertIn(storm_chip("+24"), html_bodies(at), "the Loft's telemetry chip: 0.8 x 30")
        zr = at.session_state["zone_readings"]
        self.assertTrue(all(r["pm25"] <= {"office": 40, "loft": 60, "meeting_room": 50}[ZONE_TYPE[z]]
                            for z, r in zr.items()), "the walk state never takes the storm")

        # the storm ends: it decays, the alert clears exactly once (on the first tick under 32)
        at.sidebar.select_slider(key="dust_risk_manual").set_value("Low").run()
        seen = [building_pm(at)]
        for _ in range(45):
            tick(at)
            pm = building_pm(at)
            seen.append(pm)
            active = "hepa_filter" in at.session_state["active_alerts"]
            self.assertEqual(active, pm >= 32, pm)
        self.assertTrue(all(b <= a for a, b in zip(seen, seen[1:])), seen)
        self.assertEqual(seen[-1], 20.0)
        self.assertEqual(at.session_state["storm_extra"], 0.0)
        on, off = hepa_records(at)
        self.assertEqual((len(on), len(off)), (1, 1))
        self.assertIn("Cleared: PM2.5", off[0]["command"])
        self.assertNotIn("FROM DUST STORM", html_bodies(at))
        self.assertEqual(at.session_state["sim_invariant_failures"], 0)

    def test_medium_storm_crosses_35_with_source_pm25(self):
        at = new_app()
        zones_view(at)
        slider(at, "PM2.5").set_value(30).run()
        storm_on(at, "Medium")
        crossed = None
        for i in range(60):
            tick(at)
            pm = building_pm(at)
            if crossed is None and pm > 35:
                crossed = pm
            self.assertEqual("hepa_filter" in at.session_state["active_alerts"], crossed is not None, (i, pm))
        self.assertIsNotNone(crossed)
        self.assertAlmostEqual(building_pm(at), 38.0)
        on, _ = hepa_records(at)
        self.assertEqual(len(on), 1)
        self.assertEqual(at.session_state["hepa_source"], "pm25")
        num = f"{crossed:.1f}".removesuffix(".0")
        self.assertTrue(on[0]["command"].endswith(f"(Trigger: PM2.5 {num} > 35)"), on[0]["command"])
        at.sidebar.select_slider(key="dust_risk_manual").set_value("Low").run()
        for _ in range(40):
            tick(at)
            self.assertEqual("hepa_filter" in at.session_state["active_alerts"], building_pm(at) >= 32)
        self.assertEqual([len(x) for x in hepa_records(at)], [1, 1])
        self.assertEqual(slider(at, "PM2.5").value, 30)

    def test_switch_off_mid_storm_decays_smoothly_and_overview_shows_it(self):
        at = new_app()
        storm_on(at, "Severe")
        for _ in range(15):
            tick(at)
        at.radio(key="nav").set_value("overview").run()   # the switch is not rendered here: it persists
        tick(at)
        self.assertTrue(at.session_state["storm_couples_on"])
        add = 0.8 * at.session_state["storm_extra"]
        body = html_bodies(at)
        self.assertEqual(body.count(storm_chip(f"PM2.5 +{round(add)}")), 2, "Building Vitals and Trends headers")
        zones_view(at)
        before = at.session_state["storm_extra"]
        at.toggle(key="storm_couples_on").set_value(False).run()
        self.assertEqual(at.session_state["storm_extra"], before, "switching off does not snap")
        seq = [before]
        for _ in range(60):
            tick(at)
            seq.append(at.session_state["storm_extra"])
        steps = [a - b for a, b in zip(seq, seq[1:])]
        self.assertTrue(all(0 <= d <= max(seq) / 6 + 1e-9 for d in steps), "no jump")
        self.assertEqual(seq[-1], 0.0)
        self.assertEqual(building_pm(at), 20.0)

    def test_storm_works_with_live_feed_and_sim(self):
        at = new_app(live=True)                            # live feed: mocked Severe
        zones_view(at)
        at.toggle(key="sim_on").set_value(True).run()
        at.toggle(key="storm_couples_on").set_value(True).run()
        for _ in range(4):
            at.button(key="sim_pop_plus").click().run()
        for _ in range(12):
            tick(at)
            self.assertFalse(at.exception)
        extra = at.session_state["storm_extra"]
        self.assertGreater(extra, 10.0)
        mirror = html_bodies(at)
        self.assertIn("Live · driven by the simulation", mirror)
        self.assertEqual(at.session_state["sim_invariant_failures"], 0)

    def test_corrupted_state_recovers(self):
        for key, value, want in (("storm_extra", float("nan"), 0.0), ("storm_extra", float("inf"), 0.0),
                                 ("storm_extra", -5, 0.0), ("storm_extra", "x", 0.0), ("storm_extra", None, 0.0),
                                 ("storm_extra", 1e9, 30.0), ("storm_extra", [3], 0.0),
                                 ("storm_couples_on", "yes", False), ("storm_couples_on", 1, False),
                                 ("storm_couples_on", None, False), ("storm_couples_on", [True], False)):
            at = new_app()                                 # on the Overview the toggle is not rendered
            at.session_state[key] = value
            at.run()
            self.assertFalse(at.exception, (key, value, at.exception))
            self.assertEqual(at.session_state[key], want, (key, value))
            tick(at)
            zones_view(at)
            tick(at)
            self.assertFalse(at.exception, (key, value, at.exception))


# --------------------------------------------------------------------------- switch off == before

def _head_app_dir():
    """HEAD's app.py in a temporary folder (with links to the component folders and the logo), or None
    when git or the revision is not available."""
    try:
        src = subprocess.run(["git", "show", f"{HEAD_REV}:app.py"], cwd=ROOT, capture_output=True, check=True,
                             timeout=20).stdout
    except Exception:
        return None
    d = Path(tempfile.mkdtemp(prefix="ace_head_"))
    (d / "app.py").write_bytes(src)
    for name in ("people_layer", "dust_layer", "medad-tech-logo.png"):
        if (ROOT / name).exists():
            os.symlink(ROOT / name, d / name)
    return d


def fingerprint(at) -> tuple:
    ss = at.session_state
    h = ss["history"]
    rows = tuple(tuple(round(float(h[c].iloc[i]), 9) for c in ("co2", "tvoc", "pm25", "occupancy", "bpi",
                                                                 "health_rating", "sbs_risk_score"))
                 for i in range(len(h)))
    zones = tuple((z, tuple(round(float(r[f]), 9) for f in ("co2", "tvoc", "pm25", "occupancy")))
                  for z, r in sorted(ss["zone_readings"].items()))
    log = tuple((e["severity"], e["label"], e["command"], e.get("zone")) for e in ss["action_log"])
    return (ss["tick"], rows, zones, tuple(sorted(ss["active_alerts"])), ss["hepa_source"], ss["hepa_dwell"],
            ss["hepa_quiet"], tuple(sorted(ss["alert_severity"].items())), ss["sbs_alert_band"], log,
            tuple(sorted(ss["clean_gate_armed"])), ss["sim_invariant_failures"])


class _FrozenClock:
    """time.time() that only moves when the script says so, so two runs of the same script see the same
    elapsed time (real jitter between reruns would otherwise add an extra simulation step to one of them)."""

    def __init__(self):
        self.t = time.time()

    def __call__(self):
        return self.t


def scripted_run(path, seed: int, sim: bool, steps: int, touch_key: bool) -> list:
    clk = _FrozenClock()
    with mock.patch("time.time", clk):
        return _scripted_run(path, seed, sim, steps, touch_key, clk)


def _scripted_run(path, seed: int, sim: bool, steps: int, touch_key: bool, clk) -> list:
    """The same `steps` interactions (ticks, sliders, dust, views, theme, zones, drive, tickets, people)
    on the app at `path`; the fingerprint after each. `touch_key` sets the new switch off explicitly."""
    rnd = random.Random(seed)
    at = new_app(path)
    if touch_key:
        at.session_state["storm_couples_on"] = False
        at.session_state["storm_extra"] = 0.0
        at.run()
    if sim:
        at.toggle(key="sim_on").set_value(True).run()
    out = [fingerprint(at)]
    for _ in range(steps):
        nav = at.radio(key="nav").value
        a = rnd.choice(["tick", "tick", "tick", "slider", "dust", "nav", "theme", "zone", "drive", "ticket",
                        "people"])
        if a == "tick":
            clk.t += 5.0
            at.run()
        elif a == "slider" and not sim:
            s = at.sidebar.slider[rnd.randrange(4)]
            s.set_value(rnd.randint(int(s.min), int(s.max))).run()
        elif a == "dust":
            at.sidebar.select_slider(key="dust_risk_manual").set_value(rnd.choice(["Low", "Medium", "Severe"])).run()
        elif a == "nav":
            at.radio(key="nav").set_value(rnd.choice(["overview", "zones"])).run()
        elif a == "theme":
            at.button_group(key="theme").set_value(rnd.choice(["light", "dark"])).run()
        elif a == "zone" and nav == "zones":
            at.selectbox(key="selected_zone_name").set_value(rnd.choice(at.selectbox(key="selected_zone_name").options)).run()
        elif a == "drive" and nav == "zones" and not sim:
            at.toggle(key="drive_with_sidebar").set_value(rnd.random() < 0.5).run()
        elif a == "ticket" and nav == "zones":
            b = at.button(key=rnd.choice(["btn_air_filter", "btn_recalibrate"]))
            (b.click() if not b.disabled else at).run()
        elif a == "people" and sim and nav == "zones":
            at.button(key="sim_pop_plus").click().run()
        else:
            at.run()
        assert not at.exception, at.exception
        out.append(fingerprint(at))
    return out


class TestSwitchOffIsUnchanged(MockedFeed):
    STEPS = 110

    def _compare(self, sim: bool, seed: int):
        base = scripted_run(None, seed, sim, self.STEPS, touch_key=False)
        explicit = scripted_run(None, seed, sim, self.STEPS, touch_key=True)
        self.assertEqual(len(base), self.STEPS + 1)
        for i, (a, b) in enumerate(zip(base, explicit)):
            self.assertEqual(a, b, f"step {i}: switch explicitly off differs from never set")
        self.assertGreater(base[-1][0], 30, "enough ticks ran")
        head = _head_app_dir()
        if head is None:
            self.skipTest("git / HEAD revision unavailable: compared with the key never set only")
        try:
            old = scripted_run(head / "app.py", seed, sim, self.STEPS, touch_key=False)
        finally:
            shutil.rmtree(head, ignore_errors=True)
        for i, (a, b) in enumerate(zip(base, old)):
            self.assertEqual(a, b, f"step {i}: differs from {HEAD_REV}")

    def test_off_equals_head_sim_off(self):
        self._compare(False, 31)

    def test_off_equals_head_sim_on(self):
        self._compare(True, 32)


# --------------------------------------------------------------------------- fuzz

class TestStormFuzz(MockedFeed):
    def _fuzz(self, sim_on: bool, seed: int):
        rnd = random.Random(seed)
        at = new_app(live=True)
        if sim_on:
            at.toggle(key="sim_on").set_value(True).run()
        zones_view(at)
        for i in range(FUZZ_N):
            nav = at.radio(key="nav").value
            action = rnd.choice(["storm", "storm", "dust", "dust", "elapse", "elapse", "elapse", "feed", "live",
                                 "ticket", "theme", "nav", "zone", "people", "slider", "rerun"])
            if action != "elapse":
                fresh(at)
            n_before, extra_before = len(at.session_state["history"]), at.session_state["storm_extra"]
            tick_before = at.session_state["tick"]
            try:
                if action == "storm" and nav == "zones":
                    at.toggle(key="storm_couples_on").set_value(rnd.random() < 0.6).run()
                elif action == "dust" and not at.session_state["live_dust_on"]:
                    at.sidebar.select_slider(key="dust_risk_manual").set_value(rnd.choice(["Low", "Medium", "Severe"])).run()
                elif action == "elapse":
                    elapse(at, rnd.choice([2.0, 5.0, 5.0, 700.0]))
                    at.run()
                elif action == "feed":
                    self.feed.fail = rnd.random() < 0.6
                    if rnd.random() < 0.5:
                        live_feed._failed_until.clear()
                    at.run()
                elif action == "live":
                    at.toggle(key="live_dust_on").set_value(rnd.random() < 0.5).run()
                elif action == "ticket" and nav == "zones":
                    b = at.button(key=rnd.choice(["btn_air_filter", "btn_recalibrate", "btn_dispatch_cleaners"]))
                    (b.click() if not b.disabled else at).run()
                elif action == "theme":
                    at.button_group(key="theme").set_value(rnd.choice(["light", "dark"])).run()
                elif action == "nav":
                    at.radio(key="nav").set_value(rnd.choice(["overview", "zones", "zones"])).run()
                elif action == "zone" and nav == "zones":
                    at.selectbox(key="selected_zone_name").set_value(rnd.choice(at.selectbox(key="selected_zone_name").options)).run()
                elif action == "people" and sim_on and nav == "zones":
                    b = at.button(key=rnd.choice(["sim_pop_plus", "sim_pop_plus", "sim_pop_minus"]))
                    (b.click() if not b.disabled else at).run()
                elif action == "slider" and not sim_on:
                    s = at.sidebar.slider[rnd.randrange(4)]
                    s.set_value(rnd.randint(int(s.min), int(s.max))).run()
                else:
                    at.run()
            except Exception as exc:  # pragma: no cover - reported with context
                self.fail(f"step {i} {action}: {type(exc).__name__}: {exc}")
            self.assertFalse(at.exception, f"step {i} {action}: {at.exception}")
            ss = at.session_state
            self.assertEqual(ss["sim_invariant_failures"], 0, (i, action, ss["sim_invariant_last"] if "sim_invariant_last" in ss else None))
            extra = ss["storm_extra"]
            self.assertTrue(0.0 <= extra <= 30.0, extra)
            if ss["tick"] == tick_before:
                self.assertEqual(extra, extra_before, f"step {i} {action}: moved without a tick")
            else:
                self.assertLessEqual(abs(extra - extra_before), 5.0 + 1e-9, "at most one eased step per tick")
            self.assertGreaterEqual(len(ss["history"]), min(n_before, 200))
        self.assertGreater(at.session_state["tick"], 10)

    def test_fuzz_sim_off(self):
        self._fuzz(False, 41)

    def test_fuzz_sim_on(self):
        self._fuzz(True, 42)


if __name__ == "__main__":
    unittest.main()
