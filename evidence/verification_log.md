# Verification Log — Shared Space Booking Rules and Conflict Validation

All commands below were really executed; outputs are the raw transcript
(reproduced verbatim), not predictions. Environment is stated per command.

## Environment

| Item | Value |
|---|---|
| OS | Windows (win32), 64-bit |
| Python | 3.13.14 |
| PostgreSQL | PostgreSQL 16.9, compiled by Visual C++ build 1943, 64-bit, at `127.0.0.1:5433` |
| fastapi | 0.165.0 |
| sqlalchemy | 2.1.9 |
| alembic | 1.20.1 |
| psycopg (v3) | 3.3.9 |
| pydantic | 2.14.4 |
| pytest | 9.2.0 |
| httpx | 0.29.0 |

```
$ "D:/tmp/pg16/extracted/pgsql/bin/psql.exe" -h 127.0.0.1 -p 5433 -U postgres -d booking_rules_test -t -c "SELECT version();"
 PostgreSQL 16.9, compiled by Visual C++ build 1943, 64-bit
```

## Gate 0 — full test suite (25 tests) on PostgreSQL 16

The test database `booking_rules_test` is created and schema-built ONLY by
running the Alembic migrations (`alembic upgrade head` in
`tests/conftest.py`, no create_all shortcut) on the PostgreSQL 16.9
instance above.

```
$ python -m pytest -v
tests/test_c1_overlap.py::test_c1_overlap_rejected_with_conflict_booking_id PASSED [  4%]
tests/test_c1_overlap.py::test_c1_back_to_back_adjacency_is_legal PASSED [  8%]
tests/test_c1_overlap.py::test_c1_overlap_is_per_space PASSED            [ 12%]
tests/test_c1_overlap.py::test_c1_cancelled_booking_does_not_block PASSED [ 16%]
tests/test_c1_overlap.py::test_c1_db_exclusion_constraint_blocks_concurrent_insert PASSED [ 20%]
tests/test_c2_rules.py::test_c2_over_max_duration_rejected PASSED        [ 24%]
tests/test_c2_rules.py::test_c2_below_min_duration_rejected PASSED       [ 28%]
tests/test_c2_rules.py::test_c2_over_advance_window_rejected PASSED      [ 32%]
tests/test_c2_rules.py::test_c2_lead_exactly_at_advance_boundary_is_legal PASSED [ 36%]
tests/test_c2_rules.py::test_c2_outside_bookable_slots_rejected PASSED   [ 40%]
tests/test_c2_rules.py::test_c2_cross_gap_booking_rejected PASSED        [ 44%]
tests/test_c2_rules.py::test_c2_spanning_multiple_adjacent_slots_validated_slot_by_slot PASSED [ 48%]
tests/test_c2_rules.py::test_c2_duration_exactly_at_min_and_max_is_legal PASSED [ 52%]
tests/test_c2_rules.py::test_c2_rule_codes_are_distinct_and_rule_named PASSED [ 56%]
tests/test_c3_entitlement.py::test_c3_insufficient_balance_returns_payment_required_no_deduction PASSED [ 60%]
tests/test_c3_entitlement.py::test_c3_sufficient_balance_books_and_deducts_correctly PASSED [ 64%]
tests/test_c3_entitlement.py::test_c3_balance_exactly_equal_to_duration_is_sufficient PASSED [ 68%]
tests/test_c3_entitlement.py::test_c3_confirm_paid_retries_as_mixed_booking_one_unit PASSED [ 72%]
tests/test_c3_entitlement.py::test_c3_no_partial_deduction_on_rule_failure PASSED [ 76%]
tests/test_c3_entitlement.py::test_c3_no_partial_deduction_when_overlap_blocks_mixed PASSED [ 80%]
tests/test_conventions_api.py::test_convention_columns_verbatim_on_every_business_table PASSED [ 84%]
tests/test_conventions_api.py::test_id_columns_are_uuid PASSED           [ 88%]
tests/test_conventions_api.py::test_money_columns_are_integer_cents PASSED [ 92%]
tests/test_conventions_api.py::test_space_types_enumerated_verbatim PASSED [ 96%]
tests/test_conventions_api.py::test_api_http_mapping PASSED              [100%]
======================= 25 passed, 1 warning in 21.47s ========================
```

## Gates 1-5 — per-gate mechanical verification

```
$ python verify_gates.py
[PASS] G0 pytest suite
       25 passed, 1 warning in 17.31s
[PASS] G1 C1 overlap rejected (half-open, adjacency legal, DB exclusion)
       5 passed in 4.33s
[PASS] G2 C2 rule-limit rejections (rule-named codes, boundary legal)
       9 passed in 7.15s
[PASS] G3 C3 payment-required instead of direct deduction
       6 passed in 6.46s
[PASS] G4 convention columns + money-in-cents + space types verbatim
       5 passed, 1 warning in 7.59s
[PASS] G5 bookings_no_overlap_confirmed EXCLUDE constraint in PG16 catalog
       EXCLUDE USING gist (space_id WITH =, tstzrange(start_at, end_at, '[)'::text) WITH &&) WHERE ((((status)::text = 'confirmed'::text) AND (deleted_at IS NULL)))
============================================================
ALL GATES: PASS
```

## Scripted demo — the three acceptance criteria against the real app

```
$ python evidence/smoke_demo.py
```

Full transcript: `evidence/smoke_transcript.txt`. Key excerpts:

```
Demo 2 — C1: overlapping booking is rejected with the conflict id:
--- overlapping booking -> HTTP 409
{
  "code": "OVERLAP_CONFLICT",
  "conflict_booking_id": "61d6a096-62a5-4372-aad6-cebd3ec330fb",
  ...
}

Demo 3 — C2: booking 16 days ahead (advance limit 14) is rejected:
--- over-advance booking -> HTTP 422
{
  "code": "RULE_ADVANCE_WINDOW_EXCEEDED",
  "lead_days": 16,
  "advance_booking_days": 14
}

Demo 4 — C3: 180 min with a 60-min remaining bucket -> payment-required prompt, NOT a deduction:
--- insufficient-balance booking -> HTTP 402
{
  "code": "ENTITLEMENT_INSUFFICIENT",
  "shortfall_minutes": 120,
  "shortfall_cents": 4000,
  "free_minutes_balance": 60,
  "requested_minutes": 180,
  "payment_required": true
}

balance before: 60  balance after: 60  (unchanged, nothing deducted)
```

## Acceptance criteria mapping

| # | Criterion (verbatim) | Evidence |
|---|---|---|
| C1 | Bookings with overlapping time slots in the same space are rejected | 5 tests in `tests/test_c1_overlap.py` (service-level rejection with conflict id, adjacency legality, per-space isolation, cancelled-booking reuse, DB EXCLUDE constraint under direct concurrent insert) + smoke demo 2 |
| C2 | Bookings exceeding the maximum duration or advance booking window are rejected | 9 tests in `tests/test_c2_rules.py` (over-max, below-min, over-advance, exact-boundary legal, outside slots, cross-gap, multi-slot span, distinct rule-named codes) + smoke demo 3 |
| C3 | When the entitlement balance is insufficient, a payment-required prompt is returned instead of a direct deduction | 6 tests in `tests/test_c3_entitlement.py` (402-style prompt with shortfall, balance unchanged, sufficient-balance deduction, confirm-paid mixed booking as one unit, zero deduction when rules/overlap fail first) + smoke demo 4 |
