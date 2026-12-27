# Architecture and Walkthrough Notes

## Request hot path

1. FastAPI receives an OpenAI-style request and extracts the Bearer key.
2. The key hash resolves to a team. The gateway applies that key's RPM window.
3. Team blocked-topic rules run before provider selection. PII is redacted in message text and tool arguments.
4. An active prompt version is rendered with its declared variables when `prompt_name` is supplied.
5. Non-streaming, low-temperature, tool-free requests can use the team-isolated semantic cache. The cache additionally matches model, route policy, prompt version, temperature, token limit, tools and response format metadata.
6. The gateway reserves the estimated INR spend and token allowance atomically in SQLite.
7. The router orders providers by team policy, honours the chaos header, retries transient failures with bounded exponential backoff, and checks the provider circuit breaker.
8. The response is validated against JSON Schema when requested. One repair call is made if the first output is invalid.
9. Actual provider token counts are used when returned; streaming providers that omit them use a documented approximate count. The reservation is settled against actual usage.
10. A trace is put into a bounded queue with `put_nowait`. The trace worker writes it to SQLite independently of the request handler.

## Circuit breaker

Each provider has a process-local breaker. It starts closed. Consecutive provider failures increment a counter. At the configured threshold it opens and the router skips that provider for the reset interval. After the interval, one request is allowed through in half-open state. A successful request closes and resets it; another failure opens it again. Transient failures also receive bounded retries before the next provider is tried.

## Chaos hook

`X-Tomato-Chaos: fail-provider=groq` simulates a Groq failure for only that request. It is deliberately handled by the router before a network call, so the normal fallback path can be tested deterministically. The hook is request-scoped and does not poison the circuit-breaker state.

## Cache correctness boundaries

Cache entries are isolated by team. A high cosine-similarity threshold is used, and metadata must match the routing policy, model selector, prompt version, output format, temperature, token limit and tool configuration. Requests with tools or streaming enabled are not cached. For stronger semantic matching, run a real sentence embedding backend (`sentence-transformers` or Gemini embeddings); the no-dependency local fallback is deterministic lexical vectorization and should not be represented as a trained semantic model.

## Where the hot path ends

The gateway hot path ends when it has obtained the provider response, validated any requested output schema, settled usage, and returned the OpenAI-compatible response (or finished the SSE stream). Trace persistence is not part of the hot path; only a non-blocking queue insertion is performed.

## What changes at 10x traffic

The first limits are the SQLite write lock, the in-process RPM windows, the in-process circuit-breaker state, and the bounded in-process trace queue. The next deployment step is Postgres for team/control-plane records, Redis for shared limits and cache, Redis Streams/Kafka/SQS for durable trace events, and ClickHouse/OpenSearch for trace analytics. Run multiple stateless gateway instances behind a load balancer after moving shared state out of process memory.

## Walkthrough answers

**How do you know the cache will not return another team's answer?** The team ID is a required query predicate on every cache lookup. The metadata key also includes the active prompt version and request-generation settings. Tool and streaming requests bypass cache.

**What happens when a provider returns 429 or 5xx?** The provider adapter raises a typed error. The router retries it with short exponential backoff. It records failures in that provider's circuit breaker and proceeds to the next provider according to the team policy.

**What does the chaos header do?** It excludes the named provider only for that request and then uses the same fallback route as a real transient error.

**Why is tracing asynchronous?** The gateway inserts a trace into a bounded in-memory queue without waiting for SQLite. A background worker persists it. If the queue is full, the trace is dropped and a counter increases rather than blocking user traffic.

**How are prompts promoted?** Prompt versions are immutable rows. Promotion updates the active-version flag in SQLite; no gateway deployment is necessary.

**What does evaluation accuracy mean here?** It is expected-keyword coverage, a transparent baseline metric. A reviewed rubric or judge-model evaluation is required for production quality scoring.
