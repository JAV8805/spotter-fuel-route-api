from urllib.parse import urlencode

from django.shortcuts import render
from django.urls import reverse
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import RouteRequestSerializer, RouteResponseSerializer
from .services.geocoding import GeocodingError
from .services.optimizer import FuelPlanError
from .services.planner import plan_trip
from .services.routing import RoutingError

EXAMPLE = OpenApiExample("Chicago to Houston", value={"start": "Chicago, IL", "finish": "Houston, TX"})


def _plan_or_error(start, finish):
    """Return (plan, None) or (None, (status, message))."""
    try:
        return plan_trip(start, finish), None
    except GeocodingError as exc:
        return None, (status.HTTP_400_BAD_REQUEST, str(exc))
    except FuelPlanError as exc:
        return None, (status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc))
    except RoutingError as exc:
        return None, (status.HTTP_502_BAD_GATEWAY, str(exc))


class RoutePlanView(APIView):
    """Plan a route with cost-optimal fuel stops."""

    def _respond(self, request, data):
        serializer = RouteRequestSerializer(data=data)
        serializer.is_valid(raise_exception=True)
        start, finish = serializer.validated_data["start"], serializer.validated_data["finish"]
        plan, error = _plan_or_error(start, finish)
        if error:
            return Response({"detail": error[1]}, status=error[0])
        plan["map_url"] = request.build_absolute_uri(
            reverse("route-map") + "?" + urlencode({"start": start, "finish": finish})
        )
        return Response(plan)

    @extend_schema(request=RouteRequestSerializer, responses=RouteResponseSerializer, examples=[EXAMPLE])
    def post(self, request):
        return self._respond(request, request.data)

    @extend_schema(
        parameters=[
            OpenApiParameter("start", str, required=True, description="'City, ST' or 'lat,lon'"),
            OpenApiParameter("finish", str, required=True, description="'City, ST' or 'lat,lon'"),
        ],
        responses=RouteResponseSerializer,
    )
    def get(self, request):
        return self._respond(request, request.query_params)


def route_map(request):
    """Interactive Leaflet map of the plan. Reuses the cached route, so no extra routing call."""
    start, finish = request.GET.get("start", ""), request.GET.get("finish", "")
    plan, error = _plan_or_error(start, finish)
    if error:
        return render(request, "fuel/map.html", {"error": error[1]}, status=error[0])
    return render(request, "fuel/map.html", {"plan": plan})
