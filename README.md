# LoopTrack

LoopTrack is a mobile-friendly Python web app for planning and following closed-loop routes.

## Stack

- `uv` for environment and dependency management
- `NiceGUI` (FastAPI-based) for the web UI
- `Leaflet` via `ui.leaflet` for map interaction
- `OSRM` API for path snapping and route generation
- `Geopy` and internal Haversine helpers for distance logic

## Run

```bash
uv run app.py
```

Open `http://localhost:8080`.

## Mobile test with ngrok

In a second terminal:

```bash
ngrok http 8080
```

Open the ngrok URL in Safari and add it to Home Screen for a PWA-like experience.

## Features implemented

- Tap map to add ordered waypoints
- Automatic closed-loop route (`A -> ... -> A`)
- OSRM walking/cycling route snapping (`geometries=geojson`)
- Live GPS tracking using browser geolocation
- Progress tracking to the next waypoint (Haversine)
- Mid-run waypoint insertion via `Insert Index` + map tap
- Dynamic reroute when off-route threshold is exceeded
- JSON export/import for waypoint persistence

## Project files

- `app.py`: NiceGUI page, map events, state, tracking, rerouting
- `routing.py`: OSRM API integration and route parsing
- `utils.py`: geospatial math, waypoint labels, JSON helpers
