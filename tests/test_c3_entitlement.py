# -*- coding: utf-8 -*-
"""C3 — When the entitlement balance is insufficient, a payment-required
prompt is returned instead of a direct deduction (balance unchanged)."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import select

from app.models import Booking
from app.services.conflict_validator import ErrorCode, is_payment_required, validate_and_book
from tests.conftest import MEETING_ROOM, ORG, NOW, SITE


def _dt(s: str) -> datetime:
    return datetime.fromisoformat(s)


def _book(session, crm, start, end, tier="premium", member=uuid.UUID(int=42),
          space=MEETING_ROOM, **kw):
    return validate_and_book(
        session, crm, space_id=uuid.UUID(space), member_id=member,
        membership_tier=tier, start_at=_dt(start), end_at=_dt(end),
        now=_dt(NOW), org_id=ORG, site_id=SITE, **kw,
    )


def test_c3_insufficient_balance_returns_payment_required_no_deduction(session, crm):
    # premium meeting_room balance = 120 free minutes; request 180 -> shortfall 60
    r = _book(session, crm, "2026-12-03T09:00:00+00:00", "2026-12-03T12:00:00+00:00")
    assert not r.ok
    assert is_payment_required(r.rejection)
    assert r.rejection.code == ErrorCode.ENTITLEMENT_INSUFFICIENT
    assert r.rejection.detail["shortfall_minutes"] == 60
    assert r.rejection.detail["free_minutes_balance"] == 120
    assert r.rejection.detail["payment_required"] is True
    # prompt, NOT a direct deduction: nothing written, balance untouched
    assert crm.get_free_minutes_balance(uuid.UUID(int=42), "premium", "meeting_room") == 120
    assert session.scalars(select(Booking)).all() == []


def test_c3_sufficient_balance_books_and_deducts_correctly(session, crm):
    d = _book(session, crm, "2026-12-03T09:00:00+00:00", "2026-12-03T10:30:00+00:00")
    assert d.ok, d.rejection
    assert d.booking.free_minutes_used == 90
    assert d.booking.paid_cents == 0
    assert d.booking.entitlement_deducted is True
    assert crm.get_free_minutes_balance(uuid.UUID(int=42), "premium", "meeting_room") == 30


def test_c3_balance_exactly_equal_to_duration_is_sufficient(session, crm):
    # 120-min request against a 120-min bucket: shortfall 0, no prompt needed
    d = _book(session, crm, "2026-12-03T09:00:00+00:00", "2026-12-03T11:00:00+00:00")
    assert d.ok, d.rejection
    assert d.booking.free_minutes_used == 120
    assert d.booking.paid_cents == 0
    assert crm.get_free_minutes_balance(uuid.UUID(int=42), "premium", "meeting_room") == 0


def test_c3_confirm_paid_retries_as_mixed_booking_one_unit(session, crm):
    # first attempt -> payment-required prompt
    r = _book(session, crm, "2026-12-03T09:00:00+00:00", "2026-12-03T12:00:00+00:00")
    assert is_payment_required(r.rejection)
    # caller confirms payment for the shortfall; the mixed booking is validated
    # and committed as ONE unit: free part deducted, paid part priced in cents
    d = _book(session, crm, "2026-12-03T09:00:00+00:00", "2026-12-03T12:00:00+00:00",
              confirm_paid=True)
    assert d.ok, d.rejection
    assert d.booking.free_minutes_used == 120
    # 60 paid minutes at 2000 cents/hour = 2000 cents (money stored as integer cents)
    assert d.booking.paid_cents == 2000
    assert crm.get_free_minutes_balance(uuid.UUID(int=42), "premium", "meeting_room") == 0


def test_c3_no_partial_deduction_on_rule_failure(session, crm):
    # confirm_paid mixed booking but rules fail first (fail-fast) -> zero deduction
    r = _book(session, crm, "2026-12-03T09:00:00+00:00", "2026-12-03T13:30:00+00:00",
              confirm_paid=True)  # 270 min > max 240
    assert not r.ok
    assert r.rejection.code == ErrorCode.RULE_MAX_DURATION_EXCEEDED
    assert crm.get_free_minutes_balance(uuid.UUID(int=42), "premium", "meeting_room") == 120


def test_c3_no_partial_deduction_when_overlap_blocks_mixed(session, crm):
    # seed a conflicting confirmed booking, then attempt the mixed booking:
    # overlap (step 1) fails before entitlement (step 3) -> balance unchanged
    d = _book(session, crm, "2026-12-03T09:00:00+00:00", "2026-12-03T10:00:00+00:00",
              member=uuid.UUID(int=7), tier="basic", confirm_paid=True)
    assert d.ok  # basic has 30 free min; confirm_paid covers the rest
    r = _book(session, crm, "2026-12-03T09:30:00+00:00", "2026-12-03T12:00:00+00:00",
              confirm_paid=True)
    assert not r.ok
    assert r.rejection.code == ErrorCode.OVERLAP_CONFLICT
    assert crm.get_free_minutes_balance(uuid.UUID(int=42), "premium", "meeting_room") == 120
