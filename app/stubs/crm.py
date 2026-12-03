# -*- coding: utf-8 -*-
"""S2-CRM interface stub.

Integration point (documented per unified conventions): the real S2-CRM core
objects ticket owns member profiles, tiers and entitlement balances. Swap this
stub for the real gateway by implementing the same method signatures — no
other module imports anything CRM-specific.

Assumption (documented in proposal): entitlement periods are monthly
free-minute buckets per (space_type, membership_tier).
"""
from __future__ import annotations

import uuid


from app.models import MembershipTier, SpaceType


class CrmGateway:
    """Interface the real S2-CRM gateway must satisfy."""

    def get_free_minutes_balance(
        self, member_id: uuid.UUID, tier: MembershipTier | str, space_type: SpaceType | str
    ) -> int:
        raise NotImplementedError

    def deduct_free_minutes(
        self,
        member_id: uuid.UUID,
        tier: MembershipTier,
        space_type: SpaceType,
        minutes: int,
    ) -> None:
        raise NotImplementedError


class InMemoryCrmStub(CrmGateway):
    """Thread-safe-enough stub used for tests and local runs.

    Balances are tracked per member; ``default_balances`` seeds the initial
    free-minute bucket every member starts with per (space_type, tier).
    """

    def __init__(self, default_balances: dict[tuple[str, str], int] | None = None) -> None:
        self._default: dict[tuple[str, str], int] = {}
        for (space_type, tier), minutes in (default_balances or {}).items():
            self._default[self._key(space_type, tier)] = minutes
        self._balance: dict[tuple[uuid.UUID, str, str], int] = {}

    @staticmethod
    def _key(space_type: SpaceType | str, tier: MembershipTier | str) -> tuple[str, str]:
        return (SpaceType(space_type).value, MembershipTier(tier).value)

    def _balance_for(self, member_id: uuid.UUID, space_type: SpaceType, tier: MembershipTier) -> int:
        k = self._key(space_type, tier)
        mkey = (member_id, *k)
        if mkey not in self._balance:
            self._balance[mkey] = self._default.get(k, 0)
        return self._balance[mkey]

    def get_free_minutes_balance(
        self, member_id: uuid.UUID, tier: MembershipTier, space_type: SpaceType
    ) -> int:
        return self._balance_for(member_id, SpaceType(space_type), MembershipTier(tier))

    def deduct_free_minutes(
        self,
        member_id: uuid.UUID,
        tier: MembershipTier,
        space_type: SpaceType,
        minutes: int,
    ) -> None:
        k = self._key(space_type, tier)
        mkey = (member_id, *k)
        self._balance[mkey] = self._balance_for(member_id, SpaceType(space_type), MembershipTier(tier)) - minutes
