# Shared Space Booking Rules and Conflict Validation

Backend booking rules table and conflict validation for shared spaces —
meeting rooms, negotiation rooms, multi-function halls, recording studios —
per the S2-SPACE family of the member space platform (this ticket:
S2-SPACE-011). Python 3.11+ / FastAPI / SQLAlchemy 2 / Alembic / PostgreSQL 16.

All data fictional; no real personal or enterprise information; no client name.

## What is inside

| Path | Content |
|---|---|
| `app/models.py` | SQLAlchemy 2 models: `Space`, `BookingRule`, `EntitlementRule`, `Booking` — every business table carries the convention columns verbatim: id (UUID), org_id, site_id, created_at, created_by, updated_at, deleted_at (soft delete) |
| `alembic/versions/0001_initial.py` | Initial migration incl. the partial EXCLUDE constraint `bookings_no_overlap_confirmed` (btree_gist, half-open `[start, end)`, confirmed rows only) |
| `app/services/conflict_validator.py` | Fail-fast validation: overlap → rules → entitlement. Distinct rule-named codes: `OVERLAP_CONFLICT`, `RULE_MAX_DURATION_EXCEEDED`, `RULE_MIN_DURATION`, `RULE_ADVANCE_WINDOW_EXCEEDED`, `RULE_OUTSIDE_BOOKABLE_SLOTS`, `ENTITLEMENT_INSUFFICIENT` |
| `app/stubs/crm.py` | S2-CRM interface stub (tier + free-duration balance) |
| `app/api.py` | FastAPI wiring: `POST /bookings` → 201 / 409 / 422 / 402 |
| `tests/` | 25 tests covering the three acceptance criteria + boundary edges |
| `verify_gates.py` | Per-gate mechanical verification of the acceptance criteria |
| 
| `requirements.lock.txt` | Exact dependency versions the verification ran with (companion to requirements.txt) |
| `evidence/` | Smoke demo script + its real transcript (`smoke_demo.py`, `smoke_transcript.txt`) + verification log copy |

## Acceptance criteria → tests

| # | Acceptance criterion (verbatim) | Tests |
|---|---|---|
| C1 | Bookings with overlapping time slots in the same space are rejected | `test_c1_overlap.py::test_c1_overlap_rejected_with_conflict_booking_id`, `test_c1_back_to_back_adjacency_is_legal`, `test_c1_overlap_is_per_space`, `test_c1_cancelled_booking_does_not_block`, `test_c1_db_exclusion_constraint_blocks_concurrent_insert` |
| C2 | Bookings exceeding the maximum duration or advance booking window are rejected | `test_c2_rules.py` — over-max, below-min, over-advance, boundary-legal, outside-slots, cross-gap, multi-slot span, distinct codes |
| C3 | When the entitlement balance is insufficient, a payment-required prompt is returned instead of a direct deduction | `test_c3_entitlement.py` — 402 prompt with shortfall + balance unchanged, sufficient-balance deduction, confirm-paid mixed booking as one unit, no partial deduction on rule/overlap failure |

## Integration points (per unified conventions: stub first, swap later)

| Dependency | Stub | Swap point |
|---|---|---|
| S2-CRM (CRM core objects) | `app/stubs/crm.py` — `CrmGateway` interface: `get_free_minutes_balance(member_id, tier, space_type)` / `deduct_free_minutes(...)` | Implement the same signatures against the real S2-CRM gateway; `app/api.py` holds the single `_crm` instance (see `set_crm()`) |
| Space model ticket (shared-space unit types) | `spaces.space_type` string + check constraint, canonical snake_case forms of the ticket's four types (`meeting_room`, `negotiation_room`, `multi_function_hall`, `recording_studio`) | Replace with FK to the real space table once that ticket lands |

## Assumptions (documented per proposal)

- Entitlement periods are **monthly free-minute buckets** per (space_type, membership_tier); the current period's remaining minutes live in CRM (stubbed here).
- Overflow beyond the free bucket may still be booked after an explicit paid confirmation (`confirm_paid=true` in `POST /bookings`) — priced in integer cents per hour (`price_cents_per_hour`). Without the confirmation, insufficient balance returns **402 PAYMENT_REQUIRED** with the shortfall and nothing is written or deducted.
- Bookable slots are configured per weekday as `{"day_of_week": 0-6 (Mon-Sun), "start": "HH:MM", "end": "HH:MM"}`; slots end within the same day (no midnight-crossing slots). A booking spanning several adjacent slots is validated slot-by-slot.
- Overlap uses half-open `[start, end)` intervals: back-to-back bookings are legal, overlap is not — enforced in the service query AND by the DB exclusion constraint (race-proof).
- Timestamps are timezone-aware (UTC recommended); duration must be whole minutes.

## Running

Requires PostgreSQL 16. Create a database and run the migration:

```bash
python -m venv .venv && .venv/Scripts/python -m pip install -r requirements.txt   # Windows bash
export DATABASE_URL="postgresql+psycopg://postgres@<db-host>:5433/booking_rules"
alembic upgrade head
uvicorn app.api:app --port 8080
```

Run the tests (they build an ephemeral database `booking_rules_test` via the
migrations only — no create_all shortcut — on a PostgreSQL 16 instance):

```bash
pytest -q
```

Verification records with real command output: `verification_log.md` and
`evidence/verification_log.md`.
