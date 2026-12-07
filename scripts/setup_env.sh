#!/usr/bin/env bash
set -euo pipefail

START_TIME=$(date +%s)
echo "[TIMING] env_setup_start ts=$(date -u +%Y-%m-%dT%H:%M:%SZ)"

export APP_ENV="${APP_ENV:-preflight}"
export LEDGER_DB_PATH="${LEDGER_DB_PATH:-/tmp/legacy_payments_preflight.db}"
export PYTHON_BIN="${PYTHON_BIN:-python3}"

echo "[ENV] APP_ENV=${APP_ENV}"
echo "[ENV] LEDGER_DB_PATH=${LEDGER_DB_PATH}"
echo "[ENV] PYTHON_BIN=${PYTHON_BIN}"
"$PYTHON_BIN" --version

if [ "${INSTALL_DEPS:-1}" = "1" ]; then
  PIP_START=$(date +%s)
  echo "[TIMING] pip_install_start"
  "$PYTHON_BIN" -m pip install --upgrade pip >/dev/null
  "$PYTHON_BIN" -m pip install -r requirements.txt
  PIP_END=$(date +%s)
  echo "[TIMING] pip_install_end duration_sec=$((PIP_END - PIP_START))"
fi

rm -f "$LEDGER_DB_PATH"
"$PYTHON_BIN" scripts/setup_db.py --db-path "$LEDGER_DB_PATH"

END_TIME=$(date +%s)
echo "[TIMING] env_setup_end duration_sec=$((END_TIME - START_TIME))"
