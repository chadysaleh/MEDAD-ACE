# Dust storm view (`ace_dust`)

Display only: it changes no reading, alert or score. Mounted by app.py only while the Zones view
shows and the "Dust storm view" toggle (`dust_storm_on`) is on; with the toggle off nothing of it
is in the page.

## Payload (server -> client, the component's `data`, sent with each rerun)

Built by `dust_view_payload()` in app.py (pure; clamps and validates everything):

```
{
  "v": 1,
  "level": 0.2 | 0.6 | 1,          # dust_risk Low / Medium / Severe (live feed or manual); anything else 0
  "wind": "north",               # the dust blows from the plan's north edge to the south
  "rooms": {"office_1": 0.42, …}, # every zone id: its PM2.5 normalised 0..1 over its type's
                                  # ZONE_TYPE_BOUNDS pm25 range, 3 decimals; bad values 0
  "theme": "dark" | "light"
}
```

The client ignores a payload equal to the last one. A payload without `v: 1` is ignored.

## Client (dust_layer.js)

- One versioned singleton on `window.__aceDust`; the default export is called once per rerun and
  returns a cleanup that Streamlit calls only on unmount.
- One `<canvas class="ace-dust-canvas">` appended to `.st-key-bp_plan`, z-index 12,
  `pointer-events: none` (rooms 8, people figures 14, hovered room 30).
- The level eases over about 3 s; rooms' haze eases with it. Low = a faint drift, Medium = clear blowing dust with clouds, Severe = a dense storm.
- Performance: requestAnimationFrame only; particle budget = plan area / 1300 px², capped at 400,
  cut by 30 % whenever the frame time stays above 20 ms for 1 s (never below 60); device pixel
  ratio capped at 2; delta-time motion; paused while `document.hidden`; no DOM reads or
  allocations per frame (rooms, colours and the gradient are cached, refreshed on resize / payload).
  The loop stops itself when nothing moves. `prefers-reduced-motion`: static haze only.
- Colours: `--ace-amber` and `--ace-orange` read from the page at runtime (both themes).
- Haze alpha: floor haze 0.10 dark / 0.08 light at Severe; a room's own haze up to 0.13 / 0.12;
  the combined haze over any room is capped at 0.24 dark / 0.22 light so room text stays readable.

## Test hooks

`window.__aceDust.debug()` (state snapshot) and `window.__aceDustStats` (page-lifetime counters:
`created`, `destroyed`, `instances`, `loops` = rAF callbacks pending, `frames`, `syncs`, `noops`).
