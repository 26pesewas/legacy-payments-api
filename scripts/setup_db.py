from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.ledger import PaymentLedger


def main() -> None:
    start = time.perf_counter()
    db_path = Path(os.getenv("LEDGER_DB_PATH", ROOT_DIR / "data" / "payments_ledger.db"))
    num_accounts = int(os.getenv("SYNTH_ACCOUNTS", "800"))
    intents_per_account = int(os.getenv("SYNTH_INTENTS_PER_ACCOUNT", "50"))

    if db_path.exists():
        db_path.unlink()

    ledger = PaymentLedger(db_path)
    ledger.init_schema()
    ledger.register_api_key("sk_test_valid_merchant", "merch_001", active=True)
    ledger.register_api_key("sk_test_revoked_merchant", "merch_002", active=False)
    ledger.create_account("acct_usd_01", "merch_001", "USD", "5000.00")
    ledger.create_account("acct_eur_01", "merch_001", "EUR", "3000.00")
    ledger.create_account("acct_ghs_01", "merch_001", "GHS", "25000.00")

    seed_counts = ledger.seed_synthetic_ledger(
        num_accounts=num_accounts,
        intents_per_account=intents_per_account,
    )
    reconciled = ledger.reconcile_ledger()

    total_ms = round((time.perf_counter() - start) * 1000.0, 2)
    print(f"[TIMING] scripts.setup_db: {total_ms}ms (db={db_path})")
    print(f"[SEED] {seed_counts}")
    print(f"[RECONCILE_CURRENCIES] {len(reconciled)}")


if __name__ == "__main__":
    main()
    