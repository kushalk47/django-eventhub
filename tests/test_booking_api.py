from datetime import timedelta

import pytest
from django.utils import timezone

from apps.bookings.models import Booking
from apps.events.models import Event
from apps.payments.models import Payment

pytestmark = pytest.mark.django_db


def book(client, tier, quantity=1, key="key-1"):
    headers = {"Idempotency-Key": key} if key else {}
    return client.post(
        "/api/bookings/", {"tier": tier.pk, "quantity": quantity}, format="json", headers=headers
    )


def test_booking_holds_capacity_and_creates_pending_payment(auth_client, attendee, tier):
    resp = book(auth_client(attendee), tier, quantity=2)
    assert resp.status_code == 201
    body = resp.json()
    assert body["status"] == "pending"
    assert body["total_amount"] == "998.00"
    assert body["payment_reference"].startswith("pay_")
    tier.refresh_from_db()
    assert tier.sold == 2 and tier.available == 3
    assert Payment.objects.get().status == Payment.Status.PENDING


def test_idempotency_key_is_required(auth_client, attendee, tier):
    resp = book(auth_client(attendee), tier, key=None)
    assert resp.status_code == 400
    assert "Idempotency-Key" in resp.json()
    assert book(auth_client(attendee), tier, key="x" * 65).status_code == 400


def test_replay_returns_original_booking_without_taking_more_seats(auth_client, attendee, tier):
    c = auth_client(attendee)
    first = book(c, tier, quantity=2, key="same")
    second = book(c, tier, quantity=2, key="same")
    assert first.status_code == 201 and second.status_code == 200
    assert second["Idempotent-Replayed"] == "true"
    assert first.json()["id"] == second.json()["id"]
    tier.refresh_from_db()
    assert tier.sold == 2
    assert Booking.objects.count() == 1


def test_same_key_with_different_request_is_rejected(auth_client, attendee, tier):
    c = auth_client(attendee)
    assert book(c, tier, quantity=1, key="k").status_code == 201
    assert book(c, tier, quantity=3, key="k").status_code == 422


def test_idempotency_keys_are_scoped_per_user(auth_client, attendee, make_user, tier):
    other = make_user("other")
    assert book(auth_client(attendee), tier, key="shared").status_code == 201
    assert book(auth_client(other), tier, key="shared").status_code == 201


def test_sold_out_returns_409_and_leaves_state_unchanged(auth_client, attendee, make_user, tier):
    assert book(auth_client(attendee), tier, quantity=5, key="a").status_code == 201
    resp = book(auth_client(make_user("late")), tier, quantity=1, key="b")
    assert resp.status_code == 409
    tier.refresh_from_db()
    assert tier.sold == 5


def test_quantity_validation(auth_client, attendee, tier):
    c = auth_client(attendee)
    assert book(c, tier, quantity=0).status_code == 400
    assert book(c, tier, quantity=11).status_code == 400


def test_unknown_tier_is_404(auth_client, attendee, tier):
    resp = auth_client(attendee).post(
        "/api/bookings/",
        {"tier": tier.pk + 999, "quantity": 1},
        format="json",
        headers={"Idempotency-Key": "z"},
    )
    assert resp.status_code == 404


@pytest.mark.parametrize("status", [Event.Status.DRAFT, Event.Status.CANCELLED])
def test_unpublished_events_cannot_be_booked(auth_client, attendee, tier, status):
    Event.objects.filter(pk=tier.event_id).update(status=status)
    assert book(auth_client(attendee), tier).status_code == 409


def test_started_events_cannot_be_booked(auth_client, attendee, tier):
    Event.objects.filter(pk=tier.event_id).update(starts_at=timezone.now() - timedelta(minutes=1))
    assert book(auth_client(attendee), tier).status_code == 409


def test_users_only_see_their_own_bookings(auth_client, attendee, make_user, tier):
    book(auth_client(attendee), tier)
    stranger = auth_client(make_user("stranger"))
    assert stranger.get("/api/bookings/").json()["count"] == 0
    booking = Booking.objects.get()
    assert stranger.get(f"/api/bookings/{booking.pk}/").status_code == 404
    assert auth_client(attendee).get(f"/api/bookings/{booking.pk}/").status_code == 200
    assert auth_client(attendee).get("/api/bookings/?status=confirmed").json()["count"] == 0


def test_cancel_pending_booking_releases_capacity(auth_client, attendee, tier):
    c = auth_client(attendee)
    booking_id = book(c, tier, quantity=3).json()["id"]
    resp = c.post(f"/api/bookings/{booking_id}/cancel/")
    assert resp.status_code == 200 and resp.json()["status"] == "cancelled"
    tier.refresh_from_db()
    assert tier.sold == 0
    assert c.post(f"/api/bookings/{booking_id}/cancel/").status_code == 400


def test_cancel_confirmed_booking_flags_refund(auth_client, attendee, tier):
    from apps.bookings import services

    c = auth_client(attendee)
    booking_id = book(c, tier).json()["id"]
    services.confirm_booking(booking_id)
    assert c.post(f"/api/bookings/{booking_id}/cancel/").status_code == 200
    assert Payment.objects.get().status == Payment.Status.REFUND_REQUIRED
    tier.refresh_from_db()
    assert tier.sold == 0
