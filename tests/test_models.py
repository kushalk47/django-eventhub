from datetime import timedelta

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.events.models import Event, TicketTier


def test_tier_constraint_blocks_oversell_even_if_application_logic_is_bypassed(tier):
    with pytest.raises(IntegrityError), transaction.atomic():
        TicketTier.objects.filter(pk=tier.pk).update(sold=tier.capacity + 1)
    tier.refresh_from_db()
    assert tier.sold == 0


def test_tier_available_property(tier):
    tier.sold = 2
    assert tier.available == 3


def test_event_must_end_after_it_starts(organizer_user):
    now = timezone.now()
    with pytest.raises(IntegrityError), transaction.atomic():
        Event.objects.create(
            organizer=organizer_user.organizer,
            title="Bad",
            venue="x",
            starts_at=now,
            ends_at=now - timedelta(hours=1),
        )


def test_tier_names_unique_per_event(tier):
    with pytest.raises(IntegrityError), transaction.atomic():
        TicketTier.objects.create(event=tier.event, name="General", capacity=1)


def test_negative_price_rejected(event):
    with pytest.raises(IntegrityError), transaction.atomic():
        TicketTier.objects.create(event=event, name="Neg", price="-1.00", capacity=1)


def test_string_representations(tier, attendee):
    assert str(tier.event) == "Rust Meetup"
    assert str(tier) == "Rust Meetup / General"
    assert str(tier.event.organizer) == "organizer productions"
