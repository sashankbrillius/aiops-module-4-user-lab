import json
import logging
import os
import random
import time
from typing import Dict, Optional, Tuple

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, generate_latest

from shared.telemetry import LLM_CALLS, LLM_TOKENS, prom_middleware

logging.basicConfig(level=logging.DEBUG, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("ai-assistant")

SERVICE = "ai-assistant"

DEFAULT_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
MODE_DEFAULT = os.environ.get("ASSISTANT_MODE", "mock").lower()
RAG_SERVICE_URL = os.environ.get("RAG_SERVICE_URL", "http://rag-service:7002")
MAX_CONTEXT_CHARS = int(os.environ.get("ASSISTANT_MAX_CONTEXT_CHARS", "4000"))
RAG_TOP_K_DEFAULT = int(os.environ.get("ASSISTANT_RAG_TOP_K", "4"))
CACHE_ENABLED = os.environ.get("ASSISTANT_CACHE_ENABLED", "false").lower() == "true"
CACHE_TTL_SECONDS = int(os.environ.get("ASSISTANT_CACHE_TTL_SECONDS", "300"))

CACHE_HITS = Counter("assistant_cache_hits_total", "Cache hit count", ["service"])
CACHE_MISSES = Counter("assistant_cache_misses_total", "Cache miss count", ["service"])
CACHE_SIZE = Gauge("assistant_cache_size", "Current cache size", ["service"])
ASSISTANT_MODE_GAUGE = Gauge("assistant_mode_info", "Current assistant mode (1=mock 2=llm 3=rag)", ["service", "mode"])
MOCK_CALLS = Counter("assistant_mock_calls_total", "Total mock LLM calls", ["service", "question_type"])

app = FastAPI(title="SmartDine AI Assistant", version="1.0")
app.middleware("http")(prom_middleware(SERVICE))


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error(f"Unhandled error on {request.method} {request.url.path}: {exc}", exc_info=True)
    return JSONResponse(status_code=500, content={"error": str(exc), "type": type(exc).__name__, "path": request.url.path})


@app.exception_handler(404)
async def not_found_handler(request: Request, exc):
    return JSONResponse(status_code=404, content={"error": "not found", "path": request.url.path})


@app.exception_handler(405)
async def method_not_allowed_handler(request: Request, exc):
    return JSONResponse(status_code=405, content={"error": "method not allowed", "method": request.method, "path": request.url.path})


class AskRequest(BaseModel):
    question: str
    mode: Optional[str] = None
    top_k: Optional[int] = None


class AskResponse(BaseModel):
    mode: str
    model: str
    answer: str
    sources: Optional[list] = None
    latency_ms: float
    cache_hit: bool = False
    tokens_used: Optional[dict] = None


_CACHE: Dict[str, Tuple[float, AskResponse]] = {}


def _cache_get(key: str) -> Optional[AskResponse]:
    if not CACHE_ENABLED:
        return None
    item = _CACHE.get(key)
    if not item:
        CACHE_MISSES.labels(service=SERVICE).inc()
        return None
    ts, resp = item
    if (time.time() - ts) > CACHE_TTL_SECONDS:
        _CACHE.pop(key, None)
        CACHE_MISSES.labels(service=SERVICE).inc()
        return None
    CACHE_HITS.labels(service=SERVICE).inc()
    return resp


def _cache_set(key: str, resp: AskResponse) -> None:
    if not CACHE_ENABLED:
        return
    _CACHE[key] = (time.time(), resp)
    CACHE_SIZE.labels(service=SERVICE).set(len(_CACHE))


def estimate_tokens(text: str) -> int:
    return max(1, int(len(text) / 4))


MOCK_RESPONSES = {
    "payments": {
        "llm": (
            "Payment latency could be caused by several factors: database connection pool exhaustion, "
            "downstream payment gateway throttling, or a recent deployment with an inefficient query. "
            "I would need access to SmartDine metrics, logs, and recent change IDs to give a specific answer. "
            "Without this context, I cannot determine the actual root cause."
        ),
        "rag": (
            "Based on SmartDine incident history (INC-0142), payment latency is most commonly caused by "
            "connection pool misconfiguration after a recent change. Check the following:\n"
            "1. Confirm timeframe and affected region (east vs west)\n"
            "2. Check recent deployments via change_id — INC-0142 was triggered by PAY-77\n"
            "3. Look at p95 latency panel in Grafana for payments-api\n"
            "4. If a recent deploy correlates, reduce canary weight or rollback\n"
            "5. Enable caching for read-only lookups as a safe mitigation\n\n"
            "Source: incident-runbook-payments-latency.md, incident-history-sample.md"
        ),
    },
    "order": {
        "llm": (
            "Order failures could be caused by many things — server overload, database issues, "
            "or network problems. I would need to see the error logs and metrics to diagnose. "
            "Could you share the specific error messages and affected endpoints?"
        ),
        "rag": (
            "Based on SmartDine runbooks, order API errors are typically caused by:\n"
            "1. Replica count too low (simulated overload) — check /status endpoint\n"
            "2. Error mode enabled (simulated incident)\n\n"
            "Quick fix options:\n"
            "- Increase replicas via POST /scale?replicas=5\n"
            "- Restart with ERROR_MODE=none if error mode is active\n"
            "- Validate recovery: error rate returns to baseline, p95 stabilizes\n\n"
            "Source: incident-runbook-order-errors.md"
        ),
    },
    "cost": {
        "llm": (
            "LLM cost spikes are generally caused by increased request volume, larger prompts, "
            "or switching to a more expensive model. Without visibility into your token metrics, "
            "I can only speculate. Do you have access to token usage dashboards?"
        ),
        "rag": (
            "Based on SmartDine LLMOps guidance, cost spikes are tracked via llm_tokens_total metric. "
            "Common causes:\n"
            "1. Repeated questions without cache hits — enable ASSISTANT_CACHE_ENABLED=true\n"
            "2. Large RAG context bloating prompts — reduce ASSISTANT_MAX_CONTEXT_CHARS\n"
            "3. High request volume during incidents — implement rate limiting\n\n"
            "Check Grafana Token Burn panel and compare prompt vs completion token rates.\n\n"
            "Source: llmops-guidance.md, smartdine-ops-kb.md"
        ),
    },
    "default": {
        "llm": (
            "I'm the SmartDine Ops Assistant running in LLM-only mode. I don't have access to "
            "SmartDine-specific context (runbooks, incident history, metrics). My answer would be "
            "generic and potentially inaccurate for your specific environment. "
            "Consider switching to RAG mode for grounded, evidence-based answers."
        ),
        "rag": (
            "Based on available SmartDine context, here is what I can tell you:\n"
            "- SmartDine uses a microservices architecture with payments, ordering, and inventory\n"
            "- Runbooks exist for common incidents (payment latency, order errors)\n"
            "- The LLMOps guardrails require evidence-backed statements\n"
            "- If evidence is missing, the correct response is to request more signals "
            "(logs/metrics/traces/runbook)\n\n"
            "For a more specific answer, please include details about the incident or metric you're investigating.\n\n"
            "Source: smartdine-ops-kb.md, llmops-guardrails.md"
        ),
    },
}


def _classify_question(question: str) -> str:
    q = question.lower()
    if any(w in q for w in ["payment", "checkout", "pay", "transaction", "latency"]):
        return "payments"
    if any(w in q for w in ["order", "error", "failure", "failed", "503"]):
        return "order"
    if any(w in q for w in ["cost", "token", "spend", "budget", "expensive"]):
        return "cost"
    return "default"


def _mock_llm_call(question: str, mode: str, context: str) -> Tuple[str, int, int]:
    question_type = _classify_question(question)
    effective_mode = "rag" if (mode == "rag" or context) else "llm"
    answer = MOCK_RESPONSES.get(question_type, MOCK_RESPONSES["default"]).get(effective_mode, "")

    prompt_tokens = estimate_tokens(question + context)
    completion_tokens = estimate_tokens(answer)

    time.sleep(random.uniform(0.05, 0.3) if effective_mode == "llm" else random.uniform(0.1, 0.5))

    MOCK_CALLS.labels(service=SERVICE, question_type=question_type).inc()
    logger.info(f"Mock LLM call: type={question_type}, mode={effective_mode}, prompt_tokens={prompt_tokens}, completion_tokens={completion_tokens}")
    return answer, prompt_tokens, completion_tokens


async def call_openai(prompt: str, model: str) -> Tuple[str, int, int]:
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise HTTPException(
            status_code=500,
            detail="OPENAI_API_KEY not set. Set it in .env and restart containers, or use ASSISTANT_MODE=mock.",
        )

    import openai

    client = openai.OpenAI(api_key=api_key)
    resp = client.chat.completions.create(
        model=model,
        messages=[
            {
                "role": "system",
                "content": (
                    "You are SmartDine Ops Assistant. "
                    "When context is provided, you MUST base your answer on it. "
                    "If context is missing or insufficient, say what signal is missing (logs/metrics/traces/runbook)."
                ),
            },
            {"role": "user", "content": prompt},
        ],
        temperature=0.2,
    )

    content = resp.choices[0].message.content or ""

    usage = getattr(resp, "usage", None)
    prompt_tokens = usage.prompt_tokens if usage else estimate_tokens(prompt)
    completion_tokens = usage.completion_tokens if usage else estimate_tokens(content)

    return content, prompt_tokens, completion_tokens


async def rag_retrieve(question: str, top_k: int) -> dict:
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(f"{RAG_SERVICE_URL}/query", json={"query": question, "top_k": top_k})
        if r.status_code != 200:
            raise HTTPException(status_code=500, detail=f"RAG service error: {r.text}")
        return r.json()


@app.get("/health")
def health():
    return {
        "ok": True,
        "service": SERVICE,
        "default_mode": MODE_DEFAULT,
        "cache_enabled": CACHE_ENABLED,
        "cache_ttl_seconds": CACHE_TTL_SECONDS,
        "max_context_chars": MAX_CONTEXT_CHARS,
        "model": DEFAULT_MODEL,
        "rag_service_url": RAG_SERVICE_URL,
    }


@app.get("/config")
def config():
    return {
        "service": SERVICE,
        "mode": MODE_DEFAULT,
        "model": DEFAULT_MODEL,
        "cache_enabled": CACHE_ENABLED,
        "cache_ttl_seconds": CACHE_TTL_SECONDS,
        "max_context_chars": MAX_CONTEXT_CHARS,
        "rag_top_k": RAG_TOP_K_DEFAULT,
        "rag_service_url": RAG_SERVICE_URL,
        "cache_size": len(_CACHE),
    }


@app.post("/ask", response_model=AskResponse)
async def ask(req: AskRequest):
    mode = (req.mode or MODE_DEFAULT).lower()
    if mode == "mock":
        mode = "rag"
    model = DEFAULT_MODEL
    is_mock = (MODE_DEFAULT == "mock" and not os.environ.get("OPENAI_API_KEY"))

    cache_key = f"{mode}|{model}|{req.top_k or ''}|{MAX_CONTEXT_CHARS}|{req.question.strip()}"
    cached = _cache_get(cache_key)
    if cached:
        cached.cache_hit = True
        logger.info(f"Cache HIT for question: {req.question[:50]}...")
        return cached

    t0 = time.perf_counter()

    sources = None
    context = ""

    if mode == "rag":
        top_k = int(req.top_k or RAG_TOP_K_DEFAULT)
        try:
            data = await rag_retrieve(req.question, top_k=top_k)
            sources = data.get("docs", [])
            context = data.get("context", "")[:MAX_CONTEXT_CHARS]
        except Exception as e:
            logger.warning(f"RAG retrieval failed: {e}, falling back to LLM-only")
            if is_mock:
                context = ""
            else:
                raise

    if is_mock:
        answer, prompt_tokens, completion_tokens = _mock_llm_call(req.question, mode, context)
    else:
        if context:
            prompt = (
                "Use ONLY the CONTEXT below to answer the QUESTION. "
                "If the context doesn't contain the answer, say what signal is missing.\n\n"
                f"CONTEXT:\n{context}\n\nQUESTION:\n{req.question}"
            )
        else:
            prompt = (
                "You have no SmartDine context available. "
                "Answer with caution, and explicitly ask for the missing signals.\n\n"
                f"QUESTION:\n{req.question}"
            )
        answer, prompt_tokens, completion_tokens = await call_openai(prompt, model=model)

    LLM_CALLS.labels(service=SERVICE, model=model if not is_mock else "mock", mode=mode).inc()
    LLM_TOKENS.labels(service=SERVICE, model=model if not is_mock else "mock", direction="prompt").inc(prompt_tokens)
    LLM_TOKENS.labels(service=SERVICE, model=model if not is_mock else "mock", direction="completion").inc(completion_tokens)

    latency_ms = (time.perf_counter() - t0) * 1000.0
    resp = AskResponse(
        mode=mode,
        model=model if not is_mock else f"mock ({model})",
        answer=answer,
        sources=sources,
        latency_ms=round(latency_ms, 1),
        cache_hit=False,
        tokens_used={"prompt": prompt_tokens, "completion": completion_tokens, "total": prompt_tokens + completion_tokens},
    )
    _cache_set(cache_key, resp)
    logger.info(f"Answered ({mode}{'|mock' if is_mock else ''}): latency={latency_ms:.0f}ms tokens={prompt_tokens+completion_tokens}")
    return resp


@app.get("/cache/stats")
def cache_stats():
    now = time.time()
    active = sum(1 for ts, _ in _CACHE.values() if (now - ts) <= CACHE_TTL_SECONDS)
    return {
        "cache_enabled": CACHE_ENABLED,
        "cache_ttl_seconds": CACHE_TTL_SECONDS,
        "total_entries": len(_CACHE),
        "active_entries": active,
        "expired_entries": len(_CACHE) - active,
    }


@app.post("/cache/clear")
def cache_clear():
    count = len(_CACHE)
    _CACHE.clear()
    CACHE_SIZE.labels(service=SERVICE).set(0)
    logger.info(f"Cache cleared: {count} entries removed")
    return {"ok": True, "cleared": count}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


ASSISTANT_MODE_GAUGE.labels(service=SERVICE, mode=MODE_DEFAULT).set(1 if MODE_DEFAULT == "mock" else 2 if MODE_DEFAULT == "llm" else 3)
logger.info(
    f"AI Assistant started: mode={MODE_DEFAULT}, model={DEFAULT_MODEL}, "
    f"cache={CACHE_ENABLED}, ttl={CACHE_TTL_SECONDS}s, max_context={MAX_CONTEXT_CHARS}"
)
