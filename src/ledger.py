"""Synthetic SQLite-backed payment ledger with timed initialization."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
import sqlite3
import time
from typing import Iterable, Optional


def quantize_amount(value: Decimal | str | int | float) -> Decimal:
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    return dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class LedgerEntry:
    entry_id: str
    account_id: str
    entry_type: str
    amount: Decimal
    currency: str
    reference_id: str
    status: str


class PaymentLedger:
    def __init__(self, db_path: str = ":memory:") -> None:
        self.db_path = db_path
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row

    def initialize_schema(self, seed_accounts: Optional[Iterable[tuple[str, str, str]]] = None) -> float:
        start = time.perf_counter()
        cur = self.conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS accounts (
                account_id TEXT PRIMARY KEY,
                currency TEXT NOT NULL,
                available_cents INTEGER NOT NULL,
                held_cents INTEGER NOT NULL,
                settled_cents INTEGER NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS ledger_entries (
                entry_id TEXT PRIMARY KEY,
                account_id TEXT NOT NULL,
                entry_type TEXT NOT NULL,
                amount_cents INTEGER NOT NULL,
                currency TEXT NOT NULL,
                reference_id TEXT NOT NULL,
                status TEXT NOT NULL,
                FOREIGN KEY (account_id) REFERENCES accounts(account_id)
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS processed_webhooks (
                event_id TEXT PRIMARY KEY,
                payment_id TEXT NOT NULL,
                event_type TEXT NOT NULL
            )
            """
        )
        default_accounts = (
            list(seed_accounts)
            if seed_accounts is not None
            else [
                ("acct_gh_01", "GHS", "50000.00"),
                ("acct_de_01", "EUR", "25000.00"),
                ("acct_us_01", "USD", "40000.00"),
            ]
        )
        for acct_id, currency, balance_str in default_accounts:
            cents = int((quantize_amount(balance_str) * 100).to_integral_value())
            cur.execute(
                """
                INSERT OR REPLACE INTO accounts
                    (account_id, currency, available_cents, held_cents, settled_cents)
                VALUES (?, ?, ?, 0, 0)
                """,
                (acct_id, currency, cents),
            )
        self.conn.commit()
        elapsed = time.perf_counter() - start
        print(f"[TIMING] db_schema_init duration_sec={elapsed:.4f} db_path={self.db_path}", flush=True)
        return elapsed

    def get_account_balances(self, account_id: str) -> dict[str, Decimal | str]:
        cur = self.conn.cursor()
        row = cur.execute(
            "SELECT * FROM accounts WHERE account_id = ?",
            (account_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"Unknown account: {account_id}")
        return {
            "account_id": row["account_id"],
            "currency": row["currency"],
            "available": quantize_amount(Decimal(row["available_cents"]) / Decimal(100)),
            "held": quantize_amount(Decimal(row["held_cents"]) / Decimal(100)),
            "settled": quantize_amount(Decimal(row["settled_cents"]) / Decimal(100)),
        }

    def record_entry(self, entry: LedgerEntry) -> None:
        cents = int((quantize_amount(entry.amount) * 100).to_integral_value())
        cur = self.conn.cursor()
        cur.execute(
            """
            INSERT INTO ledger_entries
                (entry_id, account_id, entry_type, amount_cents, currency, reference_id, status)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                entry.entry_id,
                entry.account_id,
                entry.entry_type,
                cents,
                entry.currency,
                entry.reference_id,
                entry.status,
            ),
        )
        self.conn.commit()

    def list_entries(self, account_id: Optional[str] = None) -> list[LedgerEntry]:
        cur = self.conn.cursor()
        if account_id:
            rows = cur.execute(
                "SELECT * FROM ledger_entries WHERE account_id = ? ORDER BY rowid ASC",
                (account_id,),
            ).fetchall()
        else:
            rows = cur.execute("SELECT * FROM ledger_entries ORDER BY rowid ASC").fetchall()
        return [
            LedgerEntry(
                entry_id=r["entry_id"],
                account_id=r["account_id"],
                entry_type=r["entry_type"],
                amount=quantize_amount(Decimal(r["amount_cents"]) / Decimal(100)),
                currency=r["currency"],
                reference_id=r["reference_id"],
                status=r["status"],
            )
            for r in rows
        ]

    def mark_webhook_processed(self, event_id: str, payment_id: str, event_type: str) -> bool:
        cur = self.conn.cursor()
        existing = cur.execute(
            "SELECT event_id FROM processed_webhooks WHERE event_id = ?",
            (event_id,),
        ).fetchone()
        if existing is not None:
            return False
        cur.execute(
            "INSERT INTO processed_webhooks (event_id, payment_id, event_type) VALUES (?, ?, ?)",
            (event_id, payment_id, event_type),
        )
        self.conn.commit()
        return True

    def close(self) -> None:
        self.conn.close()
