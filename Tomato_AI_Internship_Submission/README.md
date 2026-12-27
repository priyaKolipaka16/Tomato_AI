# Tomato AI Platform

An OpenAI-compatible internal LLM gateway prototype for multi-team AI products. It centralizes provider access, team-level limits, routing, fallback, prompt versioning, cache isolation, PII handling, evaluations, traces, and a reference refund agent.

## Architecture

- **Data plane:** `POST /v1/chat/completions`, OpenAI-style request/response objects, SSE streaming, and function/tool-call passthrough.
- **Routing:** team policies (`cheapest`, `fastest`, `quality`), Groq and Gemini adapters, retry/backoff, provider circuit breakers, and `X-Tomato-Chaos: fail-provider=<name>`.
- **Control plane:** team keys, RPM, token and INR budgets, routing policy, prompt versions, and promotion endpoints.
- **Cache:** team-isolated vector similarity cache with a metadata guard, similarity threshold, TTL, and hit-rate metrics. `sentence-transformers` or Gemini embeddings can be enabled; a local deterministic vectorizer is used as an offline fallback.
- **Guardrails:** request validation, blocked-topic checks, and redaction for email, Indian phone, Aadhaar-like and PAN-like patterns before provider requests. Prompts are not written to trace logs.
- **Evaluation:** datasets and background comparison runs across two providers and two or more prompt versions; reports accuracy proxy, latency and INR cost.
- **Observability:** bounded in-process queue, background SQLite writer, per-request trace, dashboard metrics, and `/admin` dashboard.
- **Reference app:** refund agent calls only the gateway and uses tools backed by a mock orders database.

## Windows setup (PowerShell)

1. Extract this ZIP into a new project folder.
2. Create your environment file:

   ```powershell
   Copy-Item .env.example .env
   ```

3. Open `.env` and add real API keys. Do not commit `.env`.
4. Create and activate a virtual environment:

   ```powershell
   py -3.13 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r requirements.txt
   ```

5. Start the gateway:

   ```powershell
   python -m uvicorn main:app --reload
   ```

6. Open `http://127.0.0.1:8000/docs`. The admin dashboard is at `http://127.0.0.1:8000/admin`.

The first launch creates `tomato.db` and seeds the configured teams from `TOMATO_TEAM_KEYS`.

## Environment variables

| Variable | Purpose |
|---|---|
| `GROQ_API_KEY` | Groq provider key |
| `GEMINI_API_KEY` | Gemini provider key |
| `GROQ_MODEL` | Groq model identifier |
| `GEMINI_MODEL` | Gemini model identifier |
| `ADMIN_API_KEY` | Admin endpoints and dashboard |
| `TOMATO_TEAM_KEYS` | `team_id:api_key,team_id:api_key` bootstrap format |
| `TOMATO_EVAL_HOOKS` | Enables the exact internship team/provider test hooks |
| `TOMATO_DB_PATH` | SQLite database path |
| `USD_INR_RATE` | Configurable conversion used for demo INR accounting |
| `TOMATO_CACHE_SIMILARITY` | Similarity cutoff, default `0.94` |
| `TOMATO_CACHE_TTL_SECONDS` | Cache lifetime |
| `TOMATO_EMBEDDING_BACKEND` | `local-hash`, `gemini`, or `sentence-transformers` |

The sample token prices in `.env.example` are illustrative configuration values, not a live price feed. Replace them with the current provider/model pricing before using spend figures for billing decisions. `USD_INR_RATE` is also a configurable demo rate.

## Required internship test hooks

Set `TOMATO_EVAL_HOOKS=true` in `.env`.

### Create a team

`POST /api/eval/team`

```json
{
  "rpm": 30,
  "budget_inr": 5000,
  "blocked_topics": ["restricted_topic"]
}
```

Response contract:

```json
{"api_key": "tomato_..."}
```

### List chaos-header provider names

`GET /api/eval/providers`

Response:

```json
{"providers": ["groq", "gemini"]}
```

### Chaos fallback test

Use a team key returned by the create-team hook and send a normal chat request with:

```http
X-Tomato-Chaos: fail-provider=groq
```

The router skips Groq for that request and attempts Gemini. The reverse works with `fail-provider=gemini`.

## Main API surface

| Method | Path | Purpose |
|---|---|---|
| POST | `/v1/chat/completions` | OpenAI-style chat, SSE streaming, tools |
| GET | `/v1/usage` | Authenticated team usage |
| GET | `/v1/traces` | Authenticated team traces |
| GET | `/v1/cache/metrics` | Cache entries and hit rate |
| POST | `/v1/prompts/` | Create a prompt version |
| GET | `/v1/prompts/{prompt_name}` | Read active prompt |
| GET | `/v1/prompts/{prompt_name}/history` | Prompt history |
| POST | `/v1/prompts/activate` | Promote a version without deployment |
| POST | `/v1/evals/datasets` | Save a team evaluation dataset |
| POST | `/v1/evals/runs` | Start a background prompt/provider comparison |
| GET | `/v1/evals/runs/{run_id}` | Read evaluation run and results |
| POST | `/v1/agents/refund-resolution` | Refund agent with mock order tools |
| GET | `/v1/admin/metrics` | p50/p95, errors, spend and circuit state |
| GET | `/admin` | Small admin dashboard |

Admin endpoints use `Authorization: Bearer <ADMIN_API_KEY>`. Team endpoints use `Authorization: Bearer <team_api_key>`.

## Semantic embeddings

For offline and fast startup, the default local vectorizer is dependency-free and deterministic; it is a lexical vector fallback, not a substitute for a trained semantic model. For actual sentence embeddings, install:

```powershell
python -m pip install -r requirements-embeddings.txt
```

Then set `TOMATO_EMBEDDING_BACKEND=sentence-transformers`. Alternatively set `TOMATO_EMBEDDING_BACKEND=gemini` to use Gemini's embedding endpoint when the key is available, with the local fallback if the embedding request fails. Cache lookup is isolated by team and additionally requires matching model, prompt version, temperature, token limit, tools and output format metadata. Tool calls and streaming requests are not cached.

## Run tests

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

## Load test

A 50-concurrent streaming smoke-test script is included as `load_test.py`. It reports end-to-end stream latency. The admin metrics endpoint also reports measured gateway overhead by subtracting provider-call duration from request latency. Run the test only after starting the server and setting `TOMATO_TEST_API_KEY` in your shell. Record your own p50/p95 and gateway-overhead measurements in this README; do not claim performance figures without running the test on the target deployment.

```powershell
$env:TOMATO_TEST_API_KEY = "your-test-team-key"
python load_test.py --concurrency 50 --requests 100
```

## Engineering notes and limitations

- SQLite and an in-process queue make this a runnable single-instance prototype. For multi-instance production, move team/control data to Postgres, cache/rate limits to Redis, queue events to Redis Streams/Kafka/SQS, and traces to ClickHouse/OpenSearch.
- The queue is bounded and uses non-blocking enqueue; if it fills, a trace is counted as dropped rather than delaying the model response.
- The provider circuit breaker is process-local. Use shared state for multi-worker deployments.
- The default local vector fallback is not a full semantic model. Configure a real embedding backend for semantic-cache evaluation.
- The eval accuracy metric is keyword coverage, a lightweight proxy. Replace it with a reviewed rubric or judge model for production quality evaluation.
- INR spend uses configurable sample price rates. Update them before claiming exact financial reconciliation.
- Refund tools read a mock orders table and do not authorize or execute refunds.
- Streaming retries/fallback are possible before the first response chunk; after bytes have been sent, a stream cannot be transparently restarted without duplicating output.
- The 50-stream load-test result and p95 gateway overhead are intentionally not prefilled. They must be measured in the deployment environment.

## GitHub safety checklist

- Keep `.env`, API keys, `tomato.db`, `.venv`, and logs out of Git.
- Commit `.env.example` only with placeholders.
- Run tests and manually verify real Groq/Gemini calls before publishing.
- The project is a prototype implementation of the brief; a successful automated evaluation and a hiring decision cannot be guaranteed by the source bundle alone.
''')

add('load_test.py', '''
import argparse
import asyncio
import json
import os
import statistics
import time
import httpx

async def one_request(client, url, headers, payload):
    started = time.perf_counter()
    first_byte = None
    chunks = 0
    try:
        async with client.stream("POST", url, headers=headers, json=payload) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if line.startswith("data:") and line.strip() != "data: [DONE]":
                    chunks += 1
                    if first_byte is None:
                        first_byte = time.perf_counter()
        return {"ok": True, "latency_ms": (time.perf_counter() - started) * 1000,
                "ttft_ms": ((first_byte - started) * 1000) if first_byte else None,
                "chunks": chunks}
    except Exception as exc:
        return {"ok": False, "latency_ms": (time.perf_counter() - started) * 1000,
                "error": type(exc).__name__}

async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--concurrency", type=int, default=50)
    parser.add_argument("--requests", type=int, default=100)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    key = os.getenv("TOMATO_TEST_API_KEY")
    if not key:
        raise SystemExit("Set TOMATO_TEST_API_KEY before running this test")
    headers = {"Authorization": f"Bearer {key}"}
    payload = {"model": "auto", "stream": True, "temperature": 0.2,
               "max_tokens": 80,
               "messages": [{"role": "user", "content": "Summarize why reliable service fallbacks matter."}]}
    limits = httpx.Limits(max_connections=args.concurrency, max_keepalive_connections=args.concurrency)
    async with httpx.AsyncClient(limits=limits, timeout=90) as client:
        semaphore = asyncio.Semaphore(args.concurrency)
        async def bounded():
            async with semaphore:
                return await one_request(client, args.base_url.rstrip("/") + "/v1/chat/completions", headers, payload)
        results = await asyncio.gather(*(bounded() for _ in range(args.requests)))
    ok = [r for r in results if r["ok"]]
    latencies = sorted(r["latency_ms"] for r in ok)
    def pct(values, p):
        if not values:
            return None
        return round(values[min(len(values)-1, int((len(values)-1)*p))], 2)
    print(json.dumps({"requests": args.requests, "concurrency": args.concurrency,
        "successes": len(ok), "failures": len(results)-len(ok),
        "latency_p50_ms": pct(latencies, .50), "latency_p95_ms": pct(latencies, .95),
        "mean_latency_ms": round(statistics.mean(latencies), 2) if latencies else None}, indent=2))

if __name__ == "__main__":
    asyncio.run(main())
''')

add('setup.ps1', '''
$ErrorActionPreference = "Stop"
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env. Add your real API keys before starting the server."
}
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Write-Host "Setup finished. Start with: python -m uvicorn main:app --reload"
''')

# Write latest FILES to disk
for rel, content in FILES.items():
    path = OUT / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding='utf-8')

print('Wrote API layer and docs')
PY
python /mnt/data/build_internship_project.py
