"""Offline geocoding against a bundled US cities dataset.

Resolving locations locally keeps the request path to a single external call
(the routing API) and makes geocoding effectively instantaneous.
"""

import csv
import re
from dataclasses import dataclass
from functools import lru_cache

from django.conf import settings

US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon",
    "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
    "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia",
    "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
}
STATE_BY_NAME = {name.lower(): code for code, name in US_STATES.items()}

# Generous bounding box covering the contiguous US, Alaska and Hawaii.
US_LAT_RANGE = (18.0, 72.0)
US_LON_RANGE = (-180.0, -66.0)

_COORD_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")


class GeocodingError(ValueError):
    pass


@dataclass(frozen=True)
class Location:
    label: str
    latitude: float
    longitude: float

    def as_dict(self):
        return {"name": self.label, "lat": round(self.latitude, 6), "lon": round(self.longitude, 6)}


def _normalise_city(name: str) -> str:
    name = name.strip().lower().replace(".", "")
    name = re.sub(r"\s+", " ", name)
    return re.sub(r"^(saint|st) ", "st ", name)


@lru_cache(maxsize=1)
def city_index() -> dict:
    """(normalised city, state code) -> (lat, lon, display name). Loaded once per process."""
    index = {}
    with open(settings.FUEL_PLANNER["CITIES_CSV"], newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            key = (_normalise_city(row["CITY"]), row["STATE_CODE"].strip().upper())
            # First occurrence wins; the dataset is ordered so duplicates are rare.
            index.setdefault(key, (float(row["LATITUDE"]), float(row["LONGITUDE"]), row["CITY"].strip()))
    return index


def lookup_city(city: str, state: str):
    """Return (lat, lon) for a city/state pair, or None if unknown."""
    hit = city_index().get((_normalise_city(city), state.strip().upper()))
    return (hit[0], hit[1]) if hit else None


def _in_usa(lat: float, lon: float) -> bool:
    return US_LAT_RANGE[0] <= lat <= US_LAT_RANGE[1] and US_LON_RANGE[0] <= lon <= US_LON_RANGE[1]


def geocode(query: str) -> Location:
    """Resolve "City, ST", "City, State Name" or "lat,lon" to a US location."""
    query = (query or "").strip()
    if not query:
        raise GeocodingError("Location is required.")

    coords = _COORD_RE.match(query)
    if coords:
        lat, lon = float(coords.group(1)), float(coords.group(2))
        if not _in_usa(lat, lon):
            raise GeocodingError(f"'{query}' is outside the USA. Use 'lat,lon' order.")
        return Location(query, lat, lon)

    if "," not in query:
        raise GeocodingError(f"'{query}': use the format 'City, ST' (e.g. 'Dallas, TX') or 'lat,lon'.")
    city, state = (part.strip() for part in query.rsplit(",", 1))
    state_code = state.upper() if state.upper() in US_STATES else STATE_BY_NAME.get(state.lower())
    if not state_code:
        raise GeocodingError(f"'{state}' is not a US state.")

    hit = city_index().get((_normalise_city(city), state_code))
    if not hit:
        raise GeocodingError(f"Could not find '{city}, {state_code}' in the US cities dataset.")
    lat, lon, display = hit
    return Location(f"{display}, {state_code}", lat, lon)
