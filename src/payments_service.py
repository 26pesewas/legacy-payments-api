from __future__ import annotations

import os
import uuid
from decimal import Decimal
from typing import Optional

from src.ledger import PaymentLedger, SUPPORTED_CURRENCIES, quantize_amount


class PaymentError(Exception):
    """Domain error for payment authorization, capture, refund, and settlement."""


class PaymentsService:
    def __init__(self, ledger: PaymentLedger) -> None:
        self.ledger = ledger

    def authorize(
        self,
        api_key: Optional[str],
        account_id: str,
        amount: Decimal | str | int | float,
        currency: str,
        idempotency_key: str,
    ) -> dict:
        valid, _ = self.ledger.is_valid_api_key(api_key)
        if not valid:
            raise PaymentError("Unauthorized API key")

        if not idempotency_key or not idempotency_key.strip():
            raise PaymentError("Idempotency key is required")

        if currency not in SUPPORTED_CURRENCIES:
            raise PaymentError(f"Unsupported currency: {currency}")

        quantized = quantize_amount(amount)
        if quantized <= Decimal("0.00"):
            raise PaymentError("Amount must be positive")

        amount_cents = int(quantized * 100)

        with self.ledger.connect() as conn:
            existing = conn.execute(
                "SELECT * FROM payment_intents WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
            if existing is not None:
                return {
                    "intent_id": existing["intent_id"],
                    "account_id": existing["account_id"],
                    "currency": existing["currency"],
                    "authorized": Decimal(existing["authorized_cents"]) / Decimal(100),
                    "captured": Decimal(existing["captured_cents"]) / Decimal(100),
                    "refunded": Decimal(existing["refunded_cents"]) / Decimal(100),
                    "status": existing["status"],
                }

            account = conn.execute(
                "SELECT * FROM accounts WHERE account_id = ?",
                (account_id,),
            ).fetchone()
            if account is None:
                raise PaymentError(f"Unknown account: {account_id}")

            if account["currency"] != currency:
                raise PaymentError(
                    f"Currency mismatch: intent currency {currency} does not match account currency {account['currency']}"
                )

            if account["available_cents"] < amount_cents:
                raise PaymentError("Insufficient available funds")

            intent_id = f"pi_{uuid.uuid4().hex[:12]}"
            conn.execute(
                """
                UPDATE accounts
                SET available_cents = available_cents - ?,
                    held_cents = held_cents + ?
                WHERE account_id = ?
                """,
                (amount_cents, amount_cents, account_id),
            )
            conn.execute(
                """
                INSERT INTO payment_intents
                    (intent_id, account_id, idempotency_key, currency, authorized_cents, status)
                VALUES (?, ?, ?, ?, ?, 'authorized')
                """,
                (intent_id, account_id, idempotency_key, currency, amount_cents),
            )
            conn.execute(
                """
                INSERT INTO ledger_entries
                    (account_id, intent_id, entry_type, amount_cents, currency)
                VALUES (?, ?, 'authorize', ?, ?)
                """,
                (account_id, intent_id, amount_cents, currency),
            )
            conn.commit()

        return {
            "intent_id": intent_id,
            "account_id": account_id,
            "currency": currency,
            "authorized": quantized,
            "captured": Decimal("0.00"),
            "refunded": Decimal("0.00"),
            "status": "authorized",
        }

    def capture(self, intent_id: str, amount: Optional[Decimal | str | int | float] = None) -> dict:
        with self.ledger.connect() as conn:
            intent = conn.execute(
                "SELECT * FROM payment_intents WHERE intent_id = ?",
                (intent_id,),
            ).fetchone()
            if intent is None:
                raise PaymentError(f"Unknown payment intent: {intent_id}")

            remaining_cents = intent["authorized_cents"] - intent["captured_cents"]
            capture_cents = (
                remaining_cents
                if amount is None
                else int(quantize_amount(amount) * 100)
            )

            if capture_cents <= 0 or capture_cents > remaining_cents:
                raise PaymentError("Invalid or excessive capture amount")

            new_captured = intent["captured_cents"] + capture_cents
            new_status = "captured" if new_captured == intent["authorized_cents"] else "partially_captured"

            conn.execute(
                """
                UPDATE accounts
                SET held_cents = held_cents - ?
                WHERE account_id = ?
                """,
                (capture_cents, intent["account_id"]),
            )
            conn.execute(
                """
                UPDATE payment_intents
                SET captured_cents = ?, status = ?
                WHERE intent_id = ?
                """,
                (new_captured, new_status, intent_id),
            )
            conn.execute(
                """
                INSERT INTO ledger_entries
                    (account_id, intent_id, entry_type, amount_cents, currency)
                VALUES (?, ?, 'capture', ?, ?)
                """,
                (intent["account_id"], intent_id, capture_cents, intent["currency"]),
            )
            conn.commit()

        return {
            "intent_id": intent_id,
            "captured": Decimal(new_captured) / Decimal(100),
            "remaining_capturable": Decimal(intent["authorized_cents"] - new_captured) / Decimal(100),
            "status": new_status,
        }

    def refund(self, intent_id: str, amount: Decimal | str | int | float) -> dict:
        refund_cents = int(quantize_amount(amount) * 100)
        if refund_cents <= 0:
            raise PaymentError("Refund amount must be positive")

        with self.ledger.connect() as conn:
            intent = conn.execute(
                "SELECT * FROM payment_intents WHERE intent_id = ?",
                (intent_id,),
            ).fetchone()
            if intent is None:
                raise PaymentError(f"Unknown payment intent: {intent_id}")

            refundable_cents = intent["captured_cents"] - intent["refunded_cents"]
            if refund_cents > refundable_cents:
                raise PaymentError("Refund amount exceeds captured funds")

            new_refunded = intent["refunded_cents"] + refund_cents
            new_status = "refunded" if new_refunded == intent["captured_cents"] else "partially_refunded"

            conn.execute(
                """
                UPDATE accounts
                SET available_cents = available_cents + ?
                WHERE account_id = ?
                """,
                (refund_cents, intent["account_id"]),
            )
            conn.execute(
                """
                UPDATE payment_intents
                SET refunded_cents = ?, status = ?
                WHERE intent_id = ?
                """,
                (new_refunded, new_status, intent_id),
            )
            conn.execute(
                """
                INSERT INTO ledger_entries
                    (account_id, intent_id, entry_type, amount_cents, currency)
                VALUES (?, ?, 'refund', ?, ?)
                """,
                (intent["account_id"], intent_id, refund_cents, intent["currency"]),
            )
            conn.commit()

        return {
            "intent_id": intent_id,
            "refunded": Decimal(new_refunded) / Decimal(100),
            "status": new_status,
        }

    def handle_webhook(self, event_id: str, event_type: str, intent_id: str, amount: Decimal | str | int | float) -> dict:
        amount_cents = int(quantize_amount(amount) * 100)
        with self.ledger.connect() as conn:
            existing = conn.execute(
                "SELECT event_id FROM webhook_events WHERE event_id = ?",
                (event_id,),
            ).fetchone()
            if existing is not None:
                return {"event_id": event_id, "status": "duplicate_ignored"}

            conn.execute(
                """
                INSERT INTO webhook_events (event_id, event_type, intent_id, amount_cents)
                VALUES (?, ?, ?, ?)
                """,
                (event_id, event_type, intent_id, amount_cents),
            )
            conn.commit()

        if event_type == "payment.captured":
            result = self.capture(intent_id, Decimal(amount_cents) / Decimal(100))
            return {"event_id": event_id, "status": "processed", "detail": result}
        if event_type == "payment.refunded":
            result = self.refund(intent_id, Decimal(amount_cents) / Decimal(100))
            return {"event_id": event_id, "status": "processed", "detail": result}

        raise PaymentError(f"Unsupported webhook event type: {event_type}")

    def settle_batch(self) -> dict:
        if os.getenv("TRIGGER_SETTLEMENT_FAULT", "0") == "1":
            raise PaymentError("Simulated settlement rail fault (TRIGGER_SETTLEMENT_FAULT=1)")

        settled_count = 0
        total_settled_cents = 0

        with self.ledger.connect() as conn:
            rows = conn.execute(
                """
                SELECT intent_id, account_id, currency, captured_cents, refunded_cents, settled_cents
                FROM payment_intents
                WHERE status IN ('captured', 'partially_refunded')
                  AND captured_cents > refunded_cents + settled_cents
                ORDER BY created_at ASC, intent_id ASC
                """
            ).fetchall()

            for row in rows:
                unsettleable_cents = row["captured_cents"] - row["refunded_cents"] - row["settled_cents"]
                if unsettleable_cents <= 0:
                    continue
                new_settled = row["settled_cents"] + unsettleable_cents
                new_status = "settled" if row["refunded_cents"] == 0 else "partially_refunded"
                conn.execute(
                    """
                    UPDATE accounts
                    SET settled_cents = settled_cents + ?
                    WHERE account_id = ?
                    """,
                    (unsettleable_cents, row["account_id"]),
                )
                conn.execute(
                    """
                    UPDATE payment_intents
                    SET settled_cents = ?, status = ?
                    WHERE intent_id = ?
                    """,
                    (new_settled, new_status, row["intent_id"]),
                )
                conn.execute(
                    """
                    INSERT INTO ledger_entries
                        (account_id, intent_id, entry_type, amount_cents, currency)
                    VALUES (?, ?, 'settle', ?, ?)
                    """,
                    (row["account_id"], row["intent_id"], unsettleable_cents, row["currency"]),
                )
                settled_count += 1
                total_settled_cents += unsettleable_cents

            conn.commit()

        return {
            "settled_intents": settled_count,
            "total_settled": Decimal(total_settled_cents) / Decimal(100),
        }
PaymentService = PaymentsService