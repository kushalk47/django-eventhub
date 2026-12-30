from django.contrib import admin
from django.db.models import Sum
from django.db.models.query import QuerySet
from django.http import HttpRequest

from .models import Event, Organizer, TicketTier


class TicketTierInline(admin.TabularInline):
    model = TicketTier
    extra = 0
    readonly_fields = ("sold",)


@admin.register(Organizer)
class OrganizerAdmin(admin.ModelAdmin):
    list_display = ("name", "owner", "created_at")
    search_fields = ("name", "owner__username", "owner__email")


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ("title", "organizer", "city", "starts_at", "status", "seats_sold")
    list_filter = ("status", "city", "organizer")
    search_fields = ("title", "venue", "organizer__name")
    date_hierarchy = "starts_at"
    inlines = [TicketTierInline]
    actions = ["publish", "cancel"]

    def get_queryset(self, request: HttpRequest) -> QuerySet[Event]:
        return super().get_queryset(request).annotate(_sold=Sum("tiers__sold"))

    @admin.display(description="Seats sold", ordering="_sold")
    def seats_sold(self, obj: Event) -> int:
        return getattr(obj, "_sold", 0) or 0

    @admin.action(description="Publish selected events")
    def publish(self, request: HttpRequest, queryset: QuerySet[Event]) -> None:
        for event in queryset:  # save() per row so cache-invalidation signals fire
            event.status = Event.Status.PUBLISHED
            event.save(update_fields=["status"])

    @admin.action(description="Cancel selected events")
    def cancel(self, request: HttpRequest, queryset: QuerySet[Event]) -> None:
        for event in queryset:
            event.status = Event.Status.CANCELLED
            event.save(update_fields=["status"])


@admin.register(TicketTier)
class TicketTierAdmin(admin.ModelAdmin):
    list_display = ("name", "event", "price", "capacity", "sold")
    list_filter = ("event",)
    search_fields = ("name", "event__title")
    readonly_fields = ("sold",)
