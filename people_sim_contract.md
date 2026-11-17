# People simulation: data contract (v1)

Owner of this file: the lead. Agents propose changes; the lead decides and edits.

Python session state owns the roster. The browser only animates and reports drops.

## 1. Vocabulary

- **Zone ids** (13): `office_1` … `office_6`, `loft`, `meeting_room_1` … `meeting_room_6`.
  Zone type is `office`, `loft` or `meeting_room`.
- **`"corridor"`**: the one non-room location. A person is in the corridor while walking
  between rooms, while entering the floor, or during a short hallway pause.
- **Simulation capacity**: `SIM_CAPACITY = {"office": 2, "meeting_room": 3, "loft": 3}`.
  Maximum population = 6×2 + 6×3 + 3 = **33**.
- **Sim step**: one tick of the people simulation, nominally every 2000 ms of wall time.
  It is not the app's rerun counter.

## 2. Server model (what `people_sim.py` guarantees)

Each person has:

| field | type | meaning |
|---|---|---|
| `id` | int ≥ 1 | unique for the session, never reused |
| `zone` | zone id or `"corridor"` | where the person **is counted** now |
| `slot` | int, `0 … cap−1`, or `-1` in the corridor | stable position index inside the room |
| `to` | zone id or `null` | destination while in the corridor; `null` when in a room or pausing in the hallway |
| `to_slot` | int or `-1` | slot reserved in `to` |
| `eta` | int ≥ 0 | sim steps until arrival at `to` (0 when not walking) |
| `look` | int ≥ 0 | deterministic function of `id`; the client maps it to skin/hair/shirt |

Rules:

1. A move by the simulation is two-phase. At departure the person leaves the room
   (`zone="corridor"`, `to`/`to_slot` reserved, `eta ≥ 1`); `eta` steps later they
   arrive (`zone=to`, `slot=to_slot`). So a room's headcount drops when the figure walks
   out and the target's rises when it arrives.
2. Capacity is checked against `occupants + inbound reservations`. It is never exceeded,
   and two people never share a `(zone, slot)`.
3. A new person (`+`) starts in the corridor at the entrance with a reserved destination.
4. A removed person (`−`) is deleted from the roster at once. Removal order is
   last-in-first-out (highest `id`). The client walks the orphaned figure to the
   entrance and removes it.
5. A drop (drag and drop) is applied atomically: the person is in the target room on the
   next render, with a slot, no transit.
6. Invariant, checked by `check_invariant(state)` after every mutation:
   - every person is in exactly one zone or the corridor;
   - `sum(zone occupancy) + corridor count == population`;
   - for each zone, `occupancy + inbound ≤ SIM_CAPACITY`;
   - slots are unique per zone and inside `0 … cap−1`.
7. Zone occupancy used by telemetry is the integer count of people whose `zone` is that
   zone. Building occupancy is the population (corridor included).

## 3. Server → client payload (the component's `data`, every render)

```json
{
  "v": 1,
  "enabled": true,
  "tick": 42,
  "step_ms": 2000,
  "entrance": "south",
  "caps": {"office_1": 2, "loft": 3, "meeting_room_1": 3},
  "people": [
    {"id": 3, "zone": "meeting_room_2", "slot": 1, "to": null, "to_slot": -1, "eta": 0, "look": 2654435769},
    {"id": 7, "zone": "corridor", "slot": -1, "to": "office_4", "to_slot": 0, "eta": 1, "look": 1013904242}
  ]
}
```

- `tick` is the sim step counter. Several renders may carry the same `tick`
  (widget reruns between steps); the client must treat a repeated payload as a no-op.
  The people can change while `tick` stays the same (add, remove or drop between
  steps), so "repeated" means the people list is equal, not that `tick` is equal.
- At most 6 people are in the corridor at once, at most 2 of them pausing (`to: null`).
- `caps` lists all 13 zones.
- `entrance` names the point where people enter and leave. `"south"` is the bottom edge
  of the plan at the gutter between `office_5` and `office_6`.
- `people` is sorted by `id`. An id missing from a later payload has been removed.
- `enabled: false` means the simulation is off. The component is normally not mounted at
  all when off; if the client ever receives `enabled: false` it destroys itself.

## 4. Client → server event (drop)

```json
{"type": "move", "id": 7, "to": "office_4", "seq": 12, "cid": "k3f9x2"}
```

- Sent with `setTriggerValue("event", payload)`.
- `cid` is a random string made once per page load; `seq` increases by one per event.
  The server ignores an event whose `(cid, seq)` it has already processed.
- The server validates `type`, that `id` exists, that `to` is a zone id, and capacity
  (counting reservations, not counting the person's own current place). It applies or
  rejects. **The next payload is the answer**: there is no separate acknowledgement.
- The client should refuse obviously invalid drops itself (full room, outside any room)
  with the snap-back cue and not send them. The server still validates.

## 5. How the component is mounted (measured on Streamlit 1.58)

```python
comp = st.components.v2.component("ace_people", js=JS_TEXT, css=CSS_TEXT, isolate_styles=False)
result = comp(data=payload, key="people_layer", on_event_change=handler)
```

- The JS is one self-contained ES module passed as a string (no imports):
  `export default function (component) { const { data, setTriggerValue, parentElement } = component; … return cleanup; }`
- The default export is called **once per rerun** with the new `data`. The cleanup
  function is **not** called between reruns, only when the component unmounts (view
  switch, simulation off). So each call must be idempotent: create the singleton once,
  then `sync(data)`.
- `parentElement` is a stable `HTMLDivElement` across reruns (no shadow root, no iframe).
  The script can reach the whole document.
- A node appended to a keyed container (`.st-key-bp_plan`) survived 12 consecutive
  reruns and was removed when the container unmounted. After a remount the default
  export runs again with a new `parentElement`.
- A trigger value reaches Python for exactly one run (`result.event`, and
  `st.session_state["people_layer"]["event"]` inside `on_event_change`), then resets to
  `None`. Two triggers fired in the same frame arrive as one (the last), and the
  callback can fire twice for it. Hence `seq`/`cid`, and one event per user action.

## 6. The clock (measured)

```python
@st.fragment(run_every=2 if sim_on else None)
def _clock(): …  # calls st.rerun() only on timer-driven invocations
```

gives one full-app rerun every 2 s while on (5 runs in 10 s), keeps running on the other
view, and produces no runs at all when off.

## 7. `people_sim.py` public API (pure Python, no Streamlit)

```python
SIM_CAPACITY: dict[str, int]            # by zone type
CORRIDOR = "corridor"
STEP_SECONDS = 2.0

new_state(zones, seed=0) -> SimState    # empty floor; zones = [{"id","name","type"}, …]
max_population(state) -> int
population(state) -> int
occupancy(state) -> dict[str, int]      # all 13 zones, corridor excluded
corridor_count(state) -> int

add_person(state) -> bool               # False at max population
remove_person(state) -> bool            # False at 0; LIFO
move_person(state, person_id, to_zone) -> tuple[bool, str]   # drop; (ok, reason)
apply_event(state, event) -> tuple[bool, str]                # validates + (cid, seq) dedupe

step(state) -> None                     # one sim step
advance(state, now, max_steps=3) -> int # wall-clock driver; returns steps executed
check_invariant(state) -> None          # raises AssertionError

coupled_zone_step(zone_type, prev, people, sim_cap, rng, bounds, baseline) -> dict
building_aggregate(zone_readings, occ) -> dict   # {"co2","tvoc","pm25"}
to_client(state, enabled=True) -> dict  # section 3 payload
```

`bounds` and `baseline` are the app's `ZONE_TYPE_BOUNDS[zone_type]` and
`ZONE_TYPE_BASELINE[zone_type]`, passed in so the module never imports `app.py`.
