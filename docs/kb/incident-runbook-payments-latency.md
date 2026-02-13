# SmartDine Runbook: Payments Latency Spike

## Symptoms
- Checkout requests succeed but take longer than normal
- p95 latency increases > 2s for `payments-api`
- Users report "Payment taking too long" during peak hours

## Likely Causes
- Database connection pool exhausted
- Downstream dependency throttling
- Recent change rolled out with inefficient query

## First Checks
1. Confirm timeframe and region
2. Check if a deploy happened recently (`change_id`)
3. Look for error spikes vs pure latency

## Safe Mitigations
- Reduce canary weight / rollback last change
- Enable caching for read-only lookups
- Scale up replicas cautiously

## Evidence to Collect
- p95 latency panel
- error rate panel
- last deployment marker
- a representative trace or log excerpt
