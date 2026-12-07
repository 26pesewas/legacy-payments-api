from __future__ import annotations

from decimal import Decimal
import pytest

from src.payments_service import PaymentError


def test_webhook_capture_event_captures_authorized_payment(ledger_and_service):
    _, service = ledger_and_service
    intent = service.authorize("sk_test_valid_merchant", "acct_usd_01", "90.00", "USD", "idem-wh-cap")
    res = service.handle_webhook("evt_cap_001", "payment.captured", intent["intent_id"], "90.00")
    assert res["status"] == "processed"
    assert res["detail"]["status"] == "captured"


def test_duplicate_webhook_event_is_ignored_idempotently(ledger_and_service):
    _, service = ledger_and_service
    intent = service.authorize("sk_test_valid_merchant", "acct_usd_01", "45.00", "USD", "idem-wh-dup")
    service.handle_webhook("evt_dup_001", "payment.captured", intent["intent_id"], "45.00")
    dup = service.handle_webhook("evt_dup_001", "payment.captured", intent["intent_id"], "45.00")
    assert dup["status"] == "duplicate_ignored"


def test_webhook_refund_event_refunds_captured_payment(ledger_and_service):
    _, service = ledger_and_service
    intent = service.authorize("sk_test_valid_merchant", "acct_usd_01", "80.00", "USD", "idem-wh-ref")
    service.capture(intent["intent_id"], "80.00")
    res = service.handle_webhook("evt_ref_001", "payment.refunded", intent["intent_id"], "30.00")
    assert res["status"] == "processed"
    assert res["detail"]["refunded"] == Decimal("30.00")


def test_settle_batch_updates_settled_balance_for_captured_entries(ledger_and_service):
    ledger, service = ledger_and_service
    intent = service.authorize("sk_test_valid_merchant", "acct_usd_01", "110.00", "USD", "idem-settle-1")
    service.capture(intent["intent_id"], "110.00")
    settled_before = ledger.get_account("acct_usd_01")["settled"]

    batch = service.settle_batch()
    assert batch["settled_intents"] >= 1
    assert ledger.get_account("acct_usd_01")["settled"] > settled_before


def test_settle_batch_ignores_uncaptured_authorized_intents(ledger_and_service):
    ledger, service = ledger_and_service
    service.authorize("sk_test_valid_merchant", "acct_usd_01", "55.00", "USD", "idem-unset-auth")
    settled_before = ledger.get_account("acct_usd_01")["settled"]
    service.settle_batch()
    assert ledger.get_account("acct_usd_01")["settled"] == settled_before


def test_settle_batch_triggers_fault_when_env_flag_enabled(ledger_and_service, monkeypatch):
    _, service = ledger_and_service
    monkeypatch.setenv("TRIGGER_SETTLEMENT_FAULT", "1")
    with pytest.raises(PaymentError, match="TRIGGER_SETTLEMENT_FAULT=1"):
        service.settle_batch()


def test_ledger_entries_recorded_in_chronological_order(ledger_and_service):
    ledger, service = ledger_and_service
    intent = service.authorize("sk_test_valid_merchant", "acct_usd_01", "70.00", "USD", "idem-order-1")
    service.capture(intent["intent_id"], "70.00")
    service.refund(intent["intent_id"], "20.00")

    with ledger.connect() as conn:
        rows = conn.execute(
            "SELECT entry_type FROM ledger_entries WHERE intent_id = ? ORDER BY entry_id ASC",
            (intent["intent_id"],),
        ).fetchall()
    assert [r["entry_type"] for r in rows] == ["authorize", "capture", "refund"]


def test_unknown_payment_id_raises_payment_error(ledger_and_service):
    _, service = ledger_and_service
    with pytest.raises(PaymentError, match="Unknown payment intent"):
        service.capture("pi_does_not_exist")
        