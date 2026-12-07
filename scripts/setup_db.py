"""Standalone database initialization and seeding script with duration logging."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import time

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.ledger import PaymentLedger  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Initialize synthetic payment ledger DB.")
    parser.add_argument(
        "--db-path",
        default="/tmp/legacy_payments_preflight.db",
        help="Path to SQLite database file.",
    )
    args = parser.parse_args()

    start = time.perf_counter()
    print(f"[TIMING] db_setup_start db_path={args.db_path}", flush=True)

    ledger = PaymentLedger(db_path=args.db_path)
    try:
        ledger.initialize_schema()
    finally:
        ledger.close()

    elapsed = time.perf_counter() - start
    print(f"[TIMING] db_setup_end duration_sec={elapsed:.4f} db_path={args.db_path}", flush=True)


if __name__ == "__main__":
    main()
