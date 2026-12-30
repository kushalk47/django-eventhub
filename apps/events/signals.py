from typing import Any

from django.db import transaction
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from .cache import bump_listing_version
from .models import Event, TicketTier


@receiver([post_save, post_delete], sender=Event)
@receiver([post_save, post_delete], sender=TicketTier)
def invalidate_listing_cache(**_: Any) -> None:
    # after commit, so a concurrent reader cannot re-cache the pre-commit state
    transaction.on_commit(bump_listing_version)
