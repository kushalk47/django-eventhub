import json
import time

import pytest
from django.core import mail

from apps.bookings import services
from apps.bookings.models import Booking
from apps.payments import signature
from apps.payments.models import Payment, WebhookEvent

pytestmark = pytest.mark.django_db
URL = "/api/webhooks/payments/"


@pytest.fixture
def booking(attendee, tier):
    return services.create_booking(user=attendee, tier_id=tier.pk, quantity=2, idempotency_key="w")[
        0
    ]


def send(client, payload, headers=None, body=None):
    raw = body if body is not None else json.dumps(payload).encode()
    hdrs = signature.sign(raw) if headers is None else headers
    return client.post(URL, data=raw, content_type="application/json", headers=hdrs)


def event(payment, kind="payment.succeeded", event_id="evt_1", amount=None):
    return {
        "id": event_id,
        "type": kind,
        "data": {
            "provider_reference": payment.provider_reference,
            "amount": str(payment.amount if amount is None else amount),
        },
    }


def test_valid_signature_confirms_booking_and_sends_email(
    client, booking, django_capture_on_commit_callbacks
):
    payment = booking.payment
    with django_capture_on_commit_callbacks(execute=True):
        resp = send(client, event(payment))
    assert resp.status_code == 200 and resp.json() == {"status": "confirmed"}
    booking.refresh_from_db(), payment.refresh_from_db()
    assert booking.status == Booking.Status.CONFIRMED and booking.confirmed_at
    assert payment.status == Payment.Status.SUCCEEDED
    assert len(mail.outbox) == 1


def test_missing_or_bad_signature_is_rejected_and_changes_nothing(client, booking):
    payload = event(booking.payment)
    assert send(client, payload, headers={}).status_code == 401
    bad = signature.sign(b"other body")
    assert send(client, payload, headers=bad).status_code == 401
    wrong_secret = signature.sign(json.dumps(payload).encode(), secret="nope")
    assert send(client, payload, headers=wrong_secret).status_code == 401
    booking.refresh_from_db()
    assert booking.status == Booking.Status.PENDING
    assert not WebhookEvent.objects.exists()


def test_tampered_body_fails_verification(client, booking):
    payload = event(booking.payment)
    headers = signature.sign(json.dumps(payload).encode())
    payload["data"]["amount"] = "1.00"
    assert send(client, payload, headers=headers).status_code == 401


def test_stale_timestamp_is_rejected_to_stop_replays(client, booking):
    body = json.dumps(event(booking.payment)).encode()
    old = signature.sign(body, timestamp=int(time.time()) - 3600)
    assert send(client, None, headers=old, body=body).status_code == 401


def test_non_numeric_timestamp_rejected():
    assert signature.verify(b"{}", "abc", "sig") is False


def test_redelivered_event_is_a_noop(client, booking):
    payload = event(booking.payment)
    assert send(client, payload).json() == {"status": "confirmed"}
    assert send(client, payload).json() == {"status": "duplicate"}
    assert WebhookEvent.objects.count() == 1


def test_failed_payment_releases_capacity(client, booking, tier):
    resp = send(client, event(booking.payment, kind="payment.failed"))
    assert resp.json() == {"status": "released"}
    booking.refresh_from_db(), tier.refresh_from_db()
    assert booking.status == Booking.Status.CANCELLED
    assert tier.sold == 0
    assert booking.payment.status == Payment.Status.FAILED


def test_payment_after_expiry_is_flagged_for_refund(client, booking):
    services.release_booking(booking.pk, new_status=Booking.Status.EXPIRED)
    resp = send(client, event(booking.payment))
    assert resp.json() == {"status": "late_payment"}
    booking.payment.refresh_from_db()
    assert booking.payment.status == Payment.Status.REFUND_REQUIRED
    booking.refresh_from_db()
    assert booking.status == Booking.Status.EXPIRED


def test_amount_mismatch_unknown_payment_and_malformed_payload(client, booking):
    assert send(client, event(booking.payment, amount="1.00")).status_code == 400
    ghost = {"id": "e2", "type": "payment.succeeded",
             "data": {"provider_reference": "pay_nope", "amount": "1"}}  # fmt: skip
    assert send(client, ghost).status_code == 404
    assert send(client, None, body=b"not json").status_code == 400
    assert send(client, {"id": "x"}).status_code == 400
    # rejected events are not recorded, so the provider can retry them
    assert not WebhookEvent.objects.exists()


def test_unknown_event_type_is_ignored(client, booking):
    assert send(client, event(booking.payment, kind="payment.refunded")).json() == {
        "status": "ignored"
    }
