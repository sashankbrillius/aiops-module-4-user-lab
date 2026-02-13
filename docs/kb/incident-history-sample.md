# SmartDine Incident History (Sample)

## INC-0142 (P1) — Payments latency during lunch peak
- Date: 2026-01-08
- Trigger: `payments-api` p95 latency > 2.5s for 12 minutes
- Root Cause: Connection pool misconfigured after change_id=PAY-77
- Fix: Rolled back PAY-77, set safe pool defaults in template
- Lesson: Require pool bounds policy gate

## INC-0146 (P2) — Elevated order failures (west)
- Date: 2026-01-14
- Root Cause: West region inventory dependency timeouts
- Fix: Increased timeout + added circuit breaker
