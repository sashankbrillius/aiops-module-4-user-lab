# SmartDine LLMOps Safety Guardrails

LLMs are powerful, but in operations they must be **bounded and explainable**.

## Rules
- The assistant must cite evidence (logs/metrics/runbooks) when available.
- If confidence is low, it must ask for more signals rather than guess.
- The assistant must never suggest destructive actions without a rollback plan.
- PII must not be printed or stored.

## Human-in-the-loop
For actions like rollback, scaling, or config edits:
- Assistant can recommend
- Human must execute
