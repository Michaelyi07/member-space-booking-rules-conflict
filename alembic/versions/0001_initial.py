# -*- coding: utf-8 -*-
"""initial schema — spaces, booking_rules, entitlement_rules, bookings.

Every business table carries the convention columns verbatim from the unified
conventions: id (UUID), org_id, site_id, created_at, created_by, updated_at,
deleted_at (soft delete). Money is integer cents.
Includes the partial EXCLUDE constraint (btree_gist) that makes confirmed
bookings race-proof at the DB level: no two confirmed bookings of the same
space may overlap (half-open [start, end)).
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None

_SPACE_TYPES = (
    "meeting_room", "negotiation_room", "multi_function_hall", "recording_studio"
)
_TIERS = ("basic", "standard", "premium")
_STATUSES = ("confirmed", "cancelled")


def _convention_columns() -> list[sa.Column]:
    return [
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    ]


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")

    op.create_table(
        "spaces",
        *_convention_columns(),
        sa.Column("space_type", sa.String(40), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.CheckConstraint(f"space_type IN {_SPACE_TYPES}", name="ck_spaces_space_type"),
    )
    op.create_index("ix_spaces_space_type", "spaces", ["space_type"])

    op.create_table(
        "booking_rules",
        *_convention_columns(),
        sa.Column("space_type", sa.String(40), nullable=False),
        sa.Column("bookable_slots", postgresql.JSONB, nullable=False),
        sa.Column("min_duration_minutes", sa.Integer, nullable=False),
        sa.Column("max_duration_minutes", sa.Integer, nullable=False),
        sa.Column("advance_booking_days", sa.Integer, nullable=False),
        sa.Column("price_cents_per_hour", sa.Integer, nullable=False),
        sa.UniqueConstraint("space_type", name="uq_booking_rules_space_type"),
        sa.CheckConstraint(f"space_type IN {_SPACE_TYPES}", name="ck_booking_rules_space_type"),
        sa.CheckConstraint("min_duration_minutes > 0 AND max_duration_minutes >= min_duration_minutes",
                           name="ck_booking_rules_duration"),
        sa.CheckConstraint("advance_booking_days >= 0", name="ck_booking_rules_advance"),
        sa.CheckConstraint("price_cents_per_hour >= 0", name="ck_booking_rules_price"),
    )

    op.create_table(
        "entitlement_rules",
        *_convention_columns(),
        sa.Column("space_type", sa.String(40), nullable=False),
        sa.Column("membership_tier", sa.String(20), nullable=False),
        sa.Column("free_minutes_per_period", sa.Integer, nullable=False),
        sa.UniqueConstraint("space_type", "membership_tier", name="uq_entitlement_type_tier"),
        sa.CheckConstraint(f"space_type IN {_SPACE_TYPES}", name="ck_entitlement_space_type"),
        sa.CheckConstraint(f"membership_tier IN {_TIERS}", name="ck_entitlement_tier"),
        sa.CheckConstraint("free_minutes_per_period >= 0", name="ck_entitlement_free_minutes"),
    )
    op.create_index("ix_entitlement_rules_membership_tier", "entitlement_rules", ["membership_tier"])

    op.create_table(
        "bookings",
        *_convention_columns(),
        sa.Column("space_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("spaces.id"), nullable=False, index=True),
        sa.Column("member_id", postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column("membership_tier", sa.String(20), nullable=False),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False, index=True),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False, index=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("duration_minutes", sa.Integer, nullable=False),
        sa.Column("free_minutes_used", sa.Integer, nullable=False, server_default="0"),
        sa.Column("paid_cents", sa.Integer, nullable=False, server_default="0"),
        sa.Column("entitlement_deducted", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.CheckConstraint(f"membership_tier IN {_TIERS}", name="ck_bookings_tier"),
        sa.CheckConstraint(f"status IN {_STATUSES}", name="ck_bookings_status"),
        sa.CheckConstraint("end_at > start_at", name="ck_bookings_end_after_start"),
        sa.CheckConstraint("duration_minutes > 0", name="ck_bookings_duration_positive"),
        sa.CheckConstraint("paid_cents >= 0 AND free_minutes_used >= 0", name="ck_bookings_amounts"),
    )
    op.create_index("ix_bookings_status", "bookings", ["status"])
    op.execute(
        sa.text(
            "ALTER TABLE bookings ADD CONSTRAINT bookings_no_overlap_confirmed "
            "EXCLUDE USING gist (space_id WITH =, tstzrange(start_at, end_at, '[)') WITH &&) "
            "WHERE (status = 'confirmed' AND deleted_at IS NULL)"
        )
    )
    op.execute(
        sa.text(
            "COMMENT ON CONSTRAINT bookings_no_overlap_confirmed ON bookings IS "
            "'half-open [start,end) overlap ban for confirmed bookings; "
            "back-to-back adjacency is legal'"
        )
    )


def downgrade() -> None:
    op.drop_table("bookings")
    op.drop_table("entitlement_rules")
    op.drop_table("booking_rules")
    op.drop_table("spaces")
    op.execute("DROP EXTENSION IF EXISTS btree_gist")
