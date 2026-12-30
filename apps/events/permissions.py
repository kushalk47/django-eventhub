from typing import Any

from rest_framework.permissions import SAFE_METHODS, BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView

from .models import Event, TicketTier


class IsOwnerOrReadOnly(BasePermission):
    """Organizer who owns the event (or the event of a tier) may write."""

    def has_object_permission(self, request: Request, view: APIView, obj: Any) -> bool:
        if request.method in SAFE_METHODS:
            return True
        event = (
            obj if isinstance(obj, Event) else obj.event if isinstance(obj, TicketTier) else None
        )
        return bool(event and event.organizer.owner_id == request.user.id)
