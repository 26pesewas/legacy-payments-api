from decimal import Decimal
import pytest

from src.payments_service import PaymentError, PaymentService


def test_webhook_capture_event_captures_authorized_payment(payment_service: PaymentService):
    intent = payment_service.authorize_payment(
        account_id="acct_gh_01",
        amount="180.00",
        currency="GHS",
        idempotency_key="idem_wh_cap_1",
    )
    res = payment_service.handle_webhook("evt_1001", intent.payment_id, "payment.captured")
    assert res["status"] == "processed"
    assert intent.status == "CAPTURED"


def test_duplicate_webhook_event_is_ignored_idempotently(payment_service: PaymentService):
    intent = payment_service.authorize_payment(
        account_id="acct_gh_01",
        amount="180.00",
        currency="GHS",
        idempotency_key="idem_wh_dup_1",
    )
    first = payment_service.handle_webhook("evt_1002", intent.payment_id, "payment.captured")
    second = payment_service.handle_webhook("evt_1002", intent.payment_id, "payment.captured")
    assert first["status"] == "processed"
    assert second["status"] == "duplicate_ignored"


def test_webhook_refund_event_refunds_captured_payment(payment_service: PaymentService):
    intent = payment_service.authorize_payment(
        account_id="acct_us_01",
        amount="320.00",
        currency="USD",
        idempotency_key="idem_wh_ref_1",
    )
    payment_service.capture_payment(intent.payment_id)
    res = payment_service.handle_webhook("evt_1003", intent.payment_id, "payment.refunded")
    assert res["status"] == "processed"
    assert intent.status == "REFUNDED"


def test_settle_batch_updates_settled_balance_for_captured_entries(payment_service: PaymentService):
    intent_a = payment_service.authorize_payment(
        account_id="acct_gh_01",
        amount="100.00",
        currency="GHS",
        idempotency_key="idem_settle_a",
    )
    intent_b = payment_service.authorize_payment(
        account_id="acct_gh_01",
        amount="150.00",
        currency="GHS",
        idempotency_key="idem_settle_b",
    )
    payment_service.capture_payment(intent_a.payment_id)
    payment_service.capture_payment(intent_b.payment_id)

    summary = payment_service.settle_batch("acct_gh_01", "batch_2026_12_07_01")
    balances = payment_service.ledger.get_account_balances("acct_gh_01")
    assert summary["settled_entries"] == 2
    assert summary["settled_amount"] == Decimal("250.00")
    assert balances["settled"] == Decimal("250.00")


def test_settle_batch_ignores_uncaptured_authorized_intents(payment_service: PaymentService):
    payment_service.authorize_payment(
        account_id="acct_de_01",
        amount="750.00",
        currency="EUR",
        idempotency_key="idem_settle_unheld_1",
    )
    summary = payment_service.settle_batch("acct_de_01", "batch_2026_12_07_02")
    assert summary["settled_entries"] == 0
    assert summary["settled_amount"] == Decimal("0.00")


def test_settle_batch_triggers_fault_when_env_flag_enabled(
    payment_service: PaymentService, monkeypatch
):
    monkeypatch.setenv("TRIGGER_SETTLEMENT_FAULT", "1")
    with pytest.raises(PaymentError, match="Simulated settlement rail fault"):
        payment_service.settle_batch("acct_gh_01", "batch_fault_check")


def test_ledger_entries_recorded_in_chronological_order(payment_service: PaymentService):
    intent = payment_service.authorize_payment(
        account_id="acct_us_01",
        amount="90.00",
        currency="USD",
        idempotency_key="idem_order_1",
    )
    payment_service.capture_payment(intent.payment_id)
    entries = payment_service.ledger.list_entries(account_id="acct_us_01")
    assert [e.entry_type for e in entries] == ["AUTHORIZE", "CAPTURE"]


def test_unknown_payment_id_raises_payment_error(payment_service: PaymentService):
    with pytest.raises(PaymentError, match="Unknown payment_id"):
        payment_service.capture_payment("pay_does_not_exist")
