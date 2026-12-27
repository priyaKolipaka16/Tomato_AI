from app.database import connect
from datetime import date


def lookup_order(order_id: str):
    db = connect()
    try:
        row = db.execute("SELECT order_id, customer_id, status, amount_inr, delivered_at, return_window_days, item_name FROM orders WHERE order_id = ?",
                         (order_id,)).fetchone()
        return dict(row) if row else {"found": False, "order_id": order_id}
    finally:
        db.close()


def check_refund_eligibility(order_id: str):
    order = lookup_order(order_id)
    if not order.get("order_id"):
        return {"eligible": False, "reason": "Order was not found in the mock orders database."}
    if order["status"].lower() not in {"delivered", "returned"}:
        return {"eligible": False, "reason": "Order is not in a delivered state."}
    if not order.get("delivered_at"):
        return {"eligible": False, "reason": "Delivery date is unavailable."}
    delivered = date.fromisoformat(order["delivered_at"])
    age_days = (date.today() - delivered).days
    if age_days > int(order["return_window_days"]):
        return {"eligible": False, "reason": "The mock return window has expired.",
                "order_id": order_id, "age_days": age_days}
    return {"eligible": True, "reason": "The order is within the mock return window and can be reviewed by support.",
            "order_id": order_id, "amount_inr": order["amount_inr"], "age_days": age_days}


TOOLS = [
    {"type": "function", "function": {
        "name": "lookup_order", "description": "Look up an order in the mock orders database.",
        "parameters": {"type": "object", "properties": {"order_id": {"type": "string"}},
                       "required": ["order_id"], "additionalProperties": False}}},
    {"type": "function", "function": {
        "name": "check_refund_eligibility", "description": "Check whether an order can be reviewed for a refund.",
        "parameters": {"type": "object", "properties": {"order_id": {"type": "string"}},
                       "required": ["order_id"], "additionalProperties": False}}},
]


def run_tool(name, arguments):
    if name == "lookup_order":
        return lookup_order(**arguments)
    if name == "check_refund_eligibility":
        return check_refund_eligibility(**arguments)
    raise ValueError("Tool is not permitted")
