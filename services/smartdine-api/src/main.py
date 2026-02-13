import json
import logging
import os
import random
import time
from datetime import datetime
from typing import Optional

from fastapi import FastAPI, Query, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, generate_latest

from shared.telemetry import prom_middleware

logging.basicConfig(level=logging.DEBUG, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("smartdine-api")

SERVICE = "smartdine-api"
VERSION = os.environ.get("VERSION", "v0")
CHANGE_ID = os.environ.get("CHANGE_ID", "BASELINE")

DEFAULT_REPLICAS = int(os.environ.get("SIM_REPLICAS", "3"))
BASE_LATENCY_MS = int(os.environ.get("SIM_BASE_LATENCY_MS", "80"))
ERROR_RATE = float(os.environ.get("SIM_ERROR_RATE", "0.02"))

ORDER_SUCCESS = Counter("smartdine_orders_success_total", "Successful orders", ["service", "region"])
ORDER_FAILED = Counter("smartdine_orders_failed_total", "Failed orders", ["service", "region", "reason"])
REPLICAS_GAUGE = Gauge("smartdine_replicas", "Current replica count", ["service"])
ORDER_LATENCY_GAUGE = Gauge("smartdine_order_latency_ms", "Last order latency in ms", ["service", "region"])

state = {
    "replicas": DEFAULT_REPLICAS,
    "error_rate": ERROR_RATE,
    "base_latency_ms": BASE_LATENCY_MS,
}

app = FastAPI(title="SmartDine API", version=VERSION)
app.middleware("http")(prom_middleware(SERVICE))

REPLICAS_GAUGE.labels(service=SERVICE).set(DEFAULT_REPLICAS)


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error(f"Unhandled error on {request.method} {request.url.path}: {exc}", exc_info=True)
    return JSONResponse(status_code=500, content={"error": str(exc), "type": type(exc).__name__})


@app.exception_handler(404)
async def not_found_handler(request: Request, exc):
    return JSONResponse(status_code=404, content={"error": "not found", "path": request.url.path})


@app.exception_handler(405)
async def method_not_allowed_handler(request: Request, exc):
    return JSONResponse(status_code=405, content={"error": "method not allowed", "method": request.method, "path": request.url.path})


def log(event: str, **fields):
    payload = {
        "ts": datetime.utcnow().isoformat() + "Z",
        "service": SERVICE,
        "version": VERSION,
        "change_id": CHANGE_ID,
        "event": event,
        **fields,
    }
    print(json.dumps(payload), flush=True)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": SERVICE,
        "version": VERSION,
        "change_id": CHANGE_ID,
        "replicas": state["replicas"],
        "error_rate": state["error_rate"],
    }


@app.get("/order")
def place_order(
    region: str = Query("west", pattern="^(west|east)$"),
    item: str = Query("burger"),
    promo: Optional[str] = Query(None),
):
    replicas = max(1, int(state["replicas"]))
    base_ms = int(state["base_latency_ms"])

    promo_penalty = 0
    if promo == "HAPPYHOUR":
        promo_penalty = 120

    load_factor = 3 / replicas
    jitter = random.randint(0, 120)
    latency_ms = int(base_ms * load_factor + promo_penalty + jitter)

    time.sleep(latency_ms / 1000.0)
    ORDER_LATENCY_GAUGE.labels(service=SERVICE, region=region).set(latency_ms)

    err_rate = float(state["error_rate"]) + (0.04 if promo == "HAPPYHOUR" else 0.0)

    if random.random() < err_rate:
        reason = "payment_timeout" if region == "east" else "db_conn_pool_exhausted"
        ORDER_FAILED.labels(service=SERVICE, region=region, reason=reason).inc()
        log("order.failed", region=region, item=item, promo=promo, latency_ms=latency_ms, reason=reason)
        return Response(
            content=json.dumps({
                "ok": False,
                "error": "order_failed",
                "reason": reason,
                "region": region,
                "latency_ms": latency_ms,
                "version": VERSION,
                "change_id": CHANGE_ID,
            }),
            status_code=503,
            media_type="application/json",
        )

    ORDER_SUCCESS.labels(service=SERVICE, region=region).inc()
    log("order.ok", region=region, item=item, promo=promo, latency_ms=latency_ms)
    return {
        "ok": True,
        "order_id": f"ORD-{int(time.time())}-{random.randint(1000,9999)}",
        "region": region,
        "item": item,
        "promo": promo,
        "latency_ms": latency_ms,
        "version": VERSION,
        "change_id": CHANGE_ID,
    }


@app.post("/scale")
def scale(replicas: int = Query(3, ge=1, le=10)):
    state["replicas"] = replicas
    REPLICAS_GAUGE.labels(service=SERVICE).set(replicas)
    log("scale.set", replicas=replicas)
    return {"ok": True, "replicas": replicas}


@app.get("/status")
def status():
    return {
        "service": SERVICE,
        "version": VERSION,
        "change_id": CHANGE_ID,
        "simulation": state,
    }


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


logger.info(f"SmartDine API started: version={VERSION}, change_id={CHANGE_ID}, replicas={DEFAULT_REPLICAS}")
