import json
import os
import uuid
import httpx
from app.config import PROVIDER_TIMEOUT
from app.providers.base import ProviderError

BASE_URL = os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1/chat/completions")


def _payload(request):
    body = {
        "model": os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"),
        "messages": request["messages"],
        "temperature": request.get("temperature", 0.2),
    }
    if request.get("max_tokens") is not None:
        body["max_completion_tokens"] = request["max_tokens"]
    for key in ("tools", "tool_choice", "response_format", "stream"):
        if request.get(key) is not None:
            body[key] = request[key]
    if request.get("stream"):
        body["stream_options"] = {"include_usage": True}
    return body


def chat(request):
    key = os.getenv("GROQ_API_KEY", "")
    if not key:
        raise ProviderError("groq", "GROQ_API_KEY is not configured", 503)
    try:
        response = httpx.post(BASE_URL, headers={"Authorization": f"Bearer {key}"},
                              json=_payload(request), timeout=PROVIDER_TIMEOUT)
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as exc:
        raise ProviderError("groq", exc.response.text[:500], exc.response.status_code,
                            exc.response.status_code == 429 or exc.response.status_code >= 500) from exc
    except httpx.RequestError as exc:
        raise ProviderError("groq", type(exc).__name__, None, True) from exc


def stream(request):
    key = os.getenv("GROQ_API_KEY", "")
    if not key:
        raise ProviderError("groq", "GROQ_API_KEY is not configured", 503)
    body = _payload({**request, "stream": True})
    try:
        with httpx.stream("POST", BASE_URL, headers={"Authorization": f"Bearer {key}"},
                          json=body, timeout=PROVIDER_TIMEOUT) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if not line or not line.startswith("data:"):
                    continue
                raw = line[5:].strip()
                if raw == "[DONE]":
                    yield "data: [DONE]\n\n"
                    return
                try:
                    chunk = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                yield f"data: {json.dumps(chunk)}\n\n"
    except httpx.HTTPStatusError as exc:
        raise ProviderError("groq", exc.response.text[:500], exc.response.status_code,
                            exc.response.status_code == 429 or exc.response.status_code >= 500) from exc
    except httpx.RequestError as exc:
        raise ProviderError("groq", type(exc).__name__, None, True) from exc
