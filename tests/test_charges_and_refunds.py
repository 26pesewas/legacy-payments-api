from decimal import Decimal
import pytest

from src.payments_service import PaymentError, PaymentService


def test_authorize_holds_funds_and_reduces_available(payment_service: PaymentService):
    intent = payment_service.authorize_payment(
        account_id="acct_gh_01",
        amount="250.00",
        currency="GHS",
        idempotency_key="idem_hold_1",
    )
    balances = payment_service.ledger.get_account_balances("acct_gh_01")
    assert intent.status == "REQUIRES_CAPTURE"
    assert balances["available"] == Decimal("49750.00")
    assert balances["held"] == Decimal("250.00")


def test_duplicate_idempotency_key_returns_existing_intent_without_double_hold(
    payment_service: PaymentService,
):
    first = payment_service.authorize_payment(
        account_id="acct_gh_01",
        amount="300.00",
        currency="GHS",
        idempotency_key="idem_dup_1",
    )
    second = payment_service.authorize_payment(
        account_id="acct_gh_01",
        amount="300.00",
        currency="GHS",
        idempotency_key="idem_dup_1",
    )
    balances = payment_service.ledger.get_account_balances("acct_gh_01")
    assert first.payment_id == second.payment_id
    assert balances["held"] == Decimal("300.00")


def test_authorize_fails_when_insufficient_available_funds(payment_service: PaymentService):
    with pytest.raises(PaymentError, match="Insufficient available funds"):
        payment_service.authorize_payment(
            account_id="acct_de_01",
            amount="999999.00",
            currency="EUR",
            idempotency_key="idem_overdraw_1",
        )


def test_full_capture_releases_held_funds(payment_service: PaymentService):
    intent = payment_service.authorize_payment(
        account_id="acct_us_01",
        amount="400.00",
        currency="USD",
        idempotency_key="idem_cap_full_1",
    )
    captured = payment_service.capture_payment(intent.payment_id)
    balances = payment_service.ledger.get_account_balances("acct_us_01")
    assert captured.status == "CAPTURED"
    assert captured.captured_amount == Decimal("400.00")
    assert balances["held"] == Decimal("0.00")


def test_partial_capture_leaves_remaining_amount_capturable(payment_service: PaymentService):
    intent = payment_service.authorize_payment(
        account_id="acct_us_01",
        amount="500.00",
        currency="USD",
        idempotency_key="idem_cap_part_1",
    )
    first_cap = payment_service.capture_payment(intent.payment_id, amount="200.00")
    assert first_cap.status == "REQUIRES_CAPTURE"
    assert first_cap.captured_amount == Decimal("200.00")

    second_cap = payment_service.capture_payment(intent.payment_id, amount="300.00")
    assert second_cap.status == "CAPTURED"
    assert second_cap.captured_amount == Decimal("500.00")


def test_capture_rejects_amount_exceeding_remaining(payment_service: PaymentService):
    intent = payment_service.authorize_payment(
        account_id="acct_us_01",
        amount="100.00",
        currency="USD",
        idempotency_key="idem_cap_excess_1",
    )
    with pytest.raises(PaymentError, match="Invalid capture amount"):
        payment_service.capture_payment(intent.payment_id, amount="150.00")


def test_refund_restores_available_balance_after_capture(payment_service: PaymentService):
    intent = payment_service.authorize_payment(
        account_id="acct_de_01",
        amount="600.00",
        currency="EUR",
        idempotency_key="idem_ref_1",
    )
    payment_service.capture_payment(intent.payment_id)
    refunded = payment_service.refund_payment(intent.payment_id, amount="250.00")
    balances = payment_service.ledger.get_account_balances("acct_de_01")
    assert refunded.refunded_amount == Decimal("250.00")
    assert balances["available"] == Decimal("24650.00")


def test_refund_rejects_amount_exceeding_captured(payment_service: PaymentService):
    intent = payment_service.authorize_payment(
        account_id="acct_de_01",
        amount="120.00",
        currency="EUR",
        idempotency_key="idem_ref_excess_1",
    )
    payment_service.capture_payment(intent.payment_id)
    with pytest.raises(PaymentError, match="Invalid refund amount"):
        payment_service.refund_payment(intent.payment_id, amount="120.01")
