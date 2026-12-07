from decimal import Decimal
import pytest

from src.ledger import quantize_amount
from src.payments_service import PaymentError, PaymentService


def test_quantize_amount_rounds_half_up():
    assert quantize_amount("10.125") == Decimal("10.13")
    assert quantize_amount("10.124") == Decimal("10.12")


def test_valid_api_key_authenticates(payment_service: PaymentService):
    assert payment_service.authenticate("sk_test_synthetic_brownfield_key") is True


def test_missing_or_malformed_api_key_rejected(payment_service: PaymentService):
    assert payment_service.authenticate(None) is False
    assert payment_service.authenticate("invalid_key_no_prefix") is False


def test_authorize_rejects_unauthorized_key(payment_service: PaymentService):
    with pytest.raises(PaymentError, match="Unauthorized"):
        payment_service.authorize_payment(
            account_id="acct_gh_01",
            amount="100.00",
            currency="GHS",
            idempotency_key="idem_auth_1",
            api_key="sk_wrong_key",
        )


def test_authorize_requires_non_empty_idempotency_key(payment_service: PaymentService):
    with pytest.raises(PaymentError, match="Idempotency key"):
        payment_service.authorize_payment(
            account_id="acct_gh_01",
            amount="50.00",
            currency="GHS",
            idempotency_key="   ",
        )


def test_authorize_rejects_unsupported_currency(payment_service: PaymentService):
    with pytest.raises(PaymentError, match="Unsupported currency"):
        payment_service.authorize_payment(
            account_id="acct_gh_01",
            amount="25.00",
            currency="JPY",
            idempotency_key="idem_curr_1",
        )


def test_authorize_rejects_currency_mismatch_with_account(payment_service: PaymentService):
    with pytest.raises(PaymentError, match="Currency mismatch"):
        payment_service.authorize_payment(
            account_id="acct_gh_01",
            amount="25.00",
            currency="USD",
            idempotency_key="idem_mismatch_1",
        )


def test_authorize_rejects_non_positive_amount(payment_service: PaymentService):
    with pytest.raises(PaymentError, match="greater than zero"):
        payment_service.authorize_payment(
            account_id="acct_de_01",
            amount="0.00",
            currency="EUR",
            idempotency_key="idem_zero_1",
        )
