import json
import logging
import os
import random
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import redis
from prometheus_client import Counter, Histogram, Gauge, generate_latest, CONTENT_TYPE_LATEST
from pythonjsonlogger import jsonlogger

from opentelemetry import trace
from opentelemetry.propagate import extract
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor


SERVICE_NAME = os.getenv("SERVICE_NAME", "sample-worker-service")
ENVIRONMENT = os.getenv("ENVIRONMENT", "local")
OTLP_ENDPOINT = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://otel-collector:4317")
REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")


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


def setup_logging():
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    root_logger.handlers.clear()

    handler = logging.StreamHandler()
    formatter = jsonlogger.JsonFormatter(
        "%(asctime)s %(levelname)s %(service_name)s %(environment)s "
        "%(trace_id)s %(span_id)s %(name)s %(message)s"
    )
    handler.setFormatter(formatter)
    handler.addFilter(TraceContextFilter())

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
trace_provider.add_span_processor(BatchSpanProcessor(span_exporter))

tracer = trace.get_tracer(__name__)
redis_client = redis.Redis.from_url(REDIS_URL, decode_responses=True)


WORKER_JOBS_TOTAL = Counter(
    "sample_worker_jobs_total",
    "Total jobs processed by worker",
    ["job_type", "status"],
)

WORKER_JOB_DURATION_SECONDS = Histogram(
    "sample_worker_job_duration_seconds",
    "Worker job processing duration in seconds",
    ["job_type"],
    buckets=[0.05, 0.1, 0.25, 0.5, 1, 2, 5],
)

WORKER_QUEUE_DEPTH = Gauge(
    "sample_worker_queue_depth",
    "Current jobs queue depth",
    ["queue"],
)


class MetricsHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/metrics":
            data = generate_latest()
            self.send_response(200)
            self.send_header("Content-Type", CONTENT_TYPE_LATEST)
            self.end_headers()
            self.wfile.write(data)
            return

        if self.path == "/health":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')
            return

        self.send_response(404)
        self.end_headers()

    def log_message(self, format, *args):
        return


def start_metrics_server():
    server = HTTPServer(("0.0.0.0", 8001), MetricsHandler)
    logger.info("worker metrics server started on port 8001")
    server.serve_forever()


def process_job(job):
    job_type = job.get("job_type", "unknown")
    job_id = job.get("job_id")
    order_id = job.get("order_id")
    amount = job.get("amount")
    trace_context = job.get("trace_context", {})

    parent_context = extract(trace_context)
    start = time.time()

    try:
        with tracer.start_as_current_span(
            "worker.process_order",
            context=parent_context,
        ) as span:
            span.set_attribute("job.id", job_id)
            span.set_attribute("job.type", job_type)
            span.set_attribute("order.id", order_id)
            span.set_attribute("order.amount", amount)
            span.set_attribute("process.role", "worker")
            span.set_attribute("service.expected_name", SERVICE_NAME)

            logger.info(
                "worker started job_id=%s order_id=%s amount=%s",
                job_id,
                order_id,
                amount,
            )

            with tracer.start_as_current_span("worker.validate_order") as span:
                span.set_attribute("process.role", "worker")
                span.set_attribute("service.expected_name", SERVICE_NAME)
                time.sleep(random.uniform(0.05, 0.2))

            with tracer.start_as_current_span("worker.call_payment_gateway") as payment_span:
                payment_delay = random.uniform(0.1, 1.0)
                payment_span.set_attribute("payment.delay_seconds", payment_delay)
                payment_span.set_attribute("process.role", "worker")
                payment_span.set_attribute("service.expected_name", SERVICE_NAME)
                time.sleep(payment_delay)

                if random.random() < 0.15:
                    payment_span.set_attribute("payment.error", True)
                    span.set_attribute("app.error", True)
                    WORKER_JOBS_TOTAL.labels(job_type=job_type, status="failed").inc()
                    WORKER_JOB_DURATION_SECONDS.labels(job_type=job_type).observe(time.time() - start)
                    logger.error("worker payment failed job_id=%s order_id=%s", job_id, order_id)
                    return

            with tracer.start_as_current_span("worker.save_result") as span:
                span.set_attribute("process.role", "worker")
                span.set_attribute("service.expected_name", SERVICE_NAME)
                time.sleep(random.uniform(0.03, 0.3))

            WORKER_JOBS_TOTAL.labels(job_type=job_type, status="success").inc()
            WORKER_JOB_DURATION_SECONDS.labels(job_type=job_type).observe(time.time() - start)

            logger.info("worker completed job_id=%s order_id=%s", job_id, order_id)

    except Exception as exc:
        WORKER_JOBS_TOTAL.labels(job_type=job_type, status="error").inc()
        logger.exception("worker crashed job_id=%s", job_id)
        trace.get_current_span().record_exception(exc)

    finally:
        trace.get_tracer_provider().force_flush()


def worker_loop():
    logger.info("worker loop started")

    while True:
        WORKER_QUEUE_DEPTH.labels(queue="jobs").set(redis_client.llen("jobs"))

        item = redis_client.brpop("jobs", timeout=5)
        if item is None:
            continue

        _, payload = item

        try:
            job = json.loads(payload)
        except Exception:
            logger.exception("invalid job payload")
            continue

        process_job(job)


if __name__ == "__main__":
    metrics_thread = threading.Thread(target=start_metrics_server, daemon=True)
    metrics_thread.start()

    worker_loop()