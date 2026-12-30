"""Oversell race tests.

They run real threads against the test database. On SQLite the write lock taken by
``transaction_mode = IMMEDIATE`` serializes the booking transactions; on PostgreSQL
``select_for_update`` does it. CI runs the same tests against PostgreSQL.
"""

import threading

import pytest
from django.db import close_old_connections, connection

from apps.bookings import services
from apps.bookings.models import Booking
from apps.events.models import TicketTier

pytestmark = pytest.mark.django_db(transaction=True)


def run_threads(n, target):
    barrier = threading.Barrier(n)
    results: list = [None] * n

    def worker(i):
        try:
            barrier.wait(timeout=10)
            results[i] = target(i)
        except Exception as exc:  # noqa: BLE001 - recorded and asserted on by the tests
            results[i] = exc
        finally:
            connection.close()

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    close_old_connections()
    return results


def test_concurrent_bookings_never_oversell(tier, make_user):
    users = [make_user(f"racer{i}") for i in range(12)]
    assert tier.capacity == 5

    results = run_threads(
        12,
        lambda i: services.create_booking(
            user=users[i], tier_id=tier.pk, quantity=1, idempotency_key=f"race-{i}"
        ),
    )

    won = [r for r in results if isinstance(r, tuple)]
    lost = [r for r in results if not isinstance(r, tuple)]
    assert len(won) == 5, results
    assert all(type(r).__name__ == "SoldOut" for r in lost), lost
    tier.refresh_from_db()
    assert tier.sold == 5
    assert Booking.objects.count() == 5


def test_concurrent_multi_seat_bookings_respect_capacity(tier, make_user):
    users = [make_user(f"multi{i}") for i in range(6)]
    results = run_threads(
        6,
        lambda i: services.create_booking(
            user=users[i], tier_id=tier.pk, quantity=2, idempotency_key=f"m-{i}"
        ),
    )
    won = [r for r in results if isinstance(r, tuple)]
    assert len(won) == 2  # 2 x 2 seats fit in 5; a third pair cannot
    tier.refresh_from_db()
    assert tier.sold == 4


def test_concurrent_requests_with_same_key_create_one_booking(tier, attendee):
    results = run_threads(
        6,
        lambda _: services.create_booking(
            user=attendee, tier_id=tier.pk, quantity=2, idempotency_key="dup"
        ),
    )
    assert all(isinstance(r, tuple) for r in results), results
    assert sum(1 for _, created in results if created) == 1
    assert len({b.pk for b, _ in results}) == 1
    tier.refresh_from_db()
    assert tier.sold == 2
    assert Booking.objects.count() == 1


def test_concurrent_cancel_releases_seats_once(tier, attendee):
    booking, _ = services.create_booking(
        user=attendee, tier_id=tier.pk, quantity=3, idempotency_key="c"
    )
    results = run_threads(
        5, lambda _: services.release_booking(booking.pk, new_status=Booking.Status.CANCELLED)
    )
    assert results.count(True) == 1
    assert TicketTier.objects.get(pk=tier.pk).sold == 0


@pytest.mark.postgres
@pytest.mark.skipif(connection.vendor != "postgresql", reason="needs PostgreSQL (runs in CI)")
def test_booking_takes_a_row_lock_on_postgres(tier, attendee):
    from django.test.utils import CaptureQueriesContext

    with CaptureQueriesContext(connection) as ctx:
        services.create_booking(user=attendee, tier_id=tier.pk, quantity=1, idempotency_key="lock")
    assert any("FOR UPDATE" in q["sql"] for q in ctx.captured_queries)
