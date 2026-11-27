from decimal import Decimal
from unittest import mock

import numpy as np
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from fuel.models import FuelStation
from fuel.services import planner
from fuel.services.geocoding import GeocodingError, geocode
from fuel.services.routing import build_route, decode_polyline
from fuel.services.stations import reset_station_index

# Chicago, IL -> Houston, TX: straight segments via St. Louis and Dallas, densified.
WAYPOINTS = [(41.8781, -87.6298), (38.6270, -90.1994), (32.7767, -96.7970), (29.7604, -95.3698)]


def fake_route(*_args, **_kwargs):
    pts = []
    for (a_lat, a_lon), (b_lat, b_lon) in zip(WAYPOINTS, WAYPOINTS[1:]):
        for t in np.linspace(0, 1, 400, endpoint=False):
            pts.append((a_lat + (b_lat - a_lat) * t, a_lon + (b_lon - a_lon) * t))
    pts.append(WAYPOINTS[-1])
    return build_route(pts, distance_miles=1090.0, duration_seconds=16 * 3600)


def station(opis_id, name, lat, lon, price, state="MO"):
    return FuelStation(
        opis_id=opis_id, name=name, address="I-44", city=name, state=state,
        retail_price=Decimal(price), latitude=lat, longitude=lon,
    )


class RoutePlanApiTests(TestCase):
    def setUp(self):
        cache.clear()
        reset_station_index()
        FuelStation.objects.bulk_create([
            station(1, "St Louis", 38.6270, -90.1994, "3.50"),
            station(2, "Midpoint", 35.7019, -93.4982, "2.90"),  # midway on the STL-Dallas segment
            station(3, "Far Away", 45.0, -110.0, "1.00"),      # cheap but far off route
            station(4, "Dallas", 32.7767, -96.7970, "3.20", state="TX"),
        ])
        self.client = APIClient()
        patcher = mock.patch.object(planner.OSRMClient, "route", side_effect=fake_route)
        self.route_mock = patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(reset_station_index)

    def test_post_returns_plan_with_stops_cost_and_map(self):
        resp = self.client.post("/api/route/", {"start": "Chicago, IL", "finish": "Houston, TX"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertEqual(body["summary"]["distance_miles"], 1090.0)
        ids = [s["station_id"] for s in body["fuel_stops"]]
        self.assertNotIn(3, ids)  # off-route station ignored
        self.assertTrue(ids)
        self.assertAlmostEqual(body["summary"]["total_gallons"] * 10, 1090 - 500, places=0)
        self.assertAlmostEqual(body["summary"]["total_fuel_cost"], sum(s["cost"] for s in body["fuel_stops"]), places=1)
        self.assertEqual(body["route"]["type"], "LineString")
        self.assertIn("/api/route/map/?", body["map_url"])

    def test_routing_api_called_once_across_json_and_map(self):
        params = {"start": "Chicago, IL", "finish": "Houston, TX"}
        self.client.get("/api/route/", params)
        self.client.post("/api/route/", params, format="json")
        map_resp = self.client.get("/api/route/map/", params)
        self.assertEqual(map_resp.status_code, 200)
        self.assertContains(map_resp, "plan-data")
        self.assertContains(map_resp, "server.arcgisonline.com")  # keyless default basemap
        self.assertContains(map_resp, "strict-origin-when-cross-origin")  # tile servers need a Referer
        self.assertEqual(self.route_mock.call_count, 1)

    def test_unknown_location_returns_400(self):
        resp = self.client.post("/api/route/", {"start": "Atlantis, ZZ", "finish": "Houston, TX"}, format="json")
        self.assertEqual(resp.status_code, 400)

    def test_missing_field_returns_400(self):
        resp = self.client.post("/api/route/", {"start": "Chicago, IL"}, format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("finish", resp.json())

    def test_openapi_schema_available(self):
        self.assertEqual(self.client.get("/api/schema/").status_code, 200)


class GeocodingTests(TestCase):
    def test_city_state_code_and_full_name(self):
        self.assertAlmostEqual(geocode("Chicago, IL").latitude, 41.88, places=1)
        self.assertEqual(geocode("houston, texas").label, "Houston, TX")

    def test_coordinates(self):
        loc = geocode("40.7128,-74.0060")
        self.assertEqual((loc.latitude, loc.longitude), (40.7128, -74.006))

    def test_rejects_non_us(self):
        for query in ("Toronto, ON", "51.5,-0.12", "Chicago"):
            with self.assertRaises(GeocodingError):
                geocode(query)


class PolylineTests(TestCase):
    def test_decode_reference_polyline(self):
        # Reference example from Google's polyline algorithm documentation.
        self.assertEqual(
            decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@"),
            [(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)],
        )
