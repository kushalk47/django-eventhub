from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.core.mail import EmailMessage, send_mass_mail
from django.utils import timezone


@shared_task
def send_booking_confirmation(booking_id: int) -> bool:
    from .models import Booking

    booking = Booking.objects.select_related("user", "tier__event").filter(pk=booking_id).first()
    if booking is None or booking.status != Booking.Status.CONFIRMED:
        return False
    event = booking.tier.event
    EmailMessage(
        subject=f"Booking confirmed: {event.title}",
        body=(
            f"Hi {booking.user.username},\n\n"
            f"Your {booking.quantity} x {booking.tier.name} ticket(s) for {event.title} "
            f"on {event.starts_at:%Y-%m-%d %H:%M} UTC at {event.venue} are confirmed.\n"
            f"Booking reference: {booking.pk}\n"
        ),
        to=[booking.user.email],
    ).send()
    return True


@shared_task
def expire_unpaid_bookings() -> int:
    """Expire pending bookings past their hold time and release their capacity."""
    from .models import Booking
    from .services import release_booking

    ids = list(
        Booking.objects.filter(
            status=Booking.Status.PENDING, expires_at__lte=timezone.now()
        ).values_list("id", flat=True)
    )
    return sum(release_booking(pk, new_status=Booking.Status.EXPIRED) for pk in ids)


@shared_task
def send_event_reminders() -> int:
    """Email attendees of confirmed bookings for events starting within the next 24 hours.

    Each event is claimed with a conditional UPDATE first, so overlapping beat runs cannot
    send the same reminder twice (at-most-once: a crash after the claim skips that event).
    """
    from apps.events.models import Event

    from .models import Booking

    now = timezone.now()
    horizon = now + timedelta(hours=settings.REMINDER_WINDOW_HOURS)
    due = Event.objects.filter(
        status=Event.Status.PUBLISHED,
        reminder_sent=False,
        starts_at__gt=now,
        starts_at__lte=horizon,
    )
    sent = 0
    for event in due:
        claimed = Event.objects.filter(pk=event.pk, reminder_sent=False).update(reminder_sent=True)
        if not claimed:
            continue
        emails = set(
            Booking.objects.filter(tier__event=event, status=Booking.Status.CONFIRMED).values_list(
                "user__email", flat=True
            )
        )
        messages = [
            (
                f"Reminder: {event.title} starts soon",
                f"{event.title} starts at {event.starts_at:%Y-%m-%d %H:%M} UTC at {event.venue}.",
                settings.DEFAULT_FROM_EMAIL,
                [email],
            )
            for email in sorted(emails)
        ]
        if messages:
            send_mass_mail(messages)
        sent += len(messages)
    return sent
