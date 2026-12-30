"""Booking state changes. Every capacity change happens under a row lock on the tier.

Lock order is always tier -> booking, so concurrent flows cannot deadlock each other.
"""

from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound

from apps.accounts.models import User
from apps.events.models import Event, TicketTier
from apps.payments.models import Payment

from .exceptions import BookingClosed, IdempotencyKeyReuse, SoldOut
from .models import Booking
from .tasks import send_booking_confirmation


def _fingerprint(tier_id: int, quantity: int) -> str:
    return f"{tier_id}:{quantity}"


def _replay(existing: Booking, tier_id: int, quantity: int) -> Booking:
    if _fingerprint(existing.tier_id, existing.quantity) != _fingerprint(tier_id, quantity):
        raise IdempotencyKeyReuse()
    return existing


def create_booking(
    *,
    user: User,
    tier_id: int,
    quantity: int,
    idempotency_key: str,
) -> tuple[Booking, bool]:
    """Hold ``quantity`` tickets. Returns ``(booking, created)``; ``created`` is False on replay."""
    existing = Booking.objects.filter(user=user, idempotency_key=idempotency_key).first()
    if existing:
        return _replay(existing, tier_id, quantity), False

    try:
        with transaction.atomic():
            try:
                tier = (
                    TicketTier.objects.select_for_update(of=("self",))
                    .select_related("event")
                    .get(pk=tier_id)
                )
            except TicketTier.DoesNotExist:
                raise NotFound("Ticket tier not found.") from None

            event = tier.event
            if event.status != Event.Status.PUBLISHED or event.starts_at <= timezone.now():
                raise BookingClosed()
            if tier.sold + quantity > tier.capacity:
                raise SoldOut()

            tier.sold += quantity
            tier.save(update_fields=["sold"])
            total = tier.price * quantity
            booking = Booking.objects.create(
                user=user,
                tier=tier,
                quantity=quantity,
                total_amount=total,
                idempotency_key=idempotency_key,
                expires_at=timezone.now() + timedelta(minutes=settings.BOOKING_HOLD_MINUTES),
            )
            Payment.objects.create(booking=booking, amount=total)
            return booking, True
    except IntegrityError:
        # Two requests with the same key raced; the loser sees the unique constraint fire.
        existing = Booking.objects.filter(user=user, idempotency_key=idempotency_key).first()
        if existing is None:
            raise
        return _replay(existing, tier_id, quantity), False


def _lock_tier_then_booking(booking_id: int) -> tuple[Booking, TicketTier] | None:
    tier_id = Booking.objects.filter(pk=booking_id).values_list("tier_id", flat=True).first()
    if tier_id is None:
        return None
    tier = TicketTier.objects.select_for_update().get(pk=tier_id)
    booking = Booking.objects.select_for_update().get(pk=booking_id)
    return booking, tier


def release_booking(booking_id: int, *, new_status: str) -> bool:
    """Give a booking's seats back. Returns False if the booking was no longer releasable."""
    releasable = {Booking.Status.PENDING}
    if new_status == Booking.Status.CANCELLED:
        releasable.add(Booking.Status.CONFIRMED)

    with transaction.atomic():
        locked = _lock_tier_then_booking(booking_id)
        if locked is None:
            return False
        booking, tier = locked
        if booking.status not in releasable:
            return False
        was_confirmed = booking.status == Booking.Status.CONFIRMED
        tier.sold = max(tier.sold - booking.quantity, 0)
        tier.save(update_fields=["sold"])
        booking.status = new_status
        booking.save(update_fields=["status"])
        payment = Payment.objects.filter(booking=booking).first()
        if payment and payment.status == Payment.Status.SUCCEEDED and was_confirmed:
            payment.status = Payment.Status.REFUND_REQUIRED
            payment.save(update_fields=["status"])
        elif payment and payment.status == Payment.Status.PENDING:
            payment.status = Payment.Status.FAILED
            payment.save(update_fields=["status"])
        return True


def confirm_booking(booking_id: int) -> bool:
    """Mark a paid booking confirmed. A payment that arrives after expiry needs a refund."""
    with transaction.atomic():
        locked = _lock_tier_then_booking(booking_id)
        if locked is None:
            return False
        booking, _tier = locked
        payment = Payment.objects.select_for_update().get(booking=booking)
        if booking.status == Booking.Status.CONFIRMED:
            return True
        if booking.status != Booking.Status.PENDING:
            payment.status = Payment.Status.REFUND_REQUIRED
            payment.save(update_fields=["status"])
            return False
        booking.status = Booking.Status.CONFIRMED
        booking.confirmed_at = timezone.now()
        booking.save(update_fields=["status", "confirmed_at"])
        payment.status = Payment.Status.SUCCEEDED
        payment.save(update_fields=["status"])
        transaction.on_commit(lambda: send_booking_confirmation.delay(booking_id))
        return True
