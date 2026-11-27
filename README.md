# Fuel Route Planner API

A Django REST API that takes a start and finish location in the USA and returns the driving route, the most cost-effective fuel stops along it, and the total fuel cost, for a vehicle with a 500-mile range that achieves 10 MPG.

- **One external call per trip.** Locations are geocoded offline and routes are cached, so a request makes at most one call to the routing API, and repeat requests (including the map view) make none.
- **Fast.** Station matching and optimization take about 25 ms for a coast-to-coast route in local benchmarks (35k route points, 6.6k stations). End-to-end latency is dominated by the single routing call.
- **Free services only.** Routing: [OSRM](https://project-osrm.org/) public server (no API key). Map: Leaflet with keyless basemaps (Esri World Street Map by default; OpenTopoMap and OpenStreetMap selectable).

## Stack

| Component | Choice |
|---|---|
| Framework | Django 6.1 (latest stable), Django REST Framework |
| API docs | drf-spectacular (OpenAPI 3, Swagger UI) |
| Spatial matching | NumPy + SciPy `cKDTree` on unit-sphere coordinates |
| Storage | SQLite (stations), Django cache (routes) |

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py load_stations          # imports data/fuel-prices-for-be-assessment.csv
python manage.py runserver
```

Requires Python 3.12+.

| URL | Purpose |
|---|---|
| `POST /api/route/` | Plan a trip (JSON body) |
| `GET /api/route/?start=...&finish=...` | Same, with query parameters |
| `GET /api/route/map/?start=...&finish=...` | Interactive map of the route and stops |
| `GET /api/docs/` | Swagger UI |
| `GET /api/schema/` | OpenAPI schema |

A Postman collection is included in `postman_collection.json`.

## Usage

```bash
curl -X POST http://127.0.0.1:8000/api/route/ \
  -H "Content-Type: application/json" \
  -d '{"start": "Chicago, IL", "finish": "Houston, TX"}'
```

`start` and `finish` accept `"City, ST"`, `"City, State Name"` or `"lat,lon"`.

Response (abridged, values are illustrative):

```json
{
  "start":  {"name": "Chicago, IL", "lat": 41.88, "lon": -87.63},
  "finish": {"name": "Houston, TX", "lat": 29.76, "lon": -95.37},
  "summary": {
    "distance_miles": 1083.4,
    "duration_hours": 15.9,
    "fuel_stops": 2,
    "total_gallons": 58.34,
    "total_fuel_cost": 171.12,
    "average_price_per_gallon": 2.933
  },
  "fuel_stops": [
    {"stop": 1, "name": "...", "city": "...", "state": "MO", "mile_marker": 412.3,
     "price_per_gallon": 2.899, "gallons": 31.2, "cost": 90.45, "lat": 0, "lon": 0}
  ],
  "route": {"type": "LineString", "coordinates": [[-87.63, 41.88], "..."]},
  "map_url": "http://127.0.0.1:8000/api/route/map/?start=Chicago%2C+IL&finish=Houston%2C+TX",
  "meta": {"routing_api_calls": 1, "route_cache_hit": false, "compute_ms": 96.8}
}
```

The `route` field is GeoJSON, so it can be dropped straight into any map library. `map_url` opens a ready-made Leaflet map.

Error responses: `400` for invalid or non-US locations, `422` when the trip can't be completed within the vehicle range, and `502` when the routing service is unavailable.

## How it works

```
request ─▶ geocode (offline) ─▶ route (OSRM, cached) ─▶ match stations (KD-tree) ─▶ optimize ─▶ response
```

1. **Station import** (`load_stations`). The OPIS file has 8,151 rows. Canadian rows are dropped, duplicate truck stops are collapsed to their lowest price, and each station is geocoded to its city centroid using a bundled US cities dataset (`data/us_cities.csv`). Result: 6,614 stations, and 6 US cities that could not be matched are reported. Geocoding happens once, at import time, not per request.
2. **Geocoding inputs.** Start and finish are resolved with the same offline dataset, which costs no API calls.
3. **Routing.** One OSRM call returns the full route geometry (encoded polyline) and road distance. The route is cached by origin and destination.
4. **Station matching.** Route vertices go into a KD-tree, and every station is queried against it in a single vectorized call. Stations within `MAX_DETOUR_MILES` (default 10) of the route are candidates, each with its mile marker along the route.
5. **Optimization** (`fuel/services/optimizer.py`). This is a greedy algorithm for the fixed-route refueling problem, which is cost-optimal when partial fills are allowed:
   - At each station, look ahead one full tank (500 miles).
   - If a cheaper station is in reach, buy only enough fuel to get there.
   - Otherwise, if the destination is in reach, buy only enough to finish.
   - Otherwise, fill up and go on to the cheapest station in range.

   A practical refinement removes near-empty stops: optional top-ups under `MIN_FILL_GALLONS` (default 10) are skipped, and small mandatory top-ups are merged into the previous stop when its tank has room. In a benchmark on a New York to Los Angeles corridor this cuts the plan from 12 stops to 8 for about $2 more (0.3%). Set `MIN_FILL_GALLONS=0` for the pure cost optimum.

## Assumptions

- The vehicle leaves the origin with a **full tank** and arrives with an empty one. `total_fuel_cost` is the money spent at fuel stops en route, so a trip under 500 miles costs $0 and needs no stops.
- Station coordinates are **city centroids**, because the file has no coordinates or geocodable street addresses (most addresses are interstate exits). The 10-mile corridor absorbs that error.
- When a truck stop appears more than once in the file, the **lowest price** is used.
- Only stations in the 50 US states and DC are used. Canadian provinces in the file are ignored.
- Detour distance from the route to a station is reported but not added to the trip distance.
- The public OSRM server is a demo service with fair-use limits. For production, point `ROUTING_BASE_URL` to a self-hosted OSRM instance.

## Configuration

All settings are optional environment variables:

| Variable | Default | Meaning |
|---|---|---|
| `VEHICLE_RANGE_MILES` | 500 | Full-tank range |
| `MILES_PER_GALLON` | 10 | Fuel efficiency |
| `MAX_DETOUR_MILES` | 10 | Max station distance from the route |
| `MIN_FILL_GALLONS` | 10 | Smallest optional top-up worth a stop |
| `ROUTING_BASE_URL` | `https://router.project-osrm.org` | OSRM server |
| `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS` | dev values | Standard Django settings |

## Tests

```bash
python manage.py test
```

There are 17 tests. They cover the optimizer (edge cases, minimal purchases, unreachable gaps, stop merging), the API (status codes, payload, off-route filtering), the guarantee that the routing API is called once across the JSON and map endpoints, offline geocoding, and polyline decoding. The routing API is mocked, so the tests run offline.

## Project layout

```
config/                     Django settings and URLs
fuel/
  models.py                 FuelStation
  views.py, serializers.py  DRF endpoints and OpenAPI schemas
  services/
    geocoding.py            Offline US city geocoder
    routing.py              OSRM client and polyline decoder
    stations.py             In-memory KD-tree station index
    optimizer.py            Fuel stop algorithm
    planner.py              Orchestration, caching, response shaping
  management/commands/load_stations.py
  templates/fuel/map.html   Leaflet map
data/                       Fuel prices CSV and US cities dataset
```

## Data sources

- Fuel prices: provided by the assessment (`data/fuel-prices-for-be-assessment.csv`).
- US city coordinates: [kelvins/US-Cities-Database](https://github.com/kelvins/US-Cities-Database).
- Routing: OSRM. Map tiles: © Esri; © OpenTopoMap (CC-BY-SA); map data © OpenStreetMap contributors.
