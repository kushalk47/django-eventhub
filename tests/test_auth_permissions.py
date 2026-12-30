import pytest

from apps.accounts.models import User

pytestmark = pytest.mark.django_db


def test_register_attendee_and_login(client):
    resp = client.post(
        "/api/auth/register/",
        {"username": "bob", "email": "bob@example.com", "password": "Str0ng-pass-99"},
        format="json",
    )
    assert resp.status_code == 201
    assert "password" not in resp.json()
    token = client.post(
        "/api/auth/token/", {"username": "bob", "password": "Str0ng-pass-99"}, format="json"
    )
    assert token.status_code == 200
    access = token.json()["access"]
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
    assert client.get("/api/bookings/").status_code == 200


def test_refresh_token_flow(client, attendee):
    tokens = client.post(
        "/api/auth/token/", {"username": "attendee", "password": "s3cret-pass-123"}, format="json"
    ).json()
    resp = client.post("/api/auth/token/refresh/", {"refresh": tokens["refresh"]}, format="json")
    assert resp.status_code == 200
    assert "access" in resp.json()


def test_register_organizer_requires_name_and_creates_profile(client):
    payload = {
        "username": "org",
        "email": "org@example.com",
        "password": "Str0ng-pass-99",
        "role": "organizer",
    }
    assert client.post("/api/auth/register/", payload, format="json").status_code == 400
    payload["organizer_name"] = "Org Inc"
    assert client.post("/api/auth/register/", payload, format="json").status_code == 201
    assert User.objects.get(username="org").organizer.name == "Org Inc"


def test_weak_password_rejected(client):
    resp = client.post(
        "/api/auth/register/",
        {"username": "x", "email": "x@example.com", "password": "123"},
        format="json",
    )
    assert resp.status_code == 400


def test_anonymous_cannot_book(client, tier):
    resp = client.post("/api/bookings/", {"tier": tier.pk, "quantity": 1}, format="json")
    assert resp.status_code == 401


def test_organizer_cannot_book(auth_client, organizer_user, tier):
    resp = auth_client(organizer_user).post(
        "/api/bookings/",
        {"tier": tier.pk, "quantity": 1},
        format="json",
        headers={"Idempotency-Key": "k1"},
    )
    assert resp.status_code == 403


def test_attendee_cannot_create_event(auth_client, attendee):
    resp = auth_client(attendee).post("/api/events/", {}, format="json")
    assert resp.status_code == 403


def test_attendee_cannot_read_organizer_only_endpoints(auth_client, attendee, event):
    c = auth_client(attendee)
    assert c.get("/api/events/mine/").status_code == 403
    assert c.get(f"/api/events/{event.pk}/bookings/").status_code == 403


def test_user_str_and_role_property(attendee, organizer_user):
    assert not attendee.is_organizer
    assert organizer_user.is_organizer
