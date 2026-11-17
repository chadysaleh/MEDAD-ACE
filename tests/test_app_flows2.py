"""Whole-app (AppTest) checks for the second stress-test round: the sidebar drive bound to one zone (G),
manager tickets and the cleaning gate (H), the held live dust reading and the feed refresh (J), the
?view= URL parameter (M), corrupted state, and a random-interaction fuzz with the live simulation off
and on (drive, zone changes, tickets, the feed failing and recovering).

The live dust feed is always mocked here: no network. Set ACE_STRESS_N for the fuzz length (default 200).
"""

import dataclasses
import os
import random
import sys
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
STRESS_N = int(os.environ.get("ACE_STRESS_N", "200"))
warnings.filterwarnings("ignore")
MEDAD = live_feed.LOCATIONS["Medad Holding"]
MEDAD_KEY = (round(MEDAD[0], 4), round(MEDAD[1], 4))


def severe(fetched_at=None):
    return live_feed.DustConditions(
        level="Severe", reason="dust 400 µg/m³ ≥ 300", dust=400.0, pm10=600.0, visibility_m=900.0, wind_kmh=30.0,
        gust_kmh=60.0, observed="2026-11-17T10:00", fetched_at=time.time() if fetched_at is None else fetched_at)


class Feed:
    """Mocked live_feed.fetch_conditions: counts calls, fails while .fail is set."""

    def __init__(self):
        self.calls, self.fail = 0, False

    def __call__(self, lat, lon):
        self.calls += 1
        if self.fail:
            raise live_feed.LiveFeedError("feed unreachable (test)")
        return severe()


class MockedFeed(unittest.TestCase):
    def setUp(self):
        self._fetch = live_feed.fetch_conditions
        self.feed = Feed()
        live_feed.fetch_conditions = self.feed
        live_feed._cache.clear()
        live_feed._failed_until.clear()

    def tearDown(self):
        live_feed.fetch_conditions = self._fetch
        live_feed._cache.clear()
        live_feed._failed_until.clear()


def new_app(**query) -> AppTest:
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    for k, v in query.items():
        at.query_params[k] = v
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


def zones_view(at):
    at.radio(key="nav").set_value("zones").run()
    assert not at.exception, at.exception


def slider(at, label_part):
    return next(s for s in at.sidebar.slider if label_part in s.label)


def age_ticket(at, zid, kind, seconds=5.0):
    """Pretend the open ticket was issued `seconds` ago (past the double-click guard)."""
    t = {z: {k: dict(v) for k, v in kinds.items()} for z, kinds in at.session_state["open_tickets"].items()}
    t[zid][kind]["at"] -= seconds
    at.session_state["open_tickets"] = t


# --------------------------------------------------------------------------- G

class TestDriveOneZone(MockedFeed):
    def test_drive_stays_on_the_zone_it_was_switched_on_for(self):
        at = new_app()
        zones_view(at)
        at.toggle(key="drive_with_sidebar").set_value(True).run()      # Office 1 is selected
        self.assertEqual(at.session_state["drive_zone_id"], "office_1")
        slider(at, "CO₂").set_value(2000).run()
        for name in ("Office 3", "The Loft", "Meeting Room 2", "Office 5", "Meeting Room 6"):
            at.selectbox(key="selected_zone_name").set_value(name).run()
            self.assertEqual(at.session_state["drive_zone_id"], "office_1")
            self.assertIn("Auto-simulated", html_bodies(at))
            tick(at)
        zr, zh = at.session_state["zone_readings"], at.session_state["zone_history"]
        self.assertEqual(zr["office_1"]["co2"], 2000)
        for zid in ("office_3", "loft", "meeting_room_2", "office_5", "meeting_room_6"):
            self.assertLess(max(p["co2"] for p in zh[zid]), 1600, f"{zid} got no spike")
        captions = " ".join(c.value for c in at.main.caption)
        self.assertIn("Driving **Office 1**", captions)
        self.assertIn("Driving Office 1", at.toggle(key="drive_with_sidebar").help)
        at.selectbox(key="selected_zone_name").set_value("Office 1").run()
        self.assertIn("Sidebar-driven", html_bodies(at))

    def test_occupancy_capped_in_tooltip_and_sbs(self):
        at = new_app()
        zones_view(at)
        at.toggle(key="drive_with_sidebar").set_value(True).run()
        slider(at, "Occupancy").set_value(150).run()
        self.assertEqual(at.session_state["zone_readings"]["office_1"]["occupancy"], 8)
        body = html_bodies(at)
        self.assertIn("<b>8 / 8</b>", body)
        self.assertNotIn("150 / 8", body)

    def test_release_eases_back(self):
        at = new_app()
        zones_view(at)
        at.toggle(key="drive_with_sidebar").set_value(True).run()
        slider(at, "CO₂").set_value(2000).run()
        at.toggle(key="drive_with_sidebar").set_value(False).run()
        self.assertIsNone(at.session_state["drive_zone_id"])
        seen = [at.session_state["zone_readings"]["office_1"]["co2"]]
        for _ in range(6):
            tick(at)
            seen.append(at.session_state["zone_readings"]["office_1"]["co2"])
        steps = [a - b for a, b in zip(seen, seen[1:])]
        self.assertTrue(all(0 < d <= 45.0 + 1e-9 for d in steps), seen)
        self.assertEqual(seen[1], 1955.0)

    def test_sim_parks_and_restores_the_drive(self):
        at = new_app()
        zones_view(at)
        at.toggle(key="drive_with_sidebar").set_value(True).run()
        at.selectbox(key="selected_zone_name").set_value("Office 4").run()
        at.toggle(key="sim_on").set_value(True).run()
        self.assertFalse(at.exception)
        self.assertIsNone(at.session_state["drive_zone_id"])
        self.assertFalse(at.toggle(key="drive_with_sidebar").value)
        at.toggle(key="sim_on").set_value(False).run()
        self.assertTrue(at.session_state["drive_with_sidebar"])
        self.assertEqual(at.session_state["drive_zone_id"], "office_1", "the zone it was switched on for")


# --------------------------------------------------------------------------- H

class TestTicketsInTheApp(MockedFeed):
    def labels(self, at, zone="Office 1"):
        return [e["label"] for e in at.session_state["action_log"] if e.get("zone") == zone]

    def test_issue_then_resolve(self):
        at = new_app()
        zones_view(at)
        at.button(key="btn_air_filter").click().run()
        t0 = time.time()
        while time.time() - t0 < 1.0:                           # a quick double / triple click: one ticket
            at.button(key="btn_air_filter").click().run()
        self.assertEqual(self.labels(at), ["Maintenance Ticket — Office 1"])
        self.assertEqual(at.button(key="btn_air_filter").label, "Mark Resolved · T-0001")
        self.assertIn("OPEN · T-0001", html_bodies(at))
        age_ticket(at, "office_1", "filter")
        at.button(key="btn_air_filter").click().run()
        self.assertEqual(self.labels(at)[-1], "Maintenance Ticket — Office 1 — Resolved")
        self.assertEqual(at.session_state["action_log"][-1]["severity"], "info")
        self.assertEqual(at.button(key="btn_air_filter").label, "Issue Filter Ticket")
        at.button(key="btn_air_filter").click().run()
        self.assertEqual(at.button(key="btn_air_filter").label, "Mark Resolved · T-0002")
        # per zone: another zone's buttons are independent
        at.selectbox(key="selected_zone_name").set_value("Office 2").run()
        self.assertEqual(at.button(key="btn_air_filter").label, "Issue Filter Ticket")
        at.button(key="btn_recalibrate").click().run()
        self.assertEqual(at.button(key="btn_recalibrate").label, "Mark Resolved · T-0003")
        self.assertFalse(at.exception)

    def test_fifty_clicks_never_stack_identical_tickets(self):
        at = new_app()
        zones_view(at)
        for i in range(50):
            if i % 3 == 0 and at.session_state["open_tickets"]:
                age_ticket(at, "office_1", "filter")             # some clicks come after the guard
            at.button(key="btn_air_filter").click().run()
        cmds = [e["command"] for e in at.session_state["action_log"] if e.get("zone") == "Office 1"]
        opened = 0
        for c in cmds:                                           # strictly issue, resolve, issue, ...
            opened += 1 if "New Ticket" in c else -1
            self.assertIn(opened, (0, 1), cmds)
        self.assertLess(len(cmds), 50)

    def test_cleaning_gate_hysteresis_and_dispatch(self):
        at = new_app()
        zones_view(at)
        at.toggle(key="drive_with_sidebar").set_value(True).run()   # Office 1: threshold 6
        occ = lambda v: slider(at, "Occupancy").set_value(v).run()  # noqa: E731
        btn = lambda: at.button(key="btn_dispatch_cleaners")        # noqa: E731
        # the drive starts at the slider's 25 people, capped at 8: armed; 4 is below the 4.8 release
        occ(4)
        self.assertTrue(btn().disabled)
        occ(5)
        self.assertTrue(btn().disabled, "5 does not arm it (threshold 6)")
        occ(6)
        self.assertFalse(btn().disabled)
        occ(5)
        self.assertFalse(btn().disabled, "held: 5 >= 4.8")
        self.assertIn("ARMED", html_bodies(at))
        btn().click().run()
        self.assertEqual(btn().label, "Mark Resolved · T-0001")
        occ(2)                                                        # gate released ...
        self.assertNotIn("office_1", at.session_state["clean_gate_armed"])
        self.assertFalse(btn().disabled, "... but an open ticket can still be resolved")
        age_ticket(at, "office_1", "clean")
        btn().click().run()
        self.assertEqual(btn().label, "Dispatch Cleaners")
        self.assertTrue(btn().disabled)

    def test_sim_room_at_capacity_minus_one_keeps_the_gate(self):
        at = new_app()
        at.toggle(key="sim_on").set_value(True).run()
        zones_view(at)
        sim = at.session_state["people_sim"]
        cap = sim.caps["office_1"]
        armed = "office_1" in at.session_state["clean_gate_armed"]
        occ = at.session_state["zone_readings"]["office_1"]["occupancy"]
        self.assertEqual(armed, occ >= cap)
        # unit-level proof of the capacity-1 rule is in test_state_machines2; here: no exception, and the
        # gate set only names known zones
        self.assertTrue(at.session_state["clean_gate_armed"] <= set(sim.caps))


# --------------------------------------------------------------------------- J

class TestHeldDustInTheApp(MockedFeed):
    def test_stale_then_expired_then_live_again(self):
        at = new_app()
        self.assertEqual(self.feed.calls, 1)
        zones_view(at)
        self.assertIn("Dust Severe · live", html_bodies(at))
        at.run()
        self.assertEqual(self.feed.calls, 1, "reused within 10 minutes")

        # the reading is 14 minutes old (so due for a refresh) and the feed is down
        old = dataclasses.replace(live_feed._cache[MEDAD_KEY], fetched_at=time.time() - 14 * 60)
        live_feed._cache[MEDAD_KEY] = old
        mem = dict(at.session_state["live_dust_last"], cond=old)
        at.session_state["live_dust_last"] = mem
        self.feed.fail = True
        at.run()
        self.assertEqual(self.feed.calls, 2, "a stale cache entry is fetched again")
        body = html_bodies(at)
        self.assertIn("STALE · 14 min", body)
        self.assertIn("Dust Severe · stale", body)
        self.assertEqual(at.sidebar.select_slider[0].value, "Severe", "the held reading still drives the risk")
        at.run()
        self.assertEqual(self.feed.calls, 2, "no retry during the 60 s back-off")
        live_feed._failed_until[MEDAD_KEY] = (time.monotonic() - 1, "x")
        at.run()
        self.assertEqual(self.feed.calls, 3, "retried after the back-off")

        # held for at most 60 minutes, then the manual slider (Low) with a visible message
        at.session_state["live_dust_last"] = dict(mem, cond=dataclasses.replace(old, fetched_at=time.time() - 61 * 60))
        at.run()
        body = html_bodies(at)
        self.assertIn("FEED UNAVAILABLE", body)
        self.assertIn("61 min old", body)
        self.assertIn("Dust Low", body)
        self.assertNotIn("STALE", body)

        # the feed comes back
        self.feed.fail = False
        live_feed._failed_until.clear()
        at.run()
        self.assertIn("Dust Severe · live", html_bodies(at))

    def test_no_good_reading_ever_uses_manual(self):
        self.feed.fail = True
        at = new_app()
        zones_view(at)
        body = html_bodies(at)
        self.assertIn("FEED UNAVAILABLE", body)
        self.assertNotIn("STALE", body)
        self.assertIn("Dust Low", body)

    def test_held_reading_is_not_used_for_another_location(self):
        at = new_app()
        self.feed.fail = True
        at.sidebar.selectbox(key="live_loc").set_value("Abu Dhabi").run()
        body = html_bodies(at)
        self.assertNotIn("STALE", body)
        self.assertIn("FEED UNAVAILABLE", body)


# --------------------------------------------------------------------------- M

class TestViewInUrl(MockedFeed):
    def test_view_param_round_trip(self):
        at = new_app()
        self.assertNotIn("view", at.query_params)
        zones_view(at)
        self.assertEqual(at.query_params["view"], ["zones"])
        at.radio(key="nav").set_value("overview").run()
        self.assertNotIn("view", at.query_params)

    def test_reload_opens_the_view(self):
        at = new_app(view="zones")
        self.assertEqual(at.radio(key="nav").value, "zones")
        self.assertTrue(any(b.key == "btn_air_filter" for b in at.button), "the zones view rendered")
        at = new_app(view="nonsense", theme="light")
        self.assertEqual(at.radio(key="nav").value, "overview")
        self.assertEqual(at.button_group(key="theme").value, "light")


# --------------------------------------------------------------------------- corrupted state

class TestCorruptedNewState(MockedFeed):
    def test_corrupted_values_never_break_a_run(self):
        bad = {"drive_zone_id": ["x"], "open_tickets": {"office_1": {"filter": "T"}}, "ticket_seq": "seven",
               "clean_gate_armed": 9, "live_dust_last": {"cond": 1},
               "_sim_drive_zone_saved": 3}  # (widget keys: AppTest itself cannot hold a wrong-typed value)
        for key, value in bad.items():
            at = new_app()
            zones_view(at)
            at.session_state[key] = value
            at.run()
            self.assertFalse(at.exception, (key, at.exception))
            at.button(key="btn_air_filter").click().run()
            self.assertFalse(at.exception, (key, at.exception))
            at.run()
            self.assertFalse(at.exception, (key, at.exception))


# --------------------------------------------------------------------------- fuzz

class TestFuzz(MockedFeed):
    def check(self, at, sim_on, i, action):
        self.assertFalse(at.exception, f"step {i} {action}: {at.exception}")
        ss = at.session_state
        log = ss["action_log"]
        issued = [e for e in log if e.get("zone") and "Resolved" not in e["label"]]
        open_ = ss["open_tickets"]
        for zid, kinds in open_.items():
            for kind, t in kinds.items():
                self.assertLessEqual(t["no"], ss["ticket_seq"])
        self.assertLessEqual(len(issued), ss["ticket_seq"])
        dz = ss["drive_zone_id"]
        if sim_on:
            self.assertIsNone(dz)
        else:
            self.assertEqual(dz is not None, bool(ss["drive_with_sidebar"]))
            for zid, r in ss["zone_readings"].items():
                ztype = zid.rsplit("_", 1)[0] if zid != "loft" else "loft"
                self.assertLessEqual(r["occupancy"], {"office": 8, "meeting_room": 12, "loft": 45}[ztype])

    def _fuzz(self, sim_on: bool, seed: int):
        rnd = random.Random(seed)
        at = new_app()
        if sim_on:
            at.toggle(key="sim_on").set_value(True).run()
        zones_view(at)
        prev_open = {}
        for i in range(STRESS_N):
            nav = at.radio(key="nav").value
            action = rnd.choice(["zone", "zone", "drive", "ticket", "ticket", "ticket", "slider", "elapse",
                                 "feed", "nav", "rerun", "age"])
            if action != "elapse":
                fresh(at)
            try:
                if action == "zone" and nav == "zones":
                    at.selectbox(key="selected_zone_name").set_value(rnd.choice(at.selectbox(key="selected_zone_name").options)).run()
                elif action == "drive" and nav == "zones" and not sim_on:
                    at.toggle(key="drive_with_sidebar").set_value(rnd.random() < 0.6).run()
                elif action == "ticket" and nav == "zones":
                    key = rnd.choice(["btn_air_filter", "btn_recalibrate", "btn_dispatch_cleaners"])
                    if not at.button(key=key).disabled:
                        at.button(key=key).click().run()
                    else:
                        at.run()
                elif action == "slider" and not sim_on:
                    s = at.sidebar.slider[rnd.randrange(4)]
                    s.set_value(rnd.randint(int(s.min), int(s.max))).run()
                elif action == "elapse":
                    elapse(at, rnd.choice([2.0, 5.0, 5.0, 700.0]))
                    at.run()
                elif action == "feed":
                    self.feed.fail = rnd.random() < 0.7
                    if rnd.random() < 0.5:
                        live_feed._failed_until.clear()
                    if rnd.random() < 0.5 and MEDAD_KEY in live_feed._cache:
                        c = live_feed._cache[MEDAD_KEY]
                        live_feed._cache[MEDAD_KEY] = dataclasses.replace(c, fetched_at=c.fetched_at - 700)
                    at.run()
                elif action == "nav":
                    at.radio(key="nav").set_value(rnd.choice(["overview", "zones", "zones"])).run()
                elif action == "age" and at.session_state["open_tickets"]:
                    zid = rnd.choice(list(at.session_state["open_tickets"]))
                    kind = rnd.choice(list(at.session_state["open_tickets"][zid]))
                    age_ticket(at, zid, kind)
                    at.run()
                else:
                    at.run()
            except Exception as exc:  # pragma: no cover - reported with context
                self.fail(f"step {i} {action}: {type(exc).__name__}: {exc}")
            self.check(at, sim_on, i, action)
            prev_open = at.session_state["open_tickets"]
        self.assertIsInstance(prev_open, dict)
        # every resolve record follows an issue record of the same ticket
        cmds = [e["command"] for e in at.session_state["action_log"] if e.get("zone")]
        for j, c in enumerate(cmds):
            if "Close Ticket" in c:
                tid = c.split("Close Ticket ")[1].split(":")[0]
                self.assertTrue(any(f"New Ticket {tid}:" in p for p in cmds[:j]), tid)

    def test_fuzz_sim_off(self):
        self._fuzz(False, 11)

    def test_fuzz_sim_on(self):
        self._fuzz(True, 12)


if __name__ == "__main__":
    unittest.main()
