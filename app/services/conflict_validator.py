# -*- coding: utf-8 -*-
"""Fail-fast conflict validation: overlap -> rules -> entitlement.

Half-open [start, end) intervals: back-to-back bookings are legal, overlap is
not. Backed by a DB exclusion constraint so concurrent submissions cannot
race past the application-level check.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Booking,
    BookingRule,
    BookingStatus,
    EntitlementRule,
    MembershipTier,
    Space,
    SpaceType,
)
from app.stubs.crm import CrmGateway


# --- error codes: distinct, rule-named (not a generic failure) ---
class ErrorCode:
    SPACE_NOT_FOUND = "SPACE_NOT_FOUND"
    RULE_NOT_CONFIGURED = "RULE_NOT_CONFIGURED"
    OVERLAP_CONFLICT = "OVERLAP_CONFLICT"
    RULE_MAX_DURATION_EXCEEDED = "RULE_MAX_DURATION_EXCEEDED"
    RULE_MIN_DURATION = "RULE_MIN_DURATION"
    RULE_ADVANCE_WINDOW_EXCEEDED = "RULE_ADVANCE_WINDOW_EXCEEDED"
    RULE_OUTSIDE_BOOKABLE_SLOTS = "RULE_OUTSIDE_BOOKABLE_SLOTS"
    ENTITLEMENT_INSUFFICIENT = "ENTITLEMENT_INSUFFICIENT"


@dataclass
class Rejection:
    code: str
    detail: dict = field(default_factory=dict)


@dataclass
class Decision:
    ok: bool
    booking: Booking | None = None
    rejection: Rejection | None = None


def _duration_minutes(start_at: datetime, end_at: datetime) -> int:
    seconds = (end_at - start_at).total_seconds()
    if seconds <= 0 or seconds % 60 != 0:
        raise ValueError("booking window must be whole minutes and end after start")
    return int(seconds // 60)


def _check_slots(rule: BookingRule, start_at: datetime, end_at: datetime) -> Rejection | None:
    """Validate slot-by-slot: every covered sub-interval must sit inside one
    configured bookable slot of the matching weekday. A booking spanning
    multiple configured slots is legal as long as each covered piece does."""
    remaining_start = start_at
    while remaining_start < end_at:
        day = remaining_start.date()
        weekday = day.weekday()
        t = remaining_start.timetz().replace(tzinfo=None)
        # slots on the remaining start's day, sorted; midnight-crossing slots
        # are not configured (end > start within the same day enforced at seed)
        covering = None
        for slot in sorted(rule.bookable_slots, key=lambda s: (s["start"], s["end"])):
            if int(slot["day_of_week"]) != weekday:
                continue
            s = datetime.combine(day, time.fromisoformat(slot["start"])).replace(tzinfo=remaining_start.tzinfo)
            e = datetime.combine(day, time.fromisoformat(slot["end"])).replace(tzinfo=remaining_start.tzinfo)
            if s <= remaining_start < e:
                covering = (s, e)
                break
        if covering is None:
            return Rejection(
                ErrorCode.RULE_OUTSIDE_BOOKABLE_SLOTS,
                detail={"outside_at": remaining_start.isoformat(), "day_of_week": weekday},
            )
        if covering[1] >= end_at:
            break
        # covered slot ends before the booking does: continue at the slot end
        remaining_start = covering[1]
    return None


def validate_and_book(
    session: Session,
    crm: CrmGateway,
    *,
    space_id: uuid.UUID,
    member_id: uuid.UUID,
    membership_tier: MembershipTier,
    start_at: datetime,
    end_at: datetime,
    now: datetime,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    created_by: uuid.UUID | None = None,
    confirm_paid: bool = False,
) -> Decision:
    if start_at.tzinfo is None or end_at.tzinfo is None or now.tzinfo is None:
        raise ValueError("start_at, end_at and now must be timezone-aware")
    if start_at >= end_at:
        return Decision(False, rejection=Rejection(ErrorCode.RULE_MIN_DURATION, {"duration_minutes": 0}))
    duration = _duration_minutes(start_at, end_at)

    space = session.scalar(select(Space).where(Space.id == space_id, Space.deleted_at.is_(None)))
    if space is None:
        return Decision(False, rejection=Rejection(ErrorCode.SPACE_NOT_FOUND, {"space_id": str(space_id)}))

    rule = session.scalar(
        select(BookingRule).where(
            BookingRule.space_type == space.space_type, BookingRule.deleted_at.is_(None)
        )
    )
    if rule is None:
        return Decision(
            False,
            rejection=Rejection(ErrorCode.RULE_NOT_CONFIGURED, {"space_type": space.space_type.value}),
        )

    # --- step 1: overlap over confirmed bookings of the same space (half-open [start,end)) ---
    conflict = session.scalar(
        select(Booking)
        .where(
            Booking.space_id == space_id,
            Booking.status == BookingStatus.confirmed,
            Booking.deleted_at.is_(None),
            Booking.start_at < end_at,
            Booking.end_at > start_at,
        )
        .order_by(Booking.start_at)
        .limit(1)
    )
    if conflict is not None:
        return Decision(
            False,
            rejection=Rejection(
                ErrorCode.OVERLAP_CONFLICT,
                {"conflict_booking_id": str(conflict.id), "conflict_start": conflict.start_at.isoformat(),
                 "conflict_end": conflict.end_at.isoformat()},
            ),
        )

    # --- step 2: rule limits (each rejection names the specific rule) ---
    if duration > rule.max_duration_minutes:
        return Decision(
            False,
            rejection=Rejection(
                ErrorCode.RULE_MAX_DURATION_EXCEEDED,
                {"requested_minutes": duration, "max_duration_minutes": rule.max_duration_minutes},
            ),
        )
    if duration < rule.min_duration_minutes:
        return Decision(
            False,
            rejection=Rejection(
                ErrorCode.RULE_MIN_DURATION,
                {"requested_minutes": duration, "min_duration_minutes": rule.min_duration_minutes},
            ),
        )
    lead_days = (start_at.date() - now.date()).days
    if lead_days > rule.advance_booking_days:
        return Decision(
            False,
            rejection=Rejection(
                ErrorCode.RULE_ADVANCE_WINDOW_EXCEEDED,
                {"lead_days": lead_days, "advance_booking_days": rule.advance_booking_days},
            ),
        )
    slot_rej = _check_slots(rule, start_at, end_at)
    if slot_rej is not None:
        return Decision(False, rejection=slot_rej)

    # --- step 3: entitlement balance (free duration by membership tier) ---
    # Insufficient balance returns a payment-required prompt instead of a
    # direct deduction; the caller may retry once with confirm_paid=True,
    # which books the overflow part as paid in the same validated unit.
    entitlement = session.scalar(
        select(EntitlementRule).where(
            EntitlementRule.space_type == space.space_type,
            EntitlementRule.membership_tier == membership_tier,
            EntitlementRule.deleted_at.is_(None),
        )
    )
    free_balance = (
        crm.get_free_minutes_balance(member_id, membership_tier, space.space_type)
        if entitlement is not None else 0
    )
    free_minutes_used = min(duration, free_balance)
    shortfall_minutes = duration - free_minutes_used
    if shortfall_minutes > 0 and not confirm_paid:
        # insufficient balance -> PAYMENT_REQUIRED, nothing written, nothing deducted
        return Decision(
            False,
            rejection=Rejection(
                ErrorCode.ENTITLEMENT_INSUFFICIENT,
                {
                    "shortfall_minutes": shortfall_minutes,
                    "shortfall_cents": (
                        shortfall_minutes * rule.price_cents_per_hour + 59
                    ) // 60,
                    "free_minutes_balance": free_balance,
                    "requested_minutes": duration,
                    "payment_required": True,
                },
            ),
        )

    # --- commit path: one unit — booking row + entitlement deduction together ---
    paid_minutes = duration - free_minutes_used
    paid_cents = (paid_minutes * rule.price_cents_per_hour + 59) // 60  # ceil to whole cents
    booking = Booking(
        org_id=org_id,
        site_id=site_id,
        space_id=space_id,
        member_id=member_id,
        membership_tier=membership_tier,
        start_at=start_at,
        end_at=end_at,
        status=BookingStatus.confirmed,
        duration_minutes=duration,
        free_minutes_used=free_minutes_used,
        paid_cents=paid_cents,
        entitlement_deducted=free_minutes_used > 0,
        created_by=created_by,
    )
    session.add(booking)
    session.flush()  # exclusion constraint fires here for concurrent inserts
    if free_minutes_used > 0:
        crm.deduct_free_minutes(member_id, membership_tier, space.space_type, free_minutes_used)
    return Decision(True, booking=booking)


def is_payment_required(rejection: Rejection | None) -> bool:
    return bool(rejection and rejection.code == ErrorCode.ENTITLEMENT_INSUFFICIENT)
