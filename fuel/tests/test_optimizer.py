from django.test import SimpleTestCase

from fuel.services.optimizer import FuelPlanError, plan_fuel_stops
from fuel.services.stations import Candidate


def c(sid, mile, price):
    return Candidate(station_id=sid, mile=mile, off_route_miles=0.0, price=price)


class OptimizerTests(SimpleTestCase):
    RANGE, MPG = 500, 10

    def plan(self, candidates, total):
        return plan_fuel_stops(candidates, total, self.RANGE, self.MPG)

    def test_no_stop_when_trip_fits_in_one_tank(self):
        self.assertEqual(self.plan([c(1, 100, 3.0)], 450), [])

    def test_buys_only_what_is_needed_to_finish(self):
        stops = self.plan([c(1, 300, 3.0)], 700)
        self.assertEqual(len(stops), 1)
        # Arrive at mile 300 with 200 miles left in the tank; need 400 to finish -> 200 miles = 20 gal.
        self.assertAlmostEqual(stops[0].gallons, 20.0)
        self.assertAlmostEqual(stops[0].cost, 60.0)

    def test_prefers_cheaper_station_further_ahead(self):
        stations = [c(1, 100, 4.0), c(2, 450, 3.0), c(3, 480, 3.5)]
        stops = self.plan(stations, 900)
        self.assertEqual([s.candidate.station_id for s in stops], [2])
        self.assertAlmostEqual(stops[0].gallons, 40.0)  # 50 miles left on arrival, 450 to go

    def test_buys_minimum_at_expensive_station_to_reach_cheap_one(self):
        # Must stop at the expensive one (mile 400) to reach the cheap one at 800.
        stations = [c(1, 400, 5.0), c(2, 800, 2.0)]
        stops = self.plan(stations, 1200)
        self.assertEqual([s.candidate.station_id for s in stops], [1, 2])
        self.assertAlmostEqual(stops[0].gallons, 30.0)  # 100 left, needs 400 to reach mile 800
        self.assertAlmostEqual(stops[1].gallons, 40.0)  # arrive empty, 400 to finish

    def test_fills_up_when_current_station_is_cheapest_in_range(self):
        stations = [c(1, 450, 2.5), c(2, 700, 4.0), c(3, 900, 3.9)]
        stops = self.plan(stations, 1300)
        self.assertEqual(stops[0].candidate.station_id, 1)
        self.assertAlmostEqual(stops[0].gallons, 45.0)  # fill: 50 left -> 500
        self.assertEqual(stops[-1].candidate.station_id, 3)
        total_miles_bought = sum(s.gallons for s in stops) * self.MPG
        self.assertAlmostEqual(total_miles_bought, 1300 - 500)  # never buys more than consumed

    def test_raises_when_gap_exceeds_range(self):
        with self.assertRaises(FuelPlanError):
            self.plan([c(1, 100, 3.0), c(2, 700, 3.0)], 1200)

    def test_cost_is_never_worse_than_naive_fill_at_every_stop(self):
        stations = [c(i, m, p) for i, (m, p) in enumerate([(120, 3.9), (260, 3.1), (480, 3.6), (610, 2.9), (900, 3.3), (1150, 3.7)])]
        stops = self.plan(stations, 1400)
        optimal = sum(s.cost for s in stops)
        self.assertAlmostEqual(sum(s.gallons for s in stops) * self.MPG, 900)
        self.assertLess(optimal, 900 / self.MPG * 3.9)

    def test_min_fill_skips_and_merges_tiny_stops(self):
        # Cheapest station right after the start would yield a ~1 gallon "fill up".
        stations = [c(1, 10, 3.0), c(2, 300, 3.1), c(3, 480, 3.2), c(4, 800, 3.3)]
        pure = plan_fuel_stops(stations, 1100, self.RANGE, self.MPG)
        practical = plan_fuel_stops(stations, 1100, self.RANGE, self.MPG, min_fill_gallons=10)
        self.assertTrue(all(s.gallons >= 10 for s in practical))
        self.assertLessEqual(len(practical), len(pure))
        self.assertAlmostEqual(sum(s.gallons for s in practical), sum(s.gallons for s in pure))
