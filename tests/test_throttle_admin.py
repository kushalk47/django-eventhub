import pytest
from django.contrib.admin.sites import site
from django.urls import reverse
from rest_framework.throttling import SimpleRateThrottle

from apps.bookings import services

pytestmark = pytest.mark.django_db


def test_booking_endpoint_is_throttled(auth_client, attendee, tier, monkeypatch):
    monkeypatch.setitem(SimpleRateThrottle.THROTTLE_RATES, "booking", "2/min")
    c = auth_client(attendee)
    codes = [
        c.post(
            "/api/bookings/",
            {"tier": tier.pk, "quantity": 1},
            format="json",
            headers={"Idempotency-Key": f"k{i}"},
        ).status_code
        for i in range(3)
    ]
    assert codes == [201, 201, 429]


def test_auth_endpoints_are_throttled(client, monkeypatch):
    monkeypatch.setitem(SimpleRateThrottle.THROTTLE_RATES, "auth", "2/min")
    codes = [
        client.post("/api/auth/token/", {"username": "n", "password": "n"}, format="json")
        for _ in range(3)
    ]
    assert [r.status_code for r in codes] == [401, 401, 429]


@pytest.fixture
def admin_client(client, make_user):
    admin = make_user("root", is_staff=True, is_superuser=True)
    client.force_login(admin)
    return client


@pytest.mark.parametrize(
    "name",
    [
        "accounts_user", "events_organizer", "events_event", "events_tickettier",
        "bookings_booking", "payments_payment", "payments_webhookevent",
    ],
)  # fmt: skip
def test_admin_changelists_render(admin_client, tier, attendee, name):
    services.create_booking(user=attendee, tier_id=tier.pk, quantity=1, idempotency_key="adm")
    assert admin_client.get(reverse(f"admin:{name}_changelist")).status_code == 200
    assert admin_client.get(reverse(f"admin:{name}_changelist") + "?q=a").status_code == 200


def test_admin_publish_and_cancel_actions(admin_client, tier, django_capture_on_commit_callbacks):
    from apps.events.models import Event

    url = reverse("admin:events_event_changelist")
    with django_capture_on_commit_callbacks(execute=True):
        admin_client.post(url, {"action": "cancel", "_selected_action": [tier.event_id]})
    assert Event.objects.get().status == Event.Status.CANCELLED
    admin_client.post(url, {"action": "publish", "_selected_action": [tier.event_id]})
    assert Event.objects.get().status == Event.Status.PUBLISHED
    assert site.is_registered(Event)


def test_event_admin_shows_seats_sold(admin_client, tier, attendee):
    services.create_booking(user=attendee, tier_id=tier.pk, quantity=3, idempotency_key="s")
    resp = admin_client.get(reverse("admin:events_event_changelist"))
    assert b">3<" in resp.content
