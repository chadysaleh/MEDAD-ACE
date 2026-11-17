"""People simulation engine for the ACE smart-building floor plan.

Pure Python (standard library only): no Streamlit, no import of ``app.py``.
Implements ``people_sim_contract.md`` (v1): a seeded roster of people who walk
between the 13 zones with a two-phase move model, plus the pure telemetry
functions that couple each zone's air readings to its headcount.

Everything that mutates a ``SimState`` ends with ``check_invariant``.
Randomness comes only from the state's own generator (``rng_state``), so the
same seed and the same sequence of operations always give the same state.
Wall time enters only through the ``now`` argument of ``advance``.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Optional

__all__ = [
    "SIM_CAPACITY", "CORRIDOR", "STEP_SECONDS", "STEP_TOLERANCE", "ENTRANCE", "FLOOR_WEIGHT",
    "Person", "SimState",
    "new_state", "max_population", "population", "occupancy", "corridor_count",
    "add_person", "remove_person", "move_person", "apply_event",
    "step", "advance", "check_invariant",
    "coupled_zone_step", "building_aggregate", "to_client",
]

# --------------------------------------------------------------------------
# Contract constants
# --------------------------------------------------------------------------

SIM_CAPACITY = {"office": 2, "meeting_room": 3, "loft": 3}
CORRIDOR = "corridor"
STEP_SECONDS = 2.0
ENTRANCE = "south"
PAYLOAD_VERSION = 1

# A step counts as due this much before its nominal time. The app's 2 s timer
# jitters by a few tens of milliseconds; without the tolerance a rerun landing
# at 1.98 s would run nothing and the figures would stall for a whole interval.
STEP_TOLERANCE = 0.25

# --------------------------------------------------------------------------
# Movement tuning
# --------------------------------------------------------------------------

# Steps a person stays after arriving (inclusive ranges). One step = 2 s.
OFFICE_DWELL = (16, 42)        # offices are sticky
LOFT_DWELL = (4, 9)            # the loft is a short stop
MEETING_WAIT = (6, 12)         # alone in a meeting room, waiting for company
MEETING_LENGTH = (12, 22)      # a meeting of two or three, then everyone leaves
MEETING_LATE_MIN = 4           # a late joiner stays at least this long
MEETING_JITTER = 2             # people leave a meeting within a few steps of each other
PAUSE_STEPS = (1, 2)           # hallway pause before looking for a room again
PAUSE_PATIENCE = 4             # extra steps a pauser holds out for a room other than the one just left
MAX_PAUSERS = 2                # the hallway is a thin strip
CORRIDOR_SOFT_MAX = 6          # nobody sets off while this many are already in the corridor
DROP_DWELL = (40, 55)          # a dragged person stays put long enough to watch the room react
DROP_HOLD = (30, 36)           # ... and so do the people already in that room

# Destination preference, per target room, by where the person is coming from.
# The loft is a single room, so its per-room weight is higher than an office's.
_TYPE_PREF = {
    "office": {"office": 0.30, "meeting_room": 1.00, "loft": 2.40},
    "meeting_room": {"office": 1.00, "meeting_room": 0.20, "loft": 1.80},
    "loft": {"office": 1.00, "meeting_room": 0.70, "loft": 0.50},
    "entrance": {"office": 1.00, "meeting_room": 0.30, "loft": 0.80},
}
# Preference by how many people the target already holds (occupants + inbound).
# Offices and the loft favour empty space (keeps the floor spread out); a
# meeting room with one person waiting is the most attractive (pairings).
_LOAD_PREF = {
    "office": (1.00, 0.40),
    "meeting_room": (0.45, 2.20, 0.50),
    "loft": (1.00, 0.70, 0.35),
}
HOME_BONUS = 4.0               # people drift back to the office they last sat in
_ETA_PREF = {1: 1.00, 2: 0.85, 3: 0.70}
_MIN_WEIGHT = 1e-6

# Room centres on the 8 x 6 plan grid (column, row). Only used to turn the
# distance between two rooms into a walk of 1 to 3 steps; the exact path is
# the browser's business.
_ZONE_XY = {
    "office_1": (2.5, 1.0), "office_2": (6.5, 1.0),
    "office_3": (1.0, 3.5), "office_4": (8.0, 3.5),
    "office_5": (2.5, 6.0), "office_6": (6.5, 6.0),
    "loft": (4.5, 2.0),
    "meeting_room_1": (2.5, 3.0), "meeting_room_2": (4.5, 3.0), "meeting_room_3": (6.5, 3.0),
    "meeting_room_4": (2.5, 5.0), "meeting_room_5": (4.5, 5.0), "meeting_room_6": (6.5, 5.0),
}
_ENTRANCE_XY = (4.5, 6.6)      # bottom edge, gutter between office_5 and office_6
_HALLWAY_XY = (4.5, 4.0)       # middle of the hallway strip

SEEN_EVENTS_MAX = 256
_MAX_EVENT_ID = 2 ** 31 - 1
_MAX_EVENT_SEQ = 2 ** 53
_MAX_EVENT_STR = 64
_EVENT_KEYS = frozenset({"type", "id", "to", "seq", "cid"})

# --------------------------------------------------------------------------
# Telemetry tuning (see coupled_zone_step)
# --------------------------------------------------------------------------

# Target for a room at simulation capacity, as a share k of the way from the
# type's baseline to the top of its bound:
#   target = baseline + k * (people / sim_cap) ** OCCUPANCY_EXPONENT * (hi - baseline)
# CO2 is the strongest and fastest response, TVOC moderate, PM2.5 weak.
OCCUPANCY_EXPONENT = 1.5
COUPLING = {
    "co2": {
        "rate": 0.05, "noise": 1.2,
        "gain": {"office": 0.75, "meeting_room": 0.48, "loft": 0.43},
    },
    "tvoc": {
        "rate": 0.03, "noise": 0.6,
        "gain": {"office": 0.80, "meeting_room": 0.68, "loft": 0.58},
    },
    "pm25": {
        "rate": 0.03, "noise": 0.08,
        "gain": {"office": 0.25, "meeting_room": 0.25, "loft": 0.20},
    },
}
_DEFAULT_GAIN = {"co2": 0.5, "tvoc": 0.6, "pm25": 0.2}

# Building aggregate: each zone is weighted by its headcount plus this floor
# weight (in people). With 4.0 two people in a full office (about 1050 ppm)
# lift the building CO2 by about 50 ppm instead of making that office the
# building. Measured on the natural floor (12 seeds x 500 steps, the app's
# coupled loop) the building CO2 passes the HVAC threshold (BPI < 85, about
# 886 ppm) only between about 21 and 23 people of 33, and it wobbles less
# around it; 0.0 would be the pure occupancy-weighted mean.
FLOOR_WEIGHT = 4.0
_AIR_FIELDS = ("co2", "tvoc", "pm25")


# --------------------------------------------------------------------------
# State
# --------------------------------------------------------------------------

@dataclass
class Person:
    # Contract fields (section 2).
    id: int
    zone: str
    slot: int
    to: Optional[str]
    to_slot: int
    eta: int
    look: int
    # Movement memory (never sent to the client).
    dwell: int = 0                 # steps left before moving on (in a room) or pause left (hallway)
    home: Optional[str] = None     # office this person last sat in
    origin: Optional[str] = None   # room last left; None when coming from the entrance
    waited: int = 0                # steps a hallway pauser has been looking for a room


@dataclass
class SimState:
    zone_ids: list                 # the 13 zone ids, in the order given to new_state
    zone_types: dict               # zone id -> "office" | "loft" | "meeting_room"
    caps: dict                     # zone id -> simulation capacity
    seed: int
    rng_state: int                 # SplitMix64 state; the only source of randomness
    tick: int = 0                  # sim step counter
    next_id: int = 1               # ids are never reused
    people: dict = field(default_factory=dict)        # id -> Person, in id order
    last_step_time: Optional[float] = None            # schedule anchor: nominal time of the last step (None = clock not started)
    seen_events: dict = field(default_factory=dict)   # (cid, seq) -> None, oldest first, bounded


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

_MASK64 = (1 << 64) - 1


def _rand(state: SimState) -> float:
    """Next float in [0, 1) from the state's SplitMix64 generator."""
    state.rng_state = (state.rng_state + 0x9E3779B97F4A7C15) & _MASK64
    z = state.rng_state
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & _MASK64
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & _MASK64
    z ^= z >> 31
    return (z >> 11) / float(1 << 53)


def _randint(state: SimState, bounds: tuple) -> int:
    lo, hi = bounds
    return lo + int(_rand(state) * (hi - lo + 1))


def _look(person_id: int) -> int:
    """Deterministic 32-bit hash of the id (murmur3 finaliser); every bit is well mixed."""
    h = person_id & 0xFFFFFFFF
    h ^= h >> 16
    h = (h * 0x85EBCA6B) & 0xFFFFFFFF
    h ^= h >> 13
    h = (h * 0xC2B2AE35) & 0xFFFFFFFF
    h ^= h >> 16
    return h


def _walk_steps(a: tuple, b: tuple) -> int:
    d = abs(a[0] - b[0]) + abs(a[1] - b[1])
    if d <= 3.0:
        return 1
    if d <= 6.0:
        return 2
    return 3


def _eta_from(place: Optional[str], zone: str) -> int:
    """Walk length in steps (1 to 3) from a room, the hallway or the entrance to ``zone``."""
    dest = _ZONE_XY.get(zone)
    if dest is None:
        return 2
    if place is None:
        src = _ENTRANCE_XY
    elif place == CORRIDOR:
        src = _HALLWAY_XY
    else:
        src = _ZONE_XY.get(place)
        if src is None:
            return 2
    steps = _walk_steps(src, dest)
    key = frozenset((CORRIDOR if place == CORRIDOR else ("entrance" if place is None else place), zone))
    return max(steps, _ETA_MIN.get(key, 1))


# Real walking routes are longer than the grid distance for a few pairs (they detour around the
# loft or run the full width of the plan). The people layer measured these routes: at a normal
# plan width the pairs below need more time than their grid distance allows.
_ETA_MIN = {
    **{frozenset((o, m)): 2 for o in ("office_1", "office_2") for m in ("meeting_room_1", "meeting_room_2", "meeting_room_3")},
    frozenset(("office_2", "office_6")): 3,
    frozenset((CORRIDOR, "office_2")): 3,
    frozenset(("entrance", "meeting_room_5")): 2,
}


def _counts(state: SimState) -> tuple:
    """(occupants per zone, inbound reservations per zone)."""
    occ = {zid: 0 for zid in state.zone_ids}
    inbound = {zid: 0 for zid in state.zone_ids}
    for p in state.people.values():
        if p.zone != CORRIDOR:
            occ[p.zone] += 1
        elif p.to is not None:
            inbound[p.to] += 1
    return occ, inbound


def _free_slot(state: SimState, zone: str, ignore_id: int = 0) -> int:
    """Lowest slot in ``zone`` that is neither occupied nor reserved; -1 if none."""
    taken = set()
    for p in state.people.values():
        if p.id == ignore_id:
            continue
        if p.zone == zone:
            taken.add(p.slot)
        elif p.to == zone:
            taken.add(p.to_slot)
    for slot in range(state.caps[zone]):
        if slot not in taken:
            return slot
    return -1


def _pausers(state: SimState) -> int:
    return sum(1 for p in state.people.values() if p.zone == CORRIDOR and p.to is None)


def _pick_destination(state: SimState, person: Person, from_place: Optional[str], exclude: tuple) -> Optional[str]:
    """Weighted choice among rooms with a free place (reservations counted)."""
    occ, inbound = _counts(state)
    if from_place is None:
        from_kind = "entrance"
    elif from_place == CORRIDOR:
        from_kind = state.zone_types.get(person.origin, "entrance")
    else:
        from_kind = state.zone_types[from_place]
    prefs = _TYPE_PREF[from_kind]

    options, weights, total = [], [], 0.0
    for zid in state.zone_ids:
        if zid in exclude:
            continue
        load = occ[zid] + inbound[zid]
        if load >= state.caps[zid]:
            continue
        ztype = state.zone_types[zid]
        by_load = _LOAD_PREF[ztype]
        weight = prefs[ztype] * by_load[min(load, len(by_load) - 1)]
        if zid == person.home:
            weight *= HOME_BONUS
        weight *= _ETA_PREF[_eta_from(from_place, zid)]
        weight = max(weight, _MIN_WEIGHT)
        options.append(zid)
        weights.append(weight)
        total += weight
    if not options:
        return None
    pick = _rand(state) * total
    for zid, weight in zip(options, weights):
        pick -= weight
        if pick < 0:
            return zid
    return options[-1]


def _send(state: SimState, person: Person, from_place: Optional[str], dest: str) -> None:
    """Phase one of a move: the person is in the corridor with a reserved place in ``dest``."""
    slot = _free_slot(state, dest, ignore_id=person.id)
    eta = _eta_from(from_place, dest)
    if person.zone != CORRIDOR:
        person.origin = person.zone
    person.zone = CORRIDOR
    person.slot = -1
    person.to = dest
    person.to_slot = slot
    person.eta = eta
    person.dwell = 0
    person.waited = 0
    # Whoever is waiting in a meeting room stays until the newcomer has sat down.
    if state.zone_types[dest] == "meeting_room":
        for other in state.people.values():
            if other.zone == dest and other.dwell < eta + 2:
                other.dwell = eta + 2


def _settle(state: SimState, person: Person) -> None:
    """Set the dwell timer of someone who has just taken a place in a room."""
    ztype = state.zone_types[person.zone]
    person.waited = 0
    if ztype == "office":
        person.home = person.zone
        person.dwell = _randint(state, OFFICE_DWELL)
    elif ztype == "loft":
        person.dwell = _randint(state, LOFT_DWELL)
    else:
        others = [q for q in state.people.values() if q.zone == person.zone and q.id != person.id]
        if not others:
            person.dwell = _randint(state, MEETING_WAIT)
        elif len(others) == 1:
            # A pair forms: both stay for the length of the meeting, then disperse.
            length = _randint(state, MEETING_LENGTH)
            person.dwell = length + _randint(state, (0, MEETING_JITTER))
            others[0].dwell = max(others[0].dwell, length + _randint(state, (0, MEETING_JITTER)))
        else:
            # Joining a meeting in progress: leave when the others do.
            remaining = min(q.dwell for q in others)
            person.dwell = max(MEETING_LATE_MIN, remaining) + _randint(state, (0, MEETING_JITTER))


def _starts_per_step(pop: int) -> int:
    """How many people may leave a room in one step (a small share of the floor)."""
    return 1 + pop // 14


# --------------------------------------------------------------------------
# Public API: queries
# --------------------------------------------------------------------------

def new_state(zones, seed: int = 0) -> SimState:
    """An empty floor. ``zones`` is the app's ZONES list: [{"id", "name", "type"}, ...]."""
    zone_ids, zone_types, caps = [], {}, {}
    for zone in zones:
        zid, ztype = zone["id"], zone["type"]
        if ztype not in SIM_CAPACITY:
            raise ValueError(f"unknown zone type {ztype!r} for zone {zid!r}")
        if zid == CORRIDOR or zid in zone_types:
            raise ValueError(f"invalid or duplicate zone id {zid!r}")
        zone_ids.append(zid)
        zone_types[zid] = ztype
        caps[zid] = SIM_CAPACITY[ztype]
    seed = int(seed)
    state = SimState(zone_ids=zone_ids, zone_types=zone_types, caps=caps, seed=seed, rng_state=seed & _MASK64)
    check_invariant(state)
    return state


def max_population(state: SimState) -> int:
    return sum(state.caps.values())


def population(state: SimState) -> int:
    return len(state.people)


def occupancy(state: SimState) -> dict:
    """Headcount per zone (all zones, corridor excluded). People walking are in no zone."""
    return _counts(state)[0]


def corridor_count(state: SimState) -> int:
    return sum(1 for p in state.people.values() if p.zone == CORRIDOR)


# --------------------------------------------------------------------------
# Public API: roster changes
# --------------------------------------------------------------------------

def add_person(state: SimState) -> bool:
    """A new person enters at the entrance with a reserved destination. False at max population."""
    if population(state) >= max_population(state):
        return False
    pid = state.next_id
    person = Person(id=pid, zone=CORRIDOR, slot=-1, to=None, to_slot=-1, eta=0, look=_look(pid))
    # Below max population there is always a free place: pausers hold none.
    dest = _pick_destination(state, person, None, ())
    if dest is None:  # unreachable; kept so a bug cannot create a person with nowhere to go
        return False
    state.next_id += 1
    state.people[pid] = person
    _send(state, person, None, dest)
    check_invariant(state)
    return True


def remove_person(state: SimState) -> bool:
    """Delete the most recently added person (highest id), wherever they are. False at 0."""
    if not state.people:
        return False
    del state.people[max(state.people)]
    check_invariant(state)
    return True


def move_person(state: SimState, person_id, to_zone) -> tuple:
    """Drag and drop: put a person straight into a room. Returns (ok, reason).

    Reasons: "ok", "same_room" (no-op success), "unknown_person", "unknown_zone", "full".
    A rejected drop leaves the state untouched.
    """
    if type(person_id) is not int or person_id not in state.people:
        return False, "unknown_person"
    if type(to_zone) is not str or to_zone not in state.caps:
        return False, "unknown_zone"
    person = state.people[person_id]
    if person.zone == to_zone:
        return True, "same_room"

    occ, inbound = _counts(state)
    load = occ[to_zone] + inbound[to_zone]
    if person.to == to_zone:
        load -= 1                      # the person's own reservation does not count against them
    if load >= state.caps[to_zone]:
        return False, "full"

    slot = person.to_slot if person.to == to_zone else _free_slot(state, to_zone, ignore_id=person.id)
    if person.zone != CORRIDOR:
        person.origin = person.zone
    person.zone = to_zone
    person.slot = slot
    person.to = None
    person.to_slot = -1
    person.eta = 0
    _settle(state, person)
    # The drop sticks: the person, and the room they joined, stay long enough
    # for the room's readings to respond visibly.
    person.dwell = _randint(state, DROP_DWELL)
    for other in state.people.values():
        if other.zone == to_zone and other.id != person.id:
            other.dwell = max(other.dwell, _randint(state, DROP_HOLD))
    check_invariant(state)
    return True, "ok"


def apply_event(state: SimState, event) -> tuple:
    """Validate and apply an untrusted browser event (contract section 4). Never raises on bad input.

    Returns (ok, reason). Reasons besides move_person's: "bad_event" (not a mapping,
    missing or extra keys), "bad_type", "bad_id", "bad_zone", "bad_seq", "bad_cid",
    "duplicate" (this (cid, seq) was already processed).
    """
    if not isinstance(event, Mapping):
        return False, "bad_event"
    try:
        if len(event) != len(_EVENT_KEYS) or set(event.keys()) != _EVENT_KEYS:
            return False, "bad_event"
        etype, pid, to_zone, seq, cid = event["type"], event["id"], event["to"], event["seq"], event["cid"]
    except Exception:
        return False, "bad_event"

    if type(etype) is not str or etype != "move":
        return False, "bad_type"
    if type(cid) is not str or not 1 <= len(cid) <= _MAX_EVENT_STR:
        return False, "bad_cid"
    if type(seq) is not int or not 0 <= seq <= _MAX_EVENT_SEQ:
        return False, "bad_seq"
    if type(pid) is not int or not 1 <= pid <= _MAX_EVENT_ID:
        return False, "bad_id"
    if type(to_zone) is not str or len(to_zone) > _MAX_EVENT_STR:
        return False, "bad_zone"

    key = (cid, seq)
    if key in state.seen_events:
        return False, "duplicate"
    state.seen_events[key] = None
    while len(state.seen_events) > SEEN_EVENTS_MAX:
        del state.seen_events[next(iter(state.seen_events))]

    result = move_person(state, pid, to_zone)
    check_invariant(state)
    return result


# --------------------------------------------------------------------------
# Public API: time
# --------------------------------------------------------------------------

def step(state: SimState) -> None:
    """One sim step: walkers advance and arrive, pausers look for a room, a few people set off."""
    state.tick += 1
    people = list(state.people.values())  # id order

    # 1. Walkers. Arrival is phase two of the move: the headcount of the target rises now.
    for p in people:
        if p.zone == CORRIDOR and p.to is not None:
            p.eta -= 1
            if p.eta <= 0:
                p.zone, p.slot = p.to, p.to_slot
                p.to, p.to_slot, p.eta = None, -1, 0
                _settle(state, p)

    # 2. Hallway pausers. They prefer a room other than the one they just left,
    #    and settle for any free place once their patience runs out.
    for p in people:
        if p.zone == CORRIDOR and p.to is None:
            if p.dwell > 0:
                p.dwell -= 1
            if p.dwell > 0:
                continue
            p.waited += 1
            exclude = (p.origin,) if (p.origin and p.waited <= PAUSE_PATIENCE) else ()
            dest = _pick_destination(state, p, CORRIDOR, exclude)
            if dest is not None:
                _send(state, p, CORRIDOR, dest)

    # 3. People in rooms. Only a small share may set off in one step; the most
    #    overdue go first. With nowhere to go (floor at or near capacity) a
    #    person steps into the hallway for a moment, which frees a place and
    #    keeps the floor moving.
    due = []
    for p in people:
        if p.zone != CORRIDOR:
            p.dwell -= 1
            if p.dwell <= 0:
                due.append(p)
    due.sort(key=lambda q: (q.dwell, q.id))
    in_corridor = sum(1 for p in people if p.zone == CORRIDOR)
    starts = min(_starts_per_step(len(people)), max(0, CORRIDOR_SOFT_MAX - in_corridor))
    for p in due:
        if starts <= 0:
            break
        dest = _pick_destination(state, p, p.zone, (p.zone,))
        if dest is not None:
            _send(state, p, p.zone, dest)
            starts -= 1
        elif _pausers(state) < MAX_PAUSERS:
            p.origin = p.zone
            p.zone, p.slot = CORRIDOR, -1
            p.to, p.to_slot, p.eta = None, -1, 0
            p.dwell = _randint(state, PAUSE_STEPS)
            p.waited = 0
            starts -= 1

    check_invariant(state)


def advance(state: SimState, now: float, max_steps: int = 3) -> int:
    """Wall-clock driver: run the sim steps that are due at time ``now``; return how many ran.

    - The first call after creation (``last_step_time is None``) only starts the
      clock and runs nothing. Set ``state.last_step_time = None`` to restart the
      clock the same way after the simulation has been switched off and on.
    - Steps due = floor((now - last_step_time + STEP_TOLERANCE) / STEP_SECONDS).
      ``last_step_time`` is the schedule's anchor: the nominal time of the last
      step, not the time of the call that ran it.
    - When 1 to ``max_steps`` steps are due they all run and the anchor moves
      on by exactly that many intervals, so the delay of the call that runs a
      step (timer jitter, render time) is not added to the schedule: the
      long-run rate is one step per STEP_SECONDS. A call that lands up to
      STEP_TOLERANCE early still runs its step (the anchor may then be that
      little ahead of ``now``).
    - When more than ``max_steps`` are due (a long pause) only ``max_steps``
      run and the anchor is reset to ``now``: the rest of the backlog is
      dropped and there is never a burst later.
    - Never more than ``max_steps`` steps in one call; a second call at the same
      instant runs nothing.
    - A clock that went backwards (more than STEP_TOLERANCE before the anchor),
      or a non-finite ``now``, runs nothing; the former restarts the clock.
    """
    try:
        now = float(now)
    except (TypeError, ValueError):
        return 0
    if not math.isfinite(now):
        return 0
    last = state.last_step_time
    if last is None or now < last - STEP_TOLERANCE:
        state.last_step_time = now
        return 0
    due = int((now - last + STEP_TOLERANCE) // STEP_SECONDS)
    if due <= 0:
        return 0
    cap = max(0, int(max_steps))
    if due > cap:
        count = cap
        state.last_step_time = now           # drop the backlog
    else:
        count = due
        state.last_step_time = last + due * STEP_SECONDS
    for _ in range(count):
        step(state)
    return count


def check_invariant(state: SimState) -> None:
    """Raise AssertionError if the roster breaks the contract (section 2, rule 6)."""
    zones = state.caps
    occ = {zid: 0 for zid in zones}
    inbound = {zid: 0 for zid in zones}
    used = {zid: set() for zid in zones}
    corridor = 0
    last_id = 0
    for key, p in state.people.items():
        where = f"person {p.id}"
        assert key == p.id, f"{where}: stored under key {key}"
        assert type(p.id) is int and 1 <= p.id < state.next_id, f"{where}: id outside 1..{state.next_id - 1}"
        assert p.id > last_id, f"{where}: roster not in id order"
        last_id = p.id
        assert p.look == _look(p.id), f"{where}: look {p.look} is not the hash of the id"
        if p.zone == CORRIDOR:
            corridor += 1
            assert p.slot == -1, f"{where}: in the corridor with slot {p.slot}"
            if p.to is None:
                assert p.to_slot == -1 and p.eta == 0, f"{where}: pausing with to_slot {p.to_slot}, eta {p.eta}"
            else:
                assert p.to in zones, f"{where}: walking to unknown zone {p.to!r}"
                assert type(p.to_slot) is int and 0 <= p.to_slot < zones[p.to], \
                    f"{where}: reserved slot {p.to_slot} outside {p.to}"
                assert type(p.eta) is int and 1 <= p.eta <= 3, f"{where}: walking with eta {p.eta}"
                assert p.to_slot not in used[p.to], f"{where}: slot {p.to_slot} of {p.to} taken twice"
                used[p.to].add(p.to_slot)
                inbound[p.to] += 1
        else:
            assert p.zone in zones, f"{where}: in unknown zone {p.zone!r}"
            assert type(p.slot) is int and 0 <= p.slot < zones[p.zone], f"{where}: slot {p.slot} outside {p.zone}"
            assert p.to is None and p.to_slot == -1 and p.eta == 0, \
                f"{where}: in {p.zone} but still has to={p.to!r}, to_slot={p.to_slot}, eta={p.eta}"
            assert p.slot not in used[p.zone], f"{where}: slot {p.slot} of {p.zone} taken twice"
            used[p.zone].add(p.slot)
            occ[p.zone] += 1
    for zid, cap in zones.items():
        assert occ[zid] + inbound[zid] <= cap, \
            f"{zid}: {occ[zid]} occupants + {inbound[zid]} inbound exceeds capacity {cap}"
    pop = len(state.people)
    assert sum(occ.values()) + corridor == pop, \
        f"headcount mismatch: {sum(occ.values())} in zones + {corridor} in corridor != population {pop}"
    assert pop <= sum(zones.values()), f"population {pop} above maximum {sum(zones.values())}"
    assert len(state.seen_events) <= SEEN_EVENTS_MAX, "processed-event memory is unbounded"


# --------------------------------------------------------------------------
# Public API: telemetry and payload (pure functions)
# --------------------------------------------------------------------------

def coupled_zone_step(zone_type: str, prev: dict, people: int, sim_cap: int, rng, bounds: dict, baseline: dict) -> dict:
    """One sim step of a zone's readings, driven by its headcount.

    ``occupancy`` in the result is exactly ``float(people)``. CO2, TVOC and PM2.5
    move a fixed fraction of the way toward an occupancy-dependent target each
    step, plus a little noise, clipped to ``bounds``. An empty room settles at
    ``baseline``. ``rng`` is a ``numpy.random.Generator`` supplied by the caller;
    ``bounds`` / ``baseline`` are the app's ZONE_TYPE_BOUNDS / ZONE_TYPE_BASELINE
    entries for ``zone_type``.
    """
    count = max(0, int(people))
    cap = max(1, int(sim_cap))
    load = min(1.0, count / cap) ** OCCUPANCY_EXPONENT
    reading = {}
    for name in _AIR_FIELDS:
        spec = COUPLING[name]
        lo, hi = float(bounds[name][0]), float(bounds[name][1])
        base = float(baseline[name])
        gain = spec["gain"].get(zone_type, _DEFAULT_GAIN[name])
        target = base + gain * load * (hi - base)
        try:
            before = float(prev[name])
        except (KeyError, TypeError, ValueError):
            before = base
        if not math.isfinite(before):
            before = base
        value = before + spec["rate"] * (target - before) + float(rng.normal(0.0, spec["noise"]))
        reading[name] = float(min(max(value, lo), hi))
    reading["occupancy"] = float(count)
    return reading


def building_aggregate(zone_readings: dict, occ: dict) -> dict:
    """Building CO2 / TVOC / PM2.5 as a weighted mean of the zone readings.

    Zone weight = headcount + FLOOR_WEIGHT, where ``occ`` is ``occupancy(state)``.
    Busy rooms count for more, but every room keeps a floor weight, so a few
    people in one room cannot swing the whole building. People in the corridor
    are in no zone and add no weight. With nobody in any room all weights are
    equal: the plain mean over all zones.
    """
    zone_ids = list(zone_readings)
    if not zone_ids:
        return {name: 0.0 for name in _AIR_FIELDS}
    weights = [max(0.0, float(occ.get(zid, 0))) + FLOOR_WEIGHT for zid in zone_ids]
    total = sum(weights)
    if total <= 0:
        weights, total = [1.0] * len(zone_ids), float(len(zone_ids))
    return {
        name: float(sum(w * float(zone_readings[zid][name]) for zid, w in zip(zone_ids, weights)) / total)
        for name in _AIR_FIELDS
    }


def to_client(state: SimState, enabled: bool = True) -> dict:
    """The component's ``data`` payload (contract section 3). Plain JSON types only."""
    return {
        "v": PAYLOAD_VERSION,
        "enabled": bool(enabled),
        "tick": int(state.tick),
        "step_ms": int(round(STEP_SECONDS * 1000)),
        "entrance": ENTRANCE,
        "caps": {zid: int(state.caps[zid]) for zid in state.zone_ids},
        "people": [
            {
                "id": int(p.id),
                "zone": str(p.zone),
                "slot": int(p.slot),
                "to": None if p.to is None else str(p.to),
                "to_slot": int(p.to_slot),
                "eta": int(p.eta),
                "look": int(p.look),
            }
            for _, p in sorted(state.people.items())
        ],
    }
