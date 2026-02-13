import hashlib
import logging
import os
import pathlib
import random
import time
from typing import List, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, generate_latest
from starlette.responses import Response

from shared.telemetry import RAG_CONTEXT_CHARS, RAG_RETRIEVALS, prom_middleware

logging.basicConfig(level=logging.DEBUG, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("rag-service")

RAG_LAST_INGEST_TS = Gauge("rag_index_last_ingest_timestamp", "Unix timestamp of last KB ingest", ["service"])
RAG_INGEST_COUNT = Counter("rag_ingest_total", "Total KB ingest operations", ["service"])
RAG_DOCS_INDEXED = Gauge("rag_docs_indexed_total", "Total docs in index", ["service", "index"])
RAG_QUERY_LATENCY = Gauge("rag_query_latency_ms", "Last query latency in ms", ["service"])

SERVICE = "rag-service"
INDEX_NAME = os.environ.get("RAG_INDEX", "smartdine_kb")
PERSIST_DIR = os.environ.get("RAG_PERSIST_DIR", "/data/chroma")
DOCS_DIR = os.environ.get("RAG_DOCS_DIR", "/app/kb")

OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY")
EMBED_MODEL = os.environ.get("OPENAI_EMBED_MODEL", "text-embedding-3-small")

MOCK_MODE = not bool(OPENAI_API_KEY)

app = FastAPI(title="SmartDine RAG Service")
RAG_LAST_INGEST_TS.labels(service=SERVICE).set(time.time())
app.middleware("http")(prom_middleware(SERVICE))


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error(f"Unhandled error on {request.method} {request.url.path}: {exc}", exc_info=True)
    return JSONResponse(status_code=500, content={"error": str(exc), "type": type(exc).__name__})


@app.exception_handler(404)
async def not_found_handler(request: Request, exc):
    return JSONResponse(status_code=404, content={"error": "not found", "path": request.url.path})


@app.exception_handler(405)
async def method_not_allowed_handler(request: Request, exc):
    return JSONResponse(status_code=405, content={"error": "method not allowed", "method": request.method, "path": request.url.path})


MOCK_KB = {
    "incident-runbook-payments-latency.md": (
        "# SmartDine Runbook: Payments Latency Spike\n\n"
        "## Symptoms\n"
        "- Checkout requests succeed but take longer than normal\n"
        "- p95 latency increases > 2s for payments-api\n"
        "- Users report 'Payment taking too long' during peak hours\n\n"
        "## Likely Causes\n"
        "- Database connection pool exhausted\n"
        "- Downstream dependency throttling\n"
        "- Recent change rolled out with inefficient query\n\n"
        "## First Checks\n"
        "1. Confirm timeframe and region\n"
        "2. Check if a deploy happened recently (change_id)\n"
        "3. Look for error spikes vs pure latency\n\n"
        "## Safe Mitigations\n"
        "- Reduce canary weight / rollback last change\n"
        "- Enable caching for read-only lookups\n"
        "- Scale up replicas cautiously"
    ),
    "incident-runbook-order-errors.md": (
        "# SmartDine Runbook: Order API Error Spike\n\n"
        "## Symptoms\n"
        "- Error rate increases for /order endpoint\n"
        "- Customer complaints about failed orders\n\n"
        "## Quick Checks\n"
        "1. Confirm SmartDine API health: /health\n"
        "2. Check current simulation status: /status\n"
        "3. Look at request error rate in Prometheus/Grafana\n\n"
        "## Fix Options\n"
        "- Increase replicas via /scale\n"
        "- Disable error mode by restarting with ERROR_MODE=none"
    ),
    "incident-history-sample.md": (
        "# SmartDine Incident History\n\n"
        "## INC-0142 (P1) - Payments latency during lunch peak\n"
        "- Date: 2026-01-08\n"
        "- Trigger: payments-api p95 latency > 2.5s for 12 minutes\n"
        "- Root Cause: Connection pool misconfigured after change_id=PAY-77\n"
        "- Fix: Rolled back PAY-77, set safe pool defaults\n\n"
        "## INC-0146 (P2) - Elevated order failures (west)\n"
        "- Date: 2026-01-14\n"
        "- Root Cause: West region inventory dependency timeouts\n"
        "- Fix: Increased timeout + added circuit breaker"
    ),
    "smartdine-ops-kb.md": (
        "# SmartDine Ops Knowledge Base\n\n"
        "## What is 'grounded' answering?\n"
        "A grounded answer must cite SmartDine evidence:\n"
        "- Recent logs, metrics, traces, or incident notes\n"
        "- A runbook step or known pattern\n\n"
        "## Common Incident Q&A\n"
        "### Q: Payments are slow. What should I check first?\n"
        "A: Start with p95 latency for payments-api, then DB connection pool metrics, "
        "then recent deploy/change_id markers.\n\n"
        "### Q: Why did cost spike today?\n"
        "A: Check llm_tokens_total and request volume. Look for repeated questions and missing cache hits."
    ),
    "llmops-guidance.md": (
        "# SmartDine LLMOps Guidance\n\n"
        "## When to use LLM-only vs RAG\n"
        "- LLM-only: generic templates (incident summary format, escalation message)\n"
        "- RAG: anything that must reflect SmartDine reality (runbooks, incident history)\n\n"
        "## Cost Controls\n"
        "- Use a cheaper model for triage\n"
        "- Cap max context size (ASSISTANT_MAX_CONTEXT_CHARS)\n"
        "- Cache repeated questions during incidents\n\n"
        "## Latency Controls\n"
        "- Reduce retrieved context (top_k)\n"
        "- Avoid huge prompt history\n"
        "- Cache retrieval results"
    ),
    "llmops-guardrails.md": (
        "# LLMOps Guardrails\n\n"
        "## Allowed Actions\n"
        "- Summarize incidents\n"
        "- Recommend checks and safe next steps\n"
        "- Reference runbooks\n\n"
        "## Not Allowed\n"
        "- Executing production changes automatically\n"
        "- Suggesting destructive actions without human approval\n\n"
        "## Quality Rules\n"
        "- Prefer evidence-backed statements\n"
        "- If evidence is missing, say 'I don't have enough SmartDine context'"
    ),
    "llmops-safety-guardrails.md": (
        "# SmartDine LLMOps Safety Guardrails\n\n"
        "LLMs are powerful, but in operations they must be bounded and explainable.\n\n"
        "## Rules\n"
        "- The assistant must cite evidence when available\n"
        "- If confidence is low, ask for more signals rather than guess\n"
        "- Never suggest destructive actions without a rollback plan\n"
        "- PII must not be printed or stored\n\n"
        "## Human-in-the-loop\n"
        "For actions like rollback, scaling, or config edits:\n"
        "- Assistant can recommend\n"
        "- Human must execute"
    ),
}

_mock_ingested = False
_mock_chunks: List[dict] = []

if not MOCK_MODE:
    try:
        import chromadb
        from chromadb.utils import embedding_functions

        chroma_client = chromadb.PersistentClient(path=PERSIST_DIR)
        ef = embedding_functions.OpenAIEmbeddingFunction(api_key=OPENAI_API_KEY, model_name=EMBED_MODEL)
        collection = chroma_client.get_or_create_collection(name=INDEX_NAME, embedding_function=ef)
        logger.info(f"Chroma initialized with OpenAI embeddings ({EMBED_MODEL})")
    except Exception as e:
        logger.error(f"Failed to init Chroma with OpenAI: {e}")
        MOCK_MODE = True
else:
    logger.info("Running in MOCK mode (no OpenAI API key) — using keyword-based retrieval")


class IngestResponse(BaseModel):
    ok: bool
    added: int
    index: str
    mode: str = "mock"


class QueryRequest(BaseModel):
    query: str
    top_k: int = 4


class RetrievedDoc(BaseModel):
    id: str
    source: str
    text: str
    distance: float


class QueryResponse(BaseModel):
    index: str
    query: str
    top_k: int
    context: str
    docs: List[RetrievedDoc]
    mode: str = "mock"


def _read_docs(dir_path: str) -> List[tuple]:
    base = pathlib.Path(dir_path)
    if not base.exists():
        return []
    docs = []
    for p in sorted(base.rglob("*")):
        if p.is_file() and p.suffix.lower() in {".md", ".txt"}:
            text = p.read_text(encoding="utf-8", errors="ignore")
            doc_id = p.as_posix().replace("/", "__")
            docs.append((doc_id, p.name, text))
    return docs


def _chunk(text: str, max_chars: int = 1800, overlap: int = 200) -> List[str]:
    chunks = []
    i = 0
    while i < len(text):
        chunks.append(text[i : i + max_chars])
        i += max_chars - overlap
        if i < 0:
            break
    return chunks


def _mock_relevance_score(query: str, text: str) -> float:
    query_words = set(query.lower().split())
    text_lower = text.lower()
    matches = sum(1 for w in query_words if w in text_lower)
    base_score = matches / max(len(query_words), 1)
    return round(min(0.95, base_score + random.uniform(0.05, 0.2)), 4)


@app.post("/ingest", response_model=IngestResponse)
def ingest(force: bool = False):
    global _mock_ingested, _mock_chunks

    RAG_INGEST_COUNT.labels(service=SERVICE).inc()

    if MOCK_MODE:
        _mock_chunks = []
        for source, text in MOCK_KB.items():
            for idx, part in enumerate(_chunk(text)):
                chunk_id = f"mock__{source}__{idx}"
                _mock_chunks.append({"id": chunk_id, "source": source, "text": part})

        _mock_ingested = True
        count = len(_mock_chunks)
        RAG_DOCS_INDEXED.labels(service=SERVICE, index=INDEX_NAME).set(count)
        RAG_LAST_INGEST_TS.labels(service=SERVICE).set(time.time())
        logger.info(f"Mock ingest completed: {count} chunks from {len(MOCK_KB)} docs")
        return IngestResponse(ok=True, added=count, index=INDEX_NAME, mode="mock")

    docs = _read_docs(DOCS_DIR)
    if not docs:
        raise HTTPException(status_code=404, detail=f"No docs found in {DOCS_DIR}")

    added = 0
    ids, metadatas, documents = [], [], []

    for doc_id, source, text in docs:
        for idx, part in enumerate(_chunk(text)):
            chunk_id = f"{doc_id}__{idx}"
            if not force:
                existing = collection.get(ids=[chunk_id])
                if existing and existing.get("ids"):
                    continue
            ids.append(chunk_id)
            metadatas.append({"source": source})
            documents.append(part)
            added += 1

    if added:
        collection.upsert(ids=ids, metadatas=metadatas, documents=documents)

    RAG_DOCS_INDEXED.labels(service=SERVICE, index=INDEX_NAME).set(added)
    RAG_LAST_INGEST_TS.labels(service=SERVICE).set(time.time())
    logger.info(f"Live ingest completed: {added} chunks")
    return IngestResponse(ok=True, added=added, index=INDEX_NAME, mode="live")


@app.post("/query", response_model=QueryResponse)
def query(req: QueryRequest):
    t0 = time.perf_counter()
    RAG_RETRIEVALS.labels(service=SERVICE, index=INDEX_NAME).inc()

    if MOCK_MODE:
        if not _mock_ingested:
            ingest()

        scored = []
        for chunk in _mock_chunks:
            score = _mock_relevance_score(req.query, chunk["text"])
            scored.append((score, chunk))
        scored.sort(key=lambda x: -x[0])
        top = scored[: req.top_k]

        retrieved = []
        context_parts = []
        for score, chunk in top:
            retrieved.append(RetrievedDoc(
                id=chunk["id"], source=chunk["source"],
                text=chunk["text"], distance=round(1.0 - score, 4),
            ))
            context_parts.append(f"[source={chunk['source']}]\n{chunk['text']}")

        context = "\n\n---\n\n".join(context_parts)
        latency_ms = (time.perf_counter() - t0) * 1000
        RAG_CONTEXT_CHARS.labels(service=SERVICE, index=INDEX_NAME).observe(len(context))
        RAG_QUERY_LATENCY.labels(service=SERVICE).set(round(latency_ms, 1))
        time.sleep(random.uniform(0.02, 0.08))

        logger.info(f"Mock query: '{req.query[:40]}...' returned {len(retrieved)} docs, context={len(context)} chars")
        return QueryResponse(index=INDEX_NAME, query=req.query, top_k=req.top_k, context=context, docs=retrieved, mode="mock")

    res = collection.query(query_texts=[req.query], n_results=req.top_k, include=["documents", "metadatas", "distances"])

    ids = res.get("ids", [[]])[0]
    docs = res.get("documents", [[]])[0]
    metas = res.get("metadatas", [[]])[0]
    dists = res.get("distances", [[]])[0]

    retrieved = []
    context_parts = []
    for i, doc_id in enumerate(ids):
        text = docs[i] if i < len(docs) else ""
        source = (metas[i] or {}).get("source", "unknown") if i < len(metas) else "unknown"
        dist = float(dists[i]) if i < len(dists) and dists[i] is not None else 0.0
        retrieved.append(RetrievedDoc(id=doc_id, source=source, text=text, distance=dist))
        context_parts.append(f"[source={source}]\n{text}")

    context = "\n\n---\n\n".join(context_parts)
    latency_ms = (time.perf_counter() - t0) * 1000
    RAG_CONTEXT_CHARS.labels(service=SERVICE, index=INDEX_NAME).observe(len(context))
    RAG_QUERY_LATENCY.labels(service=SERVICE).set(round(latency_ms, 1))

    logger.info(f"Live query: '{req.query[:40]}...' returned {len(retrieved)} docs")
    return QueryResponse(index=INDEX_NAME, query=req.query, top_k=req.top_k, context=context, docs=retrieved, mode="live")


@app.get("/health")
def health():
    return {
        "ok": True,
        "service": SERVICE,
        "index": INDEX_NAME,
        "mode": "mock" if MOCK_MODE else "live",
        "docs_ingested": len(_mock_chunks) if MOCK_MODE else "unknown",
        "embed_model": EMBED_MODEL if not MOCK_MODE else "keyword-based (mock)",
    }


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


logger.info(f"RAG service started: mode={'mock' if MOCK_MODE else 'live'}, index={INDEX_NAME}, docs_dir={DOCS_DIR}")
