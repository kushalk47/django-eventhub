from datetime import timedelta

import pytest
from django.utils import timezone

from apps.events.models import Event, TicketTier

pytestmark = pytest.mark.django_db


def _payload(**kw):
    start = timezone.now() + timedelta(days=10)
    base = {
        "title": "Django Conf",
        "description": "All things Django",
        "venue": "Hall A",
        "city": "Pune",
        "starts_at": start.isoformat(),
        "ends_at": (start + timedelta(hours=4)).isoformat(),
        "status": "published",
    }
    base.update(kw)
    return base


def test_organizer_creates_event_and_tier(auth_client, organizer_user):
    c = auth_client(organizer_user)
    resp = c.post("/api/events/", _payload(), format="json")
    assert resp.status_code == 201
    assert resp.json()["organizer"]["name"] == "organizer productions"
    tier = c.post(
        "/api/tiers/",
        {"event": resp.json()["id"], "name": "VIP", "price": "999.00", "capacity": 10},
        format="json",
    )
    assert tier.status_code == 201
    assert tier.json()["available"] == 10


def test_event_validation_end_before_start(auth_client, organizer_user):
    start = timezone.now() + timedelta(days=1)
    resp = auth_client(organizer_user).post(
        "/api/events/",
        _payload(starts_at=start.isoformat(), ends_at=(start - timedelta(hours=1)).isoformat()),
        format="json",
    )
    assert resp.status_code == 400


def test_only_owner_can_edit_event(auth_client, other_organizer, organizer_user, event):
    assert (
        auth_client(other_organizer)
        .patch(f"/api/events/{event.pk}/", {"title": "Hijack"}, format="json")
        .status_code
        == 403
    )
    resp = auth_client(organizer_user).patch(
        f"/api/events/{event.pk}/", {"title": "Renamed"}, format="json"
    )
    assert resp.status_code == 200
    assert resp.json()["title"] == "Renamed"


def test_cannot_add_tier_to_someone_elses_event(auth_client, other_organizer, event):
    resp = auth_client(other_organizer).post(
        "/api/tiers/", {"event": event.pk, "name": "X", "price": "1", "capacity": 1}, format="json"
    )
    assert resp.status_code == 403


def test_tier_capacity_cannot_drop_below_sold(auth_client, organizer_user, tier):
    TicketTier.objects.filter(pk=tier.pk).update(sold=3)
    c = auth_client(organizer_user)
    assert c.patch(f"/api/tiers/{tier.pk}/", {"capacity": 2}, format="json").status_code == 400
    assert c.patch(f"/api/tiers/{tier.pk}/", {"capacity": 8}, format="json").status_code == 200
    assert c.delete(f"/api/tiers/{tier.pk}/").status_code == 400


def test_tier_without_sales_can_be_deleted(auth_client, organizer_user, tier):
    assert auth_client(organizer_user).delete(f"/api/tiers/{tier.pk}/").status_code == 204


def test_tier_cannot_move_between_events(auth_client, organizer_user, tier, make_event):
    other = make_event(organizer_user, title="Other")
    resp = auth_client(organizer_user).patch(
        f"/api/tiers/{tier.pk}/", {"event": other.pk}, format="json"
    )
    assert resp.status_code == 400


def test_public_list_hides_drafts_but_mine_shows_them(
    client, auth_client, organizer_user, make_event, event
):
    draft = make_event(organizer_user, title="Secret", status=Event.Status.DRAFT)
    ids = [e["id"] for e in client.get("/api/events/").json()["results"]]
    assert event.pk in ids and draft.pk not in ids
    mine = auth_client(organizer_user).get("/api/events/mine/").json()["results"]
    assert {e["id"] for e in mine} == {event.pk, draft.pk}
    assert client.get(f"/api/events/{draft.pk}/").status_code == 404
    assert auth_client(organizer_user).get(f"/api/events/{draft.pk}/").status_code == 200


def test_filters_search_ordering_and_pagination(client, organizer_user, make_event):
    now = timezone.now()
    make_event(organizer_user, title="Jazz Night", city="Mumbai", starts_at=now + timedelta(days=1),
               ends_at=now + timedelta(days=1, hours=2))  # fmt: skip
    make_event(organizer_user, title="Go Workshop", city="Pune", starts_at=now + timedelta(days=9),
               ends_at=now + timedelta(days=9, hours=2))  # fmt: skip
    make_event(organizer_user, title="Cheap Gig", city="Pune", starts_at=now + timedelta(days=20),
               ends_at=now + timedelta(days=20, hours=2))  # fmt: skip
    TicketTier.objects.create(
        event=Event.objects.get(title="Cheap Gig"), name="GA", price="50.00", capacity=5
    )
    TicketTier.objects.create(
        event=Event.objects.get(title="Go Workshop"), name="GA", price="900.00", capacity=5
    )

    def titles(query):
        return [e["title"] for e in client.get(f"/api/events/{query}").json()["results"]]

    assert titles("?city=pune") == ["Go Workshop", "Cheap Gig"]
    assert titles("?search=jazz") == ["Jazz Night"]
    assert titles("?max_price=100") == ["Cheap Gig"]
    assert titles("?ordering=-starts_at")[0] == "Cheap Gig"
    cutoff = (now + timedelta(days=5)).isoformat().replace("+", "%2B")
    assert titles(f"?starts_after={cutoff}") == ["Go Workshop", "Cheap Gig"]
    page = client.get("/api/events/?ordering=starts_at&page_size=1").json()
    assert page["count"] == 3 and len(page["results"]) == 1 and page["next"]


def test_listing_is_cached_and_invalidated_on_change(
    client, organizer_user, event, django_capture_on_commit_callbacks
):
    assert client.get("/api/events/")["X-Cache"] == "MISS"
    assert client.get("/api/events/")["X-Cache"] == "HIT"
    with django_capture_on_commit_callbacks(execute=True):
        event.title = "Changed"
        event.save()
    resp = client.get("/api/events/")
    assert resp["X-Cache"] == "MISS"
    assert resp.json()["results"][0]["title"] == "Changed"


def test_organizer_lists_bookings_for_own_event_only(
    auth_client, organizer_user, other_organizer, attendee, tier
):
    from apps.bookings import services

    services.create_booking(user=attendee, tier_id=tier.pk, quantity=2, idempotency_key="a")
    mine = auth_client(organizer_user).get(f"/api/events/{tier.event_id}/bookings/")
    assert mine.status_code == 200 and mine.json()["count"] == 1
    assert (
        auth_client(other_organizer).get(f"/api/events/{tier.event_id}/bookings/").status_code
        == 404
    )


def test_openapi_schema_and_docs_render(client):
    schema = client.get("/api/schema/")
    assert schema.status_code == 200
    assert b"/api/bookings/" in schema.content
    assert client.get("/api/docs/").status_code == 200
    assert client.get("/health/").json() == {"status": "ok"}
