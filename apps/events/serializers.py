from typing import Any

from rest_framework import serializers

from .models import Event, Organizer, TicketTier


class OrganizerSerializer(serializers.ModelSerializer[Organizer]):
    class Meta:
        model = Organizer
        fields = ("id", "name", "description")


class TicketTierSerializer(serializers.ModelSerializer[TicketTier]):
    available = serializers.IntegerField(read_only=True)

    class Meta:
        model = TicketTier
        fields = ("id", "event", "name", "price", "capacity", "sold", "available")
        read_only_fields = ("sold",)

    def validate_capacity(self, value: int) -> int:
        if self.instance is not None and value < self.instance.sold:
            raise serializers.ValidationError("Capacity cannot drop below tickets already sold.")
        return value

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if self.instance is not None and "event" in attrs and attrs["event"] != self.instance.event:
            raise serializers.ValidationError({"event": "A tier cannot move to another event."})
        return attrs


class EventSerializer(serializers.ModelSerializer[Event]):
    organizer = OrganizerSerializer(read_only=True)
    tiers = TicketTierSerializer(many=True, read_only=True)

    class Meta:
        model = Event
        fields = (
            "id", "organizer", "title", "description", "venue", "city",
            "starts_at", "ends_at", "status", "tiers",
        )  # fmt: skip

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        starts = attrs.get("starts_at", getattr(self.instance, "starts_at", None))
        ends = attrs.get("ends_at", getattr(self.instance, "ends_at", None))
        if starts and ends and ends <= starts:
            raise serializers.ValidationError({"ends_at": "Must be after starts_at."})
        return attrs
