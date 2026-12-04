"""Pure logic added for the second stress-test round: the sidebar drive bound to one zone and the eased
release (G), manager tickets and the cleaning-gate hysteresis (H), the held ("stale") live dust reading
and the feed's refresh / back-off (J), and the ?view= URL value (M).

app.py is never imported (it is a Streamlit script); the pure pieces are lifted out of it with ``ast``
like tests/test_state_machines.py does. live_feed is imported, with its network call and clock faked.
"""

import ast
import dataclasses
import math
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import live_feed  # noqa: E402

_NAMES = {
    "ZONES", "ZONE_TYPE_BOUNDS", "ZONE_TYPE_BASELINE", "ZONE_CLEANING_THRESHOLD", "_ZONE_STEP_SIGMA",
    "simulate_zone_step", "_ZONE_FIELDS", "DRIVE_RELEASE_SIGMAS", "resolve_drive_zone", "driven_zone_reading",
    "ease_into_bounds", "step_zone", "TICKET_KINDS", "TICKET_SPECS", "ticket_id", "TICKET_RESOLVE_GUARD_S",
    "sanitize_open_tickets", "sanitize_ticket_seq", "open_ticket_no", "ticket_click", "ticket_log_record",
    "CLEAN_GATE_RELEASE", "clean_gate_release_level", "cleaning_gate", "DUST_STALE_MAX_S", "_DUST_LEVELS",
    "_coords_key", "sanitize_dust_memory", "resolve_live_dust", "age_text", "view_query_value",
}


def _load() -> dict:
    tree = ast.parse((ROOT / "app.py").read_text(encoding="utf-8"))
    keep = [n for n in tree.body
            if (isinstance(n, ast.FunctionDef) and n.name in _NAMES)
            or (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id in _NAMES for t in n.targets))]
    ns = {"np": np, "math": math}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "app_extract", "exec"), ns)
    missing = _NAMES - set(ns)
    assert not missing, missing
    return ns


APP = _load()
ZONE_IDS = [z["id"] for z in APP["ZONES"]]
BOUNDS = APP["ZONE_TYPE_BOUNDS"]
SIGMA = APP["_ZONE_STEP_SIGMA"]


# --------------------------------------------------------------------------- G: drive one zone

class TestDriveZone(unittest.TestCase):
    def test_captured_on_switch_on_and_kept_while_selection_changes(self):
        f = APP["resolve_drive_zone"]
        z = f(True, None, "office_1", ZONE_IDS)                   # the run that switches it on
        self.assertEqual(z, "office_1")
        for sel in ("office_3", "loft", "meeting_room_6"):        # user clicks through other rooms
            z = f(True, z, sel, ZONE_IDS)
            self.assertEqual(z, "office_1")
        self.assertIsNone(f(False, z, "loft", ZONE_IDS))          # switched off: released
        self.assertEqual(f(True, None, "loft", ZONE_IDS), "loft")  # on again: the zone selected now

    def test_corrupted_values(self):
        f = APP["resolve_drive_zone"]
        for bad in ("bogus", 5, None, ["office_1"], {"a": 1}):
            self.assertEqual(f(True, bad, "office_2", ZONE_IDS), "office_2", bad)
        for on in ("yes", 1, None):                                # only a real True drives
            self.assertIsNone(f(on, "office_1", "office_2", ZONE_IDS))
        self.assertIsNone(f(True, None, "nowhere", ZONE_IDS))

    def test_driven_occupancy_is_capped_at_the_room_capacity(self):
        f = APP["driven_zone_reading"]
        for ztype, cap in (("office", 8), ("meeting_room", 12), ("loft", 45)):
            r = f(ztype, 2000, 900, 140, 150)
            self.assertEqual(r["occupancy"], cap)
            self.assertEqual((r["co2"], r["tvoc"], r["pm25"]), (2000.0, 900.0, 140.0), "air spikes are kept")
            self.assertEqual(f(ztype, 650, 150, 20, -3)["occupancy"], 0)
            self.assertEqual(f(ztype, 650, 150, 20, 5)["occupancy"], 5)


class TestEasedRelease(unittest.TestCase):
    def test_ease_moves_at_most_three_sigma_and_never_past_the_bound(self):
        ease = APP["ease_into_bounds"]
        r = {"co2": 2000.0, "tvoc": 1000.0, "pm25": 0.0, "occupancy": 5.0}
        out = ease("office", r)
        self.assertEqual(out["co2"], 2000.0 - 3 * SIGMA["co2"])
        self.assertEqual(out["tvoc"], 1000.0 - 3 * SIGMA["tvoc"])
        self.assertEqual(out["pm25"], min(BOUNDS["office"]["pm25"][0], 0 + 3 * SIGMA["pm25"]))
        self.assertEqual(out["occupancy"], 5.0, "in-bounds values are untouched")
        near = ease("office", {"co2": 1210.0, "tvoc": 100.0, "pm25": 10.0, "occupancy": 1.0})
        self.assertEqual(near["co2"], 1200.0, "lands exactly on the bound, not past it")
        self.assertEqual(r["co2"], 2000.0, "input not mutated")

    def test_released_zone_eases_down_tick_by_tick(self):
        step = APP["step_zone"]
        rng = np.random.default_rng(3)
        r = {"co2": 2000.0, "tvoc": 150.0, "pm25": 20.0, "occupancy": 8.0}
        seen = [r["co2"]]
        for _ in range(40):
            r = step("office", r, rng)
            seen.append(r["co2"])
        drops = [a - b for a, b in zip(seen, seen[1:]) if a > BOUNDS["office"]["co2"][1]]
        self.assertTrue(drops)
        self.assertTrue(all(0 < d <= 3 * SIGMA["co2"] + 1e-9 for d in drops), drops)
        self.assertLessEqual(seen[-1], BOUNDS["office"]["co2"][1], "back inside within 40 ticks")
        self.assertNotEqual(seen[1], 1200.0, "no snap to the bound on the first tick")

    def test_in_bounds_zones_step_exactly_like_simulate_zone_step(self):
        """step_zone draws the same random numbers and, for in-bounds readings, returns exactly the engine's
        result, so with no zone released the zone simulation is unchanged."""
        for ztype in BOUNDS:
            prev = dict(APP["ZONE_TYPE_BASELINE"][ztype])
            a = APP["step_zone"](ztype, prev, np.random.default_rng(7))
            b = APP["simulate_zone_step"](ztype, prev, np.random.default_rng(7))
            self.assertEqual(a, b)
        # and the random stream after a released zone is the same as after a normal one
        rng_a, rng_b = np.random.default_rng(9), np.random.default_rng(9)
        APP["step_zone"]("office", {"co2": 2000.0, "tvoc": 150.0, "pm25": 20.0, "occupancy": 3.0}, rng_a)
        APP["simulate_zone_step"]("office", {"co2": 2000.0, "tvoc": 150.0, "pm25": 20.0, "occupancy": 3.0}, rng_b)
        self.assertEqual(rng_a.normal(), rng_b.normal())


# --------------------------------------------------------------------------- H: tickets and the gate

class TestTickets(unittest.TestCase):
    def setUp(self):
        self.click = APP["ticket_click"]

    def test_issue_once_then_resolve(self):
        t, seq, ev = self.click({}, 0, "office_1", "filter", None, 100.0)
        self.assertEqual((ev, seq), (("issue", 1), 1))
        self.assertEqual(APP["open_ticket_no"](t, "office_1", "filter"), 1)
        # 49 more clicks of the (stale) "Issue" button: nothing
        for i in range(49):
            t2, seq2, ev2 = self.click(t, seq, "office_1", "filter", None, 100.0 + i * 0.01)
            self.assertIsNone(ev2)
            self.assertIs(t2, t)
            self.assertEqual(seq2, 1)
        # "Mark resolved" within the double-click guard: ignored
        _, _, ev = self.click(t, seq, "office_1", "filter", 1, 100.0 + APP["TICKET_RESOLVE_GUARD_S"] / 2)
        self.assertIsNone(ev)
        t, seq, ev = self.click(t, seq, "office_1", "filter", 1, 100.0 + APP["TICKET_RESOLVE_GUARD_S"])
        self.assertEqual(ev, ("resolve", 1))
        self.assertEqual(t, {})
        # resolving twice does nothing; issuing again gets the next number
        self.assertIsNone(self.click(t, seq, "office_1", "filter", 1, 500.0)[2])
        t, seq, ev = self.click(t, seq, "office_1", "filter", None, 500.0)
        self.assertEqual(ev, ("issue", 2))

    def test_kinds_and_zones_are_independent(self):
        t, seq = {}, 0
        for zid in ("office_1", "loft"):
            for kind in APP["TICKET_KINDS"]:
                t, seq, ev = self.click(t, seq, zid, kind, None, 0.0)
                self.assertEqual(ev[0], "issue")
        self.assertEqual(seq, 6)
        self.assertEqual(sorted(t), ["loft", "office_1"])
        before = {z: dict(k) for z, k in t.items()}
        t2, _, ev = self.click(t, seq, "loft", "recal", APP["open_ticket_no"](t, "loft", "recal"), 10.0)
        self.assertEqual(ev[0], "resolve")
        self.assertEqual(t, before, "input not mutated")
        self.assertNotIn("recal", t2["loft"])
        self.assertIn("recal", t2["office_1"])

    def test_wrong_number_is_ignored(self):
        t, seq, _ = self.click({}, 4, "office_2", "clean", None, 0.0)
        self.assertIsNone(self.click(t, seq, "office_2", "clean", 99, 50.0)[2])

    def test_records(self):
        rec = APP["ticket_log_record"]
        issue = rec("filter", ("issue", 7), "Office 1", "Requested by Facility Manager", "NOW")
        self.assertEqual(issue["severity"], "elevated")
        self.assertEqual(issue["label"], "Maintenance Ticket — Office 1")
        self.assertIn("New Ticket T-0007", issue["command"])
        self.assertEqual(issue["zone"], "Office 1")
        done = rec("clean", ("resolve", 7), "Loft", "x", "NOW")
        self.assertEqual(done["severity"], "info")
        self.assertEqual(done["label"], "Cleaning Dispatch — Loft — Resolved")
        self.assertIn("Close Ticket T-0007", done["command"])
        self.assertEqual(rec("recal", ("issue", 1), "Z", "d", 0)["severity"], "info")
        self.assertEqual(rec("clean", ("issue", 1), "Z", "d", 0)["severity"], "critical")

    def test_sanitize(self):
        s = APP["sanitize_open_tickets"]
        good = {"office_1": {"filter": {"no": 3, "at": 1.0}}}
        self.assertEqual(s(good, ZONE_IDS), good)
        bad = [None, 5, "x", {"nowhere": {"filter": {"no": 1, "at": 0}}}, {"office_1": {"filter": 3}},
               {"office_1": {"bogus": {"no": 1, "at": 0}}}, {"office_1": {"filter": {"no": 0, "at": 0}}},
               {"office_1": {"filter": {"no": True, "at": 0}}}, {"office_1": {"filter": {"no": 1, "at": float("nan")}}},
               {"office_1": []}]
        for b in bad:
            self.assertEqual(s(b, ZONE_IDS), {}, b)
        seq = APP["sanitize_ticket_seq"]
        self.assertEqual(seq(None, good), 3)
        self.assertEqual(seq(-1, {}), 0)
        self.assertEqual(seq(1, good), 3, "never below an open ticket")
        self.assertEqual(seq(10, good), 10)


class TestCleaningGate(unittest.TestCase):
    def run_gate(self, values, threshold):
        armed, out = False, []
        for v in values:
            armed = APP["cleaning_gate"](armed, v, threshold)
            out.append(armed)
        return out

    def test_baseline_threshold_hysteresis(self):
        # office threshold 6: armed at 6, held down to 4.8, released below it
        self.assertEqual(APP["clean_gate_release_level"](6), 4.8)
        self.assertEqual(self.run_gate([5.9, 6, 5.5, 5, 4.8, 4.79, 5.9, 6.1], 6),
                         [False, True, True, True, True, False, False, True])

    def test_sim_capacity_minus_one_does_not_flap(self):
        for cap in (2, 3):
            seq = [cap, cap - 1, cap, cap - 1, cap - 1, cap]
            self.assertEqual(self.run_gate(seq, cap), [True] * len(seq), cap)
            self.assertEqual(self.run_gate([cap, cap - 1, 0], cap)[-1], False, "an empty room releases it")

    def test_no_flapping_around_any_threshold(self):
        rng = np.random.default_rng(5)
        for threshold in (6, 8, 30, 2, 3):
            wobble = threshold - 0.5 + rng.uniform(-0.5, 0.5, 200)
            out = self.run_gate(wobble, threshold)
            changes = sum(1 for a, b in zip(out, out[1:]) if a != b)
            self.assertLessEqual(changes, 1, threshold)

    def test_bad_inputs(self):
        for v in (None, "x", float("nan"), float("inf")):
            self.assertFalse(APP["cleaning_gate"](True, v, 6))
        self.assertFalse(APP["cleaning_gate"]("yes", 5.5, 6), "only a real True holds the gate")


# --------------------------------------------------------------------------- J: held dust reading

def cond(level="Severe", fetched_at=0.0, **kw):
    base = dict(level=level, reason="dust 400 µg/m³ ≥ 300", dust=400.0, pm10=600.0, visibility_m=900.0,
                wind_kmh=30.0, gust_kmh=60.0, observed="2026-11-17T10:00", fetched_at=fetched_at)
    base.update(kw)
    return live_feed.DustConditions(**base)


class TestHeldDustReading(unittest.TestCase):
    C = (25.2015, 55.2745)

    def test_live_stale_expired_none(self):
        f, now = APP["resolve_live_dust"], 10_000.0
        fresh = cond(fetched_at=now - 30)
        self.assertEqual(f(fresh, None, self.C, now)[:2], (fresh, "live"))
        mem = {"cond": cond(fetched_at=now - 14 * 60), "coords": self.C, "place": "Medad Holding"}
        used, status, age = f(None, mem, self.C, now)
        self.assertEqual((used.level, status, round(age)), ("Severe", "stale", 840))
        self.assertEqual(APP["age_text"](age), "14 min")
        mem["cond"] = cond(fetched_at=now - APP["DUST_STALE_MAX_S"])
        self.assertEqual(f(None, mem, self.C, now)[1], "stale", "60 min exactly is still held")
        mem["cond"] = cond(fetched_at=now - APP["DUST_STALE_MAX_S"] - 1)
        used, status, _ = f(None, mem, self.C, now)
        self.assertEqual((used, status), (None, "expired"))
        self.assertEqual(f(None, None, self.C, now)[:2], (None, "none"))

    def test_held_reading_belongs_to_its_coordinates(self):
        f, now = APP["resolve_live_dust"], 10_000.0
        mem = {"cond": cond(fetched_at=now - 60), "coords": self.C, "place": "Medad Holding"}
        self.assertEqual(f(None, mem, (24.4539, 54.3773), now)[1], "none", "another site never gets it")
        self.assertEqual(f(None, mem, (25.20154, 55.27449), now)[1], "stale", "same site, rounded to 4 places")

    def test_sanitize_memory(self):
        s = APP["sanitize_dust_memory"]
        ok = {"cond": cond(fetched_at=5.0), "coords": (25.2, 55.3), "place": "X"}
        self.assertEqual(s(ok)["coords"], (25.2, 55.3))
        for bad in (None, 3, "x", {}, dict(ok, cond="x"), dict(ok, coords=None), dict(ok, coords=("a", 1)),
                    dict(ok, place=4), dict(ok, cond=cond(level="Huge")), dict(ok, cond=cond(fetched_at=float("nan")))):
            self.assertIsNone(s(bad), bad)

    def test_age_text(self):
        self.assertEqual(APP["age_text"](0), "<1 min")
        self.assertEqual(APP["age_text"](59), "<1 min")
        self.assertEqual(APP["age_text"](60), "1 min")
        self.assertEqual(APP["age_text"](-5), "<1 min")


class FakeClock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def time(self):
        return self.t

    def monotonic(self):
        return self.t


class TestFeedRefreshAndBackoff(unittest.TestCase):
    """live_feed.cached_conditions refetches once a reading is REFRESH_S old; the app's get_live_dust
    contract (back-off after a failure) is exercised in tests/test_app_flows2.py."""

    def setUp(self):
        self._time, self._fetch = live_feed.time, live_feed.fetch_conditions
        self.clock = FakeClock()
        live_feed.time = self.clock
        self.calls = []
        self.fail = False

        def fake_fetch(lat, lon):
            self.calls.append((lat, lon))
            if self.fail:
                raise live_feed.LiveFeedError("feed unreachable (test)")
            return cond(fetched_at=self.clock.time())
        live_feed.fetch_conditions = fake_fetch
        live_feed._cache.clear()
        live_feed._failed_until.clear()

    def tearDown(self):
        live_feed.time, live_feed.fetch_conditions = self._time, self._fetch
        live_feed._cache.clear()
        live_feed._failed_until.clear()

    def test_reuses_then_refetches_after_ten_minutes(self):
        a = live_feed.cached_conditions(25.2, 55.3)
        self.clock.t += live_feed.REFRESH_S - 1
        self.assertIs(live_feed.cached_conditions(25.2, 55.3), a)
        self.assertEqual(len(self.calls), 1)
        self.clock.t += 1
        b = live_feed.cached_conditions(25.2, 55.3)
        self.assertEqual(len(self.calls), 2)
        self.assertGreater(b.fetched_at, a.fetched_at)

    def test_failure_is_not_cached_and_backoff_lasts_a_minute(self):
        live_feed.cached_conditions(25.2, 55.3)
        self.clock.t += live_feed.REFRESH_S
        self.fail = True
        with self.assertRaises(live_feed.LiveFeedError):
            live_feed.cached_conditions(25.2, 55.3)
        live_feed.note_failure(25.2, 55.3, "feed unreachable (test)")
        self.assertEqual(live_feed.recent_failure(25.2, 55.3), "feed unreachable (test)")
        self.clock.t += live_feed.RETRY_AFTER_FAILURE_S - 1
        self.assertIsNotNone(live_feed.recent_failure(25.2, 55.3))
        self.clock.t += 1
        self.assertIsNone(live_feed.recent_failure(25.2, 55.3))
        self.fail = False
        live_feed.cached_conditions(25.2, 55.3)
        self.assertEqual(len(self.calls), 3)

    def test_cache_is_bounded(self):
        for i in range(live_feed.CACHE_MAX + 5):
            self.clock.t += 1
            live_feed.cached_conditions(10.0 + i, 20.0)
        self.assertEqual(len(live_feed._cache), live_feed.CACHE_MAX)
        self.assertNotIn((10.0, 20.0), live_feed._cache, "the oldest reading went first")


# --------------------------------------------------------------------------- M: ?view=

class TestViewQuery(unittest.TestCase):
    def test_values(self):
        self.assertEqual(APP["view_query_value"]("zones"), "zones")
        self.assertEqual(APP["view_query_value"]("docs"), "docs")
        self.assertIsNone(APP["view_query_value"]("overview"))
        self.assertIsNone(APP["view_query_value"]("bogus"))
        self.assertIsNone(APP["view_query_value"](None))


if __name__ == "__main__":
    unittest.main()
