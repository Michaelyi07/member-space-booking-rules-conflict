# -*- coding: utf-8 -*-
"""SQLAlchemy 2 models. Every business table carries the convention columns:
id (UUID), org_id, site_id, created_at, created_by, updated_at, deleted_at.
Money is stored as integer cents. Durations are integer minutes.
"""
from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class SpaceType(str, enum.Enum):
    """Canonical snake_case forms of the ticket's four shared-space types:
    meeting rooms, negotiation rooms, multi-function halls, recording studios."""
    meeting_room = "meeting_room"
    negotiation_room = "negotiation_room"
    multi_function_hall = "multi_function_hall"
    recording_studio = "recording_studio"


class MembershipTier(str, enum.Enum):
    basic = "basic"
    standard = "standard"
    premium = "premium"


class BookingStatus(str, enum.Enum):
    confirmed = "confirmed"
    cancelled = "cancelled"


class ConventionMixin:
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), onupdate=func.now(), nullable=True
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Space(ConventionMixin, Base):
    __tablename__ = "spaces"

    space_type: Mapped[SpaceType] = mapped_column(
        Enum(SpaceType, name="space_type_enum", native_enum=False,
             values_callable=lambda e: [i.value for i in e]),
        nullable=False, index=True,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)


class BookingRule(ConventionMixin, Base):
    """Per-space-type bookable configuration."""
    __tablename__ = "booking_rules"
    __table_args__ = (UniqueConstraint("space_type", name="uq_booking_rules_space_type"),)

    space_type: Mapped[SpaceType] = mapped_column(
        Enum(SpaceType, name="space_type_enum", native_enum=False,
             values_callable=lambda e: [i.value for i in e]),
        nullable=False,
    )
    # bookable time slots: [{"day_of_week": 0 (Mon)..6 (Sun), "start": "HH:MM", "end": "HH:MM"}]
    bookable_slots: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    min_duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    max_duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    advance_booking_days: Mapped[int] = mapped_column(Integer, nullable=False)
    # paid overflow price for the part beyond the free entitlement, integer cents per hour
    price_cents_per_hour: Mapped[int] = mapped_column(Integer, nullable=False)


class EntitlementRule(ConventionMixin, Base):
    """Free duration by membership tier, per space type (monthly bucket)."""
    __tablename__ = "entitlement_rules"
    __table_args__ = (
        UniqueConstraint("space_type", "membership_tier", name="uq_entitlement_type_tier"),
    )

    space_type: Mapped[SpaceType] = mapped_column(
        Enum(SpaceType, name="space_type_enum", native_enum=False,
             values_callable=lambda e: [i.value for i in e]),
        nullable=False,
    )
    membership_tier: Mapped[MembershipTier] = mapped_column(
        Enum(MembershipTier, name="membership_tier_enum", native_enum=False,
             values_callable=lambda e: [i.value for i in e]),
        nullable=False, index=True,
    )
    free_minutes_per_period: Mapped[int] = mapped_column(Integer, nullable=False)


class Booking(ConventionMixin, Base):
    __tablename__ = "bookings"
    __table_args__ = (
        CheckConstraint("end_at > start_at", name="ck_bookings_end_after_start"),
    )

    space_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("spaces.id"), nullable=False, index=True
    )
    member_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    membership_tier: Mapped[MembershipTier] = mapped_column(
        Enum(MembershipTier, name="membership_tier_enum", native_enum=False,
             values_callable=lambda e: [i.value for i in e]),
        nullable=False,
    )
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    status: Mapped[BookingStatus] = mapped_column(
        Enum(BookingStatus, name="booking_status_enum", native_enum=False,
             values_callable=lambda e: [i.value for i in e]),
        nullable=False, default=BookingStatus.confirmed, index=True,
    )
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    free_minutes_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    paid_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # true once the CRM entitlement deduction has been applied for this booking
    entitlement_deducted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
