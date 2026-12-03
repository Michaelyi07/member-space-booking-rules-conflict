# -*- coding: utf-8 -*-
"""C1 — Bookings with overlapping time slots in the same space are rejected."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import exc, select

from app.models import Booking, BookingStatus
from app.services.conflict_validator import ErrorCode, validate_and_book
from tests.conftest import MEETING_ROOM, ORG, SITE, NOW


def _dt(s: str) -> datetime:
    return datetime.fromisoformat(s)


def _book(session, crm, start, end, member=uuid.UUID(int=42), tier="premium",
          space=MEETING_ROOM, **kw):
    return validate_and_book(
        session, crm, space_id=uuid.UUID(space), member_id=member,
        membership_tier=tier, start_at=_dt(start), end_at=_dt(end),
        now=_dt(NOW), org_id=ORG, site_id=SITE, **kw,
    )


def test_c1_overlap_rejected_with_conflict_booking_id(session, crm):
    first = _book(session, crm, "2026-12-03T10:00:00+00:00", "2026-12-03T11:00:00+00:00")
    assert first.ok
    session.commit()

    overlap = _book(session, crm, "2026-12-03T10:30:00+00:00", "2026-12-03T11:30:00+00:00",
                    member=uuid.UUID(int=99))
    assert not overlap.ok
    assert overlap.rejection.code == ErrorCode.OVERLAP_CONFLICT
    # rejection carries the conflicting booking id
    assert overlap.rejection.detail["conflict_booking_id"] == str(first.booking.id)


def test_c1_back_to_back_adjacency_is_legal(session, crm):
    # half-open [start, end): touching bookings back-to-back must NOT conflict
    first = _book(session, crm, "2026-12-03T10:00:00+00:00", "2026-12-03T11:00:00+00:00")
    assert first.ok
    session.commit()
    second = _book(session, crm, "2026-12-03T11:00:00+00:00", "2026-12-03T12:00:00+00:00",
                   member=uuid.UUID(int=99))
    assert second.ok, second.rejection
    session.commit()
    # member 99 books back-to-back after their own booking: [start,end) means
    # 12:00-13:00 touching 11:00-12:00 is legal, and the free-minute bucket
    # (120) covers both of member 99's hours
    third = _book(session, crm, "2026-12-03T12:00:00+00:00", "2026-12-03T13:00:00+00:00",
                  member=uuid.UUID(int=99))
    assert third.ok, third.rejection


def test_c1_overlap_is_per_space(session, crm):
    # conflict on meeting_room does not block a different space at the same time
    from tests.conftest import STUDIO
    first = _book(session, crm, "2026-12-03T10:00:00+00:00", "2026-12-03T11:00:00+00:00")
    assert first.ok
    session.commit()
    other_space = _book(session, crm, "2026-12-03T10:00:00+00:00", "2026-12-03T11:00:00+00:00",
                        space=STUDIO)
    assert other_space.ok, other_space.rejection


def test_c1_cancelled_booking_does_not_block(session, crm):
    first = _book(session, crm, "2026-12-03T10:00:00+00:00", "2026-12-03T11:00:00+00:00")
    assert first.ok
    session.commit()
    b = session.scalar(select(Booking).where(Booking.id == first.booking.id))
    b.status = BookingStatus.cancelled
    session.commit()
    retry = _book(session, crm, "2026-12-03T10:00:00+00:00", "2026-12-03T11:00:00+00:00",
                  member=uuid.UUID(int=99))
    assert retry.ok, retry.rejection


def test_c1_db_exclusion_constraint_blocks_concurrent_insert(engine):
    """Race-proofing: two confirmed overlapping rows cannot both exist even if
    application checks are bypassed — the partial EXCLUDE constraint fires."""
    from datetime import datetime, timezone
    from sqlalchemy import insert
    base = dict(
        org_id=ORG, site_id=SITE, space_id=uuid.UUID(MEETING_ROOM),
        membership_tier="premium", status="confirmed", duration_minutes=60,
        start_at=datetime(2026, 12, 3, 15, 0, tzinfo=timezone.utc),
        end_at=datetime(2026, 12, 3, 16, 0, tzinfo=timezone.utc),
    )
    with engine.begin() as conn:
        conn.execute(insert(Booking).values(**base, member_id=uuid.UUID(int=1)))
    with pytest.raises(exc.IntegrityError) as err:
        with engine.begin() as conn:
            conn.execute(insert(Booking).values(**base, member_id=uuid.UUID(int=2)))
    assert "bookings_no_overlap_confirmed" in str(err.value)
