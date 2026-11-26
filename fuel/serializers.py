from rest_framework import serializers


class RouteRequestSerializer(serializers.Serializer):
    start = serializers.CharField(help_text="'City, ST' (e.g. 'Chicago, IL') or 'lat,lon'.")
    finish = serializers.CharField(help_text="'City, ST' (e.g. 'Houston, TX') or 'lat,lon'.")


class LocationSerializer(serializers.Serializer):
    name = serializers.CharField()
    lat = serializers.FloatField()
    lon = serializers.FloatField()


class FuelStopSerializer(serializers.Serializer):
    stop = serializers.IntegerField()
    station_id = serializers.IntegerField(help_text="OPIS truck stop ID.")
    name = serializers.CharField()
    address = serializers.CharField()
    city = serializers.CharField()
    state = serializers.CharField()
    lat = serializers.FloatField()
    lon = serializers.FloatField()
    price_per_gallon = serializers.FloatField()
    mile_marker = serializers.FloatField()
    distance_from_route_miles = serializers.FloatField()
    fuel_on_arrival_miles = serializers.FloatField()
    gallons = serializers.FloatField()
    cost = serializers.FloatField()


class SummarySerializer(serializers.Serializer):
    distance_miles = serializers.FloatField()
    duration_hours = serializers.FloatField()
    vehicle_range_miles = serializers.FloatField()
    miles_per_gallon = serializers.FloatField()
    fuel_stops = serializers.IntegerField()
    total_gallons = serializers.FloatField()
    total_fuel_cost = serializers.FloatField()
    average_price_per_gallon = serializers.FloatField(allow_null=True)
    candidate_stations_on_route = serializers.IntegerField()


class GeoJSONLineSerializer(serializers.Serializer):
    type = serializers.CharField()
    coordinates = serializers.ListField(child=serializers.ListField(child=serializers.FloatField()))


class RouteResponseSerializer(serializers.Serializer):
    start = LocationSerializer()
    finish = LocationSerializer()
    summary = SummarySerializer()
    fuel_stops = FuelStopSerializer(many=True)
    route = GeoJSONLineSerializer()
    map_url = serializers.URLField()
    meta = serializers.DictField()
