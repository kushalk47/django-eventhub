import json
from decimal import Decimal, InvalidOperation

from django.db import IntegrityError, transaction
from drf_spectacular.utils import extend_schema
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.bookings import services
from apps.bookings.models import Booking

from . import signature
from .models import Payment, WebhookEvent


class PaymentWebhookView(APIView):
    """Receives events from the (fake) payment provider. Authenticated by HMAC signature only."""

    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes: list = []

    @extend_schema(request=None, responses={200: None}, auth=[])
    def post(self, request: Request) -> Response:
        body: bytes = request.body
        if not signature.verify(
            body,
            request.headers.get("X-Webhook-Timestamp", ""),
            request.headers.get("X-Webhook-Signature", ""),
        ):
            return Response({"detail": "Invalid signature."}, status=401)

        try:
            payload = json.loads(body)
            event_id = str(payload["id"])
            event_type = str(payload["type"])
            reference = str(payload["data"]["provider_reference"])
            amount = Decimal(str(payload["data"]["amount"]))
        except (ValueError, KeyError, TypeError, InvalidOperation):
            return Response({"detail": "Malformed payload."}, status=400)

        try:
            with transaction.atomic():
                WebhookEvent.objects.create(event_id=event_id, event_type=event_type)
                return self._handle(event_type, reference, amount)
        except IntegrityError:
            return Response({"status": "duplicate"})

    def _handle(self, event_type: str, reference: str, amount: Decimal) -> Response:
        payment = Payment.objects.filter(provider_reference=reference).first()
        if payment is None:
            transaction.set_rollback(True)
            return Response({"detail": "Unknown payment."}, status=404)
        if amount != payment.amount:
            transaction.set_rollback(True)
            return Response({"detail": "Amount mismatch."}, status=400)

        if event_type == "payment.succeeded":
            confirmed = services.confirm_booking(payment.booking_id)
            return Response({"status": "confirmed" if confirmed else "late_payment"})
        if event_type == "payment.failed":
            services.release_booking(payment.booking_id, new_status=Booking.Status.CANCELLED)
            return Response({"status": "released"})
        return Response({"status": "ignored"})
