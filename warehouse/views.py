from django.db.models import Prefetch, Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsAuditorOrAdmin, IsTechnicianOrAdmin
from warehouse import queries, services
from warehouse.models import STORAGE_CAPACITY, Location, Pallet, Shuttle, StockMovement
from warehouse.serializers import (
    LoadSerializer,
    LocationSerializer,
    MovementQuerySerializer,
    MovementSerializer,
    PalletQuerySerializer,
    PalletSerializer,
    ShuttleSerializer,
    UnloadSerializer,
)

# Views without permission_classes are open to every signed-in role (see settings.py).

MAX_PALLETS = 200
RECENT_MOVEMENTS = 10


def pallets_with_names():
    """Pallets with the rows the serializer reads, to avoid a query per pallet."""
    return Pallet.objects.select_related("location", "loaded_by", "unloaded_by")


def locations_with_pallets():
    return Location.objects.prefetch_related(Prefetch("pallets", queryset=pallets_with_names()))


def movements_with_names():
    return StockMovement.objects.select_related(
        "pallet", "from_location", "to_location", "performed_by"
    )


class LocationListView(APIView):
    def get(self, request):
        return Response(LocationSerializer(locations_with_pallets(), many=True).data)


class LocationDetailView(APIView):
    def get(self, request, code):
        location = get_object_or_404(locations_with_pallets(), code=code.upper())
        return Response(LocationSerializer(location).data)


class PalletListView(APIView):
    def get(self, request):
        query = PalletQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        pallets = pallets_with_names()
        wanted_status = query.validated_data.get("status")
        if wanted_status:
            pallets = pallets.filter(status=wanted_status)
        search = query.validated_data.get("search")
        if search:
            pallets = pallets.filter(
                Q(pallet_number__icontains=search)
                | Q(barcode__icontains=search)
                | Q(product_name__icontains=search)
                | Q(location__code__iexact=search)
            )
        return Response(PalletSerializer(pallets[:MAX_PALLETS], many=True).data)


class LoadView(APIView):
    permission_classes = [IsTechnicianOrAdmin]

    def post(self, request):
        serializer = LoadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        pallet = services.load_pallet(request.user, serializer.validated_data)
        return Response(PalletSerializer(pallet).data, status=status.HTTP_201_CREATED)


class UnloadView(APIView):
    permission_classes = [IsTechnicianOrAdmin]

    def post(self, request):
        serializer = UnloadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        pallet = services.unload_pallet(
            request.user, data["location_code"], data.get("pallet_number")
        )
        return Response(PalletSerializer(pallet).data)


class ShuttleView(APIView):
    def get(self, request):
        # The warehouse has one shuttle, created by seed_demo.
        shuttle = Shuttle.objects.order_by("id").first()
        if shuttle is None:
            raise Http404
        return Response(ShuttleSerializer(shuttle).data)


class DashboardSummaryView(APIView):
    permission_classes = [IsAuditorOrAdmin]

    def get(self, request):
        occupied = queries.count_occupied()
        movements = movements_with_names()[:RECENT_MOVEMENTS]
        return Response(
            {
                "capacity": STORAGE_CAPACITY,
                "occupied": occupied,
                "free": STORAGE_CAPACITY - occupied,
                "utilisation_pct": round(occupied / STORAGE_CAPACITY * 100, 1),
                "history": queries.occupancy_history(occupied),
                "recent_movements": MovementSerializer(movements, many=True).data,
            }
        )


class MovementListView(APIView):
    permission_classes = [IsAuditorOrAdmin]

    def get(self, request):
        query = MovementQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        movements = movements_with_names()[: query.validated_data["limit"]]
        return Response(MovementSerializer(movements, many=True).data)
