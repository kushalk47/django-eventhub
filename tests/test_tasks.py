from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from apps.bookings import services
from apps.bookings.models import Booking
from apps.bookings.tasks import (
    expire_unpaid_bookings,
    send_booking_confirmation,
    send_event_reminders,
)
from apps.events.models import Event
from apps.payments.models import Payment

pytestmark = pytest.mark.django_db


def make_booking(user, tier, quantity=1, key="t"):
    booking, _ = services.create_booking(
        user=user, tier_id=tier.pk, quantity=quantity, idempotency_key=key
    )
    return booking


def test_confirmation_email_sent_when_booking_confirmed(
    attendee, tier, django_capture_on_commit_callbacks
):
    booking = make_booking(attendee, tier)
    with django_capture_on_commit_callbacks(execute=True):
        assert services.confirm_booking(booking.pk)
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == [attendee.email]
    assert "Rust Meetup" in mail.outbox[0].subject


def test_confirmation_task_skips_unconfirmed_and_missing(attendee, tier):
    booking = make_booking(attendee, tier)
    assert send_booking_confirmation.delay(booking.pk).get() is False
    assert send_booking_confirmation.delay(99999).get() is False
    assert mail.outbox == []


def test_confirm_is_idempotent(attendee, tier, django_capture_on_commit_callbacks):
    booking = make_booking(attendee, tier)
    with django_capture_on_commit_callbacks(execute=True):
        assert services.confirm_booking(booking.pk)
        assert services.confirm_booking(booking.pk)
    assert len(mail.outbox) == 1


def test_expiry_releases_capacity_for_overdue_pending_only(attendee, make_user, tier):
    stale = make_booking(attendee, tier, quantity=2, key="stale")
    fresh = make_booking(make_user("fresh"), tier, quantity=1, key="fresh")
    paid = make_booking(make_user("paid"), tier, quantity=1, key="paid")
    services.confirm_booking(paid.pk)
    Booking.objects.filter(pk__in=[stale.pk, paid.pk]).update(
        expires_at=timezone.now() - timedelta(minutes=1)
    )

    assert expire_unpaid_bookings.delay().get() == 1

    stale.refresh_from_db(), fresh.refresh_from_db(), paid.refresh_from_db()
    assert stale.status == Booking.Status.EXPIRED
    assert fresh.status == Booking.Status.PENDING
    assert paid.status == Booking.Status.CONFIRMED
    tier.refresh_from_db()
    assert tier.sold == 2  # fresh (1) + paid (1)
    assert Payment.objects.get(booking=stale).status == Payment.Status.FAILED
    assert expire_unpaid_bookings.delay().get() == 0  # nothing left to do


def test_expired_capacity_can_be_booked_again(attendee, make_user, tier):
    big = make_booking(attendee, tier, quantity=5, key="big")
    Booking.objects.filter(pk=big.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
    expire_unpaid_bookings()
    again = make_booking(make_user("next"), tier, quantity=5, key="again")
    assert again.status == Booking.Status.PENDING


def test_hold_window_comes_from_settings(attendee, tier, settings):
    settings.BOOKING_HOLD_MINUTES = 15
    booking = make_booking(attendee, tier)
    delta = booking.expires_at - booking.created_at
    assert timedelta(minutes=14, seconds=55) < delta < timedelta(minutes=15, seconds=5)


def test_reminders_go_to_confirmed_attendees_within_24h_once(
    attendee, make_user, organizer_user, make_event, tier
):
    soon = Event.objects.filter(pk=tier.event_id)
    soon.update(starts_at=timezone.now() + timedelta(hours=20),
                ends_at=timezone.now() + timedelta(hours=23))  # fmt: skip
    confirmed = make_booking(attendee, tier, key="c1")
    services.confirm_booking(confirmed.pk)
    make_booking(make_user("pending"), tier, key="p1")  # unpaid: no reminder
    far = make_event(organizer_user, title="Far away")  # >24h: not due

    mail.outbox.clear()
    assert send_event_reminders.delay().get() == 1
    assert [m.to for m in mail.outbox] == [[attendee.email]]
    assert Event.objects.get(pk=tier.event_id).reminder_sent
    assert not Event.objects.get(pk=far.pk).reminder_sent

    assert send_event_reminders.delay().get() == 0  # claimed, no duplicates
    assert len(mail.outbox) == 1


def test_beat_schedule_registers_both_periodic_tasks(settings):
    tasks = {entry["task"] for entry in settings.CELERY_BEAT_SCHEDULE.values()}
    assert tasks == {
        "apps.bookings.tasks.expire_unpaid_bookings",
        "apps.bookings.tasks.send_event_reminders",
    }
