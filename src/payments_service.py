"""Synthetic payment authorization, capture, refund, webhook, and settlement logic."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import os
from typing import Optional
import uuid

from .ledger import LedgerEntry, PaymentLedger, quantize_amount


class PaymentError(Exception):
    """Domain error raised for invalid payment operations."""


@dataclass
class PaymentIntent:
    payment_id: str
    account_id: str
    amount: Decimal
    currency: str
    status: str
    idempotency_key: str
    captured_amount: Decimal = Decimal("0.00")
    refunded_amount: Decimal = Decimal("0.00")


class PaymentService:
    SUPPORTED_CURRENCIES = {"GHS", "EUR", "USD"}

    def __init__(self, ledger: PaymentLedger, api_key: Optional[str] = None) -> None:
        self.ledger = ledger
        self.api_key = api_key or "sk_test_synthetic_brownfield_key"
        self._intents_by_key: dict[str, PaymentIntent] = {}
        self._intents_by_id: dict[str, PaymentIntent] = {}

    def authenticate(self, provided_key: Optional[str]) -> bool:
        if not provided_key or not provided_key.startswith("sk_"):
            return False
        return provided_key == self.api_key

    def authorize_payment(
        self,
        account_id: str,
        amount: Decimal | str | int,
        currency: str,
        idempotency_key: str,
        api_key: Optional[str] = None,
    ) -> PaymentIntent:
        if api_key is not None and not self.authenticate(api_key):
            raise PaymentError("Unauthorized API key")
        if not idempotency_key or not idempotency_key.strip():
            raise PaymentError("Idempotency key is required")
        if idempotency_key in self._intents_by_key:
            return self._intents_by_key[idempotency_key]

        curr = currency.upper().strip()
        if curr not in self.SUPPORTED_CURRENCIES:
            raise PaymentError(f"Unsupported currency: {currency}")

        amt = quantize_amount(amount)
        if amt <= Decimal("0.00"):
            raise PaymentError("Amount must be greater than zero")

        acct = self.ledger.get_account_balances(account_id)
        if acct["currency"] != curr:
            raise PaymentError(f"Currency mismatch for {account_id}: expected {acct['currency']}, got {curr}")

        avail = Decimal(str(acct["available"]))
        held = Decimal(str(acct["held"]))
        settled = Decimal(str(acct["settled"]))
        if avail < amt:
            raise PaymentError("Insufficient available funds")

        cents_delta = int((amt * 100).to_integral_value())
        new_avail_cents = int((avail * 100).to_integral_value()) - cents_delta
        new_held_cents = int((held * 100).to_integral_value()) + cents_delta
        settled_cents = int((settled * 100).to_integral_value())

        cur = self.ledger.conn.cursor()
        cur.execute(
            """
            UPDATE accounts
            SET available_cents = ?, held_cents = ?, settled_cents = ?
            WHERE account_id = ?
            """,
            (new_avail_cents, new_held_cents, settled_cents, account_id),
        )
        self.ledger.conn.commit()

        payment_id = f"pay_{uuid.uuid4().hex[:12]}"
        intent = PaymentIntent(
            payment_id=payment_id,
            account_id=account_id,
            amount=amt,
            currency=curr,
            status="REQUIRES_CAPTURE",
            idempotency_key=idempotency_key,
        )
        self.ledger.record_entry(
            LedgerEntry(
                entry_id=f"le_{uuid.uuid4().hex[:12]}",
                account_id=account_id,
                entry_type="AUTHORIZE",
                amount=amt,
                currency=curr,
                reference_id=payment_id,
                status="POSTED",
            )
        )
        self._intents_by_key[idempotency_key] = intent
        self._intents_by_id[payment_id] = intent
        return intent

    def capture_payment(self, payment_id: str, amount: Optional[Decimal | str | int] = None) -> PaymentIntent:
        intent = self._get_intent(payment_id)
        if intent.status not in {"REQUIRES_CAPTURE", "CAPTURED"}:
            raise PaymentError(f"Cannot capture payment in status {intent.status}")

        remaining = quantize_amount(intent.amount - intent.captured_amount)
        cap_amt = remaining if amount is None else quantize_amount(amount)
        if cap_amt <= Decimal("0.00") or cap_amt > remaining:
            raise PaymentError("Invalid capture amount")

        acct = self.ledger.get_account_balances(intent.account_id)
        held_cents = int((Decimal(str(acct["held"])) * 100).to_integral_value())
        cap_cents = int((cap_amt * 100).to_integral_value())
        if held_cents < cap_cents:
            raise PaymentError("Insufficient held funds for capture")

        cur = self.ledger.conn.cursor()
        cur.execute(
            "UPDATE accounts SET held_cents = ? WHERE account_id = ?",
            (held_cents - cap_cents, intent.account_id),
        )
        self.ledger.conn.commit()

        intent.captured_amount = quantize_amount(intent.captured_amount + cap_amt)
        if intent.captured_amount == intent.amount:
            intent.status = "CAPTURED"

        self.ledger.record_entry(
            LedgerEntry(
                entry_id=f"le_{uuid.uuid4().hex[:12]}",
                account_id=intent.account_id,
                entry_type="CAPTURE",
                amount=cap_amt,
                currency=intent.currency,
                reference_id=intent.payment_id,
                status="POSTED",
            )
        )
        return intent

    def refund_payment(self, payment_id: str, amount: Optional[Decimal | str | int] = None) -> PaymentIntent:
        intent = self._get_intent(payment_id)
        if intent.status not in {"CAPTURED", "SETTLED", "REFUNDED"}:
            raise PaymentError(f"Cannot refund payment in status {intent.status}")

        refundable = quantize_amount(intent.captured_amount - intent.refunded_amount)
        ref_amt = refundable if amount is None else quantize_amount(amount)
        if ref_amt <= Decimal("0.00") or ref_amt > refundable:
            raise PaymentError("Invalid refund amount")

        acct = self.ledger.get_account_balances(intent.account_id)
        avail_cents = int((Decimal(str(acct["available"])) * 100).to_integral_value())
        ref_cents = int((ref_amt * 100).to_integral_value())

        cur = self.ledger.conn.cursor()
        cur.execute(
            "UPDATE accounts SET available_cents = ? WHERE account_id = ?",
            (avail_cents + ref_cents, intent.account_id),
        )
        self.ledger.conn.commit()

        intent.refunded_amount = quantize_amount(intent.refunded_amount + ref_amt)
        intent.status = "REFUNDED"

        self.ledger.record_entry(
            LedgerEntry(
                entry_id=f"le_{uuid.uuid4().hex[:12]}",
                account_id=intent.account_id,
                entry_type="REFUND",
                amount=ref_amt,
                currency=intent.currency,
                reference_id=intent.payment_id,
                status="POSTED",
            )
        )
        return intent

    def handle_webhook(self, event_id: str, payment_id: str, event_type: str) -> dict[str, str]:
        is_new = self.ledger.mark_webhook_processed(event_id, payment_id, event_type)
        if not is_new:
            return {"status": "duplicate_ignored", "event_id": event_id}

        intent = self._get_intent(payment_id)
        if event_type == "payment.captured" and intent.status == "REQUIRES_CAPTURE":
            self.capture_payment(payment_id)
        elif event_type == "payment.refunded":
            self.refund_payment(payment_id)
        return {"status": "processed", "event_id": event_id}

    def settle_batch(self, account_id: str, batch_id: str) -> dict[str, object]:
        if os.environ.get("TRIGGER_SETTLEMENT_FAULT", "").strip() == "1":
            raise PaymentError(f"Simulated settlement rail fault for batch={batch_id} account={account_id}")

        intent_entries = [
            e
            for e in self.ledger.list_entries(account_id=account_id)
            if e.entry_type == "CAPTURE" and e.status == "POSTED"
        ]
        settled_total = quantize_amount(sum((e.amount for e in intent_entries), Decimal("0.00")))
        settled_cents = int((settled_total * 100).to_integral_value())

        cur = self.ledger.conn.cursor()
        cur.execute(
            "UPDATE accounts SET settled_cents = ? WHERE account_id = ?",
            (settled_cents, account_id),
        )
        self.ledger.conn.commit()

        self.ledger.record_entry(
            LedgerEntry(
                entry_id=f"le_{uuid.uuid4().hex[:12]}",
                account_id=account_id,
                entry_type="SETTLE",
                amount=settled_total,
                currency=str(self.ledger.get_account_balances(account_id)["currency"]),
                reference_id=batch_id,
                status="SETTLED",
            )
        )
        return {
            "batch_id": batch_id,
            "account_id": account_id,
            "settled_entries": len(intent_entries),
            "settled_amount": settled_total,
        }

    def _get_intent(self, payment_id: str) -> PaymentIntent:
        if payment_id not in self._intents_by_id:
            raise PaymentError(f"Unknown payment_id: {payment_id}")
        return self._intents_by_id[payment_id]
