from datetime import timedelta

import pytest
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.events.models import Event, Organizer, TicketTier


@pytest.fixture(autouse=True)
def _clean_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture(autouse=True)
def _eager_celery(settings):
    settings.CELERY_TASK_ALWAYS_EAGER = True
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"


@pytest.fixture
def make_user(db):
    def _make(username="alice", role=User.Role.ATTENDEE, **extra):
        user = User.objects.create_user(
            username=username,
            email=extra.pop("email", f"{username}@example.com"),
            password="s3cret-pass-123",
            role=role,
            **extra,
        )
        if role == User.Role.ORGANIZER:
            Organizer.objects.create(owner=user, name=f"{username} productions")
        return user

    return _make


@pytest.fixture
def attendee(make_user):
    return make_user("attendee")


@pytest.fixture
def organizer_user(make_user):
    return make_user("organizer", role=User.Role.ORGANIZER)


@pytest.fixture
def other_organizer(make_user):
    return make_user("organizer2", role=User.Role.ORGANIZER)


@pytest.fixture
def client():
    return APIClient()


@pytest.fixture
def auth_client():
    def _auth(user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    return _auth


@pytest.fixture
def make_event(db):
    def _make(owner, **kw):
        defaults = {
            "title": "Rust Meetup",
            "description": "Talks about systems programming",
            "venue": "Main Hall",
            "city": "Bengaluru",
            "starts_at": timezone.now() + timedelta(days=3),
            "ends_at": timezone.now() + timedelta(days=3, hours=3),
            "status": Event.Status.PUBLISHED,
        }
        defaults.update(kw)
        return Event.objects.create(organizer=owner.organizer, **defaults)

    return _make


@pytest.fixture
def event(organizer_user, make_event):
    return make_event(organizer_user)


@pytest.fixture
def tier(event):
    return TicketTier.objects.create(event=event, name="General", price="499.00", capacity=5)
