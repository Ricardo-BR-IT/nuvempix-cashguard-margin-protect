import pytest
from decimal import Decimal
from unittest.mock import patch, MagicMock
from handler import (
    execute_action,
    handle_webhook,
    validate_cpf_cnpj,
    compute_pix_brcode_crc16,
    _to_decimal
)


def test_validate_pix_discount_margin_default_payload():
    """Tests the exact primary action 'validate_pix_discount_margin' with default required keys and numeric checks."""
    payload = {
        "store_id": 984321,
        "order_id": "ORD-2023-8891",
        "gross_order_amount": 450.0,
        "payment_method": "pix",
        "gateway_fee_percentage": 0.99,
        "minimum_margin_threshold": 15.0,
        "enforce_block_on_deficit": True
    }
    tenant_ctx = {"store_id": 984321}

    result = execute_action("validate_pix_discount_margin", payload, tenant_ctx)

    assert result["action"] == "validate_pix_discount_margin"
    assert result["store_id"] == 984321
    assert result["order_id"] == "ORD-2023-8891"
    assert result["gross_order_amount"] == 450.0
    assert result["pix_discount_applied_pct"] == 5.0
    assert result["effective_gross"] == 427.50
    assert isinstance(result["gateway_fee_value"], float)
    assert isinstance(result["net_liquid_margin"], float)
    assert isinstance(result["calculated_margin_percentage"], float)
    assert isinstance(result["minimum_margin_threshold"], float)
    assert isinstance(result["is_deficit"], bool)
    assert isinstance(result["order_blocked"], bool)
    assert "timestamp" in result


def test_secondary_actions_and_edge_cases():
    """Tests secondary actions 'calculate_net_payout' and 'reconcile_gateway_webhook' with realistic B2B edge-cases."""
    # Test calculate_net_payout with installments > 1 (triggers anticipation rate)
    payout_payload = {
        "store_id": 12345,
        "order_id": "ORD-INST-01",
        "gross_order_amount": 1200.0,
        "installments": 3,
        "gateway_fee_percentage": 2.5
    }
    payout_res = execute_action("calculate_net_payout", payout_payload, {})
    
    assert payout_res["action"] == "calculate_net_payout"
    assert payout_res["installments"] == 3
    assert payout_res["gross_amount"] == 1200.0
    assert payout_res["gateway_fee"] > 0.0
    assert payout_res["anticipation_fee"] > 0.0
    assert payout_res["net_payout"] < 1200.0

    # Test reconcile_gateway_webhook with chargeback (triggers auto-refund)
    reconcile_payload = {
        "store_id": 12345,
        "order_id": "ORD-CB-02",
        "gross_order_amount": 300.0,
        "transaction_id": "TX-REV-777",
        "gateway_status": "chargeback"
    }
    reconcile_res = execute_action("reconcile_gateway_webhook", reconcile_payload, {})

    assert reconcile_res["action"] == "reconcile_gateway_webhook"
    assert reconcile_res["gateway_status"] == "chargeback"
    assert reconcile_res["reconciliation_match"] is False
    assert reconcile_res["auto_refund_triggered"] is True
    assert reconcile_res["refund_details"]["status"] == "REFUND_DISPATCHED"
    assert reconcile_res["refund_details"]["amount"] == 300.0


def test_handle_webhook_integration():
    """Tests handle_webhook with a realistic nuvemshop webhook event payload, verifying handled is True."""
    event_type = "order/payment.updated"
    payload = {
        "store_id": 555444,
        "order_id": "ORD-WH-999",
        "gross_order_amount": 850.0,
        "gateway_status": "paid",
        "transaction_id": "TX-WH-123"
    }
    tenant_ctx = {"store_id": 555444, "access_token": "mock_token_abc"}

    result = handle_webhook(event_type, payload, tenant_ctx)

    assert result["handled"] is True
    assert result["event_type"] == event_type
    assert result["classified_action"] == "reconcile_gateway_webhook"
    assert result["tenant_store_id"] == 555444
    assert isinstance(result["execution_output"], dict)
    assert result["execution_output"]["action"] == "reconcile_gateway_webhook"
    assert "handled_at" in result


def test_boundary_zero_and_invalid_values():
    """Tests boundary conditions, zero/negative inputs, and invalid type exceptions resilience."""
    # Invalid payload type should raise ValueError across functions
    with pytest.raises(ValueError, match="Payload must be a dictionary"):
        execute_action("validate_pix_discount_margin", "not_a_dict", {})

    with pytest.raises(ValueError, match="Webhook payload must be a dictionary"):
        handle_webhook("order/created", [1, 2, 3], {})

    # Zero/negative gross amount and boundary margins
    zero_payload = {
        "store_id": 1,
        "order_id": "ORD-ZERO",
        "gross_order_amount": 0.0,
        "minimum_margin_threshold": 50.0
    }
    zero_res = execute_action("validate_pix_discount_margin", zero_payload, {})
    assert zero_res["gross_order_amount"] == 0.0
    assert zero_res["calculated_margin_percentage"] == 0.0
    assert zero_res["is_deficit"] is True

    # Test helper functions resilience
    assert _to_decimal("invalid_decimal") == Decimal("0.00")
    assert validate_cpf_cnpj("11111111111") is False
    assert validate_cpf_cnpj("12345678901") is False
    assert len(compute_pix_brcode_crc16("000201")) == 4


def test_api_sync_call_branch():
    """Tests code branch where tenant_ctx has access_token and order is blocked, triggering API call."""
    payload = {
        "store_id": 999,
        "order_id": "ORD-BLOCK",
        "gross_order_amount": 10.0, # Extremely low to force margin deficit
        "minimum_margin_threshold": 90.0,
        "enforce_block_on_deficit": True
    }
    tenant_ctx = {"store_id": 999, "access_token": "secret_token_xyz"}

    with patch("handler.call_nuvemshop_api") as mock_api:
        mock_api.return_value = {"synced": True, "status_code": 200, "body": {"success": True}}
        result = execute_action("validate_pix_discount_margin", payload, tenant_ctx)
        
        assert result["order_blocked"] is True
        mock_api.assert_called_once_with(
            "orders/ORD-BLOCK/cancel",
            tenant_ctx,
            {"reason": "CashGuard margin protection deficit"}
        )
        assert result["api_sync"] == {"synced": True, "status_code": 200, "body": {"success": True}}