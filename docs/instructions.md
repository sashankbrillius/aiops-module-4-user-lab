# Module 4: LLMOps for SmartDine — Mega-Lab

**Duration:** 30-45 minutes
**Mode:** Mock (no API keys or GPUs needed)
**Topics Covered:** Grounding, RAG, Caching, Cost Control, Observability

---

## Scenario: SmartDine's AI Incident Assistant Goes to Production

SmartDine deployed an AI-powered operations assistant to help on-call engineers during incidents. Within the first week, three problems surfaced:

1. **Hallucinated root cause during P1** — The assistant told the on-call engineer that "the Redis cluster is down" during a payments outage. SmartDine doesn't use Redis. The engineer wasted 25 minutes investigating a non-existent service before finding the real cause (database connection pool exhaustion from change PAY-77).

2. **$4,200 token bill in one weekend** — During a traffic spike, the assistant was called 800+ times with similar questions. Every call made a fresh LLM request with the full context window. No caching, no deduplication.

3. **Silent model degradation** — The assistant's response quality dropped after a prompt change, but nobody noticed for 3 days because there were no latency, token, or accuracy metrics being tracked.

Your job: Transform this ungrounded, expensive, unobservable assistant into a production-ready LLMOps system — grounded with RAG, optimized with caching, cost-controlled, and fully observable.

---

## Getting Started

### 1 — Start the Lab

```bash
cd module-4-llmops-smartdine-lab
docker compose up -d --build
```

Wait about 30 seconds for all containers to start, then verify:

```bash
docker compose ps
```

You should see five containers running:

| Container | Port | Status |
|-----------|------|--------|
| ai-assistant | 7001 | Up |
| rag-service | 7002 | Up |
| smartdine-api | 5101 | Up |
| prometheus | 9090 | Up |
| grafana | 3000 | Up |

### 2 — Health Checks

```bash
curl -s http://localhost:7001/health | python3 -m json.tool
```

**Expected output:**
```json
{
    "ok": true,
    "service": "ai-assistant",
    "default_mode": "mock",
    "cache_enabled": true,
    "cache_ttl_seconds": 300,
    "max_context_chars": 4000,
    "model": "gpt-4o-mini",
    "rag_service_url": "http://rag-service:7002"
}
```

```bash
curl -s http://localhost:7002/health | python3 -m json.tool
```

**Expected output:**
```json
{
    "ok": true,
    "service": "rag-service",
    "index": "smartdine_kb",
    "mode": "mock",
    "docs_ingested": 0,
    "embed_model": "keyword-based (mock)"
}
```

```bash
curl -s http://localhost:5101/health | python3 -m json.tool
```

**Expected output:**
```json
{
    "status": "ok",
    "service": "smartdine-api",
    "version": "v1.0",
    "change_id": "BASELINE",
    "replicas": 3,
    "error_rate": 0.02
}
```

### 3 — Open Grafana

Open http://localhost:3000 in your browser (login: **admin / admin**, skip password change).

Find the dashboard called **Module 4 — SmartDine LLMOps Dashboard**. It has 16 panels covering request rates, latency, LLM calls, token usage, cache performance, RAG retrieval, SmartDine orders, and error rates. Most panels will show "No data" until you start generating traffic — that's expected.

---

## Part 1 — Prove LLM-Only is Dangerous (10 min)

**Goal:** Show that an LLM without grounding produces hallucinated, unactionable answers during incidents.

### Why This Matters

SmartDine's P1 incident response was derailed because the assistant confidently stated a root cause it invented. In production operations, a wrong answer is worse than no answer — it sends engineers down the wrong path and increases MTTR.

### 1.1 — Ask the Assistant in LLM Mode

```bash
curl -s -X POST http://localhost:7001/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "Why are SmartDine payments slow right now? Give the most likely root cause and next step.", "mode": "llm"}' \
  | python3 -m json.tool
```

**Expected output (key fields):**
```json
{
    "mode": "llm",
    "model": "mock (gpt-4o-mini)",
    "answer": "Payment latency could be caused by several factors: database connection pool exhaustion, downstream payment gateway throttling, or a recent deployment with an inefficient query. I would need access to SmartDine metrics, logs, and recent change IDs to give a specific answer. Without this context, I cannot determine the actual root cause.",
    "sources": null,
    "cache_hit": false,
    "tokens_used": {
        "prompt": ...,
        "completion": ...,
        "total": ...
    }
}
```

**What to observe:**
- `"sources": null` — The answer has no evidence backing it
- The answer is generic — it lists possible causes but cannot identify the actual one
- No SmartDine-specific data (no incident IDs, no runbook references, no change IDs)
- In a real incident, this answer wastes time because it doesn't narrow down the problem

### 1.2 — Ask About Order Failures (LLM Mode)

```bash
curl -s -X POST http://localhost:7001/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "We are seeing order failures on the SmartDine API. What is happening?", "mode": "llm"}' \
  | python3 -m json.tool
```

**What to observe:**
- Again, `"sources": null`
- The answer asks *you* for information instead of checking SmartDine's own runbooks
- An on-call engineer under pressure gets no actionable guidance

### 1.3 — Check the Metrics Impact

```bash
curl -s http://localhost:7001/metrics | grep llm_calls_total
```

**Expected output:**
```
llm_calls_total{mode="llm",model="mock",service="ai-assistant"} 2.0
```

You've made 2 LLM calls and gotten zero grounded answers. Every call costs tokens, and none of them helped.

**Conclusion:** LLM-only mode is dangerous for operations because it hallucinates confidently, has no evidence trail, and still burns tokens.

---

## Part 2 — Ground the Assistant with RAG (12 min)

**Goal:** Connect the assistant to SmartDine's knowledge base so answers are evidence-based.

### Why This Matters

RAG (Retrieval-Augmented Generation) solves the hallucination problem by fetching relevant documents before the LLM generates an answer. Instead of guessing, the assistant cites runbooks, incident history, and operational knowledge. This is the difference between "payment latency could be caused by many things" and "based on INC-0142, payment latency is most commonly caused by connection pool misconfiguration after change PAY-77."

### 2.1 — Ingest the Knowledge Base

The RAG service has SmartDine's operational knowledge (runbooks, incident history, ops guidance). First, ingest it:

```bash
curl -s -X POST http://localhost:7002/ingest | python3 -m json.tool
```

**Expected output:**
```json
{
    "ok": true,
    "added": 7,
    "index": "smartdine_kb",
    "mode": "mock"
}
```

This loaded 7 knowledge chunks from SmartDine's runbooks and incident history into the retrieval index.

### 2.2 — Test Retrieval Directly

Before using RAG through the assistant, verify retrieval works on its own:

```bash
curl -s -X POST http://localhost:7002/query \
  -H "Content-Type: application/json" \
  -d '{"query": "Why are SmartDine payments slow?", "top_k": 4}' \
  | python3 -m json.tool
```

**Expected output (key fields):**
```json
{
    "index": "smartdine_kb",
    "top_k": 4,
    "context": "[source=incident-runbook-payments-latency.md]\n# SmartDine Runbook: Payments Latency Spike...",
    "docs": [
        {
            "id": "mock__incident-runbook-payments-latency.md__0",
            "source": "incident-runbook-payments-latency.md",
            "text": "# SmartDine Runbook: Payments Latency Spike...",
            "distance": ...
        },
        ...
    ],
    "mode": "mock"
}
```

**What to observe:**
- The `context` field contains actual SmartDine runbook content
- `docs` lists the sources with relevance scores (lower distance = more relevant)
- The retrieval found the payments latency runbook — exactly what the on-call engineer needs

### 2.3 — Ask the Same Question in RAG Mode

Now ask the same payments question, but in RAG mode:

```bash
curl -s -X POST http://localhost:7001/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "Why are SmartDine payments slow right now? Give the most likely root cause and next step.", "mode": "rag"}' \
  | python3 -m json.tool
```

**Expected output (key fields):**
```json
{
    "mode": "rag",
    "model": "mock (gpt-4o-mini)",
    "answer": "Based on SmartDine incident history (INC-0142), payment latency is most commonly caused by connection pool misconfiguration after a recent change. Check the following:\n1. Confirm timeframe and affected region (east vs west)\n2. Check recent deployments via change_id — INC-0142 was triggered by PAY-77\n3. Look at p95 latency panel in Grafana for payments-api\n4. If a recent deploy correlates, reduce canary weight or rollback\n5. Enable caching for read-only lookups as a safe mitigation\n\nSource: incident-runbook-payments-latency.md, incident-history-sample.md",
    "sources": [
        {
            "id": "mock__incident-runbook-payments-latency.md__0",
            "source": "incident-runbook-payments-latency.md",
            ...
        },
        ...
    ],
    "cache_hit": false,
    "tokens_used": { "prompt": ..., "completion": ..., "total": ... }
}
```

**What to observe — compare RAG vs LLM:**

| Dimension | LLM-Only (Part 1) | RAG (Part 2) |
|-----------|-------------------|--------------|
| Sources | `null` | Runbooks + incident history |
| Root cause | Generic guesses | INC-0142, change PAY-77 |
| Next steps | "I would need access to..." | Specific 5-step checklist |
| Actionable? | No | Yes |

### 2.4 — Ask About Order Failures (RAG Mode)

```bash
curl -s -X POST http://localhost:7001/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "We are seeing order failures on the SmartDine API. What is happening?", "mode": "rag"}' \
  | python3 -m json.tool
```

**What to observe:**
- The answer now references SmartDine's order error runbook
- Specific fix options: increase replicas, check error mode, validate recovery
- Sources are cited

**Conclusion:** RAG transforms the assistant from a generic guesser into an evidence-based advisor that cites SmartDine's own operational knowledge.

---

## Part 3 — Optimize Response Speed with Caching (10 min)

**Goal:** Reduce incident-time latency by caching repeated questions.

### Why This Matters

During SmartDine's weekend traffic spike, the same question ("why are payments slow?") was asked 800+ times. Each call went to the LLM with full context — taking 2-5 seconds and burning tokens. With caching, the second (and third, and fourth...) identical question returns instantly from cache.

### 3.1 — Check Current Cache Configuration

```bash
curl -s http://localhost:7001/config | python3 -m json.tool
```

**Expected output:**
```json
{
    "service": "ai-assistant",
    "mode": "mock",
    "model": "gpt-4o-mini",
    "cache_enabled": true,
    "cache_ttl_seconds": 300,
    "max_context_chars": 4000,
    "rag_top_k": 4,
    "cache_size": ...
}
```

Cache is already enabled with a 300-second (5-minute) TTL.

### 3.2 — Generate Traffic and Observe Cache Behavior

First, clear the cache to start fresh:

```bash
curl -s -X POST http://localhost:7001/cache/clear | python3 -m json.tool
```

Now send the same question 5 times:

```bash
for i in {1..5}; do
  echo "--- Request $i ---"
  curl -s -X POST http://localhost:7001/ask \
    -H "Content-Type: application/json" \
    -d '{"question": "What should I check first for payments latency?", "mode": "rag"}' \
    | python3 -c "import sys,json; d=json.load(sys.stdin); print(f'  cache_hit={d[\"cache_hit\"]}  latency={d[\"latency_ms\"]}ms  tokens={d[\"tokens_used\"]}')"
done
```

**Expected output:**
```
--- Request 1 ---
  cache_hit=False  latency=~200ms  tokens={'prompt': ..., 'completion': ..., 'total': ...}
--- Request 2 ---
  cache_hit=True  latency=~1ms  tokens={'prompt': ..., 'completion': ..., 'total': ...}
--- Request 3 ---
  cache_hit=True  latency=~1ms  tokens={'prompt': ..., 'completion': ..., 'total': ...}
--- Request 4 ---
  cache_hit=True  latency=~1ms  tokens={'prompt': ..., 'completion': ..., 'total': ...}
--- Request 5 ---
  cache_hit=True  latency=~1ms  tokens={'prompt': ..., 'completion': ..., 'total': ...}
```

**What to observe:**
- Request 1: `cache_hit=False` — Full RAG retrieval + LLM call (~200ms)
- Requests 2-5: `cache_hit=True` — Instant response (~1ms), no new tokens burned
- In the real $4,200 weekend, this would have saved ~$3,800 (800 calls, only ~50 unique questions)

### 3.3 — Check Cache Stats

```bash
curl -s http://localhost:7001/cache/stats | python3 -m json.tool
```

**Expected output:**
```json
{
    "cache_enabled": true,
    "cache_ttl_seconds": 300,
    "total_entries": ...,
    "active_entries": ...,
    "expired_entries": 0
}
```

### 3.4 — Verify Cache Metrics in Prometheus

```bash
curl -s http://localhost:7001/metrics | grep assistant_cache
```

**Expected output:**
```
assistant_cache_hits_total{service="ai-assistant"} 4.0
assistant_cache_misses_total{service="ai-assistant"} 1.0
assistant_cache_size{service="ai-assistant"} 1.0
```

4 hits, 1 miss — exactly what we expect for 5 identical questions.

### 3.5 — Manual Edit: Reduce Cache TTL

Now let's make a real code change. During incidents, stale cached answers are dangerous — you want fresh data. Reduce the cache TTL from 300 seconds to 60 seconds.

**File:** `services/ai-assistant/src/main.py`
**Line:** 27

**Before:**
```python
CACHE_TTL_SECONDS = int(os.environ.get("ASSISTANT_CACHE_TTL_SECONDS", "300"))
```

**After:**
```python
CACHE_TTL_SECONDS = int(os.environ.get("ASSISTANT_CACHE_TTL_SECONDS", "60"))
```

Rebuild and restart the assistant:

```bash
docker compose up -d --no-deps --build ai-assistant
```

Verify the change took effect:

```bash
curl -s http://localhost:7001/config | python3 -m json.tool
```

You should see `"cache_ttl_seconds": 60`.

**Why 60 instead of 300?** During an active incident, conditions change fast. A 5-minute cache means an engineer could get a stale answer that no longer reflects reality. 60 seconds balances speed (cached) with freshness (revalidated every minute).

**Conclusion:** Caching eliminates redundant LLM calls during incidents. Shorter TTL ensures answers stay fresh when conditions are changing.

---

## Part 4 — Control Token Spend (10 min)

**Goal:** Reduce LLM costs by limiting context size without losing answer quality.

### Why This Matters

SmartDine's $4,200 weekend bill wasn't just about volume — it was about context bloat. Every RAG query stuffed 4,000+ characters of context into the prompt. Most of that context was redundant or low-relevance. Reducing context size means fewer prompt tokens per call, which directly reduces cost.

### 4.1 — Check Current Token Usage

```bash
curl -s http://localhost:7001/metrics | grep llm_tokens_total
```

**Expected output:**
```
llm_tokens_total{direction="completion",model="mock",service="ai-assistant"} ...
llm_tokens_total{direction="prompt",model="mock",service="ai-assistant"} ...
```

Note the current token counts. Prompt tokens are almost always larger than completion tokens because the context is included in the prompt.

### 4.2 — Observe Current Context Size

Generate a RAG query and look at the token breakdown:

```bash
curl -s -X POST http://localhost:7001/cache/clear | python3 -m json.tool
curl -s -X POST http://localhost:7001/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "Why did cost spike today?", "mode": "rag"}' \
  | python3 -m json.tool
```

Note the `tokens_used.prompt` value. With `max_context_chars=4000`, the prompt can be quite large.

### 4.3 — Manual Edit: Reduce Max Context Size

Cut the context window from 4000 to 2000 characters. This forces the assistant to work with only the most relevant content.

**File:** `.env`
**Line:** 11

**Before:**
```
ASSISTANT_MAX_CONTEXT_CHARS=4000
```

**After:**
```
ASSISTANT_MAX_CONTEXT_CHARS=2000
```

Rebuild and restart:

```bash
docker compose up -d --no-deps --build ai-assistant
```

### 4.4 — Verify Context Reduction

```bash
curl -s http://localhost:7001/config | python3 -m json.tool
```

Confirm `"max_context_chars": 2000`.

Now ask the same question and compare:

```bash
curl -s -X POST http://localhost:7001/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "Why did cost spike today?", "mode": "rag"}' \
  | python3 -m json.tool
```

**What to observe:**
- `tokens_used.prompt` is now lower than before
- The answer is still grounded (sources present) — the most relevant context is preserved
- This would reduce SmartDine's token bill by roughly 40-50% while maintaining answer quality

### 4.5 — Check Token Metrics After the Change

```bash
curl -s http://localhost:7001/metrics | grep llm_tokens_total
```

Compare the prompt token count to what you saw in step 4.1. The rate of token accumulation should be lower.

**Conclusion:** Controlling context size is the most direct lever for LLM cost control. Smaller context = fewer prompt tokens = lower cost, as long as the relevant information is preserved.

---

## Part 5 — LLMOps Observability (10 min)

**Goal:** Build confidence that you can detect problems (latency spikes, token waste, RAG failures) before users notice.

### Why This Matters

SmartDine's model quality degraded for 3 days without anyone noticing because there were no dashboards, no alerts, and no metrics. In LLMOps, observability isn't optional — it's the only way to know if your AI system is healthy.

### 5.1 — Verify Prometheus Targets

Open http://localhost:9090/targets in your browser.

You should see three targets, all with state **UP**:
- `ai-assistant:7001`
- `rag-service:7002`
- `smartdine-api:5101`

### 5.2 — Generate a Traffic Burst

To populate the Grafana dashboard, generate a burst of mixed traffic:

```bash
echo "=== Generating traffic burst ==="
for i in {1..15}; do
  curl -s -X POST http://localhost:7001/ask \
    -H "Content-Type: application/json" \
    -d '{"question": "What should I check first for payments latency?", "mode": "rag"}' > /dev/null
done
for i in {1..10}; do
  curl -s "http://localhost:5101/order?region=west&item=burger" > /dev/null
done
for i in {1..5}; do
  curl -s "http://localhost:5101/order?region=east&item=sushi&promo=HAPPYHOUR" > /dev/null
done
for i in {1..5}; do
  curl -s -X POST http://localhost:7001/ask \
    -H "Content-Type: application/json" \
    -d '{"question": "Why did token cost spike?", "mode": "rag"}' > /dev/null
done
echo "=== Traffic burst complete ==="
```

### 5.3 — Explore the 16-Panel Dashboard

Open Grafana (http://localhost:3000) and navigate to the **Module 4 — SmartDine LLMOps Dashboard**.

Walk through each row of panels:

**Row 1 — Traffic & Latency:**
| Panel | What It Shows | What to Look For |
|-------|--------------|-----------------|
| Request Rate (all services) | Requests/sec for each service | Traffic spike from your burst |
| AI Assistant Latency (p50/p95) | Response time percentiles | p95 should be < 1s in mock mode |
| LLM Calls/sec by Mode | Calls broken down by mode | Most calls should be "rag (mock)" |

**Row 2 — Tokens & Caching:**
| Panel | What It Shows | What to Look For |
|-------|--------------|-----------------|
| Token Burn (Cost Proxy) | Prompt vs completion tokens (1h) | Prompt tokens >> completion tokens |
| Cache Hit/Miss Rate | Cache effectiveness | Green (hits) should dominate after repeated questions |
| RAG Retrieval Rate | How often RAG is queried | Should match your RAG-mode traffic |

**Row 3 — RAG & SmartDine:**
| Panel | What It Shows | What to Look For |
|-------|--------------|-----------------|
| RAG Context Size (chars) | How much context is retrieved | Should reflect your max_context_chars setting |
| SmartDine Order Latency | Order API response times | Varies by replica count and promo code |
| SmartDine Order Success/Failure | Order outcomes | Small failure rate (2% baseline + promo penalty) |

**Row 4 — Stats & Errors:**
| Panel | What It Shows | What to Look For |
|-------|--------------|-----------------|
| Total Tokens Used | Cumulative token count | Growing with each request |
| Total LLM Calls | Cumulative call count | Should match your /ask calls |
| Cache Entries | Active cache entries | Shows current cache utilization |
| SmartDine Replicas | Current replica count | Default: 3 |

**Row 5 — Operational Health:**
| Panel | What It Shows | What to Look For |
|-------|--------------|-----------------|
| Error Rate (5xx %) | Server error percentage | Should be near 0% for assistant |
| Token Burn Rate (per minute) | Real-time cost velocity | Shows how fast you're spending |
| RAG Index Health | Docs indexed + freshness | Should show 7 docs, recent ingest |

### 5.4 — Simulate Unhealthy Behavior

To demonstrate why observability matters, temporarily create a problem:

Scale SmartDine to 1 replica (simulating overload):

```bash
curl -s -X POST "http://localhost:5101/scale?replicas=1" | python3 -m json.tool
```

Generate orders under load:

```bash
for i in {1..20}; do
  curl -s "http://localhost:5101/order?region=west&item=burger" > /dev/null
done
```

**What to observe in Grafana:**
- SmartDine Order Latency panel: Latency spikes dramatically (load_factor increases)
- SmartDine Replicas stat: Shows 1 instead of 3
- Error Rate may increase slightly

Now restore healthy state:

```bash
curl -s -X POST "http://localhost:5101/scale?replicas=5" | python3 -m json.tool
```

Generate more orders to see the recovery:

```bash
for i in {1..20}; do
  curl -s "http://localhost:5101/order?region=west&item=burger" > /dev/null
done
```

**What to observe:** Latency drops back to normal as replicas increase. This is the kind of pattern you'd catch immediately with dashboards, but took SmartDine 3 days to notice without them.

**Conclusion:** The 16-panel dashboard gives you real-time visibility into every dimension of the LLMOps system — traffic, latency, cost, accuracy (via RAG), and operational health.

---

## Part 6 — Final Trust Test (5 min)

**Goal:** Confirm the system is production-ready by comparing all dimensions.

### 6.1 — Side-by-Side Comparison

Run both modes back-to-back:

```bash
echo "=== LLM-ONLY MODE ==="
curl -s -X POST http://localhost:7001/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "Why are SmartDine payments slow right now? Root cause + next step.", "mode": "llm"}' \
  | python3 -m json.tool

echo ""
echo "=== RAG MODE ==="
curl -s -X POST http://localhost:7001/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "Why are SmartDine payments slow right now? Root cause + next step.", "mode": "rag"}' \
  | python3 -m json.tool
```

### 6.2 — Production Readiness Checklist

After completing this lab, verify these outcomes:

| Dimension | Before (Part 1) | After (Parts 2-5) | How to Verify |
|-----------|-----------------|-------------------|---------------|
| Grounding | Hallucinated answers, no sources | Evidence-based, cites runbooks | `sources` field in /ask response |
| Speed | Every call is a fresh LLM request | Cached responses for repeated questions | `cache_hit: true` in response |
| Cost | Unlimited context, no controls | Capped context (2000 chars), cached | `tokens_used` in response, Token Burn panel |
| Observability | No metrics, no dashboards | 16-panel Grafana, Prometheus alerts | Dashboard shows real-time data |
| Reliability | Silent failures, no error handling | Structured error responses, fallbacks | `/health` endpoints, Error Rate panel |

### 6.3 — Check Final Metrics Summary

```bash
echo "=== Token Summary ==="
curl -s http://localhost:7001/metrics | grep -E "^llm_tokens_total|^llm_calls_total|^assistant_cache"
echo ""
echo "=== RAG Summary ==="
curl -s http://localhost:7002/metrics | grep -E "^rag_retrievals_total|^rag_docs_indexed"
echo ""
echo "=== SmartDine Summary ==="
curl -s http://localhost:5101/metrics | grep -E "^smartdine_orders|^smartdine_replicas"
```

---

## Cleanup

When done, stop all containers:

```bash
docker compose down --remove-orphans
```

To also remove the RAG data volume:

```bash
docker compose down --remove-orphans -v
```

---

## Troubleshooting

### "No data" in Grafana

1. Generate traffic first (at least run the commands in Part 5.2)
2. Set the time range to **Last 15 minutes** or **Last 30 minutes**
3. Verify Prometheus targets are UP at http://localhost:9090/targets

### Container not starting

```bash
docker compose ps
docker logs ai-assistant --tail=50
docker logs rag-service --tail=50
docker logs smartdine-api --tail=50
```

Common causes:
- Port already in use: `docker compose down --remove-orphans` first
- Name conflict: `docker rm -f ai-assistant rag-service smartdine-api grafana prometheus 2>/dev/null`

### "Connection refused" on curl

The container may still be starting. Wait 10 seconds and retry.

If the container exited:
```bash
docker compose up -d --no-deps --build <service-name>
```

### Cache not working

Verify cache is enabled:
```bash
curl -s http://localhost:7001/config | python3 -m json.tool
```

If `cache_enabled` is false, check the `.env` file and restart:
```bash
docker compose up -d --no-deps --build ai-assistant
```

### RAG returns empty context

Make sure you ingested the KB first:
```bash
curl -s -X POST http://localhost:7002/ingest | python3 -m json.tool
```

### Metrics not appearing in Prometheus

Check that the service exposes a `/metrics` endpoint:
```bash
curl -s http://localhost:7001/metrics | head -5
curl -s http://localhost:7002/metrics | head -5
curl -s http://localhost:5101/metrics | head -5
```

---

## What You Built

You transformed SmartDine's AI assistant from:

- **Ungrounded** (hallucinated root causes) to **Evidence-based** (RAG with runbooks + incident history)
- **Expensive** ($4,200/weekend) to **Cost-controlled** (caching + context caps)
- **Invisible** (no metrics for 3 days) to **Observable** (16-panel dashboard, real-time alerts)
- **Fragile** (silent failures) to **Resilient** (structured errors, health checks, fallbacks)

These are the four pillars of production LLMOps: **Ground, Optimize, Observe, Harden.**
