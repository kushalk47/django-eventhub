from rest_framework import serializers

from .models import Booking


class BookingCreateSerializer(serializers.Serializer[Booking]):
    tier = serializers.IntegerField(min_value=1)
    quantity = serializers.IntegerField(min_value=1, max_value=10)


class BookingSerializer(serializers.ModelSerializer[Booking]):
    event = serializers.IntegerField(source="tier.event_id", read_only=True)
    tier_name = serializers.CharField(source="tier.name", read_only=True)
    payment_reference = serializers.SerializerMethodField()

    class Meta:
        model = Booking
        fields = (
            "id", "event", "tier", "tier_name", "quantity", "status", "total_amount",
            "expires_at", "created_at", "confirmed_at", "payment_reference",
        )  # fmt: skip
        read_only_fields = fields

    def get_payment_reference(self, obj: Booking) -> str | None:
        payment = getattr(obj, "payment", None)
        return payment.provider_reference if payment else None
