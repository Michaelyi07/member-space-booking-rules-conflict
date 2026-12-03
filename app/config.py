# -*- coding: utf-8 -*-
"""Environment-only configuration. No secrets in code.

The DATABASE_URL default below is a local-development fallback only (no
credentials in it); in any real deployment DATABASE_URL must be provided
via the environment, per the unified conventions."""
from __future__ import annotations

import os


def database_url() -> str:
    # PostgreSQL 16 by convention; psycopg3 driver.
    return os.environ.get(
        "DATABASE_URL",
        "postgresql+psycopg://postgres@<db-host>:5433/booking_rules",
    )
