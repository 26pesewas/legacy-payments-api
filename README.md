# legacy-payments-api

Synthetic brownfield Python payment processing and settlement repository prepared as starting material for GitHub Actions CI/CD tasks.

## Repository Structure

- `src/ledger.py` — SQLite-backed ledger schema initialization, synthetic dataset seeding, balance tracking, ledger entries, multi-currency reconciliation, and timing logs.
- `src/payments_service.py` — Payment authorization, capture, partial/full refunds, webhook handling, and batch settlement logic (including an intentional fault toggle via `TRIGGER_SETTLEMENT_FAULT=1`).
- `scripts/setup_env.sh` — Environment variable setup, `pip` install, and database setup invocation with duration logging.
- `scripts/setup_db.py` — Standalone database initialization and synthetic dataset seeding script with duration logging.
- `tests/` — Pytest test suite containing **24 tests** total across three modules:
  - `tests/test_auth_and_validation.py` (8 tests)
  - `tests/test_charges_and_refunds.py` (8 tests)
  - `tests/test_settlement_and_webhooks.py` (8 tests)
- `.github/workflows/release-preflight.yml` — Baseline workflow running repeated environment/database setup and test groups.

## Local Setup & Running Tests

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
./scripts/setup_env.sh
pytest -v
