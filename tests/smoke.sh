#!/usr/bin/env bash
set -euo pipefail

echo "[smoke] checking SmartDine health"
curl -fsS http://127.0.0.1:5101/health >/dev/null

echo "[smoke] checking Assistant health"
curl -fsS http://127.0.0.1:7001/health >/dev/null

echo "[smoke] checking RAG health"
curl -fsS http://127.0.0.1:7002/health >/dev/null

echo "[smoke] OK"
