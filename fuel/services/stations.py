"""In-memory spatial index of fuel stations.

Stations are loaded from the database once per process into NumPy arrays and
a KD-tree, so matching ~7k stations against a route takes milliseconds.
"""

from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from scipy.spatial import cKDTree

from ..models import FuelStation
from .geo import chord_to_miles, miles_to_chord, to_unit_xyz


@dataclass
class Candidate:
    station_id: int
    mile: float  # distance along the route
    off_route_miles: float
    price: float


class StationIndex:
    def __init__(self, rows):
        self.rows = rows
        if rows:
            self.ids = np.array([r["id"] for r in rows])
            self.prices = np.array([float(r["retail_price"]) for r in rows])
            self.xyz = to_unit_xyz([r["latitude"] for r in rows], [r["longitude"] for r in rows])
        else:
            self.ids = np.empty(0, dtype=int)
            self.prices = np.empty(0)
            self.xyz = np.empty((0, 3))
        self.by_id = {r["id"]: r for r in rows}

    def candidates_along(self, route, max_detour_miles: float) -> list[Candidate]:
        """Stations within `max_detour_miles` of the route, with their mile marker."""
        if not len(self.ids):
            return []
        route_tree = cKDTree(to_unit_xyz(route.coordinates[:, 0], route.coordinates[:, 1]))
        chord, idx = route_tree.query(self.xyz, k=1, distance_upper_bound=float(miles_to_chord(max_detour_miles)))
        hits = np.isfinite(chord)
        off_route = chord_to_miles(chord[hits])
        miles = route.cumulative_miles[idx[hits]]
        out = [
            Candidate(int(sid), float(m), float(off), float(p))
            for sid, m, off, p in zip(self.ids[hits], miles, off_route, self.prices[hits])
        ]
        out.sort(key=lambda c: (c.mile, c.price))
        return out


@lru_cache(maxsize=1)
def get_station_index() -> StationIndex:
    rows = list(
        FuelStation.objects.values(
            "id", "opis_id", "name", "address", "city", "state", "retail_price", "latitude", "longitude"
        )
    )
    return StationIndex(rows)


def reset_station_index():
    get_station_index.cache_clear()
