# -*- coding: utf-8 -*-
"""Test fixtures. The test database is built ONLY via alembic migrations
(no create_all shortcut). Requires PostgreSQL 16 at 127.0.0.1:5433."""
from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

# Test infrastructure defaults (overridable via TEST_PG_HOST / TEST_PG_PORT /
# TEST_DB_NAME when replicating on a different local PostgreSQL 16 instance).
PG_HOST = os.environ.get("TEST_PG_HOST", "127.0.0.1")
PG_PORT = int(os.environ.get("TEST_PG_PORT", "5433"))
TEST_DB = os.environ.get("TEST_DB_NAME", "booking_rules_test")
TEST_URL = f"postgresql+psycopg://postgres@{PG_HOST}:{PG_PORT}/{TEST_DB}"

# env-only config: point app + alembic at the ephemeral test DB before imports
os.environ["DATABASE_URL"] = TEST_URL
os.environ["ALEMBIC_URL"] = TEST_URL

ORG = uuid.UUID("00000000-0000-0000-0000-00000000aa01")
SITE = uuid.UUID("00000000-0000-0000-0000-00000000bb01")
ADMIN = uuid.UUID("00000000-0000-0000-0000-00000000cc01")

# 2026-12-03 is a Thursday (day_of_week=3); the following Monday is 12-07
NOW = "2026-12-03T10:00:00+00:00"


@pytest.fixture(scope="session", autouse=True)
def migrated_db():
    admin = psycopg.connect(
        f"host={PG_HOST} port={PG_PORT} dbname=postgres user=postgres",
        autocommit=True,
    )
    try:
        admin.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
        admin.execute(f"CREATE DATABASE {TEST_DB}")
    finally:
        admin.close()

    cfg = Config(str(BASE / "alembic.ini"))
    cfg.set_main_option("script_location", str(BASE / "alembic"))
    command.upgrade(cfg, "head")
    yield TEST_URL


@pytest.fixture()
def engine(migrated_db):
    eng = create_engine(migrated_db, pool_pre_ping=True)
    yield eng
    eng.dispose()


@pytest.fixture()
def seed(engine):
    """Fresh convention-compliant seed per test: two space types with
    distinct rule sets."""
    eng = engine
    with eng.begin() as conn:
        for t in ("bookings", "entitlement_rules", "booking_rules", "spaces"):
            conn.execute(text(f"TRUNCATE {t} CASCADE"))
        conn.execute(text(
            "INSERT INTO spaces (id, org_id, site_id, created_by, space_type, name) VALUES"
            "('00000000-0000-0000-0000-00000000dc01', :org, :site, :by, 'meeting_room', 'Board Room A'),"
            "('00000000-0000-0000-0000-00000000dc02', :org, :site, :by, 'recording_studio', 'Studio B')"
        ), {"org": ORG, "site": SITE, "by": ADMIN})
        conn.execute(text(
            "INSERT INTO booking_rules (id, org_id, site_id, created_by, space_type, bookable_slots,"
            " min_duration_minutes, max_duration_minutes, advance_booking_days, price_cents_per_hour) VALUES"
            "('00000000-0000-0000-0000-00000000dd01', :org, :site, :by, 'meeting_room', :slots_mr,"
            " 30, 240, 14, 2000),"
            "('00000000-0000-0000-0000-00000000dd02', :org, :site, :by, 'recording_studio', :slots_rs,"
            " 30, 300, 3, 5000)"
        ), {
            "org": ORG, "site": SITE, "by": ADMIN,
            # adjacent slots: a booking spanning 09:00-12:00 and 12:00-18:00 is covered slot-by-slot
            "slots_mr": '[{"day_of_week":0,"start":"09:00","end":"12:00"},'
                        '{"day_of_week":0,"start":"12:00","end":"18:00"},'
                        '{"day_of_week":1,"start":"09:00","end":"12:00"},'
                        '{"day_of_week":1,"start":"12:00","end":"18:00"},'
                        '{"day_of_week":2,"start":"09:00","end":"12:00"},'
                        '{"day_of_week":2,"start":"12:00","end":"18:00"},'
                        '{"day_of_week":3,"start":"09:00","end":"12:00"},'
                        '{"day_of_week":3,"start":"12:00","end":"18:00"},'
                        '{"day_of_week":4,"start":"09:00","end":"12:00"},'
                        '{"day_of_week":4,"start":"12:00","end":"18:00"}]',
            # split slots with a midday gap: cross-gap booking is rejected
            "slots_rs": '[{"day_of_week":0,"start":"10:00","end":"12:00"},'
                        '{"day_of_week":0,"start":"14:00","end":"18:00"},'
                        '{"day_of_week":1,"start":"10:00","end":"12:00"},'
                        '{"day_of_week":1,"start":"14:00","end":"18:00"},'
                        '{"day_of_week":2,"start":"10:00","end":"12:00"},'
                        '{"day_of_week":2,"start":"14:00","end":"18:00"},'
                        '{"day_of_week":3,"start":"10:00","end":"12:00"},'
                        '{"day_of_week":3,"start":"14:00","end":"18:00"},'
                        '{"day_of_week":4,"start":"10:00","end":"12:00"},'
                        '{"day_of_week":4,"start":"14:00","end":"18:00"},'
                        '{"day_of_week":5,"start":"10:00","end":"12:00"},'
                        '{"day_of_week":5,"start":"14:00","end":"18:00"},'
                        '{"day_of_week":6,"start":"10:00","end":"12:00"},'
                        '{"day_of_week":6,"start":"14:00","end":"18:00"}]',
        })
        conn.execute(text(
            "INSERT INTO entitlement_rules (id, org_id, site_id, created_by, space_type,"
            " membership_tier, free_minutes_per_period) VALUES"
            "('00000000-0000-0000-0000-00000000de01', :org, :site, :by, 'meeting_room', 'premium', 120),"
            "('00000000-0000-0000-0000-00000000de02', :org, :site, :by, 'meeting_room', 'basic', 30),"
            "('00000000-0000-0000-0000-00000000de03', :org, :site, :by, 'recording_studio', 'premium', 60)"
        ), {"org": ORG, "site": SITE, "by": ADMIN})
    return eng


@pytest.fixture()
def session(seed):
    Session = sessionmaker(bind=seed, expire_on_commit=False)
    s = Session()
    yield s
    s.rollback()
    s.close()


@pytest.fixture()
def crm():
    from app.stubs.crm import InMemoryCrmStub
    # every member's initial monthly free-minute buckets mirror the seeded
    # entitlement_rules rows
    return InMemoryCrmStub(default_balances={
        ("meeting_room", "premium"): 120,
        ("meeting_room", "basic"): 30,
        ("recording_studio", "premium"): 60,
    })


MEETING_ROOM = "00000000-0000-0000-0000-00000000dc01"
STUDIO = "00000000-0000-0000-0000-00000000dc02"
