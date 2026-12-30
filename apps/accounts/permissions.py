from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.request import Request
from rest_framework.views import APIView


class IsOrganizer(BasePermission):
    message = "Only organizers can do this."

    def has_permission(self, request: Request, view: APIView) -> bool:
        user = request.user
        return bool(user and user.is_authenticated and getattr(user, "is_organizer", False))


class IsAttendee(IsAuthenticated):
    message = "Only attendees can book tickets."

    def has_permission(self, request: Request, view: APIView) -> bool:
        return super().has_permission(request, view) and not getattr(
            request.user, "is_organizer", False
        )
