from __future__ import annotations

from decimal import Decimal
import pytest

from src.ledger import quantize_amount
from src.payments_service import PaymentError


def test_quantize_amount_rounds_half_up():
    assert quantize_amount("12.345") == Decimal("12.35")
    assert quantize_amount("12.344") == Decimal("12.34")


def test_valid_api_key_authenticates(ledger_and_service):
    ledger, _ = ledger_and_service
    valid, merchant_id = ledger.is_valid_api_key("sk_test_valid_merchant")
    assert valid is True
    assert merchant_id == "merch_001"


def test_missing_or_malformed_api_key_rejected(ledger_and_service):
    ledger, _ = ledger_and_service
    assert ledger.is_valid_api_key(None) == (False, None)
    assert ledger.is_valid_api_key("") == (False, None)
    assert ledger.is_valid_api_key("live_bad_prefix_key") == (False, None)


def test_authorize_rejects_unauthorized_key(ledger_and_service):
    _, service = ledger_and_service
    with pytest.raises(PaymentError, match="Unauthorized"):
        service.authorize("sk_test_revoked_merchant", "acct_usd_01", "25.00", "USD", "idem-auth-1")


def test_authorize_requires_non_empty_idempotency_key(ledger_and_service):
    _, service = ledger_and_service
    with pytest.raises(PaymentError, match="Idempotency key"):
        service.authorize("sk_test_valid_merchant", "acct_usd_01", "25.00", "USD", "   ")


def test_authorize_rejects_unsupported_currency(ledger_and_service):
    _, service = ledger_and_service
    with pytest.raises(PaymentError, match="Unsupported currency"):
        service.authorize("sk_test_valid_merchant", "acct_usd_01", "25.00", "JPY", "idem-curr-1")


def test_authorize_rejects_currency_mismatch_with_account(ledger_and_service):
    _, service = ledger_and_service
    with pytest.raises(PaymentError, match="Currency mismatch"):
        service.authorize("sk_test_valid_merchant", "acct_usd_01", "25.00", "EUR", "idem-mismatch-1")


def test_authorize_rejects_non_positive_amount_and_verifies_seeded_reconciliation(ledger_and_service):
    ledger, service = ledger_and_service
    with pytest.raises(PaymentError, match="positive"):
        service.authorize("sk_test_valid_merchant", "acct_usd_01", "0.00", "USD", "idem-zero-1")
    summary = ledger.reconcile_ledger()
    assert len(summary) == 4
    