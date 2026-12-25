# Tomato Live — Order Dispatch & Live Tracking Backend

A deployable FastAPI reference implementation for food-order dispatch, rider tracking,
payment webhooks, and grounded AI support.

## Stack
- FastAPI + SQLAlchemy 2 + PostgreSQL
- Redis (location GEO index, queue broker, pub/sub)
- Celery dispatch worker
- SSE tracking
- HMAC-SHA256 payment webhook
- JWT role-based authentication
- Pytest

## Quick start

```bash
cp .env.example .env
docker compose up --build
```

API: http://localhost:8000  
OpenAPI: http://localhost:8000/docs  
Health: http://localhost:8000/health

The evaluation actor endpoint is enabled in the compose environment. It is intended
only for test deployments; disable `ENABLE_EVAL_ACTORS` in production.

## Authentication
Register/login is deliberately represented by the evaluation actor bootstrap in this
challenge build. `POST /api/eval/actors` returns JWTs for customer, restaurant and
rider test actors. Use `Authorization: Bearer <token>`.

## Main flow
1. Create an order as a customer with `Idempotency-Key`.
2. Send a signed `payment.succeeded` webhook.
3. Restaurant changes order to `ACCEPTED`, then `READY`.
4. READY enqueues dispatch; worker offers the order to the nearest available rider.
5. Rider lists offers and accepts one.
6. Customer subscribes to `GET /api/orders/{id}/track` for SSE events.

## Dispatch safety
- PostgreSQL transaction + row-level `FOR UPDATE` locks serialize acceptance.
- Unique constraints prevent more than one active assignment per order and duplicate
  payment event processing.
- Rider capacity is reserved in the same transaction as assignment.
- Offers have a 30-second expiry. Late acceptance returns HTTP 409.
- Dispatch tries the next eligible rider after an offer expires or is declined.
- Redis GEO stores latest rider coordinates; pings also update the database heartbeat.
- Riders with no ping for 60 seconds are excluded from dispatch.

For a multi-instance production deployment, use PostgreSQL as the final authority for
assignment/capacity and Redis as the fast geo/queue layer. Configure Celery workers
separately from API replicas.

## API contract
- `POST /api/orders` (`Idempotency-Key`)
- `POST /api/orders/{id}/status`
- `POST /api/riders/{id}/location`
- `POST /api/riders/{id}/offers/{offer_id}/accept`
- `GET /api/riders/{id}/offers`
- `GET /api/orders/{id}`
- `GET /api/orders/{id}/track` (SSE)
- `POST /api/payments/webhook`
- `POST /api/support/ask`
- `POST /api/eval/actors` (when enabled)

All errors use `{"error":{"code":"...","message":"..."}}`.

## Payment signing
Set `WEBHOOK_SECRET=whsec_aiopen_r2_test` for the evaluator. Signature header:
` t=<unix seconds>,v1=<hex HMAC-SHA256(secret, "<t>.<raw body>")> `.
The timestamp tolerance is 300 seconds. The event `id` is persisted uniquely to reject
replays.

Example signing snippet:
```python
import hashlib, hmac, json, time
body = json.dumps({
  "id":"evt_1","type":"payment.succeeded",
  "data":{"order_id":"ORDER_ID","amount":249.0}
}, separators=(",",":")).encode()
t = str(int(time.time()))
sig = hmac.new(b"whsec_aiopen_r2_test", t.encode()+b"."+body, hashlib.sha256).hexdigest()
print(f"t={t},v1={sig}")
```

## Tests
```bash
pytest
```

## Simulator
```bash
python scripts/simulator.py --base-url http://localhost:8000
```
The simulator bootstraps actors, creates orders, sends mock signed payment events,
moves riders and advances restaurant status. It is a load/demo harness, not a formal
benchmark; tune worker concurrency and database pool sizes for target hardware.

## Notes / production hardening
This repository is an engineering challenge implementation, not a payment provider or
routing certification. Replace the mock payment integration, add secret management,
TLS, observability, migrations, rate limits, dead-letter handling, and a real routing
engine before production. AI support uses deterministic database tools by default so
it cannot invent order status. Delay classification is rule-based and auditable.
