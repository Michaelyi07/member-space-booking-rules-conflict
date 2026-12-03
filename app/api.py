# -*- coding: utf-8 -*-
"""FastAPI wiring: POST /bookings runs the fail-fast validation service.

HTTP mapping of the three acceptance criteria:
- overlap (C1)                -> 409 OVERLAP_CONFLICT (conflict_booking_id in body)
- rule limits (C2)            -> 422 with the specific rule-named code
- insufficient balance (C3)   -> 402 PAYMENT_REQUIRED (prompt), never a direct deduction
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any

from fastapi import FastAPI, Response
from pydantic import BaseModel, Field
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import database_url
from app.models import MembershipTier
from app.services import conflict_validator as cv
from app.services.conflict_validator import ErrorCode, validate_and_book
from app.stubs.crm import CrmGateway, InMemoryCrmStub

engine = create_engine(
    database_url(),
    pool_pre_ping=True,
    connect_args={"options": "-c timezone=UTC"},  # stable UTC readback regardless of server TZ
)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

app = FastAPI(title="Shared Space Booking Rules and Conflict Validation")

# Swap point: replace with the real S2-CRM gateway implementing CrmGateway.
_crm: CrmGateway = InMemoryCrmStub()


def set_crm(gateway: CrmGateway) -> None:
    """Testing/seam helper: install a specific CRM gateway instance."""
    global _crm
    _crm = gateway


class BookingRequest(BaseModel):
    org_id: uuid.UUID
    site_id: uuid.UUID
    space_id: uuid.UUID
    member_id: uuid.UUID
    membership_tier: MembershipTier
    start_at: datetime
    end_at: datetime
    created_by: uuid.UUID | None = None
    # set after receiving a PAYMENT_REQUIRED prompt to book the overflow as paid
    confirm_paid: bool = Field(default=False)


def _http_status(code: str) -> int:
    if code == ErrorCode.ENTITLEMENT_INSUFFICIENT:
        return 402
    if code in (ErrorCode.OVERLAP_CONFLICT,):
        return 409
    if code in (ErrorCode.SPACE_NOT_FOUND, ErrorCode.RULE_NOT_CONFIGURED):
        return 404
    return 422


@app.post("/bookings", status_code=201)
def create_booking(req: BookingRequest) -> dict[str, Any]:
    session = SessionLocal()
    try:
        decision = validate_and_book(
            session,
            _crm,
            space_id=req.space_id,
            member_id=req.member_id,
            membership_tier=req.membership_tier,
            start_at=req.start_at,
            end_at=req.end_at,
            now=datetime.now(req.start_at.tzinfo or req.end_at.tzinfo),
            org_id=req.org_id,
            site_id=req.site_id,
            created_by=req.created_by,
            confirm_paid=req.confirm_paid,
        )
        if not decision.ok:
            rej = decision.rejection
            return Response(
                content=json.dumps({"code": rej.code, **rej.detail}),
                status_code=_http_status(rej.code),
                media_type="application/json",
            )
        session.commit()
        b = decision.booking
        return {
            "booking_id": str(b.id),
            "space_id": str(b.space_id),
            "start_at": b.start_at.isoformat(),
            "end_at": b.end_at.isoformat(),
            "duration_minutes": b.duration_minutes,
            "free_minutes_used": b.free_minutes_used,
            "paid_cents": b.paid_cents,
            "status": b.status.value,
        }
    except ValueError as exc:
        return Response(
            content=json.dumps({"code": "INVALID_REQUEST", "detail": str(exc)}),
            status_code=422,
            media_type="application/json",
        )
    finally:
        session.close()
