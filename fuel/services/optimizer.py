"""Fuel stop optimisation along a fixed route.

Greedy strategy for the classic "gas station problem" (fixed route, linear
prices, partial fills allowed), which is provably cost-optimal:

* At each station, look ahead one full tank of range.
* If a cheaper station is reachable, buy only enough fuel to get there.
* Otherwise, if the destination is reachable, buy only enough to finish.
* Otherwise fill the tank and continue to the cheapest station in range.

One practical refinement: an optional top-up smaller than `min_fill_gallons`
is skipped (the truck drives on to the cheapest station it can reach), which
avoids "stops" of a gallon or two at the cost of a few cents. Likewise, a
small mandatory top-up is merged into the previous stop when its tank has room.

Assumptions: the vehicle leaves the origin with a full tank and should arrive
with an empty one, so all purchased fuel is actually consumed on the trip.
"""

from dataclasses import dataclass

EPS = 1e-6


class FuelPlanError(ValueError):
    pass


@dataclass
class Stop:
    candidate: object  # stations.Candidate
    gallons: float
    cost: float
    fuel_on_arrival_miles: float


def plan_fuel_stops(
    candidates, total_miles: float, range_miles: float, mpg: float, start_fuel_miles=None, min_fill_gallons=0.0
):
    """Return the list of purchase stops. `candidates` must be sorted by mile."""
    fuel = range_miles if start_fuel_miles is None else start_fuel_miles
    if total_miles <= fuel + EPS:
        return []

    # Drop anything before the origin or past the destination.
    stations = [c for c in candidates if 0 <= c.mile <= total_miles]
    stops: list[Stop] = []
    position, price, i = 0.0, float("inf"), -1  # origin behaves like a station that sells nothing
    n = len(stations)

    while True:
        window = range_miles if i >= 0 else fuel  # at the origin we cannot buy fuel
        reach = position + window

        # 1) Nearest station that is cheaper than the current one, within reach.
        nxt = None
        for j in range(i + 1, n):
            if stations[j].mile > reach + EPS:
                break
            if stations[j].price < price - EPS:
                nxt = j
                break

        if nxt is None and total_miles <= reach + EPS:
            # 2) Destination in reach and nothing cheaper on the way: buy just enough.
            _buy(stops, stations, i, total_miles - position - fuel, mpg, fuel)
            return _merge_small_stops([s for s in stops if s.gallons > EPS], range_miles, mpg, min_fill_gallons)

        if nxt is None:
            # 3) Fill up and move to the cheapest station within a full tank.
            in_range = [j for j in range(i + 1, n) if stations[j].mile <= reach + EPS]
            if not in_range:
                raise FuelPlanError(
                    f"No fuel station within {range_miles:.0f} miles after mile {position:.0f}; "
                    "the trip cannot be completed with the given range."
                )
            needed = range_miles - fuel if i >= 0 else 0.0
            if needed / mpg < min_fill_gallons:
                # Not worth a stop: drive on to the cheapest station the current fuel reaches.
                in_range = [j for j in in_range if stations[j].mile <= position + fuel + EPS]
                needed = 0.0
            if not in_range:
                raise FuelPlanError(f"No fuel station reachable after mile {position:.0f}.")
            nxt = min(in_range, key=lambda j: (stations[j].price, -stations[j].mile))
        else:
            needed = stations[nxt].mile - position - fuel

        _buy(stops, stations, i, needed, mpg, fuel)
        fuel = max(fuel, fuel + max(needed, 0.0)) - (stations[nxt].mile - position)
        position, price, i = stations[nxt].mile, stations[nxt].price, nxt


def _buy(stops, stations, i, miles_needed, mpg, fuel_on_arrival):
    if i < 0 or miles_needed <= EPS:
        return
    gallons = miles_needed / mpg
    stops.append(Stop(stations[i], gallons, gallons * stations[i].price, fuel_on_arrival))


def _merge_small_stops(stops, range_miles, mpg, min_fill_gallons):
    """Move tiny purchases back to the previous stop when its tank can hold them."""
    merged: list[Stop] = []
    for stop in stops:
        prev = merged[-1] if merged else None
        if prev and stop.gallons < min_fill_gallons:
            room_gallons = (range_miles - prev.fuel_on_arrival_miles) / mpg - prev.gallons
            if room_gallons + EPS >= stop.gallons:
                prev.gallons += stop.gallons
                prev.cost = prev.gallons * prev.candidate.price
                continue
        merged.append(stop)
    return merged
