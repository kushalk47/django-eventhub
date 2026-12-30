from django.contrib import admin

from .models import Payment, WebhookEvent


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("provider_reference", "booking", "amount", "status", "updated_at")
    list_filter = ("status",)
    search_fields = ("provider_reference", "booking__user__email")
    raw_id_fields = ("booking",)


@admin.register(WebhookEvent)
class WebhookEventAdmin(admin.ModelAdmin):
    list_display = ("event_id", "event_type", "received_at")
    search_fields = ("event_id",)
    readonly_fields = ("event_id", "event_type", "received_at")
