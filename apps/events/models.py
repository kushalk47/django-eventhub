from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import F, Q


class Organizer(models.Model):
    owner = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="organizer"
    )
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return self.name


class Event(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"
        CANCELLED = "cancelled", "Cancelled"

    organizer = models.ForeignKey(Organizer, on_delete=models.CASCADE, related_name="events")
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    venue = models.CharField(max_length=200)
    city = models.CharField(max_length=100, blank=True, db_index=True)
    starts_at = models.DateTimeField(db_index=True)
    ends_at = models.DateTimeField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    reminder_sent = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["starts_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(ends_at__gt=F("starts_at")), name="event_ends_after_start"
            ),
        ]

    def __str__(self) -> str:
        return self.title


class TicketTier(models.Model):
    """A purchasable ticket type with a hard capacity.

    ``sold`` counts seats that are held (pending bookings) or confirmed. It is only changed
    while the row is locked, and the CHECK constraint is the last line of defence.
    """

    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="tiers")
    name = models.CharField(max_length=100)
    price = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    capacity = models.PositiveIntegerField()
    sold = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["price", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(sold__lte=F("capacity")), name="tier_never_oversold"
            ),
            models.CheckConstraint(condition=Q(price__gte=0), name="tier_price_non_negative"),
            models.UniqueConstraint(fields=["event", "name"], name="unique_tier_name_per_event"),
        ]

    def __str__(self) -> str:
        return f"{self.event.title} / {self.name}"

    @property
    def available(self) -> int:
        return self.capacity - self.sold
