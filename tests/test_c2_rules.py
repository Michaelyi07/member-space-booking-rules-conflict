# -*- coding: utf-8 -*-
"""C2 — Bookings exceeding the maximum duration or advance booking window are
rejected; each rejection names the specific rule (distinct codes)."""
from __future__ import annotations

import uuid
from datetime import datetime

from app.services.conflict_validator import ErrorCode, validate_and_book
from tests.conftest import MEETING_ROOM, ORG, NOW, SITE, STUDIO


def _dt(s: str) -> datetime:
    return datetime.fromisoformat(s)


def _book(session, crm, start, end, space=MEETING_ROOM, tier="premium",
          member=uuid.UUID(int=42), **kw):
    return validate_and_book(
        session, crm, space_id=uuid.UUID(space), member_id=member,
        membership_tier=tier, start_at=_dt(start), end_at=_dt(end),
        now=_dt(NOW), org_id=ORG, site_id=SITE, **kw,
    )


def test_c2_over_max_duration_rejected(session, crm):
    # meeting_room max = 240 min
    r = _book(session, crm, "2026-12-03T09:00:00+00:00", "2026-12-03T13:01:00+00:00")
    assert not r.ok
    assert r.rejection.code == ErrorCode.RULE_MAX_DURATION_EXCEEDED
    assert r.rejection.detail["max_duration_minutes"] == 240
    assert r.rejection.detail["requested_minutes"] == 241


def test_c2_below_min_duration_rejected(session, crm):
    # meeting_room min = 30 min
    r = _book(session, crm, "2026-12-03T09:00:00+00:00", "2026-12-03T09:29:00+00:00")
    assert not r.ok
    assert r.rejection.code == ErrorCode.RULE_MIN_DURATION


def test_c2_over_advance_window_rejected(session, crm):
    # meeting_room advance = 14 days; 2026-12-19 is 16 days ahead
    r = _book(session, crm, "2026-12-19T09:00:00+00:00", "2026-12-19T10:00:00+00:00")
    assert not r.ok
    assert r.rejection.code == ErrorCode.RULE_ADVANCE_WINDOW_EXCEEDED
    assert r.rejection.detail["advance_booking_days"] == 14
    assert r.rejection.detail["lead_days"] == 16


def test_c2_lead_exactly_at_advance_boundary_is_legal(session, crm):
    # 2026-12-17 is exactly 14 days ahead of 2026-12-03 -> allowed (boundary)
    r = _book(session, crm, "2026-12-17T09:00:00+00:00", "2026-12-17T10:00:00+00:00")
    assert r.ok, r.rejection


def test_c2_outside_bookable_slots_rejected(session, crm):
    r = _book(session, crm, "2026-12-03T20:00:00+00:00", "2026-12-03T21:00:00+00:00")
    assert not r.ok
    assert r.rejection.code == ErrorCode.RULE_OUTSIDE_BOOKABLE_SLOTS


def test_c2_cross_gap_booking_rejected(session, crm):
    # recording_studio slots have a midday gap (12:00-14:00); 11:00-15:00 spans it
    r = _book(session, crm, "2026-12-03T11:00:00+00:00", "2026-12-03T15:00:00+00:00",
              space=STUDIO)
    assert not r.ok
    assert r.rejection.code == ErrorCode.RULE_OUTSIDE_BOOKABLE_SLOTS
    assert r.rejection.detail["outside_at"].startswith("2026-12-03T12:00")


def test_c2_spanning_multiple_adjacent_slots_validated_slot_by_slot(session, crm):
    # meeting_room has adjacent slots 09:00-12:00 and 12:00-18:00 on Thursday:
    # a 3.5h booking spans both and is covered slot-by-slot. 210 min exceeds
    # the 120-min free bucket, so the paid part is confirmed (the point under
    # test is slot coverage, which is checked before entitlement).
    r = _book(session, crm, "2026-12-03T09:00:00+00:00", "2026-12-03T12:30:00+00:00",
              confirm_paid=True)
    assert r.ok, r.rejection


def test_c2_duration_exactly_at_min_and_max_is_legal(session, crm):
    # exactly min (30) and exactly max (240) are inside the rules
    r_min = _book(session, crm, "2026-12-03T09:00:00+00:00", "2026-12-03T09:30:00+00:00")
    assert r_min.ok, r_min.rejection
    session.commit()
    r_max = _book(session, crm, "2026-12-03T13:00:00+00:00", "2026-12-03T17:00:00+00:00",
                  member=uuid.UUID(int=99), confirm_paid=True)
    assert r_max.ok, r_max.rejection
    assert r_max.booking.duration_minutes == 240


def test_c2_rule_codes_are_distinct_and_rule_named(session, crm):
    codes = set()
    for start, end in [
        ("2026-12-03T09:00:00+00:00", "2026-12-03T13:01:00+00:00"),   # over max
        ("2026-12-03T09:00:00+00:00", "2026-12-03T09:20:00+00:00"),   # below min
        ("2026-12-19T09:00:00+00:00", "2026-12-19T10:00:00+00:00"),   # over advance
        ("2026-12-03T20:00:00+00:00", "2026-12-03T21:00:00+00:00"),   # outside slots
    ]:
        r = _book(session, crm, start, end)
        assert not r.ok
        codes.add(r.rejection.code)
    assert codes == {
        ErrorCode.RULE_MAX_DURATION_EXCEEDED,
        ErrorCode.RULE_MIN_DURATION,
        ErrorCode.RULE_ADVANCE_WINDOW_EXCEEDED,
        ErrorCode.RULE_OUTSIDE_BOOKABLE_SLOTS,
    }
