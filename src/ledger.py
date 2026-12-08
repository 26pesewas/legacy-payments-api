from __future__ import annotations

import hashlib
import sqlite3
import time
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Optional

SUPPORTED_CURRENCIES = {"USD", "EUR", "GBP", "GHS"}


def quantize_amount(value: Decimal | str | int | float) -> Decimal:
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    return dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


@dataclass
class LedgerTiming:
    operation: str
    elapsed_ms: float


@dataclass
class LedgerEntry:
    entry_id: Optional[int]
    account_id: str
    intent_id: Optional[str]
    entry_type: str
    amount_cents: int
    currency: str


class PaymentLedger:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.timings: list[LedgerTiming] = []

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _record_timing(self, operation: str, start: float) -> None:
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        self.timings.append(LedgerTiming(operation=operation, elapsed_ms=elapsed_ms))
        print(f"[TIMING] ledger.{operation}: {elapsed_ms}ms")

    def init_schema(self) -> None:
        start = time.perf_counter()
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS api_keys (
                    key_hash TEXT PRIMARY KEY,
                    merchant_id TEXT NOT NULL,
                    active INTEGER NOT NULL DEFAULT 1
                );

                CREATE TABLE IF NOT EXISTS accounts (
                    account_id TEXT PRIMARY KEY,
                    merchant_id TEXT NOT NULL,
                    currency TEXT NOT NULL,
                    available_cents INTEGER NOT NULL,
                    held_cents INTEGER NOT NULL DEFAULT 0,
                    settled_cents INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS payment_intents (
                    intent_id TEXT PRIMARY KEY,
                    account_id TEXT NOT NULL REFERENCES accounts(account_id),
                    idempotency_key TEXT NOT NULL UNIQUE,
                    currency TEXT NOT NULL,
                    authorized_cents INTEGER NOT NULL,
                    captured_cents INTEGER NOT NULL DEFAULT 0,
                    refunded_cents INTEGER NOT NULL DEFAULT 0,
                    settled_cents INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS ledger_entries (
                    entry_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    account_id TEXT NOT NULL REFERENCES accounts(account_id),
                    intent_id TEXT REFERENCES payment_intents(intent_id),
                    entry_type TEXT NOT NULL,
                    amount_cents INTEGER NOT NULL,
                    currency TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS webhook_events (
                    event_id TEXT PRIMARY KEY,
                    event_type TEXT NOT NULL,
                    intent_id TEXT NOT NULL,
                    amount_cents INTEGER NOT NULL,
                    processed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE INDEX IF NOT EXISTS idx_accounts_merchant_currency
                    ON accounts(merchant_id, currency);
                CREATE INDEX IF NOT EXISTS idx_intents_account_status
                    ON payment_intents(account_id, status);
                CREATE INDEX IF NOT EXISTS idx_ledger_account_entry
                    ON ledger_entries(account_id, entry_type, entry_id);
                """
            )
            conn.commit()
        self._record_timing("init_schema", start)

    @staticmethod
    def hash_api_key(raw_key: str) -> str:
        return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()

    def register_api_key(self, raw_key: str, merchant_id: str, active: bool = True) -> None:
        key_hash = self.hash_api_key(raw_key)
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO api_keys (key_hash, merchant_id, active)
                VALUES (?, ?, ?)
                ON CONFLICT(key_hash) DO UPDATE SET
                    merchant_id = excluded.merchant_id,
                    active = excluded.active
                """,
                (key_hash, merchant_id, 1 if active else 0),
            )
            conn.commit()

    def is_valid_api_key(self, raw_key: Optional[str]) -> tuple[bool, Optional[str]]:
        if not raw_key or not raw_key.startswith("sk_test_"):
            return False, None
        key_hash = self.hash_api_key(raw_key)
        with self.connect() as conn:
            row = conn.execute(
                "SELECT merchant_id, active FROM api_keys WHERE key_hash = ?",
                (key_hash,),
            ).fetchone()
        if row is None or row["active"] != 1:
            return False, None
        return True, row["merchant_id"]

    def create_account(
        self,
        account_id: str,
        merchant_id: str,
        currency: str,
        initial_available: Decimal | str | int | float,
    ) -> None:
        if currency not in SUPPORTED_CURRENCIES:
            raise ValueError(f"Unsupported currency: {currency}")
        available_cents = int(quantize_amount(initial_available) * 100)
        with self.connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO accounts
                    (account_id, merchant_id, currency, available_cents, held_cents, settled_cents)
                VALUES (?, ?, ?, ?, 0, 0)
                """,
                (account_id, merchant_id, currency, available_cents),
            )
            conn.commit()

    def get_account(self, account_id: str) -> dict:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM accounts WHERE account_id = ?",
                (account_id,),
            ).fetchone()
        if row is None:
            raise KeyError(f"Unknown account: {account_id}")
        return {
            "account_id": row["account_id"],
            "merchant_id": row["merchant_id"],
            "currency": row["currency"],
            "available": Decimal(row["available_cents"]) / Decimal(100),
            "held": Decimal(row["held_cents"]) / Decimal(100),
            "settled": Decimal(row["settled_cents"]) / Decimal(100),
        }

    def seed_synthetic_ledger(
        self,
        num_accounts: int = 800,
        intents_per_account: int = 50,
    ) -> dict[str, int]:
        """Populate realistic synthetic accounts, payment intents, captures, refunds, and ledger rows."""
        start = time.perf_counter()
        currencies = ["USD", "EUR", "GBP", "GHS"]
        created_accounts = 0
        created_intents = 0
        created_ledger_rows = 0

        with self.connect() as conn:
            for acc_idx in range(num_accounts):
                currency = currencies[acc_idx % len(currencies)]
                account_id = f"acct_synth_{acc_idx:04d}"
                merchant_id = f"merch_synth_{acc_idx // 2:04d}"
                key_hash = self.hash_api_key(f"sk_test_synth_{acc_idx:04d}")
                initial_available_cents = 2_500_000 + (acc_idx % 23) * 50_000

                conn.execute(
                    """
                    INSERT OR IGNORE INTO api_keys (key_hash, merchant_id, active)
                    VALUES (?, ?, 1)
                    """,
                    (key_hash, merchant_id),
                )
                conn.execute(
                    """
                    INSERT OR IGNORE INTO accounts
                        (account_id, merchant_id, currency, available_cents, held_cents, settled_cents)
                    VALUES (?, ?, ?, ?, 0, 0)
                    """,
                    (account_id, merchant_id, currency, initial_available_cents),
                )
                created_accounts += 1

                for item_idx in range(intents_per_account):
                    intent_id = f"pi_synth_{acc_idx:04d}_{item_idx:03d}"
                    idempotency_key = f"idem_synth_{acc_idx:04d}_{item_idx:03d}"
                    auth_cents = 1_500 + ((acc_idx * 13 + item_idx * 29) % 8_500)
                    mode = item_idx % 4

                    if mode == 0:
                        status = "authorized"
                        captured_cents = 0
                        refunded_cents = 0
                        settled_cents = 0
                        conn.execute(
                            "UPDATE accounts SET available_cents = available_cents - ?, held_cents = held_cents + ? WHERE account_id = ?",
                            (auth_cents, auth_cents, account_id),
                        )
                    elif mode == 1:
                        status = "captured"
                        captured_cents = auth_cents
                        refunded_cents = 0
                        settled_cents = 0
                    elif mode == 2:
                        refund_cents = max(100, auth_cents // 3)
                        captured_cents = auth_cents
                        status = "partially_refunded"
                        refunded_cents = refund_cents
                        settled_cents = 0
                        conn.execute(
                            "UPDATE accounts SET available_cents = available_cents + ? WHERE account_id = ?",
                            (refund_cents, account_id),
                        )
                    else:
                        status = "settled"
                        captured_cents = auth_cents
                        refunded_cents = 0
                        settled_cents = auth_cents
                        conn.execute(
                            "UPDATE accounts SET settled_cents = settled_cents + ? WHERE account_id = ?",
                            (settled_cents, account_id),
                        )

                    conn.execute(
                        """
                        INSERT OR IGNORE INTO payment_intents
                            (intent_id, account_id, idempotency_key, currency, authorized_cents,
                             captured_cents, refunded_cents, settled_cents, status)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            intent_id,
                            account_id,
                            idempotency_key,
                            currency,
                            auth_cents,
                            captured_cents,
                            refunded_cents,
                            settled_cents,
                            status,
                        ),
                    )
                    created_intents += 1

                    if mode == 0:
                        conn.execute(
                            """
                            INSERT OR IGNORE INTO ledger_entries
                                (account_id, intent_id, entry_type, amount_cents, currency)
                            VALUES (?, ?, 'authorize', ?, ?)
                            """,
                            (account_id, intent_id, auth_cents, currency),
                        )
                        created_ledger_rows += 1
                    elif mode == 1:
                        conn.execute(
                            """
                            INSERT OR IGNORE INTO ledger_entries
                                (account_id, intent_id, entry_type, amount_cents, currency)
                            VALUES (?, ?, 'authorize', ?, ?),
                                   (?, ?, 'capture', ?, ?)
                            """,
                            (
                                account_id,
                                intent_id,
                                auth_cents,
                                currency,
                                account_id,
                                intent_id,
                                captured_cents,
                                currency,
                            ),
                        )
                        created_ledger_rows += 2
                    elif mode == 2:
                        conn.execute(
                            """
                            INSERT OR IGNORE INTO ledger_entries
                                (account_id, intent_id, entry_type, amount_cents, currency)
                            VALUES (?, ?, 'authorize', ?, ?),
                                   (?, ?, 'capture', ?, ?),
                                   (?, ?, 'refund', ?, ?)
                            """,
                            (
                                account_id,
                                intent_id,
                                auth_cents,
                                currency,
                                account_id,
                                intent_id,
                                auth_cents,
                                currency,
                                account_id,
                                intent_id,
                                refund_cents,
                                currency,
                            ),
                        )
                        created_ledger_rows += 3
                    else:
                        conn.execute(
                            """
                            INSERT OR IGNORE INTO ledger_entries
                                (account_id, intent_id, entry_type, amount_cents, currency)
                            VALUES (?, ?, 'authorize', ?, ?),
                                   (?, ?, 'capture', ?, ?),
                                   (?, ?, 'settle', ?, ?)
                            """,
                            (
                                account_id,
                                intent_id,
                                auth_cents,
                                currency,
                                account_id,
                                intent_id,
                                auth_cents,
                                currency,
                                account_id,
                                intent_id,
                                settled_cents,
                                currency,
                            ),
                        )
                        created_ledger_rows += 3

            conn.commit()

        self._record_timing("seed_synthetic_ledger", start)
        return {
            "accounts": created_accounts,
            "intents": created_intents,
            "ledger_entries": created_ledger_rows,
        }

    def reconcile_ledger(self) -> list[dict]:
        """Compute cross-table balance, intent, and entry totals per currency."""
        start = time.perf_counter()
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    a.currency,
                    COUNT(DISTINCT a.account_id) AS account_count,
                    COALESCE(SUM(a.available_cents), 0) AS total_available_cents,
                    COALESCE(SUM(a.held_cents), 0) AS total_held_cents,
                    COALESCE(SUM(a.settled_cents), 0) AS total_settled_cents,
                    (
                        SELECT COUNT(*)
                        FROM payment_intents pi
                        WHERE pi.currency = a.currency
                    ) AS intent_count,
                    (
                        SELECT COALESCE(SUM(le.amount_cents), 0)
                        FROM ledger_entries le
                        WHERE le.currency = a.currency AND le.entry_type = 'authorize'
                    ) AS ledger_authorized_cents,
                    (
                        SELECT COALESCE(SUM(le.amount_cents), 0)
                        FROM ledger_entries le
                        WHERE le.currency = a.currency AND le.entry_type = 'capture'
                    ) AS ledger_captured_cents,
                    (
                        SELECT COALESCE(SUM(le.amount_cents), 0)
                        FROM ledger_entries le
                        WHERE le.currency = a.currency AND le.entry_type = 'refund'
                    ) AS ledger_refunded_cents,
                    (
                        SELECT COALESCE(SUM(le.amount_cents), 0)
                        FROM ledger_entries le
                        WHERE le.currency = a.currency AND le.entry_type = 'settle'
                    ) AS ledger_settled_cents
                FROM accounts a
                GROUP BY a.currency
                ORDER BY a.currency
                """
            ).fetchall()

            # Verify per-account intent and ledger entry consistency across all accounts
            conn.execute(
                """
                SELECT
                    a.account_id,
                    a.currency,
                    a.available_cents,
                    a.held_cents,
                    a.settled_cents,
                    COUNT(DISTINCT pi.intent_id) AS account_intent_count,
                    COUNT(le.entry_id) AS account_entry_count
                FROM accounts a
                LEFT JOIN payment_intents pi ON pi.account_id = a.account_id
                LEFT JOIN ledger_entries le ON le.account_id = a.account_id
                GROUP BY a.account_id
                ORDER BY a.account_id
                """
            ).fetchall()

        self._record_timing("reconcile_ledger", start)
        return [dict(r) for r in rows]
    