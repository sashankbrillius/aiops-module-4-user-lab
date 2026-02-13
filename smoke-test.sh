#!/usr/bin/env bash
set -euo pipefail

PASS=0
FAIL=0
WARN=0

pass() { echo "  PASS: $1"; ((PASS++)); }
fail() { echo "  FAIL: $1"; ((FAIL++)); }
warn() { echo "  WARN: $1"; ((WARN++)); }

check_http() {
  local url="$1" label="$2" expected="$3"
  local resp
  resp=$(curl -sf "$url" 2>/dev/null) || { fail "$label — connection refused"; return; }
  if echo "$resp" | grep -q "$expected"; then
    pass "$label"
  else
    fail "$label — expected '$expected' in response"
  fi
}

echo "============================================"
echo " Module 4 — SmartDine LLMOps Smoke Test"
echo "============================================"
echo ""

echo "[1/6] Health checks"
check_http "http://localhost:7001/health" "ai-assistant health" '"ok": true'
check_http "http://localhost:7002/health" "rag-service health" '"ok": true'
check_http "http://localhost:5101/health" "smartdine-api health" '"status": "ok"'
check_http "http://localhost:9090/-/healthy" "prometheus health" "OK"
echo ""

echo "[2/6] Metrics endpoints"
check_http "http://localhost:7001/metrics" "ai-assistant metrics" "http_requests_total"
check_http "http://localhost:7002/metrics" "rag-service metrics" "http_requests_total"
check_http "http://localhost:5101/metrics" "smartdine-api metrics" "http_requests_total"
echo ""

echo "[3/6] RAG ingest"
INGEST=$(curl -sf -X POST http://localhost:7002/ingest 2>/dev/null) || { fail "RAG ingest — connection refused"; }
if echo "$INGEST" | grep -q '"ok": true'; then
  ADDED=$(echo "$INGEST" | python3 -c "import sys,json; print(json.load(sys.stdin).get('added',0))" 2>/dev/null || echo "0")
  if [ "$ADDED" -gt 0 ]; then
    pass "RAG ingest ($ADDED chunks)"
  else
    warn "RAG ingest returned 0 chunks"
  fi
else
  fail "RAG ingest did not return ok"
fi
echo ""

echo "[4/6] LLM-only mode (no sources expected)"
LLM_RESP=$(curl -sf -X POST http://localhost:7001/ask \
  -H "Content-Type: application/json" \
  -d '{"question":"test payment issue","mode":"llm"}' 2>/dev/null) || { fail "LLM ask — connection refused"; }
if echo "$LLM_RESP" | grep -q '"sources": null'; then
  pass "LLM mode returns null sources"
else
  warn "LLM mode did not return null sources"
fi
echo ""

echo "[5/6] RAG mode (sources expected)"
RAG_RESP=$(curl -sf -X POST http://localhost:7001/ask \
  -H "Content-Type: application/json" \
  -d '{"question":"test payment issue","mode":"rag"}' 2>/dev/null) || { fail "RAG ask — connection refused"; }
if echo "$RAG_RESP" | grep -q '"source"'; then
  pass "RAG mode returns sources"
else
  fail "RAG mode did not return sources"
fi
if echo "$RAG_RESP" | grep -q '"tokens_used"'; then
  pass "RAG mode returns token usage"
else
  warn "RAG mode did not return token usage"
fi
echo ""

echo "[6/6] SmartDine order API"
ORDER_RESP=$(curl -sf "http://localhost:5101/order?region=west&item=burger" 2>/dev/null) || { fail "SmartDine order — connection refused"; }
if echo "$ORDER_RESP" | grep -q '"order_id"'; then
  pass "SmartDine order succeeds"
elif echo "$ORDER_RESP" | grep -q '"error"'; then
  pass "SmartDine order responded (simulated failure)"
else
  fail "SmartDine order unexpected response"
fi
echo ""

echo "============================================"
echo " Results: $PASS passed, $FAIL failed, $WARN warnings"
echo "============================================"

if [ "$FAIL" -gt 0 ]; then
  echo ""
  echo "Some checks failed. Run 'docker compose ps' to check container status."
  echo "Run 'docker logs <container>' to see error details."
  exit 1
fi
