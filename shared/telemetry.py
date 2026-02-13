import time
from typing import Callable

from prometheus_client import Counter, Histogram

# ---- Common metrics for all services ----
REQUESTS = Counter(
    "http_requests_total",
    "Total HTTP requests",
    ["service", "method", "path", "status"],
)

LATENCY = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency (seconds)",
    ["service", "method", "path"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 3, 5, 8, 13),
)

# ---- LLM / RAG specific metrics ----
LLM_CALLS = Counter(
    "llm_calls_total",
    "Total LLM calls",
    ["service", "model", "mode"],
)

LLM_TOKENS = Counter(
    "llm_tokens_total",
    "Total token usage (estimated if exact not available)",
    ["service", "model", "direction"],  # direction: prompt|completion
)

RAG_RETRIEVALS = Counter(
    "rag_retrievals_total",
    "Total RAG retrieval operations",
    ["service", "index"],
)

RAG_CONTEXT_CHARS = Histogram(
    "rag_context_chars",
    "Size of retrieved context in characters",
    ["service", "index"],
    buckets=(0, 500, 1000, 2000, 4000, 8000, 12000, 20000),
)


def prom_middleware(service_name: str):
    """FastAPI middleware factory to record request count + latency."""

    async def middleware(request, call_next: Callable):
        path = request.url.path
        method = request.method
        start = time.perf_counter()
        status = "500"
        try:
            response = await call_next(request)
            status = str(response.status_code)
            return response
        finally:
            dur = time.perf_counter() - start
            REQUESTS.labels(service=service_name, method=method, path=path, status=status).inc()
            LATENCY.labels(service=service_name, method=method, path=path).observe(dur)

    return middleware
