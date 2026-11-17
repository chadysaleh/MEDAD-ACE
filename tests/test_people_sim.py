"""Tests for people_sim.py. Run from the project root:

    .venv/bin/python -m unittest discover -s tests -v

app.py is never imported (that would run the whole Streamlit script); the
constants and score functions the tests need are lifted out of it with ``ast``.
"""

import ast
import copy
import json
import random
import re
import subprocess
import sys
import unittest
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import people_sim as ps  # noqa: E402

_APP_NAMES = {
    "ZONES", "ZONE_TYPE_BOUNDS", "ZONE_TYPE_BASELINE", "calc_bpi", "calc_sbs_risk_score",
    "_sbs_factor_contributions", "SBS_WEIGHTS", "_DUST_RISK_SCORE", "sbs_risk_band", "THRESHOLDS", "SBS_BAND_RANGES",
}


def _load_app_names() -> dict:
    tree = ast.parse((ROOT / "app.py").read_text(encoding="utf-8"))
    keep = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in _APP_NAMES:
            keep.append(node)
        elif isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in _APP_NAMES for t in node.targets):
            keep.append(node)
    namespace = {"np": np}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "app_extract", "exec"), namespace)
    missing = _APP_NAMES - set(namespace)
    assert not missing, f"could not extract {missing} from app.py"
    return namespace


APP = _load_app_names()
ZONES = APP["ZONES"]
BOUNDS = APP["ZONE_TYPE_BOUNDS"]
BASELINE = APP["ZONE_TYPE_BASELINE"]
ZONE_IDS = [z["id"] for z in ZONES]
ZONE_TYPE = {z["id"]: z["type"] for z in ZONES}
CAP = {z["id"]: ps.SIM_CAPACITY[z["type"]] for z in ZONES}
MAX_POP = 33
PAUSE_LIMIT = 2            # most people allowed to stand in the hallway with nowhere to go
CORRIDOR_LIMIT = 6         # most people in the corridor through the simulation's own moves
AIR = ("co2", "tvoc", "pm25")
PERSON_KEYS = {"id", "zone", "slot", "to", "to_slot", "eta", "look"}
PAYLOAD_KEYS = {"v", "enabled", "tick", "step_ms", "entrance", "caps", "people"}


class QuietRng:
    """Stands in for numpy's Generator with the noise switched off."""

    def normal(self, loc=0.0, scale=1.0):
        return 0.0


class LoudRng:
    """Noise far larger than any bound, alternating sign."""

    def __init__(self):
        self.sign = 1

    def normal(self, loc=0.0, scale=1.0):
        self.sign = -self.sign
        return self.sign * 1e9


def fresh(seed=0):
    return ps.new_state(ZONES, seed=seed)


def filled(n, seed=0):
    state = fresh(seed)
    for _ in range(n):
        assert ps.add_person(state)
    return state


def pausers(state):
    return [p for p in state.people.values() if p.zone == ps.CORRIDOR and p.to is None]


def loads(state):
    """occupants + inbound reservations per zone, computed from the client payload."""
    load = Counter()
    for p in ps.to_client(state)["people"]:
        if p["zone"] != ps.CORRIDOR:
            load[p["zone"]] += 1
        elif p["to"] is not None:
            load[p["to"]] += 1
    return load


def free_zones(state, exclude=()):
    load = loads(state)
    return [z for z in ZONE_IDS if load[z] < CAP[z] and z not in exclude]


def full_zones(state):
    load = loads(state)
    return [z for z in ZONE_IDS if load[z] >= CAP[z]]


def assert_consistent(test, state, seen_ids=None):
    """The contract invariant, checked independently of people_sim.check_invariant."""
    ps.check_invariant(state)
    payload = ps.to_client(state)
    people = payload["people"]
    ids = [p["id"] for p in people]
    test.assertEqual(ids, sorted(set(ids)), "ids must be unique and sorted")
    occ, inbound, places = Counter(), Counter(), set()
    corridor = 0
    for p in people:
        test.assertGreaterEqual(p["id"], 1)
        if p["zone"] == ps.CORRIDOR:
            corridor += 1
            test.assertEqual(p["slot"], -1)
            if p["to"] is None:
                test.assertEqual((p["to_slot"], p["eta"]), (-1, 0))
            else:
                test.assertIn(p["to"], CAP)
                test.assertTrue(1 <= p["eta"] <= 3, f"walk eta {p['eta']}")
                test.assertTrue(0 <= p["to_slot"] < CAP[p["to"]])
                inbound[p["to"]] += 1
                place = (p["to"], p["to_slot"])
                test.assertNotIn(place, places, "slot reserved or taken twice")
                places.add(place)
        else:
            test.assertIn(p["zone"], CAP)
            test.assertTrue(0 <= p["slot"] < CAP[p["zone"]])
            test.assertEqual((p["to"], p["to_slot"], p["eta"]), (None, -1, 0))
            occ[p["zone"]] += 1
            place = (p["zone"], p["slot"])
            test.assertNotIn(place, places, "slot reserved or taken twice")
            places.add(place)
    for zid in ZONE_IDS:
        test.assertLessEqual(occ[zid] + inbound[zid], CAP[zid], f"{zid} over capacity")
    test.assertEqual(sum(occ.values()) + corridor, ps.population(state))
    test.assertEqual(dict(ps.occupancy(state)), {z: occ[z] for z in ZONE_IDS})
    test.assertEqual(ps.corridor_count(state), corridor)
    test.assertLessEqual(ps.population(state), MAX_POP)
    test.assertLessEqual(len(pausers(state)), PAUSE_LIMIT)
    test.assertLessEqual(len(state.seen_events), ps.SEEN_EVENTS_MAX)
    if seen_ids is not None:
        # ids never reused: anything new must be above every id ever seen.
        new = set(ids) - seen_ids["all"]
        if new:
            test.assertGreater(min(new), seen_ids["max"], "an id was reused")
            seen_ids["max"] = max(new)
            seen_ids["all"] |= new


BAD_EVENTS = [
    None, 7, "move", [], ["move", 1, "loft", 0, "c"], {},
    {"type": "move", "id": 1, "to": "loft", "seq": 1},                                  # no cid
    {"type": "move", "id": 1, "to": "loft", "cid": "c"},                                # no seq
    {"type": "move", "id": 1, "seq": 1, "cid": "c"},                                    # no to
    {"type": "move", "to": "loft", "seq": 1, "cid": "c"},                               # no id
    {"id": 1, "to": "loft", "seq": 1, "cid": "c"},                                      # no type
    {"type": "move", "id": 1, "to": "loft", "seq": 1, "cid": "c", "extra": 1},          # extra key
    {"type": "move", "id": 1, "to": "loft", "seq": 1, "cid": "c", "__proto__": {}},
    {"type": "remove", "id": 1, "to": "loft", "seq": 1, "cid": "c"},
    {"type": "Move", "id": 1, "to": "loft", "seq": 1, "cid": "c"},
    {"type": 1, "id": 1, "to": "loft", "seq": 1, "cid": "c"},
    {"type": None, "id": 1, "to": "loft", "seq": 1, "cid": "c"},
    {"type": ["move"], "id": 1, "to": "loft", "seq": 1, "cid": "c"},
    {"type": "move", "id": True, "to": "loft", "seq": 1, "cid": "c"},                   # bool as int
    {"type": "move", "id": 1.0, "to": "loft", "seq": 1, "cid": "c"},
    {"type": "move", "id": "1", "to": "loft", "seq": 1, "cid": "c"},
    {"type": "move", "id": None, "to": "loft", "seq": 1, "cid": "c"},
    {"type": "move", "id": [1], "to": "loft", "seq": 1, "cid": "c"},
    {"type": "move", "id": {"a": 1}, "to": "loft", "seq": 1, "cid": "c"},
    {"type": "move", "id": 0, "to": "loft", "seq": 1, "cid": "c"},
    {"type": "move", "id": -1, "to": "loft", "seq": 1, "cid": "c"},
    {"type": "move", "id": 10 ** 30, "to": "loft", "seq": 1, "cid": "c"},               # huge
    {"type": "move", "id": float("nan"), "to": "loft", "seq": 1, "cid": "c"},
    {"type": "move", "id": 9999, "to": "loft", "seq": 1, "cid": "c"},                   # no such person
    {"type": "move", "id": 1, "to": None, "seq": 1, "cid": "c"},
    {"type": "move", "id": 1, "to": 3, "seq": 1, "cid": "c"},
    {"type": "move", "id": 1, "to": ["loft"], "seq": 1, "cid": "c"},
    {"type": "move", "id": 1, "to": "corridor", "seq": 1, "cid": "c"},
    {"type": "move", "id": 1, "to": "office_7", "seq": 1, "cid": "c"},
    {"type": "move", "id": 1, "to": "", "seq": 1, "cid": "c"},
    {"type": "move", "id": 1, "to": "x" * 100000, "seq": 1, "cid": "c"},
    {"type": "move", "id": 1, "to": "loft", "seq": True, "cid": "c"},
    {"type": "move", "id": 1, "to": "loft", "seq": -1, "cid": "c"},
    {"type": "move", "id": 1, "to": "loft", "seq": 1.5, "cid": "c"},
    {"type": "move", "id": 1, "to": "loft", "seq": "1", "cid": "c"},
    {"type": "move", "id": 1, "to": "loft", "seq": None, "cid": "c"},
    {"type": "move", "id": 1, "to": "loft", "seq": 10 ** 40, "cid": "c"},
    {"type": "move", "id": 1, "to": "loft", "seq": 1, "cid": ""},
    {"type": "move", "id": 1, "to": "loft", "seq": 1, "cid": 5},
    {"type": "move", "id": 1, "to": "loft", "seq": 1, "cid": None},
    {"type": "move", "id": 1, "to": "loft", "seq": 1, "cid": ["c"]},
    {"type": "move", "id": 1, "to": "loft", "seq": 1, "cid": "c" * 5000},
]


# --------------------------------------------------------------------------
# 1. Invariant under long random sequences
# --------------------------------------------------------------------------

class TestInvariantFuzz(unittest.TestCase):
    PROFILES = (
        # step, add, remove, drop, bad drop, event, bad event, repeated event
        (0.42, 0.14, 0.08, 0.12, 0.05, 0.10, 0.05, 0.04),   # balanced
        (0.36, 0.30, 0.02, 0.12, 0.05, 0.08, 0.04, 0.03),   # crowded: sits at or near 33
        (0.20, 0.22, 0.22, 0.14, 0.05, 0.10, 0.04, 0.03),   # churn: constant adds and removes
    )

    def _run(self, seed, ops=500):
        rnd = random.Random(seed)
        state = fresh(seed)
        profile = self.PROFILES[seed % len(self.PROFILES)]
        names = ("step", "add", "remove", "drop", "bad_drop", "event", "bad_event", "repeat")
        seen = {"all": set(), "max": 0}
        sent, seq, peak = [], 0, 0
        for _ in range(ops):
            op = rnd.choices(names, weights=profile)[0]
            pop = ps.population(state)
            ids = list(state.people)
            if op == "step":
                tick = state.tick
                ps.step(state)
                self.assertEqual(state.tick, tick + 1)
                self.assertEqual(ps.population(state), pop)
            elif op == "add":
                self.assertEqual(ps.add_person(state), pop < MAX_POP)
                self.assertEqual(ps.population(state), min(pop + 1, MAX_POP))
            elif op == "remove":
                self.assertEqual(ps.remove_person(state), pop > 0)
                self.assertEqual(ps.population(state), max(pop - 1, 0))
                if ids:
                    self.assertNotIn(max(ids), state.people)
            elif op == "drop" and ids:
                pid, zone = rnd.choice(ids), rnd.choice(ZONE_IDS)
                before = copy.deepcopy(state)
                was_full = zone in full_zones(state) and state.people[pid].to != zone
                same = state.people[pid].zone == zone
                ok, reason = ps.move_person(state, pid, zone)
                if same:
                    self.assertEqual((ok, reason), (True, "same_room"))
                    self.assertEqual(state, before)
                elif was_full:
                    self.assertEqual((ok, reason), (False, "full"))
                    self.assertEqual(state, before)
                else:
                    self.assertEqual((ok, reason), (True, "ok"))
                    self.assertEqual(state.people[pid].zone, zone)
            elif op == "bad_drop":
                before = copy.deepcopy(state)
                bad_id = rnd.choice([0, -3, state.next_id, state.next_id + 50, "1", None, True, 2.0, (1,)])
                bad_zone = rnd.choice(["corridor", "office_0", "", None, 4, "LOFT", ("loft",)])
                if rnd.random() < 0.5 or not ids:
                    result = ps.move_person(state, bad_id, rnd.choice(ZONE_IDS))
                    self.assertEqual(result, (False, "unknown_person"))
                else:
                    result = ps.move_person(state, rnd.choice(ids), bad_zone)
                    self.assertEqual(result, (False, "unknown_zone"))
                self.assertEqual(state, before)
            elif op == "event" and ids:
                seq += 1
                event = {"type": "move", "id": rnd.choice(ids), "to": rnd.choice(ZONE_IDS), "seq": seq, "cid": f"c{seed}"}
                sent.append(dict(event))
                ok, reason = ps.apply_event(state, event)
                self.assertIn(reason, ("ok", "same_room", "full"))
                self.assertEqual(ok, reason != "full")
            elif op == "bad_event":
                before = copy.deepcopy(state.people)
                ok, reason = ps.apply_event(state, copy.deepcopy(rnd.choice(BAD_EVENTS)))
                self.assertFalse(ok)
                self.assertEqual(state.people, before)
            elif op == "repeat" and sent:
                before = copy.deepcopy(state)
                recent = sent[-ps.SEEN_EVENTS_MAX:]
                self.assertEqual(ps.apply_event(state, dict(rnd.choice(recent))), (False, "duplicate"))
                self.assertEqual(state, before)
            assert_consistent(self, state, seen)
            peak = max(peak, ps.population(state))
        return peak

    def test_invariant_holds_across_seeds(self):
        peaks = [self._run(seed) for seed in range(36)]
        # The crowded profile must really reach the full floor, or the test proves little.
        self.assertEqual(max(peaks), MAX_POP)
        self.assertGreaterEqual(sum(1 for p in peaks if p == MAX_POP), 6)

    def test_check_invariant_detects_corruption(self):
        def corrupt(mutate, text):
            state = filled(12, seed=3)
            for _ in range(40):
                ps.step(state)
            mutate(state)
            with self.assertRaises(AssertionError) as caught:
                ps.check_invariant(state)
            self.assertRegex(str(caught.exception), text)

        def in_room(state):
            return next(p for p in state.people.values() if p.zone != ps.CORRIDOR)

        def share_slot(state):
            a = in_room(state)
            b = next(p for p in state.people.values() if p.zone != ps.CORRIDOR and p.id != a.id)
            b.zone, b.slot = a.zone, a.slot

        def overfill(state):
            for i, p in enumerate(list(state.people.values())[:3]):
                p.zone, p.slot, p.to, p.to_slot, p.eta = "office_1", i, None, -1, 0

        corrupt(share_slot, "taken twice")
        corrupt(overfill, "outside office_1|exceeds capacity")
        corrupt(lambda s: setattr(in_room(s), "slot", 7), "outside")
        corrupt(lambda s: setattr(in_room(s), "zone", "office_9"), "unknown zone")
        corrupt(lambda s: setattr(in_room(s), "eta", 2), "still has")
        corrupt(lambda s: setattr(in_room(s), "look", 1), "look")
        corrupt(lambda s: setattr(s, "next_id", 2), "id outside")


# --------------------------------------------------------------------------
# 2. Seeded reproducibility
# --------------------------------------------------------------------------

class TestReproducible(unittest.TestCase):
    @staticmethod
    def _script(seed, perturb_globals=False):
        state = fresh(seed)
        trace = []
        plan = random.Random(99)  # the script of operations is the same for every seed
        for i in range(700):
            if perturb_globals:
                random.seed(i * 7919)
                np.random.seed(i)
            roll = plan.random()
            if roll < 0.12:
                ps.add_person(state)
            elif roll < 0.15:
                ps.remove_person(state)
            elif roll < 0.22 and state.people:
                ps.move_person(state, plan.choice(list(state.people)), plan.choice(ZONE_IDS))
            elif roll < 0.26 and state.people:
                ps.apply_event(state, {"type": "move", "id": plan.choice(list(state.people)),
                                       "to": plan.choice(ZONE_IDS), "seq": i, "cid": "p"})
            else:
                ps.step(state)
            trace.append(json.dumps(ps.to_client(state), sort_keys=True))
        return state, trace

    def test_same_seed_same_states(self):
        a, trace_a = self._script(5)
        b, trace_b = self._script(5, perturb_globals=True)
        self.assertEqual(trace_a, trace_b)
        self.assertEqual(a, b)                     # full state, timers and generator included
        self.assertGreater(len(a.people), 5)

    def test_different_seeds_differ(self):
        traces = [self._script(seed)[1] for seed in (1, 2, 3)]
        self.assertNotEqual(traces[0], traces[1])
        self.assertNotEqual(traces[1], traces[2])
        self.assertNotEqual(traces[0], traces[2])

    def test_engine_has_no_hidden_randomness_or_clock(self):
        source = (ROOT / "people_sim.py").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"^\s*(import|from)\s+(random|time|datetime|secrets|os|uuid)\b", source, re.M))


# --------------------------------------------------------------------------
# 3. Empty floor
# --------------------------------------------------------------------------

class TestEmptyFloor(unittest.TestCase):
    def test_new_state_is_empty_and_steps_are_harmless(self):
        state = fresh(7)
        self.assertEqual(ps.population(state), 0)
        self.assertEqual(ps.max_population(state), MAX_POP)
        self.assertEqual(ps.corridor_count(state), 0)
        self.assertEqual(ps.occupancy(state), {z: 0 for z in ZONE_IDS})
        for _ in range(250):
            ps.step(state)
        self.assertEqual(state.tick, 250)
        self.assertEqual(ps.population(state), 0)
        self.assertFalse(ps.remove_person(state))
        self.assertEqual(ps.move_person(state, 1, "loft"), (False, "unknown_person"))
        payload = ps.to_client(state)
        self.assertEqual(payload["people"], [])
        self.assertEqual(set(payload), PAYLOAD_KEYS)
        self.assertEqual(json.loads(json.dumps(payload)), payload)
        assert_consistent(self, state)

    def test_aggregate_of_empty_floor_is_plain_mean(self):
        readings = {z["id"]: dict(BASELINE[z["type"]]) for z in ZONES}
        agg = ps.building_aggregate(readings, ps.occupancy(fresh()))
        for name in AIR:
            expected = sum(readings[z][name] for z in ZONE_IDS) / 13
            self.assertAlmostEqual(agg[name], expected, places=9)
        self.assertAlmostEqual(agg["co2"], (6 * 600 + 700 + 6 * 650) / 13, places=9)

    def test_empty_room_settles_at_baseline(self):
        for ztype in ("office", "meeting_room", "loft"):
            cap, bounds, base = ps.SIM_CAPACITY[ztype], BOUNDS[ztype], BASELINE[ztype]
            rng = np.random.default_rng(11)
            # From the worst the bounds allow, and from the app's random-walk style reading.
            for start in ({k: bounds[k][1] for k in AIR}, {k: bounds[k][0] for k in AIR}):
                reading = dict(start, occupancy=5.5)
                for _ in range(300):
                    reading = ps.coupled_zone_step(ztype, reading, 0, cap, rng, bounds, base)
                tail = []
                for _ in range(4000):
                    reading = ps.coupled_zone_step(ztype, reading, 0, cap, rng, bounds, base)
                    self.assertEqual(reading["occupancy"], 0.0)
                    tail.append([reading[k] for k in AIR])
                tail = np.array(tail)
                mean, spread = tail.mean(axis=0), tail.std(axis=0)
                # Settles (mean on the baseline) and does not wander (small spread).
                self.assertAlmostEqual(mean[0], base["co2"], delta=2.0)
                self.assertAlmostEqual(mean[1], base["tvoc"], delta=1.5)
                self.assertAlmostEqual(mean[2], base["pm25"], delta=0.2)
                self.assertLess(spread[0], 8.0)
                self.assertLess(spread[1], 4.0)
                self.assertLess(spread[2], 0.6)
                self.assertLess(np.abs(tail[:, 0] - base["co2"]).max(), 25.0)
            # Without noise the baseline is an exact fixed point.
            still = ps.coupled_zone_step(ztype, dict(base), 0, cap, QuietRng(), bounds, base)
            for name in AIR:
                self.assertAlmostEqual(still[name], base[name], places=9)


# --------------------------------------------------------------------------
# 4. Coupled telemetry
# --------------------------------------------------------------------------

class TestCoupledTelemetry(unittest.TestCase):
    CROSS_WINDOW = (15, 30)        # steps for a full room to pass CO2 900 (30 to 60 s)

    @staticmethod
    def _run(ztype, people, steps, rng, start=None):
        cap = ps.SIM_CAPACITY[ztype]
        reading = dict(start if start is not None else BASELINE[ztype])
        series = []
        for _ in range(steps):
            reading = ps.coupled_zone_step(ztype, reading, people, cap, rng, BOUNDS[ztype], BASELINE[ztype])
            series.append(reading)
        return series

    def test_occupancy_is_the_exact_headcount(self):
        rng = np.random.default_rng(0)
        for ztype, cap in ps.SIM_CAPACITY.items():
            for people in range(0, cap + 1):
                out = ps.coupled_zone_step(ztype, dict(BASELINE[ztype]), people, cap, rng, BOUNDS[ztype], BASELINE[ztype])
                self.assertEqual(set(out), {"co2", "tvoc", "pm25", "occupancy"})
                self.assertIs(type(out["occupancy"]), float)
                self.assertEqual(out["occupancy"], float(people))
                for name in AIR:
                    self.assertIs(type(out[name]), float)
        prev = {"co2": 800.0, "tvoc": 200.0, "pm25": 20.0, "occupancy": 3.7}
        out = ps.coupled_zone_step("office", prev, np.int64(2), 2, rng, BOUNDS["office"], BASELINE["office"])
        self.assertEqual(out["occupancy"], 2.0)
        self.assertEqual(prev["occupancy"], 3.7, "prev must not be mutated")

    def test_full_room_worsens_monotonically_in_expectation(self):
        for ztype, cap in ps.SIM_CAPACITY.items():
            series = self._run(ztype, cap, 120, QuietRng())      # noise off = the expected path
            for name in AIR:
                values = [BASELINE[ztype][name]] + [r[name] for r in series]
                self.assertTrue(all(b > a for a, b in zip(values, values[1:])), f"{ztype} {name} not rising")
            # CO2 responds fastest and strongest, TVOC next, PM2.5 weakly
            # (compared as a share of each reading's baseline).
            rise = {n: (series[19][n] - BASELINE[ztype][n]) / BASELINE[ztype][n] for n in AIR}
            self.assertGreater(rise["co2"], rise["tvoc"] * 0.5)
            self.assertGreater(rise["tvoc"], rise["pm25"])
            self.assertLess(series[-1]["pm25"], 35.0, "PM2.5 only moves a little")
            # Averaged over noisy runs the same path appears.
            runs = np.array([[r["co2"] for r in self._run(ztype, cap, 60, np.random.default_rng(s))] for s in range(40)])
            mean = runs.mean(axis=0)
            self.assertTrue(all(b > a for a, b in zip(mean[::5], mean[5::5])))

    def test_full_room_crosses_co2_900_in_the_stated_window(self):
        lo, hi = self.CROSS_WINDOW
        for ztype, cap in ps.SIM_CAPACITY.items():
            crossings = []
            for seed in range(60):
                series = self._run(ztype, cap, 80, np.random.default_rng(seed))
                crossings.append(next(i for i, r in enumerate(series, 1) if r["co2"] > 900))
            self.assertGreaterEqual(min(crossings), lo, f"{ztype}: crosses too fast {crossings}")
            self.assertLessEqual(max(crossings), hi, f"{ztype}: crosses too slowly {crossings}")
            print(f"[stat] full {ztype}: CO2 passes 900 after {min(crossings)}-{max(crossings)} steps "
                  f"({min(crossings) * 2}-{max(crossings) * 2} s)", file=sys.stderr)

    def test_bpi_falls_tvoc_follows_and_sbs_stays_low(self):
        for ztype, cap in ps.SIM_CAPACITY.items():
            series = self._run(ztype, cap, 400, np.random.default_rng(4))
            end = series[-1]
            bpi_empty = APP["calc_bpi"](BASELINE[ztype]["co2"])
            bpi_full = APP["calc_bpi"](end["co2"])
            self.assertLess(bpi_full, 85.0)
            self.assertGreater(bpi_empty - bpi_full, 12.0)
            # TVOC passes 300 in a full room, but later than CO2 passes 900.
            co2_at = next(i for i, r in enumerate(series, 1) if r["co2"] > 900)
            tvoc_at = next(i for i, r in enumerate(series, 1) if r["tvoc"] > 300)
            self.assertGreater(tvoc_at, co2_at + 8)
            self.assertLess(tvoc_at, 90)
            sbs = APP["calc_sbs_risk_score"](end["co2"], end["tvoc"], end["pm25"], end["occupancy"], "Low", 3, 3)
            self.assertEqual(APP["sbs_risk_band"](sbs), "Low")
            self.assertLess(sbs, 30.0)
            print(f"[stat] full {ztype} steady: CO2 {end['co2']:.0f} TVOC {end['tvoc']:.0f} PM2.5 {end['pm25']:.1f} "
                  f"BPI {bpi_full:.1f} SBS {sbs:.1f}; TVOC passes 300 after {tvoc_at} steps", file=sys.stderr)
            # Even pinned at the top of the app's bounds, a room cannot leave the Low band
            # with dust Low and flu = sickness = 3.
            top = BOUNDS[ztype]
            worst = APP["calc_sbs_risk_score"](top["co2"][1], top["tvoc"][1], top["pm25"][1], cap, "Low", 3, 3)
            self.assertLess(worst, 40.0)

    def test_more_people_means_worse_air_and_one_person_stays_below_full(self):
        for ztype, cap in ps.SIM_CAPACITY.items():
            steady = []
            for people in range(0, cap + 1):
                series = self._run(ztype, people, 500, np.random.default_rng(people))
                steady.append({n: float(np.mean([r[n] for r in series[-150:]])) for n in AIR})
            for name in AIR:
                values = [s[name] for s in steady]
                self.assertTrue(all(b > a for a, b in zip(values, values[1:])), f"{ztype} {name}: {values}")
            self.assertLess(steady[1]["co2"], 800.0, "one person must not trip the CO2 accent")
            self.assertGreater(steady[cap]["co2"] - steady[1]["co2"], 200.0)
            self.assertGreater(steady[cap]["tvoc"] - steady[1]["tvoc"], 100.0)
            self.assertGreater(steady[cap]["co2"], 950.0)
            # Partly filled rooms keep clear of the 900 threshold instead of flickering around it.
            for people in range(1, cap):
                self.assertLess(steady[people]["co2"], 885.0)
            # Path by path too: one person is below a full room at every step.
            one, full = self._run(ztype, 1, 200, QuietRng()), self._run(ztype, cap, 200, QuietRng())
            for a, b in zip(one, full):
                for name in AIR:
                    self.assertLess(a[name], b[name])
            # More people than the simulation capacity behaves like a full room.
            over = self._run(ztype, cap + 4, 200, QuietRng())[-1]
            for name in AIR:
                self.assertAlmostEqual(over[name], full[-1][name], places=6)
            print(f"[stat] {ztype} steady CO2 by headcount: " + ", ".join(f"{i}: {s['co2']:.0f}" for i, s in enumerate(steady))
                  + " | TVOC: " + ", ".join(f"{i}: {s['tvoc']:.0f}" for i, s in enumerate(steady))
                  + " | PM2.5: " + ", ".join(f"{i}: {s['pm25']:.1f}" for i, s in enumerate(steady)), file=sys.stderr)

    def test_emptied_room_recovers_to_baseline(self):
        for ztype, cap in ps.SIM_CAPACITY.items():
            rng = np.random.default_rng(21)
            full = self._run(ztype, cap, 300, rng)[-1]
            self.assertGreater(full["co2"], 950.0)
            after = self._run(ztype, 0, 150, rng, start=full)
            below_900 = next(i for i, r in enumerate(after, 1) if r["co2"] < 900)
            near = next(i for i, r in enumerate(after, 1) if r["co2"] < BASELINE[ztype]["co2"] + 20)
            self.assertLessEqual(below_900, 20)
            self.assertTrue(30 <= near <= 90, f"{ztype}: back near baseline after {near} steps")
            end = after[-1]
            self.assertAlmostEqual(end["co2"], BASELINE[ztype]["co2"], delta=15.0)
            self.assertAlmostEqual(end["tvoc"], BASELINE[ztype]["tvoc"], delta=8.0)
            self.assertAlmostEqual(end["pm25"], BASELINE[ztype]["pm25"], delta=1.0)
            # Recovery falls monotonically in expectation.
            quiet = self._run(ztype, 0, 100, QuietRng(), start=full)
            values = [full["co2"]] + [r["co2"] for r in quiet]
            self.assertTrue(all(b < a for a, b in zip(values, values[1:])))
            print(f"[stat] emptied {ztype}: CO2 below 900 after {below_900} steps, within 20 ppm of baseline after {near}", file=sys.stderr)

    def test_readings_stay_within_bounds(self):
        for ztype, cap in ps.SIM_CAPACITY.items():
            bounds, base = BOUNDS[ztype], BASELINE[ztype]
            starts = [
                {"co2": -5000.0, "tvoc": -1.0, "pm25": -3.0, "occupancy": 0.0},
                {"co2": 9e9, "tvoc": 9e9, "pm25": 9e9, "occupancy": 99.0},
                {"co2": float("nan"), "tvoc": float("inf"), "pm25": float("-inf"), "occupancy": 1.0},
                {},
                {"co2": "bad", "tvoc": None, "pm25": [], "occupancy": None},
            ]
            for start in starts:
                for rng in (np.random.default_rng(1), LoudRng()):
                    reading = start
                    for i in range(40):
                        reading = ps.coupled_zone_step(ztype, reading, i % (cap + 2), cap, rng, bounds, base)
                        for name in AIR:
                            lo, hi = bounds[name]
                            self.assertTrue(lo <= reading[name] <= hi, f"{ztype} {name}={reading[name]}")

    def test_coupled_step_follows_a_live_floor(self):
        """Driven the way the app will drive it: readings track where people are."""
        state = filled(20, seed=8)
        readings = {z["id"]: dict(BASELINE[z["type"]]) for z in ZONES}
        full_since = Counter()
        for _ in range(600):
            ps.step(state)
            occ = ps.occupancy(state)
            rng = np.random.default_rng((state.seed, state.tick))
            for z in ZONES:
                zid, zt = z["id"], z["type"]
                readings[zid] = ps.coupled_zone_step(zt, readings[zid], occ[zid], state.caps[zid], rng, BOUNDS[zt], BASELINE[zt])
                self.assertEqual(readings[zid]["occupancy"], float(occ[zid]))
                full_since[zid] = full_since[zid] + 1 if occ[zid] == state.caps[zid] else 0
                if full_since[zid] >= 35:
                    self.assertGreater(readings[zid]["co2"], 900.0, f"{zid} full for 35 steps")
            self.assertEqual(sum(r["occupancy"] for r in readings.values()) + ps.corridor_count(state), 20)


# --------------------------------------------------------------------------
# 5. Building aggregate
# --------------------------------------------------------------------------

class TestBuildingAggregate(unittest.TestCase):
    """Zone weight = headcount + FLOOR_WEIGHT (4 people). Hand-computed with w0 = 4 throughout,
    so every expected value below changes (and the test fails) if the floor weight is 0."""

    def test_floor_weight_constant(self):
        self.assertEqual(ps.FLOOR_WEIGHT, 4.0)

    def test_hand_computed_cases(self):
        readings = {
            "a": {"co2": 600.0, "tvoc": 100.0, "pm25": 10.0, "occupancy": 1.0},
            "b": {"co2": 1000.0, "tvoc": 300.0, "pm25": 30.0, "occupancy": 3.0},
            "c": {"co2": 800.0, "tvoc": 200.0, "pm25": 20.0, "occupancy": 0.0},
        }
        # Weights a = 1 + 4 = 5, b = 3 + 4 = 7, c = 0 + 4 = 4; total 16.
        agg = ps.building_aggregate(readings, {"a": 1, "b": 3, "c": 0})
        self.assertEqual(set(agg), {"co2", "tvoc", "pm25"})
        self.assertAlmostEqual(agg["co2"], (5 * 600 + 7 * 1000 + 4 * 800) / 16)     # 825
        self.assertAlmostEqual(agg["co2"], 825.0)
        self.assertAlmostEqual(agg["tvoc"], (5 * 100 + 7 * 300 + 4 * 200) / 16)     # 212.5
        self.assertAlmostEqual(agg["tvoc"], 212.5)
        self.assertAlmostEqual(agg["pm25"], (5 * 10 + 7 * 30 + 4 * 20) / 16)        # 21.25
        self.assertAlmostEqual(agg["pm25"], 21.25)
        # Empty floor: all weights 4, the plain mean over all zones.
        empty = ps.building_aggregate(readings, {"a": 0, "b": 0, "c": 0})
        self.assertAlmostEqual(empty["co2"], 800.0)
        self.assertAlmostEqual(empty["tvoc"], 200.0)
        self.assertAlmostEqual(empty["pm25"], 20.0)
        # A single occupied room no longer is the building: weights 4, 6, 4; total 14.
        single = ps.building_aggregate(readings, {"a": 0, "b": 2, "c": 0})
        self.assertAlmostEqual(single["co2"], (4 * 600 + 6 * 1000 + 4 * 800) / 14)  # 828.57
        self.assertAlmostEqual(single["co2"], 11600 / 14)
        self.assertAlmostEqual(single["tvoc"], 3000 / 14)
        self.assertAlmostEqual(single["pm25"], 300 / 14)
        self.assertLess(single["co2"], 1000.0)
        # Weights come from ``occ``, not from the readings' own occupancy field: 7, 5, 4; total 16.
        other = ps.building_aggregate(readings, {"a": 3, "b": 1, "c": 0})
        self.assertAlmostEqual(other["co2"], (7 * 600 + 5 * 1000 + 4 * 800) / 16)   # 775
        self.assertAlmostEqual(other["co2"], 775.0)
        for value in agg.values():
            self.assertIs(type(value), float)

    def test_empty_floor_is_the_plain_mean(self):
        readings = {z: {"co2": 500.0 + 37 * i, "tvoc": 90.0 + 11 * i, "pm25": 8.0 + 1.5 * i, "occupancy": 0.0}
                    for i, z in enumerate(ZONE_IDS)}
        agg = ps.building_aggregate(readings, {z: 0 for z in ZONE_IDS})
        for name in AIR:
            self.assertAlmostEqual(agg[name], sum(r[name] for r in readings.values()) / 13, places=9)
        # Missing entries in ``occ`` count as empty rooms.
        self.assertEqual(ps.building_aggregate(readings, {}), agg)

    def test_one_occupied_room_cannot_dominate(self):
        readings = {z["id"]: dict(BASELINE[z["type"]]) for z in ZONES}
        readings["office_1"]["co2"] = 1050.0                     # two people, a full office at steady state
        occ = {z: 0 for z in ZONE_IDS}
        occ["office_1"] = 2
        agg = ps.building_aggregate(readings, occ)
        others = 5 * 600 + 700 + 6 * 650                         # the other 12 rooms at baseline
        self.assertAlmostEqual(agg["co2"], (6 * 1050 + 4 * others) / (6 + 12 * 4))   # 679.63
        self.assertAlmostEqual(agg["co2"], 36700 / 54)
        self.assertLess(agg["co2"], 700.0)                       # well below the office ...
        self.assertGreater(1050.0 - agg["co2"], 300.0)
        self.assertLess(APP["calc_bpi"](1050.0), 85.0)           # ... which is in HVAC-flush territory itself
        self.assertGreater(APP["calc_bpi"](agg["co2"]), 95.0)    # the building is not
        # It still moves the building, a little.
        self.assertGreater(agg["co2"], (others + 600.0) / 13 + 40.0)   # empty-floor mean is about 631

    def test_weight_grows_with_occupancy(self):
        readings = {z: {"co2": 600.0, "tvoc": 100.0, "pm25": 10.0, "occupancy": 0.0} for z in ZONE_IDS}
        readings["loft"] = {"co2": 1100.0, "tvoc": 400.0, "pm25": 30.0, "occupancy": 0.0}   # the worst room
        readings["office_2"] = {"co2": 450.0, "tvoc": 50.0, "pm25": 5.0, "occupancy": 0.0}  # the best room
        for zid, sign in (("loft", 1), ("office_2", -1)):
            values = []
            for n in range(0, 4):
                occ = {z: 1 for z in ZONE_IDS}
                occ[zid] = n
                values.append(ps.building_aggregate(readings, occ))
            for name in AIR:
                series = [v[name] for v in values]
                steps = [sign * (b - a) for a, b in zip(series, series[1:])]
                self.assertTrue(all(d > 0 for d in steps), f"{zid} {name}: {series}")
        # Exactly: one more person in the loft (weight 5 -> 6) shifts CO2 by a known amount.
        occ = {z: 1 for z in ZONE_IDS}
        base = ps.building_aggregate(readings, occ)["co2"]
        occ["loft"] = 2
        more = ps.building_aggregate(readings, occ)["co2"]
        total_before = 13 * 5
        sum_before = 5 * (11 * 600 + 1100 + 450)
        self.assertAlmostEqual(base, sum_before / total_before)
        self.assertAlmostEqual(more, (sum_before + 1100) / (total_before + 1))

    def test_bounds(self):
        rnd = random.Random(5)
        for _ in range(300):
            readings = {z: {"co2": rnd.uniform(400, 2000), "tvoc": rnd.uniform(0, 900), "pm25": rnd.uniform(0, 120),
                            "occupancy": 0.0} for z in ZONE_IDS}
            occ = {z: rnd.choice([0, 0, 1, 2, 3]) for z in ZONE_IDS}
            agg = ps.building_aggregate(readings, occ)
            for name in AIR:
                lo = min(r[name] for r in readings.values())
                hi = max(r[name] for r in readings.values())
                self.assertTrue(lo - 1e-9 <= agg[name] <= hi + 1e-9)
                self.assertIs(type(agg[name]), float)
        # Garbage-free edge cases: no zones, negative counts treated as empty.
        self.assertEqual(ps.building_aggregate({}, {}), {"co2": 0.0, "tvoc": 0.0, "pm25": 0.0})
        r2 = {"a": {"co2": 600.0, "tvoc": 100.0, "pm25": 10.0}, "b": {"co2": 1000.0, "tvoc": 300.0, "pm25": 30.0}}
        self.assertAlmostEqual(ps.building_aggregate(r2, {"a": -5, "b": 0})["co2"], 800.0)

    def test_corridor_people_weight_nothing(self):
        state = fresh(2)
        ps.add_person(state)                       # in the corridor, walking in
        ps.add_person(state)
        self.assertEqual(ps.corridor_count(state), 2)
        readings = {z["id"]: dict(BASELINE[z["type"]]) for z in ZONES}
        readings["office_1"]["co2"] = 1200.0
        agg = ps.building_aggregate(readings, ps.occupancy(state))
        self.assertAlmostEqual(agg["co2"], (1200 + 5 * 600 + 700 + 6 * 650) / 13)   # still the plain mean
        self.assertEqual(ps.move_person(state, 1, "office_1"), (True, "ok"))
        agg = ps.building_aggregate(readings, ps.occupancy(state))
        # office_1 now weighs 1 + 4 = 5, the other 12 rooms 4 each: total 53.
        self.assertAlmostEqual(agg["co2"], (5 * 1200 + 4 * (5 * 600 + 700 + 6 * 650)) / 53)   # 686.79
        self.assertAlmostEqual(agg["co2"], 36400 / 53)

    def test_whole_floor(self):
        state = filled(MAX_POP, seed=1)
        for _ in range(60):
            ps.step(state)
        occ = ps.occupancy(state)
        readings = {z: {"co2": 500.0 + 10 * i, "tvoc": 100.0 + i, "pm25": 10.0 + i, "occupancy": float(occ[z])}
                    for i, z in enumerate(ZONE_IDS)}
        agg = ps.building_aggregate(readings, occ)
        in_rooms = sum(occ.values())
        self.assertEqual(in_rooms + ps.corridor_count(state), MAX_POP)
        total = in_rooms + 4 * 13
        self.assertAlmostEqual(agg["co2"], sum((occ[z] + 4) * readings[z]["co2"] for z in ZONE_IDS) / total)
        self.assertEqual(json.loads(json.dumps(agg)), agg)

    def test_building_hvac_alert_on_the_natural_floor(self):
        """Driven as the app drives it: the building alert (BPI < 85, i.e. CO2 above about 886 ppm)
        stays off with a few people and is on for good once the floor is crowded."""
        def building_co2(pop, seed, steps=260, warm=80):
            state = filled(pop, seed=seed)
            readings = {z["id"]: dict(BASELINE[z["type"]]) for z in ZONES}
            out = []
            for i in range(steps):
                ps.step(state)
                occ = ps.occupancy(state)
                rng = np.random.default_rng([abs(state.seed), state.tick])
                for z in ZONES:
                    zid, zt = z["id"], z["type"]
                    readings[zid] = ps.coupled_zone_step(zt, readings[zid], occ[zid], state.caps[zid], rng,
                                                         BOUNDS[zt], BASELINE[zt])
                if i >= warm:
                    out.append(ps.building_aggregate(readings, occ)["co2"])
            return out
        hvac = lambda co2: co2 > 900 or APP["calc_bpi"](co2) < 85
        for seed in (1001, 1002, 1003):
            for pop in (2, 4, 12, 16):
                series = building_co2(pop, seed)
                self.assertFalse(any(hvac(c) for c in series), f"{pop} people, seed {seed}: max {max(series):.0f}")
            series = building_co2(28, seed)
            self.assertTrue(all(hvac(c) for c in series), f"28 people, seed {seed}: min {min(series):.0f}")


# --------------------------------------------------------------------------
# 6. Wall-clock driver
# --------------------------------------------------------------------------

class TestAdvance(unittest.TestCase):
    T0 = 1_794_873_600.25          # a realistic time.time() value

    def _primed(self, pop=6):
        state = filled(pop, seed=4)
        self.assertEqual(ps.advance(state, self.T0), 0)        # the first call only starts the clock
        self.assertEqual(state.tick, 0)
        self.assertEqual(state.last_step_time, self.T0)
        return state

    def test_zero_steps_at_the_same_instant(self):
        state = self._primed()
        self.assertEqual(ps.advance(state, self.T0), 0)
        self.assertEqual(ps.advance(state, self.T0), 0)
        self.assertEqual(ps.advance(state, self.T0 + 2.0), 1)
        self.assertEqual(ps.advance(state, self.T0 + 2.0), 0)
        self.assertEqual(ps.advance(state, self.T0 + 2.0), 0)
        self.assertEqual(state.tick, 1)

    def test_exactly_n_steps_for_n_intervals_up_to_the_cap(self):
        for n in (1, 2, 3):
            state = self._primed()
            self.assertEqual(ps.advance(state, self.T0 + n * ps.STEP_SECONDS), n)
            self.assertEqual(state.tick, n)
        for n in (4, 5, 50):
            state = self._primed()
            self.assertEqual(ps.advance(state, self.T0 + n * ps.STEP_SECONDS), 3)
            self.assertEqual(state.tick, 3)
        state = self._primed()
        self.assertEqual(ps.advance(state, self.T0 + 20.0, max_steps=1), 1)
        self.assertEqual(ps.advance(state, self.T0 + 40.0, max_steps=5), 5)
        self.assertEqual(ps.advance(state, self.T0 + 60.0, max_steps=0), 0)
        self.assertEqual(state.tick, 6)

    def test_backlog_is_dropped_after_a_long_gap(self):
        state = self._primed()
        t = self.T0 + 3600.0                                   # an hour away
        self.assertEqual(ps.advance(state, t), 3)
        self.assertEqual(ps.advance(state, t), 0)              # no burst afterwards
        self.assertEqual(ps.advance(state, t + 0.5), 0)
        self.assertEqual(ps.advance(state, t + 1.0), 0)
        self.assertEqual(ps.advance(state, t + 2.0), 1)
        self.assertEqual(ps.advance(state, t + 4.0), 1)
        self.assertEqual(state.tick, 5)

    def test_rapid_calls_run_at_most_one_step_per_interval(self):
        state = self._primed()
        stepped_at, t = [], self.T0
        for i in range(1, 401):                                # a call every 50 ms for 20 s
            t = self.T0 + i * 0.05
            ran = ps.advance(state, t)
            self.assertIn(ran, (0, 1))
            if ran:
                stepped_at.append(t)
        self.assertTrue(10 <= len(stepped_at) <= 11, len(stepped_at))
        gaps = [b - a for a, b in zip(stepped_at, stepped_at[1:])]
        self.assertGreaterEqual(min(gaps), ps.STEP_SECONDS - ps.STEP_TOLERANCE - 1e-6)
        # Nothing at all inside the first interval.
        fresh_state = self._primed()
        for dt in (0.1, 0.5, 1.0, 1.5, 1.7):
            self.assertEqual(ps.advance(fresh_state, self.T0 + dt), 0)
        self.assertEqual(fresh_state.tick, 0)

    def test_a_jittery_two_second_timer_gives_one_step_per_call(self):
        rnd = random.Random(1)
        state = self._primed()
        for i in range(1, 300):
            now = self.T0 + i * 2.0 + rnd.uniform(-0.08, 0.08)   # timer fires a little early or late
            self.assertEqual(ps.advance(state, now), 1, f"call {i}")
        self.assertEqual(state.tick, 299)

    def test_late_calls_do_not_slow_the_clock(self):
        """The schedule is anchored: render latency on each call is not added to the step interval."""
        for seed in range(5):
            rnd = random.Random(seed)
            # Calls near the nominal times, each 0 to 400 ms late.
            state = self._primed()
            total = 0
            for i in range(1, 301):
                ran = ps.advance(state, self.T0 + i * 2.0 + rnd.uniform(0.0, 0.4))
                self.assertIn(ran, (0, 1, 2))
                total += ran
            self.assertLessEqual(abs(total - 300), 1, total)
            # A timer restarted after every call (the app's case): the next call comes 2 s plus
            # 0 to 400 ms of latency after the previous one, so there are fewer calls than steps due.
            state = self._primed()
            t, total, calls = self.T0, 0, 0
            while True:
                t += 2.0 + rnd.uniform(0.0, 0.4)
                if t > self.T0 + 600.0:
                    break
                ran = ps.advance(state, t)
                self.assertLessEqual(ran, 3)
                total += ran
                calls += 1
            self.assertLess(calls, 290)
            self.assertLessEqual(abs(total - 300), 1, (total, calls))
            self.assertEqual(state.tick, total)

    def test_a_timer_a_little_early_still_steps(self):
        for early in (0.02, 0.05, 0.1, 0.2):
            state = self._primed()
            for i in range(1, 40):
                self.assertEqual(ps.advance(state, self.T0 + i * 2.0 - early), 1, (early, i))
            self.assertEqual(state.tick, 39)
            self.assertAlmostEqual(state.last_step_time, self.T0 + 39 * 2.0)

    def test_a_pause_runs_max_steps_then_continues_on_schedule(self):
        state = self._primed()
        for i in range(1, 6):
            self.assertEqual(ps.advance(state, self.T0 + i * 2.0 + 0.3), 1)
        t = self.T0 + 10.3 + 60.0                                  # a 60 s pause (e.g. a hidden tab)
        self.assertEqual(ps.advance(state, t), 3)                  # exactly max_steps, backlog dropped
        self.assertEqual(state.last_step_time, t)                  # anchor restarts at the resume
        self.assertEqual(ps.advance(state, t), 0)                  # same instant: nothing
        self.assertEqual(ps.advance(state, t + 0.01), 0)
        self.assertEqual(ps.advance(state, t + 1.0), 0)            # no burst afterwards
        total = 0
        for i in range(1, 51):                                     # then the anchored rate, latency and all
            ran = ps.advance(state, t + i * 2.0 + 0.3)
            self.assertEqual(ran, 1, i)
            total += ran
        self.assertEqual(total, 50)
        self.assertEqual(state.tick, 5 + 3 + 50)
        self.assertAlmostEqual(state.last_step_time, t + 100.0)

    def test_two_calls_at_the_same_instant(self):
        state = self._primed()
        for i in range(1, 30):
            now = self.T0 + i * 2.0 + (0.17 * i) % 0.4
            self.assertEqual(ps.advance(state, now), 1)
            self.assertEqual(ps.advance(state, now), 0)
            self.assertEqual(ps.advance(state, now), 0)

    def test_odd_clocks_are_safe(self):
        state = self._primed()
        self.assertEqual(ps.advance(state, self.T0 - 500.0), 0)      # clock went backwards: restart it
        self.assertEqual(ps.advance(state, self.T0 - 498.0), 1)
        for bad in (float("nan"), float("inf"), float("-inf"), None, "soon"):
            before = copy.deepcopy(state)
            self.assertEqual(ps.advance(state, bad), 0)
            self.assertEqual(state, before)
        state.last_step_time = None                                  # documented way to restart the clock
        self.assertEqual(ps.advance(state, self.T0 + 9999.0), 0)
        self.assertEqual(ps.advance(state, self.T0 + 10001.0), 1)

    def test_advance_matches_plain_steps(self):
        a, b = filled(10, seed=6), filled(10, seed=6)
        ps.advance(a, 100.0)
        total = 0
        for i in range(1, 60):
            total += ps.advance(a, 100.0 + i * 2.0)
        for _ in range(total):
            ps.step(b)
        self.assertEqual(total, 59)
        a.last_step_time = b.last_step_time
        self.assertEqual(a, b)


# --------------------------------------------------------------------------
# 7. Add and remove
# --------------------------------------------------------------------------

class TestRoster(unittest.TestCase):
    def test_new_person_enters_in_the_corridor_with_a_reservation(self):
        state = fresh(3)
        self.assertTrue(ps.add_person(state))
        p = ps.to_client(state)["people"][0]
        self.assertEqual((p["id"], p["zone"], p["slot"]), (1, ps.CORRIDOR, -1))
        self.assertIn(p["to"], ZONE_IDS)
        self.assertTrue(1 <= p["eta"] <= 3)
        self.assertTrue(0 <= p["to_slot"] < CAP[p["to"]])
        self.assertEqual(ps.population(state), 1)
        self.assertEqual(sum(ps.occupancy(state).values()), 0)      # not counted in a room yet
        dest, slot, eta = p["to"], p["to_slot"], p["eta"]
        for i in range(eta):
            self.assertEqual(ps.occupancy(state)[dest], 0)
            ps.step(state)
        q = ps.to_client(state)["people"][0]
        self.assertEqual((q["zone"], q["slot"], q["to"], q["to_slot"], q["eta"]), (dest, slot, None, -1, 0))
        self.assertEqual(ps.occupancy(state)[dest], 1)

    def test_add_at_max_and_remove_at_zero(self):
        state = fresh(1)
        self.assertFalse(ps.remove_person(state))
        for i in range(MAX_POP):
            self.assertTrue(ps.add_person(state), f"add {i + 1}")
        self.assertEqual(ps.population(state), MAX_POP)
        before = copy.deepcopy(state)
        self.assertFalse(ps.add_person(state))
        self.assertFalse(ps.add_person(state))
        self.assertEqual(state, before)
        self.assertEqual(sorted(state.people), list(range(1, MAX_POP + 1)))
        # Everyone has a reserved place, each room exactly full once they arrive.
        self.assertEqual(dict(loads(state)), CAP)
        for expected in range(MAX_POP, 0, -1):                      # last in, first out
            self.assertEqual(max(state.people), expected)
            self.assertTrue(ps.remove_person(state))
            self.assertNotIn(expected, state.people)
        self.assertFalse(ps.remove_person(state))
        self.assertEqual(ps.population(state), 0)

    def test_ids_are_never_reused(self):
        state = fresh(2)
        for _ in range(5):
            ps.add_person(state)
        ps.remove_person(state)
        ps.remove_person(state)
        ps.add_person(state)
        self.assertEqual(sorted(state.people), [1, 2, 3, 6])
        for _ in range(40):
            ps.remove_person(state)
        ps.add_person(state)
        self.assertEqual(sorted(state.people), [7])
        looks = {ps.to_client(filled(MAX_POP, seed=s))["people"][i]["look"] for s in (0, 9) for i in (0, 5)}
        self.assertEqual(len(looks), 2, "look depends on the id only, not on the seed")

    def test_removing_someone_in_transit_releases_the_reservation(self):
        state = filled(MAX_POP, seed=5)                             # every place taken or reserved
        self.assertEqual(free_zones(state), [])
        last = state.people[MAX_POP]
        self.assertEqual(last.zone, ps.CORRIDOR)
        dest, slot = last.to, last.to_slot
        self.assertTrue(ps.remove_person(state))
        self.assertEqual(free_zones(state), [dest])                 # the reserved place is free again
        self.assertTrue(ps.add_person(state))
        newcomer = state.people[MAX_POP + 1]
        self.assertEqual((newcomer.to, newcomer.to_slot), (dest, slot))
        assert_consistent(self, state)
        # Same while people are mid-walk in a running floor.
        state = filled(20, seed=6)
        for _ in range(200):
            ps.step(state)
            if state.people[max(state.people)].zone == ps.CORRIDOR and state.people[max(state.people)].to:
                break
        walker = state.people[max(state.people)]
        self.assertEqual(walker.zone, ps.CORRIDOR)
        target, load_before = walker.to, loads(state)[walker.to]
        self.assertTrue(ps.remove_person(state))
        self.assertEqual(loads(state)[target], load_before - 1)
        assert_consistent(self, state)


# --------------------------------------------------------------------------
# 8. Drag and drop
# --------------------------------------------------------------------------

class TestDrop(unittest.TestCase):
    def _floor(self):
        state = filled(5, seed=12)
        for pid, zone in ((1, "office_1"), (2, "office_1"), (3, "meeting_room_2"), (4, "loft")):
            self.assertEqual(ps.move_person(state, pid, zone), (True, "ok"))
        return state                                                # person 5 is still walking in

    def test_drop_is_atomic(self):
        state = self._floor()
        p = ps.to_client(state)["people"]
        self.assertEqual([q["zone"] for q in p[:4]], ["office_1", "office_1", "meeting_room_2", "loft"])
        self.assertEqual({p[0]["slot"], p[1]["slot"]}, {0, 1})
        self.assertIn(p[2]["slot"], (0, 1, 2))
        self.assertIn(p[3]["slot"], (0, 1, 2))
        for q in p[:4]:
            self.assertEqual((q["to"], q["to_slot"], q["eta"]), (None, -1, 0))
        self.assertEqual(ps.occupancy(state)["office_1"], 2)
        # ... and the person stays put for a while (the drop is not undone by the next steps).
        for _ in range(25):
            ps.step(state)
        self.assertEqual(state.people[1].zone, "office_1")
        self.assertEqual(state.people[3].zone, "meeting_room_2")

    def test_full_room_is_rejected_and_state_is_unchanged(self):
        state = self._floor()
        before = copy.deepcopy(state)
        self.assertEqual(ps.move_person(state, 3, "office_1"), (False, "full"))
        self.assertEqual(ps.move_person(state, 5, "office_1"), (False, "full"))     # walker
        self.assertEqual(state, before)
        self.assertEqual(json.dumps(ps.to_client(state)), json.dumps(ps.to_client(before)))

    def test_reservations_count_toward_capacity(self):
        state = self._floor()
        walker = state.people[5]
        ps.move_person(state, 4, "office_2")
        # Point the walker at office_2's last place.
        walker.to, walker.to_slot, walker.eta = "office_2", 1, 2
        ps.check_invariant(state)
        before = copy.deepcopy(state)
        self.assertEqual(ps.move_person(state, 3, "office_2"), (False, "full"))     # 1 inside + 1 inbound
        self.assertEqual(state, before)
        # The walker's own reservation does not count against the walker.
        self.assertEqual(ps.move_person(state, 5, "office_2"), (True, "ok"))
        self.assertEqual((walker.zone, walker.slot, walker.to, walker.to_slot, walker.eta), ("office_2", 1, None, -1, 0))
        assert_consistent(self, state)

    def test_unknown_id_and_zone_are_rejected(self):
        state = self._floor()
        before = copy.deepcopy(state)
        for bad in (0, -1, 6, 99, 10 ** 40, "1", None, True, 1.0, [1], (1,), {"id": 1}):
            self.assertEqual(ps.move_person(state, bad, "loft"), (False, "unknown_person"), repr(bad))
        for bad in ("corridor", "office_7", "Office_1", "", None, 3, True, ["loft"], ("loft",), {"loft": 1}):
            self.assertEqual(ps.move_person(state, 1, bad), (False, "unknown_zone"), repr(bad))
        self.assertEqual(state, before)

    def test_same_room_is_a_no_op_success(self):
        state = self._floor()
        before = copy.deepcopy(state)
        self.assertEqual(ps.move_person(state, 1, "office_1"), (True, "same_room"))  # the room is full, with them in it
        self.assertEqual(ps.move_person(state, 4, "loft"), (True, "same_room"))
        self.assertEqual(state, before)

    def test_drop_of_a_person_in_transit(self):
        state = self._floor()
        walker = state.people[5]
        self.assertEqual(walker.zone, ps.CORRIDOR)
        old_dest = walker.to
        target = next(z for z in free_zones(state) if z != old_dest)
        load_before = loads(state)[old_dest]
        self.assertEqual(ps.move_person(state, 5, target), (True, "ok"))
        self.assertEqual((walker.zone, walker.to, walker.to_slot, walker.eta), (target, None, -1, 0))
        self.assertTrue(0 <= walker.slot < CAP[target])
        self.assertEqual(loads(state)[old_dest], load_before - 1)                   # reservation released
        assert_consistent(self, state)
        # Entering person dropped onto the room they were walking to keeps the reserved slot.
        ps.add_person(state)
        newcomer = state.people[6]
        dest, slot = newcomer.to, newcomer.to_slot
        self.assertEqual(ps.move_person(state, 6, dest), (True, "ok"))
        self.assertEqual((newcomer.zone, newcomer.slot), (dest, slot))
        assert_consistent(self, state)

    def test_drop_of_a_hallway_pauser(self):
        state = filled(MAX_POP, seed=3)
        for _ in range(400):
            ps.step(state)
            if pausers(state):
                break
        self.assertTrue(pausers(state), "a full floor should produce a hallway pause")
        person = pausers(state)[0]
        before = copy.deepcopy(state)
        self.assertEqual(ps.move_person(state, person.id, full_zones(state)[0]), (False, "full"))
        self.assertEqual(state, before)
        target = free_zones(state)[0]
        self.assertEqual(ps.move_person(state, person.id, target), (True, "ok"))
        self.assertEqual(person.zone, target)
        assert_consistent(self, state)

    def test_leaving_a_room_frees_its_place(self):
        state = self._floor()
        self.assertEqual(ps.move_person(state, 3, "office_1"), (False, "full"))
        self.assertEqual(ps.move_person(state, 2, "office_3"), (True, "ok"))
        self.assertEqual(ps.move_person(state, 3, "office_1"), (True, "ok"))
        self.assertEqual(state.people[3].slot, 1)                                   # the slot person 2 left
        self.assertEqual(ps.occupancy(state)["meeting_room_2"], 0)
        assert_consistent(self, state)


# --------------------------------------------------------------------------
# Browser events
# --------------------------------------------------------------------------

class TestApplyEvent(unittest.TestCase):
    def _floor(self):
        state = filled(4, seed=2)
        for pid, zone in ((1, "office_1"), (2, "office_1"), (3, "meeting_room_1"), (4, "office_4")):
            ps.move_person(state, pid, zone)
        return state

    @staticmethod
    def _event(pid, to, seq, cid="k3f9x2"):
        return {"type": "move", "id": pid, "to": to, "seq": seq, "cid": cid}

    def test_valid_event_moves_the_person(self):
        state = self._floor()
        self.assertEqual(ps.apply_event(state, self._event(3, "loft", 1)), (True, "ok"))
        self.assertEqual(state.people[3].zone, "loft")
        self.assertEqual(ps.apply_event(state, self._event(3, "loft", 2)), (True, "same_room"))
        self.assertEqual(ps.apply_event(state, self._event(3, "office_1", 3)), (False, "full"))
        self.assertEqual(state.people[3].zone, "loft")
        assert_consistent(self, state)

    def test_repeats_are_ignored(self):
        state = self._floor()
        event = self._event(3, "loft", 12)
        self.assertEqual(ps.apply_event(state, dict(event)), (True, "ok"))
        ps.move_person(state, 3, "meeting_room_5")                  # the user moves them on
        before = copy.deepcopy(state)
        for _ in range(3):                                          # the callback fires again for the old trigger
            self.assertEqual(ps.apply_event(state, dict(event)), (False, "duplicate"))
        self.assertEqual(state, before)
        self.assertEqual(state.people[3].zone, "meeting_room_5")
        # A rejected event is processed too: its repeat is a duplicate, not a second attempt.
        self.assertEqual(ps.apply_event(state, self._event(4, "office_1", 13)), (False, "full"))
        ps.move_person(state, 2, "office_2")                        # office_1 now has room
        self.assertEqual(ps.apply_event(state, self._event(4, "office_1", 13)), (False, "duplicate"))
        self.assertEqual(state.people[4].zone, "office_4")
        # Same seq from another page load is a different event.
        self.assertEqual(ps.apply_event(state, self._event(4, "office_1", 13, cid="other")), (True, "ok"))

    def test_malformed_events_are_rejected_without_raising(self):
        state = self._floor()
        for bad in BAD_EVENTS:
            before = copy.deepcopy(state.people)
            rng_before = state.rng_state
            try:
                ok, reason = ps.apply_event(state, copy.deepcopy(bad))
            except Exception as exc:                                # pragma: no cover
                self.fail(f"apply_event raised {exc!r} for {str(bad)[:80]}")
            self.assertFalse(ok, str(bad)[:80])
            self.assertIsInstance(reason, str)
            self.assertNotIn(reason, ("ok", "same_room"))
            self.assertEqual(state.people, before)
            self.assertEqual(state.rng_state, rng_before)
        assert_consistent(self, state)
        self.assertEqual(ps.apply_event(state, self._event(True, "loft", 1))[1], "bad_id")
        self.assertEqual(ps.apply_event(state, self._event(1, "loft", True))[1], "bad_seq")
        self.assertEqual(ps.apply_event(state, self._event(99, "loft", 50)), (False, "unknown_person"))
        self.assertEqual(ps.apply_event(state, self._event(1, "nowhere", 51)), (False, "unknown_zone"))
        extra = dict(self._event(3, "loft", 52), note="x")
        self.assertEqual(ps.apply_event(state, extra), (False, "bad_event"))
        self.assertEqual(state.people[3].zone, "meeting_room_1")
        # A JSON round trip (what the browser really sends) is accepted.
        wire = json.loads(json.dumps(self._event(3, "loft", 53)))
        self.assertEqual(ps.apply_event(state, wire), (True, "ok"))

    def test_processed_set_is_bounded(self):
        state = self._floor()
        total = ps.SEEN_EVENTS_MAX * 3
        for seq in range(total):
            target = "loft" if seq % 2 else "meeting_room_3"
            self.assertTrue(ps.apply_event(state, self._event(3, target, seq))[0])
            self.assertLessEqual(len(state.seen_events), ps.SEEN_EVENTS_MAX)
        self.assertEqual(len(state.seen_events), ps.SEEN_EVENTS_MAX)
        for seq in range(total - ps.SEEN_EVENTS_MAX, total):        # everything recent is still remembered
            self.assertEqual(ps.apply_event(state, self._event(3, "office_6", seq)), (False, "duplicate"))


# --------------------------------------------------------------------------
# 9 and 10. Movement character
# --------------------------------------------------------------------------

def run_floor(pop, seed, steps, burn=300):
    """Step a floor and collect movement statistics after a burn-in."""
    state = filled(pop, seed=seed)
    stats = Counter()
    visits = {"office": [], "meeting_room": [], "loft": []}
    arrived_at, last_room, movers = {}, {}, set()
    for i in range(burn + steps):
        in_room_before = {p.id for p in state.people.values() if p.zone != ps.CORRIDOR}
        ps.step(state)
        left = sum(1 for p in state.people.values() if p.id in in_room_before and p.zone == ps.CORRIDOR)
        occ = ps.occupancy(state)
        for zid in ZONE_IDS:
            assert occ[zid] <= CAP[zid]
        for p in state.people.values():
            if p.zone == ps.CORRIDOR:
                if p.id in arrived_at and i >= burn:
                    room, since = arrived_at[p.id]
                    visits[ZONE_TYPE[room]].append(i - since)
                arrived_at.pop(p.id, None)
            else:
                if p.id not in arrived_at:
                    arrived_at[p.id] = (p.zone, i)
                    if last_room.get(p.id) not in (None, p.zone) and i >= burn:
                        stats["room_changes"] += 1
                        movers.add(p.id)
                    last_room[p.id] = p.zone
        if i < burn:
            continue
        stats["steps"] += 1
        stats["empty"] += sum(1 for z in ZONE_IDS if occ[z] == 0)
        stats["single"] += sum(1 for z in ZONE_IDS if occ[z] == 1)
        stats["at_cap"] += sum(1 for z in ZONE_IDS if occ[z] == CAP[z])
        stats["meetings"] += sum(1 for z in ZONE_IDS if ZONE_TYPE[z] == "meeting_room" and occ[z] >= 2)
        stats["corridor"] += ps.corridor_count(state)
        stats["max_corridor"] = max(stats["max_corridor"], ps.corridor_count(state))
        stats["max_pausers"] = max(stats["max_pausers"], len(pausers(state)))
        stats["max_left"] = max(stats["max_left"], left)
        stats["left"] += left
    stats["movers"] = len(movers)
    return state, stats, visits


class TestMovement(unittest.TestCase):
    def test_no_deadlock_at_full_population(self):
        for pop in (MAX_POP, MAX_POP - 1):
            for seed in (0, 1, 2):
                state, stats, _ = run_floor(pop, seed, steps=300, burn=30)
                self.assertEqual(ps.population(state), pop)
                self.assertGreaterEqual(stats["room_changes"], 150, f"pop {pop} seed {seed}: floor is stuck")
                self.assertGreaterEqual(stats["movers"], 25, "most people should have changed room")
                self.assertLessEqual(stats["max_pausers"], PAUSE_LIMIT)
                self.assertLessEqual(stats["max_corridor"], CORRIDOR_LIMIT, "the hallway is a thin strip")
                assert_consistent(self, state)
                if seed == 0:
                    print(f"[stat] pop {pop}: {stats['room_changes']} room changes in 300 steps by {stats['movers']} people; "
                          f"corridor mean {stats['corridor'] / stats['steps']:.2f} max {stats['max_corridor']}, "
                          f"hallway pausers max {stats['max_pausers']}", file=sys.stderr)

    def test_full_floor_keeps_moving_for_a_long_time(self):
        state = filled(MAX_POP, seed=11)
        last_change, zones_before = 0, {p.id: p.zone for p in state.people.values()}
        for i in range(3000):
            ps.step(state)
            if i >= 5:                                             # once everyone has walked in
                self.assertLessEqual(ps.corridor_count(state), CORRIDOR_LIMIT)
                self.assertLessEqual(len(pausers(state)), PAUSE_LIMIT)
            zones_now = {p.id: p.zone for p in state.people.values()}
            if zones_now != zones_before:
                last_change = i
            self.assertLess(i - last_change, 40, "nothing moved for 40 steps on a full floor")
            zones_before = zones_now

    def test_spread_statistics(self):
        expect = {
            # population: (min mean empty rooms, min mean single rooms, max mean rooms at cap, min mean meetings)
            8: (5.5, 2.8, 2.2, 0.3),
            16: (2.8, 2.6, 5.0, 1.2),
            24: (0.9, 1.9, 8.0, 2.5),
        }
        for pop, (min_empty, min_single, max_cap, min_meetings) in expect.items():
            totals = Counter()
            for seed in range(4):
                _, stats, _ = run_floor(pop, seed, steps=2000)
                totals.update({k: v for k, v in stats.items() if not k.startswith("max")})
            n = totals["steps"]
            empty, single, at_cap = totals["empty"] / n, totals["single"] / n, totals["at_cap"] / n
            meetings, corridor = totals["meetings"] / n, totals["corridor"] / n
            print(f"[stat] pop {pop:2d}: mean empty rooms {empty:.2f}, single-person rooms {single:.2f}, rooms at cap {at_cap:.2f}, "
                  f"meeting rooms with 2+ {meetings:.2f}, in corridor {corridor:.2f}, departures/step {totals['left'] / n:.2f}",
                  file=sys.stderr)
            self.assertGreaterEqual(empty, min_empty)
            self.assertGreaterEqual(single, min_single)
            self.assertLessEqual(at_cap, max_cap)
            self.assertLess(at_cap, 13 - empty - 1, "rooms must not all sit at their cap")
            self.assertGreaterEqual(meetings, min_meetings, "meeting-room pairings should be visible")
            self.assertLess(corridor, 0.12 * pop + 0.5)

    def test_offices_are_sticky_the_loft_is_a_short_stop(self):
        visits = {"office": [], "meeting_room": [], "loft": []}
        for seed in range(3):
            _, _, v = run_floor(12, seed, steps=2500)
            for k in visits:
                visits[k] += v[k]
        mean = {k: sum(v) / len(v) for k, v in visits.items()}
        print(f"[stat] mean stay in steps (pop 12): office {mean['office']:.1f}, meeting room {mean['meeting_room']:.1f}, "
              f"loft {mean['loft']:.1f}", file=sys.stderr)
        self.assertGreater(len(visits["loft"]), 30)
        self.assertGreater(mean["office"], 20.0)
        self.assertGreater(mean["office"], 2.5 * mean["loft"])
        self.assertGreater(mean["meeting_room"], mean["loft"])
        self.assertLess(mean["loft"], 12.0)

    def test_only_a_small_share_sets_off_each_step(self):
        for pop in (1, 6, 13, 20, 33):
            _, stats, _ = run_floor(pop, seed=2, steps=800)
            self.assertLessEqual(stats["max_left"], 1 + pop // 14)
            self.assertLessEqual(stats["left"] / stats["steps"], max(0.12 * pop, 0.2))
            self.assertLessEqual(stats["max_corridor"], CORRIDOR_LIMIT)
            self.assertLessEqual(stats["max_pausers"], PAUSE_LIMIT)
            self.assertGreater(stats["room_changes"], 10, f"pop {pop}: the floor looks frozen")

    def test_two_phase_move(self):
        """Headcount drops at departure and rises on arrival, eta steps later."""
        state = filled(14, seed=9)
        tracked = {}
        completed = 0
        for _ in range(600):
            before = {p.id: (p.zone, p.to, p.to_slot, p.eta) for p in state.people.values()}
            occ_before = ps.occupancy(state)
            ps.step(state)
            occ = ps.occupancy(state)
            left, arrived = Counter(), Counter()
            for p in state.people.values():
                zone0, to0, slot0, eta0 = before[p.id]
                if zone0 != ps.CORRIDOR and p.zone == ps.CORRIDOR:
                    left[zone0] += 1                               # phase one: out of the room at once
                    if p.to is not None:
                        self.assertNotEqual(p.to, zone0)
                        self.assertTrue(1 <= p.eta <= 3)
                        self.assertEqual(p.eta, ps._eta_from(zone0, p.to))
                        tracked[p.id] = (p.to, p.to_slot, p.eta, state.tick)
                elif zone0 == ps.CORRIDOR and to0 is not None:
                    if p.zone == ps.CORRIDOR:
                        self.assertEqual((p.to, p.to_slot, p.eta), (to0, slot0, eta0 - 1))
                    else:
                        arrived[p.zone] += 1                       # phase two
                        self.assertEqual(eta0, 1, "arrival only when eta runs out")
                        self.assertEqual((p.zone, p.slot), (to0, slot0))
                        if p.id in tracked:
                            dest, slot, eta, tick = tracked.pop(p.id)
                            self.assertEqual((dest, slot, state.tick - tick), (p.zone, p.slot, eta))
                            completed += 1
                elif zone0 != ps.CORRIDOR and p.zone != ps.CORRIDOR:
                    self.assertEqual(p.zone, zone0, "nobody teleports between rooms")
            for zid in ZONE_IDS:
                self.assertEqual(occ[zid], occ_before[zid] - left[zid] + arrived[zid], zid)
        self.assertGreater(completed, 100)

    def test_walk_length_grows_with_distance(self):
        eta = ps._eta_from
        self.assertEqual(eta("meeting_room_1", "meeting_room_2"), 1)
        self.assertEqual(eta("meeting_room_2", "meeting_room_5"), 1)
        self.assertEqual(eta("loft", "meeting_room_2"), 1)
        self.assertEqual(eta("office_1", "office_2"), 2)
        self.assertEqual(eta("meeting_room_1", "meeting_room_6"), 2)
        self.assertEqual(eta("office_1", "office_6"), 3)
        self.assertEqual(eta("office_3", "office_4"), 3)
        self.assertEqual(eta(None, "office_5"), 1)                  # from the south entrance
        self.assertEqual(eta(None, "office_1"), 3)
        for a in ZONE_IDS:
            for b in ZONE_IDS:
                self.assertEqual(eta(a, b), eta(b, a))
                self.assertIn(eta(a, b), (1, 2, 3))
            self.assertIn(eta(None, a), (1, 2, 3))
            self.assertIn(eta(ps.CORRIDOR, a), (1, 2, 3))
        seen = {eta(a, b) for a in ZONE_IDS for b in ZONE_IDS if a != b}
        self.assertEqual(seen, {1, 2, 3})


# --------------------------------------------------------------------------
# 11. Client payload
# --------------------------------------------------------------------------

class TestPayload(unittest.TestCase):
    def _check(self, payload, enabled=True):
        self.assertEqual(json.loads(json.dumps(payload)), payload)
        self.assertEqual(set(payload), PAYLOAD_KEYS)
        self.assertEqual(payload["v"], 1)
        self.assertIs(payload["enabled"], enabled)
        self.assertIs(type(payload["tick"]), int)
        self.assertEqual(payload["step_ms"], 2000)
        self.assertIs(type(payload["step_ms"]), int)
        self.assertEqual(payload["entrance"], "south")
        self.assertEqual(payload["caps"], CAP)
        self.assertEqual(len(payload["caps"]), 13)
        for value in payload["caps"].values():
            self.assertIs(type(value), int)
        ids = [p["id"] for p in payload["people"]]
        self.assertEqual(ids, sorted(ids))
        for p in payload["people"]:
            self.assertEqual(set(p), PERSON_KEYS)
            for key in ("id", "slot", "to_slot", "eta", "look"):
                self.assertIs(type(p[key]), int, key)
            self.assertIs(type(p["zone"]), str)
            self.assertTrue(p["to"] is None or type(p["to"]) is str)
            self.assertTrue(0 <= p["look"] < 2 ** 32)
            self.assertEqual(p["look"], ps._look(p["id"]))

    def test_payload_matches_the_contract(self):
        state = filled(18, seed=14)
        self._check(ps.to_client(state))
        states = set()
        for i in range(120):
            ps.step(state)
            if i % 17 == 0:
                ps.remove_person(state)
                ps.add_person(state)
                ps.move_person(state, min(state.people), ZONE_IDS[i % 13])
            payload = ps.to_client(state)
            self._check(payload)
            self.assertEqual(payload["tick"], state.tick)
            for p in payload["people"]:
                states.add("room" if p["zone"] != ps.CORRIDOR else ("walk" if p["to"] else "pause"))
        self.assertLessEqual({"room", "walk"}, states)
        self._check(ps.to_client(state, enabled=False), enabled=False)
        self.assertEqual(len({p["look"] for p in ps.to_client(filled(MAX_POP))["people"]}), MAX_POP)

    def test_payload_is_a_copy(self):
        state = filled(3, seed=1)
        payload = ps.to_client(state)
        payload["people"][0]["zone"] = "office_1"
        payload["caps"]["loft"] = 99
        self.assertEqual(state.people[1].zone, ps.CORRIDOR)
        self.assertEqual(state.caps["loft"], 3)
        self.assertEqual(ps.to_client(state), ps.to_client(state))

    def test_constants(self):
        self.assertEqual(ps.SIM_CAPACITY, {"office": 2, "meeting_room": 3, "loft": 3})
        self.assertEqual(ps.CORRIDOR, "corridor")
        self.assertEqual(ps.STEP_SECONDS, 2.0)
        self.assertEqual(ps.max_population(fresh()), 33)
        self.assertEqual(len(ZONES), 13)

    def test_state_survives_a_session(self):
        """SimState is plain data: it can be deep-copied and pickled like anything in session_state."""
        import pickle
        state = filled(15, seed=2)
        ps.apply_event(state, {"type": "move", "id": 2, "to": "loft", "seq": 1, "cid": "c"})
        for _ in range(30):
            ps.step(state)
        clone = pickle.loads(pickle.dumps(state))
        self.assertEqual(clone, state)
        for _ in range(50):
            ps.step(state)
            ps.step(clone)
        self.assertEqual(clone, state)


# --------------------------------------------------------------------------
# 12. No Streamlit
# --------------------------------------------------------------------------

class TestNoStreamlit(unittest.TestCase):
    def test_source_has_no_streamlit_or_app_import(self):
        source = (ROOT / "people_sim.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported |= {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom):
                imported.add((node.module or "").split(".")[0])
        self.assertNotIn("streamlit", imported)
        self.assertNotIn("app", imported)
        self.assertNotIn("live_feed", imported)
        self.assertIsNone(re.search(r"^\s*(import|from)\s+streamlit", source, re.M))
        self.assertNotIn("__import__", source)
        self.assertNotIn("importlib", source)
        self.assertLessEqual(imported, {"__future__", "math", "collections", "dataclasses", "typing", "numpy"})

    def test_importing_does_not_load_streamlit(self):
        code = ("import sys; import people_sim; "
                "bad = [m for m in ('streamlit', 'app', 'live_feed') if m in sys.modules]; "
                "print(bad); sys.exit(1 if bad else 0)")
        result = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
