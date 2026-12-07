from __future__ import annotations

import os
from pathlib import Path
import pytest

from src.ledger import PaymentLedger
from src.payments_service import PaymentsService


@pytest.fixture
def ledger_and_service(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    shared_db = os.getenv("LEDGER_DB_PATH")
    if shared_db:
        db_path = Path(shared_db)
        ledger = PaymentLedger(db_path)
        ledger.init_schema()
        ledger.register_api_key("sk_test_valid_merchant", "merch_001", active=True)
        ledger.register_api_key("sk_test_revoked_merchant", "merch_002", active=False)
        ledger.create_account("acct_usd_01", "merch_001", "USD", "5000.00")
        ledger.create_account("acct_eur_01", "merch_001", "EUR", "3000.00")
        ledger.create_account("acct_ghs_01", "merch_001", "GHS", "25000.00")
        ledger.seed_synthetic_ledger(num_accounts=60, intents_per_account=15)
    else:
        db_path = tmp_path / "test_ledger.db"
        ledger = PaymentLedger(db_path)
        ledger.init_schema()
        ledger.register_api_key("sk_test_valid_merchant", "merch_001", active=True)
        ledger.register_api_key("sk_test_revoked_merchant", "merch_002", active=False)
        ledger.create_account("acct_usd_01", "merch_001", "USD", "5000.00")
        ledger.create_account("acct_eur_01", "merch_001", "EUR", "3000.00")
        ledger.create_account("acct_ghs_01", "merch_001", "GHS", "25000.00")
        ledger.seed_synthetic_ledger(num_accounts=40, intents_per_account=12)

    monkeypatch.setenv("LEDGER_DB_PATH", str(db_path))
    service = PaymentsService(ledger)
    return ledger, service
