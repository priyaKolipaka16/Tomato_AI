import json
import time
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import StreamingResponse
from jsonschema import validate as validate_json_schema, ValidationError as JSONSchemaError

from app.schemas import ChatRequest
from app.security import get_team_context
from app.database import connect
from app.core.rate_limit import enforce_rpm
from app.core.guardrails import validate_messages, redact_messages, enforce_blocked_topics
from app.core.costing import estimate_cost_inr, calculate_cost_inr
from app.core.billing import reserve_check, record_usage, release_reservation
from app.core.semantic_cache import lookup as cache_lookup, store as cache_store
from app.core.tracing import enqueue_trace
from app.routing.router import route_chat_completion, route_stream

router = APIRouter(tags=["Gateway"])


def _team(team_id):
    db = connect()
    try:
        row = db.execute("SELECT * FROM teams WHERE team_id = ?", (team_id,)).fetchone()
        return dict(row) if row else None
    finally:
        db.close()


def _prompt(team_id, name, variables):
    db = connect()
    try:
        row = db.execute("""SELECT version, template, variables FROM prompts
            WHERE team_id = ? AND prompt_name = ? AND is_active = 1
            ORDER BY version DESC LIMIT 1""", (team_id, name)).fetchone()
    finally:
        db.close()
    if not row:
        raise HTTPException(status_code=404, detail=f"Active prompt '{name}' was not found")
    required = json.loads(row["variables"])
    missing = [item for item in required if item not in variables]
    if missing:
        raise HTTPException(status_code=400, detail={"error": "missing_prompt_variables", "variables": missing})
    try:
        rendered = row["template"].format_map(variables)
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"Prompt rendering failed: {exc}") from exc
    return rendered, row["version"]


def _tokens(text):
    return max(1, (len(text) + 3) // 4)


def _completion_content(result):
    choices = result.get("choices") or []
    if not choices:
        return None
    return (choices[0].get("message") or {}).get("content")


def _json_schema_from_format(response_format):
    if not response_format or response_format.get("type") != "json_schema":
        return None
    return response_format.get("json_schema", {}).get("schema")


def _validate_json_response(result, schema):
    if not schema:
        return
    content = _completion_content(result)
    if not isinstance(content, str):
        raise JSONSchemaError("The model did not return JSON text")
    parsed = json.loads(content)
    validate_json_schema(instance=parsed, schema=schema)


def _trace(request_id, team_id, route, provider, status, cache_hit,
           usage, spend, latency, error=None):
    enqueue_trace({
        "request_id": request_id,
        "team_id": team_id,
        "route_policy": route.get("policy") if route else None,
        "provider": provider,
        "status": status,
        "cache_hit": cache_hit,
        "fallback_used": route.get("fallback_used", False) if route else False,
        "prompt_tokens": usage.get("prompt_tokens", 0),
        "completion_tokens": usage.get("completion_tokens", 0),
        "total_tokens": usage.get("total_tokens", 0),
        "spend_inr": spend,
        "latency_ms": latency,
        "gateway_overhead_ms": max(0.0, latency - (route.get("provider_latency_ms", 0.0) if route else 0.0)),
        "error_type": error,
    })


def _prepare(request, team_id, team):
    messages = [dict(message) for message in request.messages]
    issue = validate_messages(messages)
    if issue:
        raise HTTPException(status_code=400, detail={"error": "invalid_request", "message": issue})
    blocked = json.loads(team["blocked_topics"] or "[]")
    enforce_blocked_topics(messages, blocked)
    prompt_version = None
    if request.prompt_name:
        rendered, prompt_version = _prompt(team_id, request.prompt_name, request.prompt_variables)
        messages.insert(0, {"role": "system", "content": rendered})
    safe_messages = redact_messages(messages)
    return safe_messages, prompt_version


@router.post("/v1/chat/completions")
def chat_completions(
    request: ChatRequest,
    context=Depends(get_team_context),
    chaos: str | None = Header(default=None, alias="X-Tomato-Chaos"),
):
    start = time.perf_counter()
    request_id = "req_" + uuid.uuid4().hex
    team_id = context["team_id"]
    team = _team(team_id)
    if not team:
        raise HTTPException(status_code=403, detail="Team is not configured")
    enforce_rpm(context["key_hash"], int(team["rpm"]))
    messages, prompt_version = _prepare(request, team_id, team)

    if request.stream:
        estimated_prompt = _tokens(json.dumps(messages, ensure_ascii=False))
        reserved_cost = estimate_cost_inr(estimated_prompt, request.max_tokens)
        reserved_tokens = estimated_prompt + request.max_tokens
        reserve_check(team_id, reserved_cost, reserved_tokens)
        reservation_settled = False
        payload = {"model": request.model, "messages": messages, "temperature": request.temperature,
                   "max_tokens": request.max_tokens, "tools": request.tools,
                   "tool_choice": request.tool_choice, "stream": True}
        try:
            chunks, provider, route = route_stream(payload, team["routing_policy"], chaos)
        except ValueError as exc:
            release_reservation(team_id, reserved_cost, reserved_tokens)
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            release_reservation(team_id, reserved_cost, reserved_tokens)
            _trace(request_id, team_id, None, None, "error", False, {}, 0,
                   (time.perf_counter() - start) * 1000, type(exc).__name__)
            raise HTTPException(status_code=502, detail="All streaming providers failed") from exc

        def stream_body():
            nonlocal reservation_settled
            content_text = []
            provider_usage = None
            done_sent = False
            try:
                for chunk in chunks:
                    if chunk.strip() == "data: [DONE]":
                        done_sent = True
                    if chunk.startswith("data:") and chunk.strip() != "data: [DONE]":
                        try:
                            item = json.loads(chunk.split("data:", 1)[1].strip())
                            choices = item.get("choices") or []
                            delta = choices[0].get("delta", {}) if choices else {}
                            if delta.get("content"):
                                content_text.append(delta["content"])
                            if item.get("usage"):
                                provider_usage = item["usage"]
                        except Exception:
                            pass
                    yield chunk
                usage = provider_usage or {"prompt_tokens": _tokens(json.dumps(messages)),
                                           "completion_tokens": _tokens("".join(content_text))}
                usage["total_tokens"] = int(usage.get("total_tokens") or
                                             usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0))
                spend = calculate_cost_inr(provider, usage["prompt_tokens"], usage["completion_tokens"])
                record_usage(request_id, team_id, provider, request.model,
                             usage["prompt_tokens"], usage["completion_tokens"], spend,
                             reserved_cost, reserved_tokens)
                reservation_settled = True
                stream_elapsed = (time.perf_counter() - route.get("provider_started", start)) * 1000
                route["provider_latency_ms"] = stream_elapsed
                _trace(request_id, team_id, route, provider, "success", False, usage, spend,
                       (time.perf_counter() - start) * 1000)
                if not done_sent:
                    yield "data: [DONE]\n\n"
            except Exception as exc:
                _trace(request_id, team_id, route, provider, "error", False, {}, 0,
                       (time.perf_counter() - start) * 1000, type(exc).__name__)
                raise
            finally:
                if not reservation_settled:
                    release_reservation(team_id, reserved_cost, reserved_tokens)

        return StreamingResponse(stream_body(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no",
                                          "X-Request-ID": request_id})

    if request.tools:
        cache_allowed = False
    else:
        cache_allowed = request.temperature <= 0.3

    if cache_allowed:
        cached, similarity = cache_lookup(
            team_id, request.model, messages, request.temperature,
            request.max_tokens, request.tools, request.response_format, prompt_version,
            routing_policy=team["routing_policy"])
        if cached is not None:
            cached["request_id"] = request_id
            cached["cache"] = {"hit": True, "similarity": round(similarity, 4)}
            cached["billing"] = {"spend_inr": 0, "prompt_tokens": 0,
                                 "completion_tokens": 0, "total_tokens": 0}
            _trace(request_id, team_id, {"policy": team["routing_policy"]},
                   cached.get("provider"), "success", True, {}, 0,
                   (time.perf_counter() - start) * 1000)
            return cached

    estimated_prompt = _tokens(json.dumps(messages, ensure_ascii=False))
    reserved_cost = estimate_cost_inr(estimated_prompt, request.max_tokens)
    if request.response_format and request.response_format.get("type") == "json_schema":
        reserved_cost *= 2
        reserved_tokens = 2 * (estimated_prompt + request.max_tokens)
    else:
        reserved_tokens = estimated_prompt + request.max_tokens
    reserve_check(team_id, reserved_cost, reserved_tokens)

    payload = {"model": request.model, "messages": messages,
               "temperature": request.temperature, "max_tokens": request.max_tokens,
               "tools": request.tools, "tool_choice": request.tool_choice,
               "response_format": request.response_format, "stream": False}
    try:
        result, provider, route = route_chat_completion(payload, team["routing_policy"], chaos)
        usage_parts = [(provider, result.get("usage") or {})]
        schema = _json_schema_from_format(request.response_format)
        if schema:
            try:
                _validate_json_response(result, schema)
            except (JSONSchemaError, json.JSONDecodeError, TypeError) as first_error:
                repair_messages = messages + [
                    {"role": "assistant", "content": str(_completion_content(result) or "")},
                    {"role": "user", "content": "Repair your previous output. Return only valid JSON matching this schema. Validation error: " + str(first_error) + " Schema: " + json.dumps(schema)}
                ]
                repaired, repair_provider, repair_route = route_chat_completion(
                    {**payload, "messages": repair_messages}, team["routing_policy"],
                    chaos, preferred_provider=provider)
                _validate_json_response(repaired, schema)
                usage_parts.append((repair_provider, repaired.get("usage") or {}))
                result, provider = repaired, repair_provider
                route["repair_attempted"] = True
                route["fallback_used"] = route.get("fallback_used", False) or repair_route.get("fallback_used", False)

        prompt_tokens = 0
        completion_tokens = 0
        spend = 0.0
        for used_provider, part in usage_parts:
            part_prompt = int(part.get("prompt_tokens") or estimated_prompt)
            part_completion = int(part.get("completion_tokens") or _tokens(str(_completion_content(result) or "")))
            prompt_tokens += part_prompt
            completion_tokens += part_completion
            spend += calculate_cost_inr(used_provider, part_prompt, part_completion)
        total_tokens = prompt_tokens + completion_tokens
        spend = round(spend, 8)
        result["usage"] = {"prompt_tokens": prompt_tokens,
                           "completion_tokens": completion_tokens,
                           "total_tokens": total_tokens}
        record_usage(request_id, team_id, provider, request.model,
                     prompt_tokens, completion_tokens, spend,
                     reserved_cost, reserved_tokens)
        result.update({
            "request_id": request_id,
            "provider": provider,
            "route": route,
            "cache": {"hit": False},
            "billing": {"spend_inr": spend, "prompt_tokens": prompt_tokens,
                        "completion_tokens": completion_tokens, "total_tokens": total_tokens}
        })
        if cache_allowed and result.get("choices"):
            cache_store(team_id, request.model, messages, request.temperature,
                        request.max_tokens, result, request.tools,
                        request.response_format, prompt_version,
                        routing_policy=team["routing_policy"])
        _trace(request_id, team_id, route, provider, "success", False,
               {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
                "total_tokens": total_tokens}, spend,
               (time.perf_counter() - start) * 1000)
        return result
    except HTTPException:
        release_reservation(team_id, reserved_cost, reserved_tokens)
        raise
    except Exception as exc:
        release_reservation(team_id, reserved_cost, reserved_tokens)
        _trace(request_id, team_id, None, None, "error", False, {}, 0,
               (time.perf_counter() - start) * 1000, type(exc).__name__)
        raise HTTPException(status_code=502, detail="All configured providers failed") from exc
