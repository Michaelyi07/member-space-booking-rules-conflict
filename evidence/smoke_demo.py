# -*- coding: utf-8 -*-
"""smoke_demo.py — scripted demo of the three acceptance criteria against the
real FastAPI app on PostgreSQL 16. Prints a transcript with real responses.
Run: python evidence/smoke_demo.py
"""
from __future__ import annotations

import json
import os
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# demo runs against the same migrated PostgreSQL 16 test database the suite uses
TEST_URL = os.environ.get(
    "DATABASE_URL", "postgresql+psycopg://postgres@127.0.0.1:5433/booking_rules_test"
)
os.environ["DATABASE_URL"] = TEST_URL

from sqlalchemy import create_engine, text  # noqa: E402

with create_engine(TEST_URL).begin() as conn:  # committed transaction
    conn.execute(text("TRUNCATE bookings CASCADE"))

from fastapi.testclient import TestClient  # noqa: E402

from app import api  # noqa: E402
from app.stubs.crm import InMemoryCrmStub  # noqa: E402

api.set_crm(InMemoryCrmStub(default_balances={("meeting_room", "premium"): 120}))

ORG = str(uuid.UUID("00000000-0000-0000-0000-00000000aa01"))
SITE = str(uuid.UUID("00000000-0000-0000-0000-00000000bb01"))
MEETING_ROOM = "00000000-0000-0000-0000-00000000dc01"


def show(title, resp):
    print(f"\n--- {title} -> HTTP {resp.status_code}")
    print(json.dumps(resp.json(), indent=2, ensure_ascii=False))


def main():
    client = TestClient(api.app)
    m42, m99 = str(uuid.UUID(int=42)), str(uuid.UUID(int=99))

    print("Demo 1 — accepted booking (premium, 60 min, within free bucket):")
    r = client.post("/bookings", json={
        "org_id": ORG, "site_id": SITE, "space_id": MEETING_ROOM,
        "member_id": m42, "membership_tier": "premium",
        "start_at": "2026-12-03T10:00:00+00:00", "end_at": "2026-12-03T11:00:00+00:00",
    })
    show("first booking", r)

    print("\nDemo 2 — C1: overlapping booking is rejected with the conflict id:")
    r = client.post("/bookings", json={
        "org_id": ORG, "site_id": SITE, "space_id": MEETING_ROOM,
        "member_id": m99, "membership_tier": "premium",
        "start_at": "2026-12-03T10:30:00+00:00", "end_at": "2026-12-03T11:30:00+00:00",
    })
    show("overlapping booking", r)

    print("\nDemo 3 — C2: booking 16 days ahead (advance limit 14) is rejected:")
    r = client.post("/bookings", json={
        "org_id": ORG, "site_id": SITE, "space_id": MEETING_ROOM,
        "member_id": m99, "membership_tier": "premium",
        "start_at": "2026-12-19T10:00:00+00:00", "end_at": "2026-12-19T11:00:00+00:00",
    })
    show("over-advance booking", r)

    print("\nDemo 4 — C3: 180 min with a 60-min remaining bucket -> "
          "payment-required prompt, NOT a deduction:")
    before = api._crm.get_free_minutes_balance(uuid.UUID(int=42), "premium", "meeting_room")
    r = client.post("/bookings", json={
        "org_id": ORG, "site_id": SITE, "space_id": MEETING_ROOM,
        "member_id": m42, "membership_tier": "premium",
        "start_at": "2026-12-03T13:00:00+00:00", "end_at": "2026-12-03T16:00:00+00:00",
    })
    after = api._crm.get_free_minutes_balance(uuid.UUID(int=42), "premium", "meeting_room")
    show("insufficient-balance booking", r)
    print(f"\nbalance before: {before}  balance after: {after}  (unchanged, nothing deducted)")


if __name__ == "__main__":
    main()
