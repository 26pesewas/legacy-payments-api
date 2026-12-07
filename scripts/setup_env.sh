#!/usr/bin/env bash
set -euo pipefail

START_TIME=$(python3 -c 'import time; print(time.perf_counter())')

export APP_ENV="${APP_ENV:-ci-baseline}"
export LEDGER_DB_PATH="${LEDGER_DB_PATH:-data/payments_ledger.db}"
export SYNTH_ACCOUNTS="${SYNTH_ACCOUNTS:-120}"
export SYNTH_INTENTS_PER_ACCOUNT="${SYNTH_INTENTS_PER_ACCOUNT:-25}"

python3 -m pip install --upgrade pip >/dev/null
pip install -r requirements.txt

python3 scripts/setup_db.py

END_TIME=$(python3 -c 'import time; print(time.perf_counter())')
ELAPSED_MS=$(python3 -c "print(round(($END_TIME - $START_TIME) * 1000, 2))")
echo "[TIMING] scripts.setup_env: ${ELAPSED_MS}ms"