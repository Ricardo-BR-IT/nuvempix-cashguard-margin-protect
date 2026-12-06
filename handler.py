import hmac
import hashlib
import json
import math
import re
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, Any, List, Optional
import urllib.request
import urllib.error

PRODUCT_SLUG = "nuvempix-cashguard-margin-protect"
DEFAULT_GATEWAY_FIXED = Decimal("0.00")

def _to_decimal(val: Any) -> Decimal:
    """Converts input to Decimal safely with 2 decimal places."""
    if isinstance(val, Decimal):
        return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    try:
        return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except Exception:
        return Decimal("0.00")

def validate_cpf_cnpj(doc_number: str) -> bool:
    """Validates CPF or CNPJ using Modulo-11 checksum algorithm."""
    clean = re.sub(r'\D', '', doc_number)
    if len(clean) == 11:
        if clean == clean[0] * 11 or clean in {
            "00000000000", "11111111111", "22222222222", "33333333333",
            "44444444444", "55555555555", "66666666666", "77777777777",
            "88888888888", "99999999999", "12345678909"
        }:
            return False
        for i in range(9, 11):
            s = sum(int(clean[num]) * ((i + 1) - num) for num in range(i))
            d = ((s * 10) % 11) % 10
            if d != int(clean[i]):
                return False
        return True
    elif len(clean) == 14:
        if clean == clean[0] * 14:
            return False
        weights_1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
        weights_2 = [6] + weights_1
        s1 = sum(int(clean[i]) * weights_1[i] for i in range(12))
        d1 = 11 - (s1 % 11)
        d1 = d1 if d1 < 10 else 0
        if d1 != int(clean[12]):
            return False
        s2 = sum(int(clean[i]) * weights_2[i] for i in range(13))
        d2 = 11 - (s2 % 11)
        d2 = d2 if d2 < 10 else 0
        if d2 != int(clean[13]):
            return False
        return True
    return False

def compute_pix_brcode_crc16(payload_string: str) -> str:
    """Computes CRC16-CCITT for PIX BRCode generation validation."""
    crc = 0xFFFF
    for char in (payload_string + "6304").encode('utf-8'):
        crc ^= (char << 8)
        for _ in range(8):
            if crc & 0x8000:
                crc = (crc << 1) ^ 0x1021
            else:
                crc = crc << 1
            crc &= 0xFFFF
    return f"{crc:04X}"

def call_nuvemshop_api(endpoint: str, tenant_ctx: Dict[str, Any], data: Optional[Dict] = None) -> Dict[str, Any]:
    """Performs authenticated Nuvemshop API sync if access_token is provided."""
    token = tenant_ctx.get("access_token")
    store_id = tenant_ctx.get("store_id", "unknown")
    if not token:
        return {"synced": False, "reason": "No access_token in tenant_ctx"}
    
    url = f"https://api.tiendanube.com/v1/{store_id}/{endpoint.lstrip('/')}"
    headers = {
        "Authentication": f"bearer {token}",
        "Content-Type": "application/json",
        "User-Agent": f"{PRODUCT_SLUG}/1.0.0"
    }
    try:
        req_data = json.dumps(data).encode('utf-8') if data else None
        req = urllib.request.Request(url, data=req_data, headers=headers, method="POST" if data else "GET")
        with urllib.request.urlopen(req, timeout=5) as response:
            return {"synced": True, "status_code": response.status, "body": json.loads(response.read().decode('utf-8'))}
    except Exception as e:
        return {"synced": False, "error": str(e)}

def execute_action(action: str, payload: dict, tenant_ctx: dict) -> dict:
    """Executes core business actions for NuvemPix CashGuard & Margin Protect."""
    if not isinstance(payload, dict):
        raise ValueError("Payload must be a dictionary")

    store_id = payload.get("store_id", tenant_ctx.get("store_id", 0))
    order_id = payload.get("order_id", "ORD-UNKNOWN")
    gross_amount = _to_decimal(payload.get("gross_order_amount", 0.0))
    payment_method = payload.get("payment_method", "pix").lower()
    fee_pct = _to_decimal(payload.get("gateway_fee_percentage", 0.99))
    min_margin = _to_decimal(payload.get("minimum_margin_threshold", 15.0))
    enforce_block = bool(payload.get("enforce_block_on_deficit", True))

    if action == "validate_pix_discount_margin":
        pix_discount_pct = Decimal("5.00") if payment_method == "pix" else Decimal("0.00")
        discount_value = (gross_amount * pix_discount_pct) / Decimal("100.00")
        effective_gross = gross_amount - discount_value
        
        gateway_fee_value = (effective_gross * fee_pct) / Decimal("100.00") + DEFAULT_GATEWAY_FIXED
        estimated_cogs = effective_gross * Decimal("0.50")
        logistics_reserve = Decimal("18.50")
        
        net_liquid = effective_gross - gateway_fee_value - estimated_cogs - logistics_reserve
        margin_percentage = (net_liquid / gross_amount * Decimal("100.00")) if gross_amount > 0 else Decimal("0.00")
        
        is_deficit = margin_percentage < min_margin
        order_blocked = is_deficit and enforce_block
        
        sync_result = {}
        if tenant_ctx.get("access_token") and order_blocked:
            sync_result = call_nuvemshop_api(f"orders/{order_id}/cancel", tenant_ctx, {"reason": "CashGuard margin protection deficit"})

        return {
            "action": action,
            "store_id": store_id,
            "order_id": order_id,
            "gross_order_amount": float(gross_amount),
            "pix_discount_applied_pct": float(pix_discount_pct),
            "effective_gross": float(effective_gross),
            "gateway_fee_value": float(gateway_fee_value),
            "estimated_cogs": float(estimated_cogs),
            "logistics_reserve": float(logistics_reserve),
            "net_liquid_margin": float(net_liquid),
            "calculated_margin_percentage": float(margin_percentage),
            "minimum_margin_threshold": float(min_margin),
            "is_deficit": is_deficit,
            "order_blocked": order_blocked,
            "api_sync": sync_result,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }

    elif action == "calculate_net_payout":
        installments = int(payload.get("installments", 1))
        anticipation_rate = Decimal("1.49") if installments > 1 else Decimal("0.00")
        total_anticipation_fee = (gross_amount * anticipation_rate * Decimal(str(installments))) / Decimal("100.00")
        gateway_fee = (gross_amount * fee_pct) / Decimal("100.00")
        net_payout = gross_amount - gateway_fee - total_anticipation_fee

        return {
            "action": action,
            "store_id": store_id,
            "order_id": order_id,
            "gross_amount": float(gross_amount),
            "installments": installments,
            "gateway_fee": float(gateway_fee),
            "anticipation_fee": float(total_anticipation_fee),
            "net_payout": float(net_payout),
            "timestamp": datetime.now(timezone.utc).isoformat()
        }

    elif action == "reconcile_gateway_webhook":
        transaction_id = payload.get("transaction_id", "TX-SEC-9988")
        gateway_status = payload.get("gateway_status", "paid")
        reconciliation_match = gateway_status in ["paid", "authorized", "captured"]
        
        auto_refund_triggered = False
        refund_details = {}
        if not reconciliation_match and gateway_status == "chargeback":
            auto_refund_triggered = True
            refund_details = {"status": "REFUND_DISPATCHED", "amount": float(gross_amount)}

        return {
            "action": action,
            "store_id": store_id,
            "order_id": order_id,
            "transaction_id": transaction_id,
            "gateway_status": gateway_status,
            "reconciliation_match": reconciliation_match,
            "auto_refund_triggered": auto_refund_triggered,
            "refund_details": refund_details,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }

    else:
        return {
            "action": action,
            "store_id": store_id,
            "order_id": order_id,
            "status": "processed_default",
            "payload_received": payload,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }

def handle_webhook(event_type: str, payload: dict, tenant_ctx: dict) -> dict:
    """Classifies and handles Nuvemshop webhooks, applying safety guard execution."""
    if not isinstance(payload, dict):
        raise ValueError("Webhook payload must be a dictionary")

    classified_action = "validate_pix_discount_margin"
    if "payment" in event_type.lower() or "overdue" in event_type.lower():
        classified_action = "reconcile_gateway_webhook"
    elif "payout" in event_type.lower():
        classified_action = "calculate_net_payout"

    execution_result = execute_action(classified_action, payload, tenant_ctx)

    return {
        "handled": True,
        "event_type": event_type,
        "classified_action": classified_action,
        "tenant_store_id": tenant_ctx.get("store_id"),
        "execution_output": execution_result,
        "handled_at": datetime.now(timezone.utc).isoformat()
    }