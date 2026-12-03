# -*- coding: utf-8 -*-
"""Convention + API-level checks.

- convention columns verbatim: id (UUID), org_id, site_id, created_at,
  created_by, updated_at, deleted_at on every business table
- money as integer cents
- HTTP mapping: overlap 409 / rule limits 422 / payment-required 402
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import inspect, text

from tests.conftest import MEETING_ROOM, ORG, SITE

CONVENTION_COLUMNS = {"id", "org_id", "site_id", "created_at", "created_by", "updated_at", "deleted_at"}
BUSINESS_TABLES = {"spaces", "booking_rules", "entitlement_rules", "bookings"}


def test_convention_columns_verbatim_on_every_business_table(engine):
    insp = inspect(engine)
    for table in BUSINESS_TABLES:
        cols = {c["name"] for c in insp.get_columns(table)}
        missing = CONVENTION_COLUMNS - cols
        assert not missing, f"{table} missing convention columns: {missing}"


def test_id_columns_are_uuid(engine):
    insp = inspect(engine)
    for table in BUSINESS_TABLES:
        col = next(c for c in insp.get_columns(table) if c["name"] == "id")
        assert "UUID" in str(col["type"]).upper(), (table, col["type"])


def test_money_columns_are_integer_cents(engine):
    insp = inspect(engine)
    cents_cols = {
        "bookings": {"paid_cents"},
        "booking_rules": {"price_cents_per_hour"},
    }
    for table, cols in cents_cols.items():
        for name in cols:
            col = next(c for c in insp.get_columns(table) if c["name"] == name)
            assert "INT" in str(col["type"]).upper(), (table, name, col["type"])


def test_space_types_enumerated_verbatim(engine):
    """The four shared-space types from the ticket are the only allowed values."""
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conname = 'ck_spaces_space_type'"
        )).fetchall()
    assert rows
    definition = rows[0][1]
    for space_type in ("meeting_room", "negotiation_room",
                       "multi_function_hall", "recording_studio"):
        assert space_type in definition, (space_type, definition)


def _dt(s):
    return datetime.fromisoformat(s)


def test_api_http_mapping(seed):
    from fastapi.testclient import TestClient
    from app import api
    from app.services.conflict_validator import ErrorCode

    client = TestClient(api.app)
    org, site = str(ORG), str(SITE)

    # C3 mapping: insufficient balance -> 402 PAYMENT_REQUIRED prompt
    r = client.post("/bookings", json={
        "org_id": org, "site_id": site, "space_id": MEETING_ROOM,
        "member_id": str(uuid.UUID(int=42)), "membership_tier": "premium",
        "start_at": "2026-12-03T09:00:00+00:00", "end_at": "2026-12-03T12:00:00+00:00",
    })
    assert r.status_code == 402, r.text
    body = r.json()
    assert body["code"] == ErrorCode.ENTITLEMENT_INSUFFICIENT
    assert body["payment_required"] is True

    # C1 mapping: overlap -> 409 with conflict id
    r2 = client.post("/bookings", json={
        "org_id": org, "site_id": site, "space_id": MEETING_ROOM,
        "member_id": str(uuid.UUID(int=42)), "membership_tier": "basic",
        "start_at": "2026-12-03T13:00:00+00:00", "end_at": "2026-12-03T14:00:00+00:00",
        "confirm_paid": True,
    })
    assert r2.status_code == 201, r2.text
    first_id = r2.json()["booking_id"]
    r3 = client.post("/bookings", json={
        "org_id": org, "site_id": site, "space_id": MEETING_ROOM,
        "member_id": str(uuid.UUID(int=99)), "membership_tier": "premium",
        "start_at": "2026-12-03T13:30:00+00:00", "end_at": "2026-12-03T14:30:00+00:00",
    })
    assert r3.status_code == 409, r3.text
    assert r3.json()["code"] == ErrorCode.OVERLAP_CONFLICT
    assert r3.json()["conflict_booking_id"] == first_id

    # C2 mapping: over max duration -> 422 rule-named code
    # (15:00-19:01 = 241 min; max-duration check fires before slot coverage,
    #  and it does not overlap the earlier 13:00-14:00 confirmed booking)
    r4 = client.post("/bookings", json={
        "org_id": org, "site_id": site, "space_id": MEETING_ROOM,
        "member_id": str(uuid.UUID(int=99)), "membership_tier": "premium",
        "start_at": "2026-12-03T15:00:00+00:00", "end_at": "2026-12-03T19:01:00+00:00",
    })
    assert r4.status_code == 422, r4.text
    assert r4.json()["code"] == ErrorCode.RULE_MAX_DURATION_EXCEEDED
