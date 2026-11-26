"""Routing client for the free OSRM API (one HTTP call per route)."""

from dataclasses import dataclass

import numpy as np
import requests
from django.conf import settings

from .geo import haversine_miles

METERS_PER_MILE = 1609.344


class RoutingError(RuntimeError):
    pass


@dataclass
class Route:
    coordinates: np.ndarray  # shape (n, 2) as (lat, lon)
    cumulative_miles: np.ndarray  # shape (n,), distance along the route at each vertex
    distance_miles: float
    duration_seconds: float


def decode_polyline(encoded: str, precision: int = 5) -> list[tuple[float, float]]:
    """Decode a Google encoded polyline into (lat, lon) pairs."""
    coords, index, lat, lon = [], 0, 0, 0
    factor = 10**precision
    length = len(encoded)
    while index < length:
        deltas = []
        for _ in range(2):
            shift = result = 0
            while True:
                byte = ord(encoded[index]) - 63
                index += 1
                result |= (byte & 0x1F) << shift
                shift += 5
                if byte < 0x20:
                    break
            deltas.append(~(result >> 1) if result & 1 else result >> 1)
        lat += deltas[0]
        lon += deltas[1]
        coords.append((lat / factor, lon / factor))
    return coords


def build_route(coords, distance_miles: float, duration_seconds: float) -> Route:
    arr = np.asarray(coords, dtype=float)
    seg = haversine_miles(arr[:-1, 0], arr[:-1, 1], arr[1:, 0], arr[1:, 1])
    cumulative = np.concatenate(([0.0], np.cumsum(seg)))
    # Scale geometric length to the router's road distance so mile markers line up.
    if cumulative[-1] > 0:
        cumulative *= distance_miles / cumulative[-1]
    return Route(arr, cumulative, distance_miles, duration_seconds)


class OSRMClient:
    def __init__(self, base_url: str | None = None, timeout: float | None = None, session=None):
        cfg = settings.FUEL_PLANNER
        self.base_url = (base_url or cfg["ROUTING_BASE_URL"]).rstrip("/")
        self.timeout = timeout or cfg["ROUTING_TIMEOUT_SECONDS"]
        self.session = session or requests.Session()

    def route(self, start_lat, start_lon, end_lat, end_lon) -> Route:
        url = f"{self.base_url}/route/v1/driving/{start_lon},{start_lat};{end_lon},{end_lat}"
        params = {"overview": "full", "geometries": "polyline", "steps": "false", "alternatives": "false"}
        try:
            resp = self.session.get(url, params=params, timeout=self.timeout)
            resp.raise_for_status()
            payload = resp.json()
        except (requests.RequestException, ValueError) as exc:
            raise RoutingError(f"Routing service unavailable: {exc}") from exc

        if payload.get("code") != "Ok" or not payload.get("routes"):
            raise RoutingError(f"No drivable route found ({payload.get('code', 'unknown error')}).")

        best = payload["routes"][0]
        return build_route(
            decode_polyline(best["geometry"]),
            distance_miles=best["distance"] / METERS_PER_MILE,
            duration_seconds=best["duration"],
        )
