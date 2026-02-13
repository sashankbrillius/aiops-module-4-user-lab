# SmartDine LLMOps Guidance

## When to use LLM-only vs RAG
- **LLM-only**: generic templates (incident summary format, escalation message)
- **RAG**: anything that must reflect SmartDine reality (runbooks, incident history, current metrics)

## Hallucination Control
- Require citations (source titles) in answers
- Prefer RAG context over guessing
- If confidence is low, answer with questions + next checks

## Cost Controls (practical)
- Use a cheaper model for triage
- Cap max context size
- Cache repeated questions during incidents

## Latency Controls (practical)
- Reduce retrieved context (top_k)
- Avoid huge prompt history
- Cache retrieval results
