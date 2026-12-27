import json
import os
import uuid
import httpx
from app.config import PROVIDER_TIMEOUT
from app.providers.base import ProviderError

BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"


def _to_gemini(request):
    system_parts = []
    contents = []
    for message in request["messages"]:
        role = message.get("role")
        content = message.get("content")
        if role == "system":
            if isinstance(content, str):
                system_parts.append({"text": content})
            continue
        if role == "tool":
            contents.append({"role": "user", "parts": [{"functionResponse": {
                "name": message.get("name", "tool"),
                "response": {"result": content}
            }}]})
            continue
        gem_role = "model" if role == "assistant" else "user"
        parts = []
        if isinstance(content, str) and content:
            parts.append({"text": content})
        for tool_call in message.get("tool_calls", []) or []:
            function = tool_call.get("function", {})
            try:
                args = json.loads(function.get("arguments", "{}"))
            except json.JSONDecodeError:
                args = {}
            parts.append({"functionCall": {"name": function.get("name"), "args": args}})
        if parts:
            contents.append({"role": gem_role, "parts": parts})

    body = {"contents": contents, "generationConfig": {
        "temperature": request.get("temperature", 0.2),
        "maxOutputTokens": request.get("max_tokens", 1024)
    }}
    if system_parts:
        body["systemInstruction"] = {"parts": system_parts}
    tool_defs = []
    for tool in request.get("tools") or []:
        function = tool.get("function", {})
        if function:
            tool_defs.append({"name": function.get("name"),
                              "description": function.get("description", ""),
                              "parameters": function.get("parameters", {"type": "object", "properties": {}})})
    if tool_defs:
        body["tools"] = [{"functionDeclarations": tool_defs}]
    response_format = request.get("response_format") or {}
    if response_format.get("type") in {"json_object", "json_schema"}:
        body["generationConfig"]["responseMimeType"] = "application/json"
        schema = response_format.get("json_schema", {}).get("schema")
        if schema:
            body["generationConfig"]["responseSchema"] = schema
    return body


def _convert(data, model):
    candidates = data.get("candidates") or []
    parts = (candidates[0].get("content") or {}).get("parts", []) if candidates else []
    text_parts = [part.get("text", "") for part in parts if part.get("text")]
    tool_calls = []
    for part in parts:
        call = part.get("functionCall")
        if call:
            tool_calls.append({"id": "call_" + uuid.uuid4().hex[:20], "type": "function",
                               "function": {"name": call.get("name"),
                                            "arguments": json.dumps(call.get("args") or {})}})
    usage = data.get("usageMetadata", {})
    prompt_tokens = int(usage.get("promptTokenCount", 0))
    completion_tokens = int(usage.get("candidatesTokenCount", 0))
    message = {"role": "assistant", "content": "".join(text_parts) or None}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return {"id": "chatcmpl-" + uuid.uuid4().hex,
            "object": "chat.completion", "created": 0, "model": model,
            "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls" if tool_calls else "stop"}],
            "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
                      "total_tokens": prompt_tokens + completion_tokens}}


def chat(request):
    key = os.getenv("GEMINI_API_KEY", "")
    if not key:
        raise ProviderError("gemini", "GEMINI_API_KEY is not configured", 503)
    model = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
    url = f"{BASE_URL}/{model}:generateContent"
    try:
        response = httpx.post(url, params={"key": key}, json=_to_gemini(request), timeout=PROVIDER_TIMEOUT)
        response.raise_for_status()
        return _convert(response.json(), model)
    except httpx.HTTPStatusError as exc:
        raise ProviderError("gemini", exc.response.text[:500], exc.response.status_code,
                            exc.response.status_code == 429 or exc.response.status_code >= 500) from exc
    except httpx.RequestError as exc:
        raise ProviderError("gemini", type(exc).__name__, None, True) from exc


def stream(request):
    key = os.getenv("GEMINI_API_KEY", "")
    if not key:
        raise ProviderError("gemini", "GEMINI_API_KEY is not configured", 503)
    model = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
    url = f"{BASE_URL}/{model}:streamGenerateContent"
    try:
        with httpx.stream("POST", url, params={"key": key, "alt": "sse"},
                          json=_to_gemini(request), timeout=PROVIDER_TIMEOUT) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if not line.startswith("data:"):
                    continue
                try:
                    data = json.loads(line[5:].strip())
                except json.JSONDecodeError:
                    continue
                candidates = data.get("candidates") or []
                parts = (candidates[0].get("content") or {}).get("parts", []) if candidates else []
                content = "".join(part.get("text", "") for part in parts if part.get("text"))
                function_calls = [part["functionCall"] for part in parts if part.get("functionCall")]
                delta = {}
                if content:
                    delta["content"] = content
                if function_calls:
                    delta["tool_calls"] = [
                        {"index": index, "id": "call_" + uuid.uuid4().hex[:16], "type": "function",
                         "function": {"name": call.get("name"), "arguments": json.dumps(call.get("args") or {})}}
                        for index, call in enumerate(function_calls)
                    ]
                usage = data.get("usageMetadata", {})
                usage_payload = None
                if usage:
                    prompt_tokens = int(usage.get("promptTokenCount", 0))
                    completion_tokens = int(usage.get("candidatesTokenCount", 0))
                    usage_payload = {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
                                     "total_tokens": prompt_tokens + completion_tokens}
                if delta or usage_payload:
                    chunk = {"id": "chatcmpl-stream", "object": "chat.completion.chunk",
                             "choices": ([{"index": 0, "delta": delta, "finish_reason": None}] if delta else [])}
                    if usage_payload:
                        chunk["usage"] = usage_payload
                    yield f"data: {json.dumps(chunk)}\n\n"
            yield "data: [DONE]\n\n"
    except httpx.HTTPStatusError as exc:
        raise ProviderError("gemini", exc.response.text[:500], exc.response.status_code,
                            exc.response.status_code == 429 or exc.response.status_code >= 500) from exc
    except httpx.RequestError as exc:
        raise ProviderError("gemini", type(exc).__name__, None, True) from exc
