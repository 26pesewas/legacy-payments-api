from __future__ import annotations

from decimal import Decimal
import pytest

from src.payments_service import PaymentError


def test_authorize_holds_funds_and_reduces_available(ledger_and_service):
    ledger, service = ledger_and_service
    before = ledger.get_account("acct_usd_01")
    intent = service.authorize("sk_test_valid_merchant", "acct_usd_01", "120.00", "USD", "idem-hold-1")
    after = ledger.get_account("acct_usd_01")

    assert intent["status"] == "authorized"
    assert after["available"] == before["available"] - Decimal("120.00")
    assert after["held"] == before["held"] + Decimal("120.00")


def test_duplicate_idempotency_key_returns_existing_intent_without_double_hold(ledger_and_service):
    ledger, service = ledger_and_service
    first = service.authorize("sk_test_valid_merchant", "acct_usd_01", "75.00", "USD", "idem-dup-1")
    held_after_first = ledger.get_account("acct_usd_01")["held"]
    second = service.authorize("sk_test_valid_merchant", "acct_usd_01", "75.00", "USD", "idem-dup-1")

    assert second["intent_id"] == first["intent_id"]
    assert ledger.get_account("acct_usd_01")["held"] == held_after_first


def test_authorize_fails_when_insufficient_available_funds(ledger_and_service):
    _, service = ledger_and_service
    with pytest.raises(PaymentError, match="Insufficient available funds"):
        service.authorize("sk_test_valid_merchant", "acct_usd_01", "9999999.00", "USD", "idem-overdraft-1")


def test_full_capture_releases_held_funds(ledger_and_service):
    ledger, service = ledger_and_service
    intent = service.authorize("sk_test_valid_merchant", "acct_usd_01", "100.00", "USD", "idem-cap-full")
    held_before_capture = ledger.get_account("acct_usd_01")["held"]

    captured = service.capture(intent["intent_id"])
    assert captured["status"] == "captured"
    assert captured["captured"] == Decimal("100.00")
    assert ledger.get_account("acct_usd_01")["held"] == held_before_capture - Decimal("100.00")


def test_partial_capture_leaves_remaining_amount_capturable(ledger_and_service):
    _, service = ledger_and_service
    intent = service.authorize("sk_test_valid_merchant", "acct_eur_01", "200.00", "EUR", "idem-cap-part")
    partial = service.capture(intent["intent_id"], "80.00")

    assert partial["status"] == "partially_captured"
    assert partial["remaining_capturable"] == Decimal("120.00")


def test_capture_rejects_amount_exceeding_remaining(ledger_and_service):
    _, service = ledger_and_service
    intent = service.authorize("sk_test_valid_merchant", "acct_usd_01", "50.00", "USD", "idem-cap-over")
    with pytest.raises(PaymentError, match="excessive capture amount"):
        service.capture(intent["intent_id"], "50.01")


def test_refund_restores_available_balance_after_capture(ledger_and_service):
    ledger, service = ledger_and_service
    intent = service.authorize("sk_test_valid_merchant", "acct_ghs_01", "400.00", "GHS", "idem-ref-ok")
    service.capture(intent["intent_id"], "400.00")
    avail_before_refund = ledger.get_account("acct_ghs_01")["available"]

    refunded = service.refund(intent["intent_id"], "150.00")
    assert refunded["status"] == "partially_refunded"
    assert ledger.get_account("acct_ghs_01")["available"] == avail_before_refund + Decimal("150.00")


def test_refund_rejects_amount_exceeding_captured(ledger_and_service):
    _, service = ledger_and_service
    intent = service.authorize("sk_test_valid_merchant", "acct_usd_01", "60.00", "USD", "idem-ref-over")
    service.capture(intent["intent_id"], "40.00")
    with pytest.raises(PaymentError, match="exceeds captured funds"):
        service.refund(intent["intent_id"], "40.01")
        