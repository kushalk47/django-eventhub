from typing import Any

from django.conf import settings
from django.core.cache import cache
from django.db.models import Q, QuerySet
from drf_spectacular.utils import extend_schema
from rest_framework import filters, mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import SAFE_METHODS, BasePermission
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.permissions import IsOrganizer
from apps.bookings.models import Booking
from apps.bookings.serializers import BookingSerializer

from .cache import listing_key
from .filters import EventFilter
from .models import Event, TicketTier
from .permissions import IsOwnerOrReadOnly
from .serializers import EventSerializer, TicketTierSerializer


class EventViewSet(viewsets.ModelViewSet[Event]):
    serializer_class = EventSerializer
    filterset_class = EventFilter
    search_fields = ["title", "description", "venue", "city", "organizer__name"]
    ordering_fields = ["starts_at", "created_at", "title"]

    def get_permissions(self) -> list[BasePermission]:
        if self.action in ("mine", "bookings", "create"):
            return [IsOrganizer()]
        if self.request.method in SAFE_METHODS:
            return [IsOwnerOrReadOnly()]
        return [IsOrganizer(), IsOwnerOrReadOnly()]

    def get_queryset(self) -> QuerySet[Event]:
        qs = Event.objects.select_related("organizer").prefetch_related("tiers")
        if self.action == "list":
            return qs.filter(status=Event.Status.PUBLISHED)
        if self.action == "mine":
            return qs.filter(organizer__owner_id=self.request.user.pk)
        user = self.request.user
        if self.action == "bookings":
            return qs
        if self.request.method in SAFE_METHODS:
            # drafts are visible to their owner only
            if user.is_authenticated:
                return qs.filter(Q(status=Event.Status.PUBLISHED) | Q(organizer__owner=user))
            return qs.filter(status=Event.Status.PUBLISHED)
        return qs

    def perform_create(self, serializer: serializers.BaseSerializer[Event]) -> None:
        serializer.save(organizer=self.request.user.organizer)  # type: ignore[union-attr]

    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        key = listing_key(request.get_full_path())
        cached = cache.get(key)
        if cached is not None:
            return Response(cached, headers={"X-Cache": "HIT"})
        response = super().list(request, *args, **kwargs)
        cache.set(key, response.data, settings.EVENT_LIST_CACHE_SECONDS)
        response["X-Cache"] = "MISS"
        return response

    @extend_schema(responses=EventSerializer(many=True))
    @action(detail=False, methods=["get"])
    def mine(self, request: Request) -> Response:
        """The organizer's own events, drafts included."""
        queryset = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(queryset)
        serializer = self.get_serializer(page, many=True)
        return self.get_paginated_response(serializer.data)

    @extend_schema(responses=BookingSerializer(many=True))
    @action(detail=True, methods=["get"])
    def bookings(self, request: Request, pk: str | None = None) -> Response:
        """Bookings for one of the organizer's events."""
        event = self.get_object()
        if event.organizer.owner_id != request.user.id:
            return Response(status=404)
        qs = Booking.objects.filter(tier__event=event).select_related("tier", "payment")
        page = self.paginate_queryset(qs)  # type: ignore[arg-type]
        data = BookingSerializer(page, many=True).data  # type: ignore[arg-type]
        return self.get_paginated_response(data)


class TicketTierViewSet(
    mixins.CreateModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet[TicketTier],
):
    serializer_class = TicketTierSerializer
    filter_backends = [filters.OrderingFilter]

    def get_permissions(self) -> list[BasePermission]:
        if self.request.method in SAFE_METHODS:
            return [IsOwnerOrReadOnly()]
        return [IsOrganizer(), IsOwnerOrReadOnly()]

    def get_queryset(self) -> QuerySet[TicketTier]:
        visible = Q(event__status__in=[Event.Status.PUBLISHED, Event.Status.CANCELLED])
        owner_id = getattr(self.request.user, "id", None)
        if owner_id is not None:
            visible |= Q(event__organizer__owner_id=owner_id)
        return TicketTier.objects.select_related("event__organizer").filter(visible)

    def perform_create(self, serializer: serializers.BaseSerializer[TicketTier]) -> None:
        event = serializer.validated_data["event"]
        if event.organizer.owner_id != self.request.user.id:
            raise PermissionDenied("You can only add tiers to your own events.")
        serializer.save()

    def perform_destroy(self, instance: TicketTier) -> None:
        if instance.sold:
            raise ValidationError("A tier with bookings cannot be deleted.")
        instance.delete()
