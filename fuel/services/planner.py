"""Orchestrates geocoding, routing, station matching and fuel optimisation."""

import time

import numpy as np
from django.conf import settings
from django.core.cache import cache

from .geocoding import geocode
from .optimizer import plan_fuel_stops
from .routing import OSRMClient
from .stations import get_station_index

MAX_GEOMETRY_POINTS = 1500


def _route_cache_key(start, finish):
    return "route:{:.4f},{:.4f}:{:.4f},{:.4f}".format(start.latitude, start.longitude, finish.latitude, finish.longitude)


def get_route(start, finish, client=None):
    """Return (route, cache_hit). The routing API is called at most once per origin/destination pair."""
    key = _route_cache_key(start, finish)
    route = cache.get(key)
    if route is not None:
        return route, True
    route = (client or OSRMClient()).route(start.latitude, start.longitude, finish.latitude, finish.longitude)
    cache.set(key, route)
    return route, False


def simplify(coords: np.ndarray, max_points: int = MAX_GEOMETRY_POINTS) -> list[list[float]]:
    """Uniform down-sampling for the response payload; GeoJSON order is [lon, lat]."""
    if len(coords) > max_points:
        idx = np.unique(np.linspace(0, len(coords) - 1, max_points).astype(int))
        coords = coords[idx]
    return [[round(lon, 5), round(lat, 5)] for lat, lon in coords]


def plan_trip(start_query: str, finish_query: str, client=None) -> dict:
    t0 = time.perf_counter()
    cfg = settings.FUEL_PLANNER
    start, finish = geocode(start_query), geocode(finish_query)

    route, cache_hit = get_route(start, finish, client)
    index = get_station_index()
    candidates = index.candidates_along(route, cfg["MAX_DETOUR_MILES"])
    stops = plan_fuel_stops(
        candidates,
        total_miles=route.distance_miles,
        range_miles=cfg["VEHICLE_RANGE_MILES"],
        mpg=cfg["MILES_PER_GALLON"],
        min_fill_gallons=cfg["MIN_FILL_GALLONS"],
    )

    fuel_stops = []
    for order, stop in enumerate(stops, start=1):
        row = index.by_id[stop.candidate.station_id]
        fuel_stops.append(
            {
                "stop": order,
                "station_id": row["opis_id"],
                "name": row["name"],
                "address": row["address"],
                "city": row["city"],
                "state": row["state"],
                "lat": row["latitude"],
                "lon": row["longitude"],
                "price_per_gallon": round(stop.candidate.price, 3),
                "mile_marker": round(stop.candidate.mile, 1),
                "distance_from_route_miles": round(stop.candidate.off_route_miles, 1),
                "fuel_on_arrival_miles": round(stop.fuel_on_arrival_miles, 1),
                "gallons": round(stop.gallons, 2),
                "cost": round(stop.cost, 2),
            }
        )

    total_gallons = sum(s.gallons for s in stops)
    total_cost = sum(s.cost for s in stops)
    return {
        "start": start.as_dict(),
        "finish": finish.as_dict(),
        "summary": {
            "distance_miles": round(route.distance_miles, 1),
            "duration_hours": round(route.duration_seconds / 3600, 2),
            "vehicle_range_miles": cfg["VEHICLE_RANGE_MILES"],
            "miles_per_gallon": cfg["MILES_PER_GALLON"],
            "fuel_stops": len(fuel_stops),
            "total_gallons": round(total_gallons, 2),
            "total_fuel_cost": round(total_cost, 2),
            "average_price_per_gallon": round(total_cost / total_gallons, 3) if total_gallons else None,
            "candidate_stations_on_route": len(candidates),
        },
        "fuel_stops": fuel_stops,
        "route": {"type": "LineString", "coordinates": simplify(route.coordinates)},
        "meta": {
            "routing_api_calls": 0 if cache_hit else 1,
            "route_cache_hit": cache_hit,
            "compute_ms": round((time.perf_counter() - t0) * 1000, 1),
            "assumptions": [
                "Vehicle starts with a full tank and arrives empty; cost covers fuel bought en route.",
                "Stations are geocoded to their city centroid; candidates are within "
                f"{cfg['MAX_DETOUR_MILES']:.0f} miles of the route.",
            ],
        },
    }
