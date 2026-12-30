# django-eventhub

Event booking and ticketing backend built with Django 5, Django REST Framework, Celery and Redis.
Organizers publish events with capacity-limited ticket tiers; attendees book tickets, pay through a
(fake) payment provider webhook, and get confirmation and reminder emails.

The interesting part is the booking path: it must never sell more tickets than a tier holds, even
when many requests arrive at the same moment or a client retries a request.

## Architecture

```mermaid
flowchart LR
    Client -->|JWT| API[Django + DRF]
    Provider[Payment provider] -->|signed webhook| API
    API --> DB[(PostgreSQL / SQLite)]
    API <--> Cache[(Redis cache / locmem)]
    API -->|on_commit| Broker[(Redis broker)]
    Broker --> Worker[Celery worker]
    Beat[Celery beat] --> Broker
    Worker --> DB
    Worker --> Mail[Console email]
```

| App        | Responsibility                                                              |
|------------|-----------------------------------------------------------------------------|
| `accounts` | Custom user with `attendee` / `organizer` role, registration, JWT endpoints |
| `events`   | Organizer, Event, TicketTier, public listing (filter/search/cache), admin   |
| `bookings` | Booking model, concurrency-safe booking service, cancel, Celery tasks       |
| `payments` | Payment model, HMAC signature helper, webhook endpoint                      |

## Run it

With Docker (web, worker, beat, postgres, redis):

```bash
docker compose up --build
# API docs: http://localhost:8000/api/docs/   admin: http://localhost:8000/admin/
docker compose exec web python manage.py createsuperuser
```

Locally with SQLite (no Redis needed; the cache falls back to local memory):

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
python manage.py migrate
python manage.py runserver
```

To run background jobs locally set `REDIS_URL` and start `celery -A config worker -l info` and
`celery -A config beat -l info`.

### API overview

| Method and path                         | Who                | Notes |
|-----------------------------------------|--------------------|-------|
| `POST /api/auth/register/`              | anyone             | `role=organizer` also needs `organizer_name` |
| `POST /api/auth/token/`, `.../refresh/` | anyone             | JWT pair / refresh |
| `GET /api/events/`                      | anyone             | published only; `?search=`, `?city=`, `?max_price=`, `?starts_after=`, `?ordering=`, `?page_size=` |
| `POST/PATCH/DELETE /api/events/{id}/`   | owning organizer   | |
| `GET /api/events/mine/`                 | organizer          | includes drafts |
| `GET /api/events/{id}/bookings/`        | owning organizer   | |
| `POST /api/tiers/`, `PATCH/DELETE`      | owning organizer   | capacity cannot drop below tickets sold |
| `POST /api/bookings/`                   | attendee           | requires `Idempotency-Key` header |
| `POST /api/bookings/{id}/cancel/`       | booking owner      | releases capacity |
| `POST /api/webhooks/payments/`          | payment provider   | HMAC-signed |
| `GET /api/docs/`, `/api/schema/`        | anyone             | OpenAPI via drf-spectacular |

Throttling is on: anonymous and user defaults, plus stricter scopes for booking creation and the
auth endpoints. Rates are environment variables (see `config/settings.py`).

### Trying the payment flow

```bash
python manage.py shell -c "
import json
from apps.payments.signature import sign
body = json.dumps({'id': 'evt_demo_1', 'type': 'payment.succeeded',
                   'data': {'provider_reference': 'pay_...', 'amount': '499.00'}}).encode()
print(sign(body))"
```

Send the body with the printed `X-Webhook-Timestamp` and `X-Webhook-Signature` headers. The
`payment_reference` and amount come from the booking response.

## Tests and quality

```bash
pytest                      # pytest-django, coverage report included
ruff check . && ruff format --check .
mypy .                      # django-stubs + djangorestframework-stubs
```

Coverage on the last local run was 99% (`pytest` prints the per-file table). One test is marked
`postgres` and skips on SQLite; CI runs the whole suite against PostgreSQL 16 and a Redis cache as
well as SQLite. Docker is only used in CI (`docker build`, `docker compose config`).

## Design decisions

**No overselling.** `TicketTier.sold` counts held plus confirmed seats. `create_booking` locks the
tier row with `select_for_update`, checks `sold + quantity <= capacity`, then increments `sold` and
inserts the booking in the same transaction. A `CHECK (sold <= capacity)` constraint backs this up,
so a bug in application code fails with an `IntegrityError` instead of selling a ticket twice.
A counter on the tier (instead of `COUNT(*)` over bookings) keeps the locked section small and the
check O(1).

**SQLite vs PostgreSQL.** SQLite has no row locks, and `select_for_update` is a no-op there. For
local use and tests the SQLite connection uses `transaction_mode = IMMEDIATE`, which takes the
database write lock at the start of every transaction, so booking transactions serialize. The
threaded race tests (`tests/test_concurrency.py`) therefore pass on both databases for different
reasons; the PostgreSQL job in CI is the one that exercises real row locks.

**Lock order.** Everything that changes capacity (create, cancel, expire, payment confirmation)
locks the tier first and the booking second, which avoids deadlocks between those flows.

**Idempotency.** `POST /api/bookings/` requires an `Idempotency-Key`. A unique constraint on
`(user, idempotency_key)` decides races: the loser catches the `IntegrityError` and returns the
winner's booking. A replay returns `200` with `Idempotent-Replayed: true`; reusing a key with a
different tier or quantity returns `422`. Keys do not expire in this project; a production system
would purge old ones.

**Holds and expiry.** A booking is `pending` for `BOOKING_HOLD_MINUTES` (15). A beat task runs every
minute, expires overdue bookings and returns their seats. A payment that arrives after expiry marks
the payment `refund_required` instead of confirming a booking whose seats may be gone.

**Webhook.** The signature is `HMAC-SHA256(secret, "<timestamp>.<raw body>")` compared in constant
time, with a 5 minute tolerance against replays. Provider event ids are stored in `WebhookEvent`
(unique), so redelivery is a no-op. Events that fail validation (bad amount, unknown payment) roll
back without recording the id, so the provider can retry them.

**Tasks.** Confirmation emails are queued with `transaction.on_commit` so a worker never sees an
uncommitted booking. The reminder task claims each event with a conditional `UPDATE ... WHERE
reminder_sent = false` before sending: overlapping runs cannot double-send, at the cost of
at-most-once delivery if a worker crashes after the claim.

**Caching.** The public listing is cached per full query string with a short TTL. Keys include a
version number that is bumped (after commit) whenever an event or tier is saved or deleted, which
covers admin edits and booking-driven availability changes without enumerating keys. Redis in
production, local memory if `REDIS_URL` is unset.

**Trade-offs.** Payments are a simulation (one payment per booking, no refunds executed, only flagged).
Roles are a single field; an organizer cannot also book. Emails go to the console backend.

## License

MIT
