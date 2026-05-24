import logging
import os
import random
import time
from typing import Dict

import requests
from fastapi import FastAPI, Response
from prometheus_client import Counter, Histogram, Gauge, generate_latest, CONTENT_TYPE_LATEST
from pythonjsonlogger import jsonlogger

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.requests import RequestsInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

import json
import uuid
import redis
from opentelemetry.propagate import inject

REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")
redis_client = redis.Redis.from_url(REDIS_URL, decode_responses=True)


SERVICE_NAME = os.getenv("SERVICE_NAME", "sample-fastapi-service")
ENVIRONMENT = os.getenv("ENVIRONMENT", "local")
OTLP_ENDPOINT = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://otel-collector:4317")


class TraceContextFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        span = trace.get_current_span()
        ctx = span.get_span_context()

        if ctx and ctx.is_valid:
            record.trace_id = format(ctx.trace_id, "032x")
            record.span_id = format(ctx.span_id, "016x")
        else:
            record.trace_id = ""
            record.span_id = ""

        record.service_name = SERVICE_NAME
        record.environment = ENVIRONMENT
        return True


def setup_logging() -> logging.Logger:
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)

    handler = logging.StreamHandler()
    formatter = jsonlogger.JsonFormatter(
        "%(asctime)s %(levelname)s %(service_name)s %(environment)s "
        "%(trace_id)s %(span_id)s %(name)s %(message)s"
    )
    handler.setFormatter(formatter)
    handler.addFilter(TraceContextFilter())

    root_logger.handlers.clear()
    root_logger.addHandler(handler)

    return logging.getLogger(SERVICE_NAME)


logger = setup_logging()


resource = Resource.create(
    {
        "service.name": SERVICE_NAME,
        "deployment.environment": ENVIRONMENT,
        "service.version": "1.0.0",
    }
)

trace_provider = TracerProvider(resource=resource)
trace.set_tracer_provider(trace_provider)

span_exporter = OTLPSpanExporter(endpoint=OTLP_ENDPOINT, insecure=True)
span_processor = BatchSpanProcessor(span_exporter)
trace_provider.add_span_processor(span_processor)

tracer = trace.get_tracer(__name__)

app = FastAPI(title="Observability Sample App", version="1.0.0")

FastAPIInstrumentor.instrument_app(app)
RequestsInstrumentor().instrument()


HTTP_REQUESTS_TOTAL = Counter(
    "sample_http_requests_total",
    "Total HTTP requests handled by sample app",
    ["method", "endpoint", "status_code"],
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "sample_http_request_duration_seconds",
    "HTTP request duration in seconds",
    ["method", "endpoint"],
    buckets=[0.05, 0.1, 0.25, 0.5, 1, 2, 5],
)

ORDERS_TOTAL = Counter(
    "sample_orders_total",
    "Total orders processed",
    ["status"],
)

ACTIVE_USERS = Gauge(
    "sample_active_users",
    "Simulated active users",
)

JOBS_PUBLISHED_TOTAL = Counter(
    "sample_jobs_published_total",
    "Total async jobs published by API",
    ["job_type"],
)

JOBS_PUBLISH_FAILURES_TOTAL = Counter(
    "sample_jobs_publish_failures_total",
    "Total async job publish failures by API",
    ["job_type"],
)

@app.get("/")
def root() -> Dict[str, str]:
    logger.info("root endpoint called")
    HTTP_REQUESTS_TOTAL.labels("GET", "/", "200").inc()
    return {
        "message": "observability lab running",
        "try": "/work, /orders, /external, /metrics",
    }


@app.get("/health")
def health() -> Dict[str, str]:
    return {"status": "ok"}


@app.get("/work")
def work():
    start = time.time()
    endpoint = "/work"

    with tracer.start_as_current_span("work.business_logic") as span:
        user_id = random.randint(1, 100)
        delay = random.uniform(0.05, 1.5)
        ACTIVE_USERS.set(random.randint(10, 200))

        span.set_attribute("app.user_id", user_id)
        span.set_attribute("app.delay_seconds", delay)

        logger.info("work started user_id=%s delay=%s", user_id, round(delay, 3))
        time.sleep(delay)

        if random.random() < 0.20:
            logger.error("work failed user_id=%s", user_id)
            span.set_attribute("app.error", True)
            HTTP_REQUESTS_TOTAL.labels("GET", endpoint, "500").inc()
            HTTP_REQUEST_DURATION_SECONDS.labels("GET", endpoint).observe(time.time() - start)
            return Response(
                content='{"error":"simulated work failure"}',
                media_type="application/json",
                status_code=500,
            )

        logger.info("work completed user_id=%s", user_id)
        HTTP_REQUESTS_TOTAL.labels("GET", endpoint, "200").inc()
        HTTP_REQUEST_DURATION_SECONDS.labels("GET", endpoint).observe(time.time() - start)

        return {
            "status": "ok",
            "user_id": user_id,
            "delay_seconds": round(delay, 3),
        }


@app.post("/orders")
def create_order():
    start = time.time()
    endpoint = "/orders"

    with tracer.start_as_current_span("orders.create") as span:
        order_id = random.randint(10000, 99999)
        amount = round(random.uniform(100, 5000), 2)

        span.set_attribute("order.id", order_id)
        span.set_attribute("order.amount", amount)

        logger.info("order received order_id=%s amount=%s", order_id, amount)

        with tracer.start_as_current_span("payment.charge") as payment_span:
            payment_delay = random.uniform(0.1, 1.0)
            payment_span.set_attribute("payment.delay_seconds", payment_delay)
            time.sleep(payment_delay)

            if random.random() < 0.15:
                logger.error("payment failed order_id=%s", order_id)
                payment_span.set_attribute("payment.error", True)
                ORDERS_TOTAL.labels("failed").inc()
                HTTP_REQUESTS_TOTAL.labels("POST", endpoint, "502").inc()
                HTTP_REQUEST_DURATION_SECONDS.labels("POST", endpoint).observe(time.time() - start)
                return Response(
                    content='{"error":"payment failed"}',
                    media_type="application/json",
                    status_code=502,
                )

        with tracer.start_as_current_span("database.save_order"):
            db_delay = random.uniform(0.03, 0.3)
            time.sleep(db_delay)
            logger.info("order saved order_id=%s", order_id)

        ORDERS_TOTAL.labels("success").inc()
        HTTP_REQUESTS_TOTAL.labels("POST", endpoint, "201").inc()
        HTTP_REQUEST_DURATION_SECONDS.labels("POST", endpoint).observe(time.time() - start)

        logger.info("order completed order_id=%s", order_id)
        return Response(
            content=f'{{"status":"created","order_id":{order_id},"amount":{amount}}}',
            media_type="application/json",
            status_code=201,
        )


@app.get("/external")
def external():
    start = time.time()
    endpoint = "/external"

    with tracer.start_as_current_span("external.httpbin_call") as span:
        logger.info("calling external service")
        try:
            response = requests.get("https://httpbin.org/delay/1", timeout=5)
            span.set_attribute("httpbin.status_code", response.status_code)
            HTTP_REQUESTS_TOTAL.labels("GET", endpoint, "200").inc()
            HTTP_REQUEST_DURATION_SECONDS.labels("GET", endpoint).observe(time.time() - start)
            logger.info("external service completed status_code=%s", response.status_code)
            return {"status": "ok", "httpbin_status_code": response.status_code}
        except Exception as exc:
            logger.exception("external service failed")
            span.record_exception(exc)
            span.set_attribute("app.error", True)
            HTTP_REQUESTS_TOTAL.labels("GET", endpoint, "500").inc()
            HTTP_REQUEST_DURATION_SECONDS.labels("GET", endpoint).observe(time.time() - start)
            return Response(
                content='{"error":"external call failed"}',
                media_type="application/json",
                status_code=500,
            )


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

@app.post("/async-orders")
def create_async_order():
    endpoint = "/async-orders"
    start = time.time()

    with tracer.start_as_current_span("api.create_async_order") as span:
        order_id = random.randint(10000, 99999)
        amount = round(random.uniform(100, 5000), 2)
        job_id = str(uuid.uuid4())

        span.set_attribute("job.id", job_id)
        span.set_attribute("order.id", order_id)
        span.set_attribute("order.amount", amount)

        carrier = {}
        inject(carrier)

        job = {
            "job_id": job_id,
            "job_type": "process_order",
            "order_id": order_id,
            "amount": amount,
            "trace_context": carrier,
        }

        try:
            with tracer.start_as_current_span("redis.publish_job"):
                redis_client.lpush("jobs", json.dumps(job))

            JOBS_PUBLISHED_TOTAL.labels(job_type="process_order").inc()
            HTTP_REQUESTS_TOTAL.labels("POST", endpoint, "202").inc()
            HTTP_REQUEST_DURATION_SECONDS.labels("POST", endpoint).observe(time.time() - start)

            logger.info(
                "async order job published job_id=%s order_id=%s amount=%s",
                job_id,
                order_id,
                amount,
            )
            trace.get_tracer_provider().force_flush()

            return Response(
                content=json.dumps(
                    {
                        "status": "accepted",
                        "job_id": job_id,
                        "order_id": order_id,
                        "amount": amount,
                    }
                ),
                media_type="application/json",
                status_code=202,
            )

        except Exception as exc:
            span.record_exception(exc)
            span.set_attribute("app.error", True)

            JOBS_PUBLISH_FAILURES_TOTAL.labels(job_type="process_order").inc()
            HTTP_REQUESTS_TOTAL.labels("POST", endpoint, "500").inc()
            HTTP_REQUEST_DURATION_SECONDS.labels("POST", endpoint).observe(time.time() - start)

            logger.exception("failed to publish async order job_id=%s", job_id)

            return Response(
                content='{"error":"failed to publish job"}',
                media_type="application/json",
                status_code=500,
            )