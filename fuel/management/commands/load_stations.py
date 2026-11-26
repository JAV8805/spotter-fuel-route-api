"""Load the OPIS fuel price CSV into the database, geocoding offline by city."""

import csv
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from fuel.models import FuelStation
from fuel.services.geocoding import US_STATES, lookup_city
from fuel.services.stations import reset_station_index


class Command(BaseCommand):
    help = "Import fuel stations from the OPIS CSV (US only), geocoded to city centroids."

    def add_arguments(self, parser):
        parser.add_argument("csv_path", nargs="?", default=str(settings.FUEL_PLANNER["FUEL_PRICES_CSV"]))

    def handle(self, csv_path, **options):
        stations, skipped_non_us, unmatched = {}, 0, set()
        with open(csv_path, newline="", encoding="utf-8-sig") as fh:
            for row in csv.DictReader(fh):
                state = row["State"].strip().upper()
                city = row["City"].strip()
                if state not in US_STATES:
                    skipped_non_us += 1
                    continue
                try:
                    opis_id = int(row["OPIS Truckstop ID"])
                    price = Decimal(row["Retail Price"].strip()).quantize(Decimal("0.0001"))
                except (InvalidOperation, ValueError):
                    continue
                coords = lookup_city(city, state)
                if coords is None:
                    unmatched.add(f"{city}, {state}")
                    continue
                # The file repeats some truck stops; keep the lowest listed price per OPIS ID.
                current = stations.get(opis_id)
                if current is None or price < current.retail_price:
                    stations[opis_id] = FuelStation(
                        opis_id=opis_id,
                        name=row["Truckstop Name"].strip(),
                        address=row["Address"].strip(),
                        city=city,
                        state=state,
                        rack_id=int(row["Rack ID"]) if row["Rack ID"].strip().isdigit() else None,
                        retail_price=price,
                        latitude=coords[0],
                        longitude=coords[1],
                    )

        # Full refresh: the CSV is the source of truth for prices.
        with transaction.atomic():
            FuelStation.objects.all().delete()
            FuelStation.objects.bulk_create(stations.values(), batch_size=1000)
        reset_station_index()

        self.stdout.write(self.style.SUCCESS(f"Loaded {len(stations)} US stations."))
        self.stdout.write(f"Skipped {skipped_non_us} non-US rows; {len(unmatched)} US cities not geocoded.")
        if unmatched and options["verbosity"] > 1:
            self.stdout.write("Unmatched: " + "; ".join(sorted(unmatched)))
