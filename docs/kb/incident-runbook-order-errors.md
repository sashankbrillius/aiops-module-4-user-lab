# SmartDine Runbook: Order API Error Spike

## Symptoms
- Error rate increases for `/order` endpoint
- Customer complaints about failed orders

## Quick Checks
1. Confirm SmartDine API health: `/health`
2. Check current simulation status: `/status`
3. Look at request error rate in Prometheus/Grafana

## Likely Causes in this Lab
- Replicas set too low (simulated overload)
- Error mode enabled (simulated incident)

## Fix Options
- Increase replicas via `/scale`
- Disable error mode by restarting with `ERROR_MODE=none`

## Validate
- Error rate returns to baseline
- p95 latency stabilizes
