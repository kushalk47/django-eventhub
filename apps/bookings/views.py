from typing import Any, cast

from django.db.models import QuerySet
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import BaseThrottle, ScopedRateThrottle

from apps.accounts.models import User
from apps.accounts.permissions import IsAttendee

from . import services
from .models import Booking
from .serializers import BookingCreateSerializer, BookingSerializer

IDEMPOTENCY_HEADER = "Idempotency-Key"


class BookingViewSet(
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet[Booking],
):
    serializer_class = BookingSerializer
    filterset_fields = ["status"]
    ordering_fields = ["created_at", "total_amount"]

    def get_permissions(self) -> list[BasePermission]:
        if self.action == "create":
            return [IsAttendee()]
        return [IsAuthenticated()]

    def get_throttles(self) -> list[BaseThrottle]:
        throttles = super().get_throttles()
        if self.action == "create":
            self.throttle_scope = "booking"
            throttles.append(ScopedRateThrottle())
        return throttles

    def get_queryset(self) -> QuerySet[Booking]:
        user = cast(User, self.request.user)
        return Booking.objects.filter(user=user).select_related("tier", "payment")

    @extend_schema(
        request=BookingCreateSerializer,
        responses={201: BookingSerializer, 200: BookingSerializer},
        parameters=[
            OpenApiParameter(
                IDEMPOTENCY_HEADER,
                str,
                OpenApiParameter.HEADER,
                required=True,
                description="Unique per booking attempt; retries with the same key return the "
                "original booking.",
            )  # fmt: skip
        ],
    )
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        key = request.headers.get(IDEMPOTENCY_HEADER, "").strip()
        if not key or len(key) > 64:
            raise ValidationError({IDEMPOTENCY_HEADER: "Required header, 1-64 characters."})
        body = BookingCreateSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        booking, created = services.create_booking(
            user=cast(User, request.user),
            tier_id=body.validated_data["tier"],
            quantity=body.validated_data["quantity"],
            idempotency_key=key,
        )
        booking = self.get_queryset().get(pk=booking.pk)
        response = Response(
            BookingSerializer(booking).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )
        if not created:
            response["Idempotent-Replayed"] = "true"
        return response

    @extend_schema(request=None, responses=BookingSerializer)
    @action(detail=True, methods=["post"])
    def cancel(self, request: Request, pk: str | None = None) -> Response:
        booking = self.get_object()
        if not services.release_booking(booking.pk, new_status=Booking.Status.CANCELLED):
            raise ValidationError("Only pending or confirmed bookings can be cancelled.")
        booking.refresh_from_db()
        return Response(BookingSerializer(booking).data)
