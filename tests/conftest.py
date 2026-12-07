"""Pytest fixtures with measurable DB and test setup durations."""

from __future__ import annotations

import time
import pytest

from src.ledger import PaymentLedger
from src.payments_service import PaymentService


@pytest.fixture()
def initialized_ledger(tmp_path) -> PaymentLedger:
    setup_start = time.perf_counter()
    db_file = tmp_path / "test_payments.db"
    ledger = PaymentLedger(db_path=str(db_file))
    ledger.initialize_schema()
    elapsed = time.perf_counter() - setup_start
    print(f"[TIMING] fixture_db_setup duration_sec={elapsed:.4f} test_db={db_file}", flush=True)
    yield ledger
    teardown_start = time.perf_counter()
    ledger.close()
    teardown_elapsed = time.perf_counter() - teardown_start
    print(f"[TIMING] fixture_db_teardown duration_sec={teardown_elapsed:.4f}", flush=True)


@pytest.fixture()
def payment_service(initialized_ledger: PaymentLedger) -> PaymentService:
    return PaymentService(ledger=initialized_ledger, api_key="sk_test_synthetic_brownfield_key")
