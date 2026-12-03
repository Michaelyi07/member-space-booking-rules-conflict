# -*- coding: utf-8 -*-
"""verify_gates.py — per-gate mechanical verification of this ticket's
acceptance criteria. Each gate is a real assertion, not an existence check.
Exit code 0 = all gates pass. Run: python verify_gates.py
"""
from __future__ import annotations

import os
import subprocess
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

results: list[tuple[str, bool, str]] = []


def gate(name: str, ok: bool, detail: str) -> None:
    results.append((name, ok, detail))


def main() -> None:
    # G0: the full test suite passes (builds the test DB via migrations on PG16)
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q"], capture_output=True, text=True
    )
    tail = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr.strip()[-200:]
    gate("G0 pytest suite", r.returncode == 0, tail)

    # G1: overlap rejection + adjacency legality covered by named tests
    r1 = subprocess.run(
        [sys.executable, "-m", "pytest", "-q",
         "tests/test_c1_overlap.py"], capture_output=True, text=True
    )
    gate("G1 C1 overlap rejected (half-open, adjacency legal, DB exclusion)",
         r1.returncode == 0, r1.stdout.strip().splitlines()[-1] if r1.stdout.strip() else "")

    # G2: rule-limit rejections (max duration, advance window, distinct codes)
    r2 = subprocess.run(
        [sys.executable, "-m", "pytest", "-q",
         "tests/test_c2_rules.py"], capture_output=True, text=True
    )
    gate("G2 C2 rule-limit rejections (rule-named codes, boundary legal)",
         r2.returncode == 0, r2.stdout.strip().splitlines()[-1] if r2.stdout.strip() else "")

    # G3: payment-required prompt on insufficient balance, no deduction
    r3 = subprocess.run(
        [sys.executable, "-m", "pytest", "-q",
         "tests/test_c3_entitlement.py"], capture_output=True, text=True
    )
    gate("G3 C3 payment-required instead of direct deduction",
         r3.returncode == 0, r3.stdout.strip().splitlines()[-1] if r3.stdout.strip() else "")

    # G4: convention columns verbatim on every business table
    r4 = subprocess.run(
        [sys.executable, "-m", "pytest", "-q",
         "tests/test_conventions_api.py"], capture_output=True, text=True
    )
    gate("G4 convention columns + money-in-cents + space types verbatim",
         r4.returncode == 0, r4.stdout.strip().splitlines()[-1] if r4.stdout.strip() else "")

    # G5: the DB-level exclusion constraint exists (race-proofing is real DDL,
    # not only an application-level query). Same ephemeral test DB the suite
    # builds via migrations (PostgreSQL 16 at 127.0.0.1:5433).
    TEST_URL = os.environ.get(
        "ALEMBIC_URL", "postgresql+psycopg://postgres@127.0.0.1:5433/booking_rules_test"
    )
    os.environ["ALEMBIC_URL"] = TEST_URL
    from alembic import command
    from alembic.config import Config
    cfg = Config("alembic.ini")
    cfg.set_main_option("script_location", "alembic")
    command.upgrade(cfg, "head")  # idempotent on an already-migrated DB
    from sqlalchemy import create_engine, text
    eng = create_engine(TEST_URL)
    with eng.connect() as conn:
        row = conn.execute(text(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conname = 'bookings_no_overlap_confirmed'"
        )).fetchone()
    ok5 = bool(row) and "EXCLUDE" in row[0] and "&&" in row[0]
    gate("G5 bookings_no_overlap_confirmed EXCLUDE constraint in PG16 catalog",
         ok5, str(row[0]) if row else "constraint not found")

    print("=" * 60)
    ok_all = True
    for name, ok, detail in results:
        ok_all = ok_all and ok
        print(f"[{'PASS' if ok else 'FAIL'}] {name}\n       {detail}")
    print("=" * 60)
    print("ALL GATES:", "PASS" if ok_all else "FAIL")
    sys.exit(0 if ok_all else 1)


if __name__ == "__main__":
    main()
