from django.contrib import admin
from django.http import HttpRequest, JsonResponse
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework.routers import DefaultRouter

from apps.accounts.views import (
    RegisterView,
    ThrottledTokenObtainPairView,
    ThrottledTokenRefreshView,
)
from apps.bookings.views import BookingViewSet
from apps.events.views import EventViewSet, TicketTierViewSet
from apps.payments.views import PaymentWebhookView

router = DefaultRouter()
router.register("events", EventViewSet, basename="event")
router.register("tiers", TicketTierViewSet, basename="tier")
router.register("bookings", BookingViewSet, basename="booking")


def health(_: HttpRequest) -> JsonResponse:
    return JsonResponse({"status": "ok"})


urlpatterns = [
    path("admin/", admin.site.urls),
    path("health/", health),
    path("api/auth/register/", RegisterView.as_view(), name="register"),
    path("api/auth/token/", ThrottledTokenObtainPairView.as_view(), name="token"),
    path("api/auth/token/refresh/", ThrottledTokenRefreshView.as_view(), name="token-refresh"),
    path("api/webhooks/payments/", PaymentWebhookView.as_view(), name="payment-webhook"),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="docs"),
    path("api/", include(router.urls)),
]
