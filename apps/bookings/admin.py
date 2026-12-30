from django.contrib import admin

from .models import Booking


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "tier", "quantity", "status", "total_amount", "expires_at")
    list_filter = ("status", "tier__event")
    search_fields = ("user__username", "user__email", "idempotency_key", "tier__event__title")
    list_select_related = ("user", "tier", "tier__event")
    date_hierarchy = "created_at"
    readonly_fields = ("idempotency_key", "created_at", "confirmed_at", "total_amount")
    raw_id_fields = ("user", "tier")
