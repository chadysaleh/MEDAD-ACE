# ACE Analytics Control Center

Air · Capacity · Efficiency: a facility-intelligence dashboard proof of concept for **Medad Technology**.
It turns simulated sensor telemetry (CO₂, TVOC, PM2.5, occupancy) and live outdoor dust conditions into building-health scores, automation rules and room-level insight across a 13-zone floor plan.

**Live demo: https://medad-ace.streamlit.app/**

![Building overview](docs/screenshots/overview-dark.png)

## Features

- **Building Overview:** Brain Power Index, Building Health, Sick Building Syndrome (SBS) risk and occupancy, with live trend charts and an automation log. Click any tile to chart it.
- **Floor Plan & Zones:** interactive blueprint of 13 rooms. Click a room for its telemetry. Resize the plan with a drag handle and a zoom control.
- **Live simulation:** animated people move between rooms and drive each room's air quality.
- **Live dust & wind feed:** real conditions for a preset city or pasted coordinates, from [Open-Meteo](https://open-meteo.com) (no API key).
- **Edge-triggered automation rules** (HVAC flush, cleaning ticket, HEPA filter, pandemic protocol) with Facilio-style tickets and an audit trail.
- **Dark and light themes**, and an in-app **Documentation** tab.

| Floor plan | Light mode | Documentation |
|---|---|---|
| ![Floor plan](docs/screenshots/floor-plan-dark.png) | ![Light mode](docs/screenshots/floor-plan-light.png) | ![Documentation](docs/screenshots/documentation-dark.png) |

## Run it

Requires Python 3.11+ and Streamlit 1.58 or newer.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

Open http://localhost:8501. Add `?theme=light` for light mode, or `?view=zones` / `?view=docs` to open a tab directly.

## Tests

```bash
python -m unittest discover -s tests
```

## Project layout

| Path | Purpose |
|---|---|
| `app.py` | Streamlit app: analytics engine, UI and views |
| `live_feed.py` | Open-Meteo dust and wind connector (pure Python) |
| `people_sim.py` | Live people simulation (see `people_sim_contract.md`) |
| `people_layer/`, `dust_layer/` | Front-end layers for the floor plan |
| `tests/` | Unit and app-flow tests |

All sensor data is simulated. This is a proof of concept.
