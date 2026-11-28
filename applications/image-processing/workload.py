import concurrent.futures
import logging
import threading
import time
import uuid

from image_processor import process_image


logger = logging.getLogger(__name__)


class WorkloadManager:
    def __init__(self):
        self._lock = threading.Lock()
        self._active = {}
        self._executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=4, thread_name_prefix="image-workload"
        )

    def run(self, source_path, image_width, image_height, iterations, workers):
        run_id = str(uuid.uuid4())
        stop_event = threading.Event()
        with self._lock:
            self._active[run_id] = stop_event

        operations = ("grayscale", "resize", "blur")
        jobs = []
        for index in range(iterations):
            operation = operations[index % len(operations)]
            parameters = {}
            if operation == "resize":
                parameters = {
                    "width": max(1, image_width // 2),
                    "height": max(1, image_height // 2),
                }
            elif operation == "blur":
                parameters = {"blur_radius": 4}
            jobs.append((operation, parameters))

        started = time.perf_counter()
        job_lock = threading.Lock()
        status = "completed"
        futures = []
        try:
            worker_count = min(workers, iterations)
            for _ in range(worker_count):
                futures.append(
                    self._executor.submit(
                        self._run_worker,
                        stop_event,
                        source_path,
                        jobs,
                        job_lock,
                    )
                )
            completed_jobs = 0
            failure = None
            for future in concurrent.futures.as_completed(futures):
                try:
                    completed_jobs += future.result()
                except Exception as exc:
                    failure = failure or exc
                    logger.exception("A CPU workload processing job failed.")
                    stop_event.set()
            if failure is not None:
                status = "failed"
            elif stop_event.is_set():
                status = "stopped"
        finally:
            with self._lock:
                self._active.pop(run_id, None)

        return {
            "id": run_id,
            "iterations": iterations,
            "workers": workers,
            "completed_jobs": completed_jobs,
            "total_duration": time.perf_counter() - started,
            "status": status,
        }

    @staticmethod
    def _next_job(jobs, job_lock):
        with job_lock:
            if not jobs:
                return None
            return jobs.pop(0)

    def _run_worker(self, stop_event, source_path, jobs, job_lock):
        completed = 0
        while not stop_event.is_set():
            job = self._next_job(jobs, job_lock)
            if job is None:
                break
            operation, parameters = job
            if self._run_job(stop_event, source_path, operation, parameters):
                completed += 1
        return completed

    @staticmethod
    def _run_job(stop_event, source_path, operation, parameters):
        if stop_event.is_set():
            return False
        temporary_output = f"{source_path}.{uuid.uuid4().hex}.png"
        try:
            process_image(source_path, temporary_output, operation, parameters)
            return True
        finally:
            try:
                import os

                os.remove(temporary_output)
            except FileNotFoundError:
                pass

    def stop_all(self):
        with self._lock:
            active = list(self._active.items())
            for _, stop_event in active:
                stop_event.set()
        return [run_id for run_id, _ in active]
