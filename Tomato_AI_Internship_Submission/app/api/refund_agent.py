import json
import os
import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from app.security import get_team_context
from app.agents.tools import TOOLS, run_tool

router = APIRouter(tags=["Reference Refund Agent"])

class RefundAgentRequest(BaseModel):
    customer_message: str = Field(min_length=1, max_length=5000)
    order_id: str | None = None

SYSTEM_PROMPT = """You are the Tomato refund resolution assistant. Be empathetic and concise. Use lookup_order when an order ID is provided. Use check_refund_eligibility before describing eligibility. The tools read a mock database and do not issue money. Never say a refund is processed or approved. Explain what is verified and when human support is needed. Never request passwords, OTPs, CVVs or full card numbers."""

@router.post("/v1/agents/refund-resolution")
def refund_resolution(request: RefundAgentRequest, context=Depends(get_team_context)):
    messages = [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps({"order_id": request.order_id,
                 "customer_message": request.customer_message})}]
    body = {"model": "auto", "messages": messages, "tools": TOOLS,
            "tool_choice": "auto", "temperature": 0.1, "max_tokens": 600}
    headers = {"Authorization": f"Bearer {context['api_key']}"}
    gateway = os.getenv("TOMATO_GATEWAY_URL", "http://127.0.0.1:8000").rstrip("/")
    try:
        with httpx.Client(timeout=60) as client:
            for _ in range(5):
                response = client.post(gateway + "/v1/chat/completions", headers=headers, json=body)
                response.raise_for_status()
                result = response.json()
                message = result["choices"][0]["message"]
                calls = message.get("tool_calls") or []
                if not calls:
                    return {"agent": "Tomato Refund Resolution Agent", "team_id": context["team_id"],
                            "request_id": result.get("request_id"), "provider": result.get("provider"),
                            "response": message.get("content"), "billing": result.get("billing")}
                body["messages"].append(message)
                for call in calls:
                    function = call.get("function", {})
                    args = json.loads(function.get("arguments", "{}"))
                    tool_result = run_tool(function.get("name"), args)
                    body["messages"].append({"role": "tool", "tool_call_id": call.get("id"),
                                             "name": function.get("name"), "content": json.dumps(tool_result)})
    except httpx.HTTPStatusError as exc:
        raise HTTPException(status_code=502, detail=f"Gateway error: {exc.response.status_code}") from exc
    except (httpx.RequestError, KeyError, ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=502, detail=f"Refund agent failed: {type(exc).__name__}") from exc
    raise HTTPException(status_code=502, detail="Agent exceeded the tool-call limit")
