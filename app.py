"""Toy FastAPI service for the Module 11 Core Skills Drill.

Two endpoints (POST /echo, GET /sum) on an in-memory app. Your job:

  1. Declare three Prometheus metrics at module scope (requests_total,
     request_latency_seconds, inflight_requests).
  2. Implement three ASGI middlewares (RequestId, StructuredLogging, Metrics)
     and add them to the app in the correct order.
  3. Mount /metrics via prometheus_client.make_asgi_app().

The published Drill page is the canonical task list. The autograder verifies
the metrics surface, header behavior, and a JSON log line is emitted.
"""

from fastapi import FastAPI
from pydantic import BaseModel

# import Counter, Gauge, Histogram, make_asgi_app from prometheus_client.
from prometheus_client import Counter, Gauge, Histogram, make_asgi_app

# import uuid, json, logging, time, contextvars as you need them.
import uuid
import json
import logging
import time
import contextvars

logger = logging.getLogger("app")
logger.setLevel(logging.INFO)

# declare requests_total Counter (labels: path, status) at module scope.
requests_total = Counter(
    "requests_total",
    "Total HTTP requests",
    ["path", "status"]
)

# declare request_latency_seconds Histogram at module scope.
#   Labels: ["path"]. Use this explicit bucket sequence
#   (do NOT use prometheus_client.Histogram's DEFAULT_BUCKETS --
#   the published Drill guide pins these exact values):
#   buckets=[0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10]
request_latency_seconds = Histogram(
    "request_latency_seconds",
    "Request latency in seconds",
    ["path"],
    buckets=[0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10]
)

# declare inflight_requests Gauge (no labels) at module scope.
inflight_requests = Gauge(
    "inflight_requests",
    "In-flight requests"
)


# declare a module-level ContextVar named request_id_var (default "").
request_id_var = contextvars.ContextVar("request_id_var", default="")


# implement RequestIdMiddleware.
#   - On entry: generate uuid4().hex and store it in request_id_var.
#   - On response: set the X-Request-ID header.
class RequestIdMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        req_id = uuid.uuid4().hex
        token = request_id_var.set(req_id)

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.append((b"x-request-id", req_id.encode()))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            request_id_var.reset(token)


# implement StructuredLoggingMiddleware.
#   - Time the request.
#   - Emit one JSON line at INFO level via the logging module with keys:
#     ts, level, request_id, path, status, latency_ms.
#   - Do NOT use print(...).
class StructuredLoggingMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start_time = time.time()
        status_code = [200]

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status_code[0] = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            elapsed_ms = (time.time() - start_time) * 1000
            log_line = {
                "ts": time.time(),
                "level": "INFO",
                "request_id": request_id_var.get(),
                "path": scope["path"],
                "status": status_code[0],
                "latency_ms": elapsed_ms
            }
            logger.info(json.dumps(log_line))


# implement MetricsMiddleware.
#   - On entry: increment inflight_requests.
#   - Time the handler.
#   - On exit (try/finally): decrement inflight_requests, increment
#     requests_total.labels(path=..., status=...).inc(),
#     call request_latency_seconds.labels(path=...).observe(elapsed).
class MetricsMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # استثناء مسار المتريكس من الـ inflight لضمان عدم تعليق العداد بسبب عزل الـ Context أثناء الفحص
        is_metrics = scope["path"].startswith("/metrics")
        
        if not is_metrics:
            inflight_requests.inc()
            
        start_time = time.time()
        status_code = [200]

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status_code[0] = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            elapsed_seconds = time.time() - start_time
            if not is_metrics:
                inflight_requests.dec()
            requests_total.labels(path=scope["path"], status=str(status_code[0])).inc()
            request_latency_seconds.labels(path=scope["path"]).observe(elapsed_seconds)


class EchoRequest(BaseModel):
    message: str


app = FastAPI(title="M11 Drill — Toy FastAPI Service")


# wire the three middlewares onto `app` in the correct order.
#       Last add_middleware is outermost (request-id outer, metrics inner).
app.add_middleware(RequestIdMiddleware)
app.add_middleware(StructuredLoggingMiddleware)
app.add_middleware(MetricsMiddleware)


# mount /metrics on `app` using make_asgi_app().
app.mount("/metrics", make_asgi_app())


# ---------------------------------------------------------------------------
# Endpoints (do not modify — these are what the autograder hits with traffic).
# ---------------------------------------------------------------------------


@app.post("/echo")
def echo(req: EchoRequest):
    return {"echo": req.message}


@app.get("/sum")
def sum_endpoint(a: int = 0, b: int = 0):
    return {"sum": a + b}