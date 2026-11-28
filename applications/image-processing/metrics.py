"""Prometheus metrics shared by the Flask API and image processing code."""

import time
from functools import wraps

import psutil
from flask import request
from prometheus_client import Counter, Gauge, Histogram, generate_latest
from prometheus_client.exposition import CONTENT_TYPE_LATEST


HTTP_REQUESTS = Counter(
    "http_requests_total",
    "Total HTTP requests handled by the application.",
    ("method", "endpoint", "status_code"),
)
HTTP_REQUEST_DURATION = Histogram(
    "http_request_duration_seconds",
    "HTTP response time in seconds.",
    ("method", "endpoint"),
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)
IMAGES_PROCESSED = Counter(
    "images_processed_total", "Number of image operations completed successfully."
)
IMAGE_PROCESSING_SUCCESSES = Counter(
    "image_processing_successes_total", "Number of successful image operations."
)
IMAGE_PROCESSING_FAILURES = Counter(
    "image_processing_failures_total", "Number of failed image operations."
)
IMAGE_PROCESSING_DURATION = Histogram(
    "image_processing_duration_seconds",
    "Image operation duration in seconds.",
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60),
)
ACTIVE_IMAGE_PROCESSING_JOBS = Gauge(
    "active_image_processing_jobs", "Image operations currently running."
)
BACKEND_PROCESS_CPU_PERCENT = Gauge(
    "backend_process_cpu_percent",
    "CPU utilization of the Flask process as a percentage of one CPU core.",
)
BACKEND_PROCESS_MEMORY_BYTES = Gauge(
    "backend_process_memory_bytes", "Resident memory used by the Flask process in bytes."
)

_backend_process = psutil.Process()


def track_http_request(response):
    """Record one response using Flask's stable endpoint name as a bounded label."""
    if request.endpoint == "metrics":
        return response

    endpoint = request.endpoint or "unmatched"
    status_code = str(response.status_code)
    started = request.environ.get("prometheus.request_start", time.perf_counter())
    elapsed = time.perf_counter() - started
    HTTP_REQUESTS.labels(request.method, endpoint, status_code).inc()
    HTTP_REQUEST_DURATION.labels(request.method, endpoint).observe(elapsed)
    return response


def record_request_start():
    request.environ["prometheus.request_start"] = time.perf_counter()


def process_metrics():
    """Refresh lightweight Flask-process resource gauges and render exposition."""
    BACKEND_PROCESS_CPU_PERCENT.set(_backend_process.cpu_percent(interval=None))
    BACKEND_PROCESS_MEMORY_BYTES.set(_backend_process.memory_info().rss)
    return generate_latest(), CONTENT_TYPE_LATEST


def instrument_image_processing(function):
    """Measure every call to the existing processor, including workload jobs."""
    @wraps(function)
    def measured(*args, **kwargs):
        ACTIVE_IMAGE_PROCESSING_JOBS.inc()
        started = time.perf_counter()
        try:
            result = function(*args, **kwargs)
        except Exception:
            IMAGE_PROCESSING_FAILURES.inc()
            raise
        else:
            IMAGES_PROCESSED.inc()
            IMAGE_PROCESSING_SUCCESSES.inc()
            return result
        finally:
            IMAGE_PROCESSING_DURATION.observe(time.perf_counter() - started)
            ACTIVE_IMAGE_PROCESSING_JOBS.dec()

    return measured
