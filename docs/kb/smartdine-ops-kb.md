# SmartDine Ops Knowledge Base (Module 4)

## What is "grounded" answering?
A grounded answer must cite SmartDine evidence:
- Recent logs, metrics, traces, or incident notes
- A runbook step or known pattern

If the answer is generic or speculative, treat it as **untrusted**.

## Common Incident Q&A
### Q: "Payments are slow. What should I check first?"
A: Start with p95 latency for `payments-api`, then DB connection pool metrics, then recent deploy/change_id markers.

### Q: "Why did cost spike today?"
A: Check `llm_tokens_total` and request volume. Look for repeated questions and missing cache hits.
