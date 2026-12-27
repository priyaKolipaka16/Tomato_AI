import os
import time
from app.config import MAX_PROVIDER_RETRIES
from app.providers import groq, gemini
from app.providers.base import ProviderError
from app.core.circuit_breaker import BREAKERS

PROVIDERS = {"groq": groq, "gemini": gemini}


def get_provider_names():
    return ["groq", "gemini"]


def _ordered(policy, requested_model=None):
    if requested_model and requested_model.startswith("groq/"):
        return ["groq", "gemini"]
    if requested_model and requested_model.startswith("gemini/"):
        return ["gemini", "groq"]
    if policy == "quality":
        return ["gemini", "groq"]
    if policy == "fastest":
        return ["groq", "gemini"]
    return ["groq", "gemini"]


def route_chat_completion(request, policy="cheapest", chaos_header=None, preferred_provider=None):
    order = _ordered(policy, request.get("model"))
    if preferred_provider in PROVIDERS:
        order = [preferred_provider] + [name for name in order if name != preferred_provider]
    failed = None
    if chaos_header:
        prefix = "fail-provider="
        if not chaos_header.startswith(prefix):
            raise ValueError("X-Tomato-Chaos must use fail-provider=<provider>")
        failed = chaos_header[len(prefix):].strip().lower()
        if failed not in PROVIDERS:
            raise ValueError(f"Unknown provider in chaos header: {failed}")
    errors = []
    attempted = []
    for name in order:
        if name == failed:
            errors.append(f"{name}: simulated chaos failure")
            attempted.append(name)
            continue
        breaker = BREAKERS[name]
        if not breaker.allow():
            errors.append(f"{name}: circuit_open")
            continue
        for attempt in range(MAX_PROVIDER_RETRIES + 1):
            try:
                provider_started = time.perf_counter()
                result = PROVIDERS[name].chat(request)
                provider_latency_ms = (time.perf_counter() - provider_started) * 1000
                breaker.success()
                return result, name, {"policy": policy, "fallback_used": bool(attempted),
                                      "attempted": attempted + [name],
                                      "provider_latency_ms": provider_latency_ms}
            except ProviderError as exc:
                errors.append(f"{name}: {str(exc)}")
                attempted.append(name)
                breaker.failure()
                if not exc.retryable or attempt >= MAX_PROVIDER_RETRIES:
                    break
                time.sleep(min(0.15 * (2 ** attempt), 0.8))
    raise RuntimeError("All providers failed: " + "; ".join(errors))


def route_stream(request, policy="cheapest", chaos_header=None):
    order = _ordered(policy, request.get("model"))
    failed = None
    if chaos_header:
        prefix = "fail-provider="
        if not chaos_header.startswith(prefix):
            raise ValueError("X-Tomato-Chaos must use fail-provider=<provider>")
        failed = chaos_header[len(prefix):].strip().lower()
        if failed not in PROVIDERS:
            raise ValueError(f"Unknown provider in chaos header: {failed}")
    errors, attempted = [], []
    for name in order:
        if name == failed:
            attempted.append(name)
            errors.append(f"{name}: simulated chaos failure")
            continue
        breaker = BREAKERS[name]
        if not breaker.allow():
            errors.append(f"{name}: circuit_open")
            continue
        for attempt in range(MAX_PROVIDER_RETRIES + 1):
            provider_started = time.perf_counter()
            try:
                iterator = iter(PROVIDERS[name].stream(request))
                first = next(iterator, None)
                breaker.success()
                def chunks(first_chunk=first, rest=iterator):
                    if first_chunk:
                        yield first_chunk
                    yield from rest
                return chunks(), name, {"policy": policy, "fallback_used": bool(attempted),
                                        "attempted": attempted + [name],
                                        "provider_started": provider_started}
            except ProviderError as exc:
                errors.append(f"{name}: {str(exc)}")
                breaker.failure()
                if not exc.retryable or attempt >= MAX_PROVIDER_RETRIES:
                    attempted.append(name)
                    break
                time.sleep(min(0.15 * (2 ** attempt), 0.8))
            except StopIteration:
                breaker.success()
                return iter(()), name, {"policy": policy, "fallback_used": bool(attempted),
                                        "attempted": attempted + [name],
                                        "provider_started": provider_started}
    raise RuntimeError("All streaming providers failed before response: " + "; ".join(errors))
