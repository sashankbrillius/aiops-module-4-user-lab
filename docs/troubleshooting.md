# Troubleshooting

## 1) Services not reachable from browser
- Confirm Security Group inbound rules include the ports
- Confirm docker containers are running:
  ```bash
  docker compose ps
  ```

## 2) OpenAI errors
- Confirm `.env` contains `OPENAI_API_KEY`
- Check assistant logs:
  ```bash
  docker compose logs -f ai-assistant
  ```

## 3) RAG returns empty context
- Ensure ingest ran successfully:
  ```bash
  curl -sS -X POST http://127.0.0.1:7002/ingest | jq
  ```
- Then query again.

## 4) Grafana login
Default: admin/admin (you will be asked to change password on first login).

## 5) Prometheus shows targets down
Open Prometheus → Status → Targets and confirm containers are up.
