# Module 4 — SmartDine LLMOps Mega-Lab

**Duration:** 30-45 minutes | **Mode:** Mock (no API keys needed) | **Topics:** Grounding, RAG, Caching, Cost Control, Observability

SmartDine deployed an AI assistant for incident response — and it hallucinated a root cause during a P1, ran up a $4,200 token bill over a weekend, and degraded silently for 3 days. This lab teaches you to fix all of that using production LLMOps patterns.

## Quick Start

```bash
cd module-4-llmops-smartdine-lab

# Start all services (runs in mock mode by default — no API key needed)
docker compose up -d --build

# Wait 30 seconds, then verify
docker compose ps
curl -s http://localhost:7001/health | python3 -m json.tool
```

## Services & Ports

| Service | Purpose | URL |
|---------|---------|-----|
| **ai-assistant** | LLM-only or RAG-grounded ops assistant | http://localhost:7001 |
| **rag-service** | KB ingest + keyword/vector retrieval | http://localhost:7002 |
| **smartdine-api** | Simulated SmartDine operational signals | http://localhost:5101 |
| **prometheus** | Metrics scraping + alerts | http://localhost:9090 |
| **grafana** | 16-panel dashboard (admin / admin) | http://localhost:3000 |

## Modes

| Mode | What it does | API Key needed? |
|------|-------------|-----------------|
| **mock** (default) | Deterministic responses, simulated tokens/latency | No |
| **llm** | Real OpenAI calls, no RAG context | Yes |
| **rag** | Real OpenAI calls + KB retrieval | Yes |

## Lab Guide

See **[docs/instructions.md](docs/instructions.md)** for the full step-by-step walkthrough (6 parts).

## Manual Edits (hands-on learning)

1. **Edit 1:** Change `cache_ttl_seconds` default from `300` to `60` in `services/ai-assistant/src/main.py` (line 27)
2. **Edit 2:** Change `ASSISTANT_MAX_CONTEXT_CHARS` from `4000` to `2000` in `.env` (line 11)

## Smoke Test

```bash
bash smoke-test.sh
```

Runs automated health checks and validates all services are responding correctly.

## Cleanup

```bash
docker compose down --remove-orphans -v
```
