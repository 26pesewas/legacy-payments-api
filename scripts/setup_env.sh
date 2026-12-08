#!/usr/bin/env bash
set -euo pipefail

start_ns="$(python3 -c 'import time; print(time.perf_counter_ns())')"

python3 -m pip install --upgrade pip >/dev/null
python3 -m pip install -r requirements.txt

python3 scripts/setup_db.py

end_ns="$(python3 -c 'import time; print(time.perf_counter_ns())')"
elapsed_ms="$(python3 -c "print(round((${end_ns} - ${start_ns}) / 1_000_000.0, 2))")"
echo "[TIMING] scripts.setup_env: ${elapsed_ms}ms"
