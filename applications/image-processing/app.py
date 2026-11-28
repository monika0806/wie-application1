import os
import sqlite3
import tempfile
import time
import uuid
import warnings
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, jsonify, request, send_file
from flask import Response
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename
from PIL import Image

import database
from image_processor import (
    ImageValidationError,
    MAX_IMAGE_PIXELS,
    SUPPORTED_OPERATIONS,
    inspect_image,
    process_image,
    validate_operation,
)
from workload import WorkloadManager
from metrics import process_metrics, record_request_start, track_http_request


MAX_UPLOAD_BYTES = 15 * 1024 * 1024
ALLOWED_EXTENSIONS = {".png", ".jpg", ".jpeg"}

Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
workload_manager = WorkloadManager()


def create_app(test_config=None):
    frontend_dist = os.path.join(os.path.dirname(__file__), "frontend", "dist")
    storage_root = (
        os.path.join(tempfile.gettempdir(), "image-processing")
        if os.environ.get("VERCEL")
        else os.path.dirname(__file__)
    )
    app = Flask(
        __name__,
        instance_relative_config=True,
        static_folder=frontend_dist,
        static_url_path="",
    )
    app.config.from_mapping(
        DATABASE=os.path.join(storage_root, "instance", "images.sqlite3"),
        UPLOAD_FOLDER=os.path.join(storage_root, "uploads"),
        PROCESSED_FOLDER=os.path.join(storage_root, "processed"),
        MAX_CONTENT_LENGTH=MAX_UPLOAD_BYTES + 1024 * 1024,
    )
    if test_config:
        app.config.update(test_config)

    app.before_request(record_request_start)
    app.after_request(track_http_request)

    @app.get("/metrics")
    def metrics():
        body, content_type = process_metrics()
        return Response(body, content_type=content_type)

    database_directory = os.path.dirname(app.config["DATABASE"])
    if database_directory:
        os.makedirs(database_directory, exist_ok=True)
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    os.makedirs(app.config["PROCESSED_FOLDER"], exist_ok=True)
    database.initialize_database(app.config["DATABASE"])

    def error_response(message, code, status):
        return jsonify(
            {"success": False, "error": {"code": code, "message": message}}
        ), status

    def image_record(image_id):
        with database.database_connection(app.config["DATABASE"]) as connection:
            return connection.execute(
                "SELECT * FROM images WHERE id = ?", (image_id,)
            ).fetchone()

    @app.errorhandler(RequestEntityTooLarge)
    def request_too_large(_error):
        return error_response(
            "The request exceeds the maximum allowed upload size.",
            "file_too_large",
            413,
        )

    @app.errorhandler(404)
    def not_found(_error):
        return error_response("The requested resource was not found.", "not_found", 404)

    @app.get("/")
    def frontend():
        if not os.path.isfile(os.path.join(frontend_dist, "index.html")):
            return error_response(
                "The frontend build is missing. Run 'npm run build' in the frontend directory.",
                "frontend_not_built",
                503,
            )
        return app.send_static_file("index.html")

    @app.post("/api/images/upload")
    def upload_image():
        uploaded_file = request.files.get("file")
        if uploaded_file is None or not uploaded_file.filename:
            return error_response(
                "Provide an image in the 'file' form field.", "missing_file", 400
            )

        original_filename = secure_filename(uploaded_file.filename)
        extension = Path(original_filename).suffix.lower()
        if extension not in ALLOWED_EXTENSIONS:
            return error_response(
                "Only PNG, JPG, and JPEG files are supported.",
                "invalid_image_format",
                415,
            )

        image_bytes = uploaded_file.stream.read(MAX_UPLOAD_BYTES + 1)
        if len(image_bytes) > MAX_UPLOAD_BYTES:
            return error_response(
                "Image file exceeds the 15 MB upload limit.", "file_too_large", 413
            )

        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                width, height, image_format = inspect_image(image_bytes)
            expected_format = "PNG" if extension == ".png" else "JPEG"
            if image_format != expected_format:
                raise ImageValidationError(
                    "The file extension does not match the image content."
                )
        except ImageValidationError as exc:
            return error_response(str(exc), "invalid_image", 400)

        image_id = str(uuid.uuid4())
        stored_filename = f"{image_id}{extension}"
        destination = os.path.join(app.config["UPLOAD_FOLDER"], stored_filename)
        upload_timestamp = datetime.now(timezone.utc).isoformat()
        try:
            with open(destination, "wb") as image_file:
                image_file.write(image_bytes)
            with database.database_connection(app.config["DATABASE"]) as connection:
                connection.execute(
                    """
                    INSERT INTO images
                        (id, original_filename, stored_filename, width, height,
                         file_size, upload_timestamp)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        image_id,
                        original_filename,
                        stored_filename,
                        width,
                        height,
                        len(image_bytes),
                        upload_timestamp,
                    ),
                )
        except sqlite3.Error:
            if os.path.exists(destination):
                os.remove(destination)
            app.logger.exception("Database error while storing uploaded image.")
            return error_response(
                "The image could not be stored due to a database error.",
                "database_error",
                500,
            )
        except OSError:
            app.logger.exception("Failed to save uploaded image.")
            return error_response("The uploaded image could not be saved.", "storage_error", 500)

        return jsonify(
            {
                "success": True,
                "data": {
                    "image_id": image_id,
                    "filename": original_filename,
                    "width": width,
                    "height": height,
                    "file_size": len(image_bytes),
                    "upload_timestamp": upload_timestamp,
                },
            }
        ), 201

    @app.get("/api/images")
    def list_images():
        try:
            with database.database_connection(app.config["DATABASE"]) as connection:
                rows = connection.execute(
                    """
                    SELECT id, original_filename, width, height, file_size, upload_timestamp
                    FROM images ORDER BY upload_timestamp DESC
                    """
                ).fetchall()
        except sqlite3.Error:
            app.logger.exception("Database error while listing images.")
            return error_response("Could not retrieve images.", "database_error", 500)

        return jsonify(
            {
                "success": True,
                "data": [
                    {
                        "image_id": row["id"],
                        "filename": row["original_filename"],
                        "width": row["width"],
                        "height": row["height"],
                        "file_size": row["file_size"],
                        "upload_timestamp": row["upload_timestamp"],
                    }
                    for row in rows
                ],
            }
        )

    @app.get("/api/images/<image_id>")
    def get_image(image_id):
        try:
            row = image_record(image_id)
        except sqlite3.Error:
            app.logger.exception("Database error while retrieving image metadata.")
            return error_response("Could not retrieve image metadata.", "database_error", 500)
        if row is None:
            return error_response("Image was not found.", "image_not_found", 404)
        return jsonify(
            {
                "success": True,
                "data": {
                    "image_id": row["id"],
                    "filename": row["original_filename"],
                    "width": row["width"],
                    "height": row["height"],
                    "file_size": row["file_size"],
                    "upload_timestamp": row["upload_timestamp"],
                },
            }
        )

    @app.post("/api/images/<image_id>/process")
    def process_uploaded_image(image_id):
        try:
            row = image_record(image_id)
        except sqlite3.Error:
            app.logger.exception("Database error while retrieving source image.")
            return error_response("Could not retrieve the image.", "database_error", 500)
        if row is None:
            return error_response("Image was not found.", "image_not_found", 404)

        parameters = request.get_json(silent=True)
        if not isinstance(parameters, dict):
            return error_response("Request body must be a JSON object.", "invalid_json", 400)
        operation = parameters.get("operation")
        if not isinstance(operation, str) or operation not in SUPPORTED_OPERATIONS:
            return error_response(
                "Operation must be grayscale, resize, or blur.",
                "invalid_operation",
                400,
            )
        try:
            validate_operation(operation, parameters)
        except ImageValidationError as exc:
            return error_response(str(exc), "invalid_parameters", 400)

        job_id = str(uuid.uuid4())
        output_filename = f"{job_id}.png"
        source_path = os.path.join(app.config["UPLOAD_FOLDER"], row["stored_filename"])
        output_path = os.path.join(app.config["PROCESSED_FOLDER"], output_filename)
        try:
            with database.database_connection(app.config["DATABASE"]) as connection:
                connection.execute(
                    """
                    INSERT INTO processing_jobs
                        (id, image_id, operation, processing_time, status, created_at,
                         output_filename)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        job_id,
                        image_id,
                        operation,
                        0,
                        "processing",
                        datetime.now(timezone.utc).isoformat(),
                        output_filename,
                    ),
                )
            started = time.perf_counter()
            output_width, output_height = process_image(
                source_path, output_path, operation, parameters
            )
            duration = time.perf_counter() - started
            with database.database_connection(app.config["DATABASE"]) as connection:
                connection.execute(
                    """
                    UPDATE processing_jobs
                    SET processing_time = ?, status = ?
                    WHERE id = ?
                    """,
                    (duration, "completed", job_id),
                )
        except (ImageValidationError, OSError, ValueError):
            app.logger.exception("Image processing failed for job %s.", job_id)
            with database.database_connection(app.config["DATABASE"]) as connection:
                connection.execute(
                    """
                    UPDATE processing_jobs
                    SET processing_time = ?, status = ?
                    WHERE id = ?
                    """,
                    (time.perf_counter() - started, "failed", job_id),
                )
            return error_response("Image processing failed.", "processing_failed", 500)
        except sqlite3.Error:
            app.logger.exception("Database error while processing image.")
            return error_response("Could not record processing details.", "database_error", 500)

        return jsonify(
            {
                "success": True,
                "data": {
                    "image_id": image_id,
                    "output_image_id": job_id,
                    "operation": operation,
                    "width": output_width,
                    "height": output_height,
                    "processing_time": duration,
                    "status": "completed",
                },
            }
        ), 200

    @app.get("/api/images/<image_id>/download")
    def download_processed_image(image_id):
        try:
            with database.database_connection(app.config["DATABASE"]) as connection:
                image = connection.execute(
                    "SELECT id FROM images WHERE id = ?", (image_id,)
                ).fetchone()
                if image is None:
                    return error_response("Image was not found.", "image_not_found", 404)
                job = connection.execute(
                    """
                    SELECT output_filename FROM processing_jobs
                    WHERE image_id = ? AND status = 'completed'
                    ORDER BY created_at DESC LIMIT 1
                    """,
                    (image_id,),
                ).fetchone()
        except sqlite3.Error:
            app.logger.exception("Database error while locating processed image.")
            return error_response("Could not locate the processed image.", "database_error", 500)
        if job is None:
            return error_response(
                "No processed image is available for this image.",
                "processed_image_not_found",
                404,
            )

        output_path = os.path.join(app.config["PROCESSED_FOLDER"], job["output_filename"])
        if not os.path.isfile(output_path):
            app.logger.error("Processed image file is missing: %s", output_path)
            return error_response(
                "The processed image file is unavailable.",
                "processed_file_missing",
                404,
            )
        return send_file(output_path, mimetype="image/png", as_attachment=True)

    @app.get("/api/health")
    def health():
        try:
            with database.database_connection(app.config["DATABASE"]) as connection:
                connection.execute("SELECT 1").fetchone()
        except sqlite3.Error:
            app.logger.exception("Health check database connectivity failure.")
            return jsonify(
                {
                    "success": False,
                    "data": {"status": "unhealthy", "database": "unavailable"},
                }
            ), 503
        return jsonify(
            {
                "success": True,
                "data": {"status": "healthy", "database": "connected"},
            }
        )

    @app.post("/api/workload/cpu")
    def run_cpu_workload():
        parameters = request.get_json(silent=True)
        if not isinstance(parameters, dict):
            return error_response("Request body must be a JSON object.", "invalid_json", 400)
        image_id = parameters.get("image_id")
        iterations = parameters.get("iterations", 3)
        workers = parameters.get("workers", 1)
        for field, value, minimum, maximum in (
            ("iterations", iterations, 1, 10),
            ("workers", workers, 1, 4),
        ):
            if (
                isinstance(value, bool)
                or not isinstance(value, int)
                or value < minimum
                or value > maximum
            ):
                return error_response(
                    f"{field} must be an integer from {minimum} to {maximum}.",
                    "invalid_workload_parameters",
                    400,
                )
        if not isinstance(image_id, str) or not image_id:
            return error_response(
                "image_id must identify an uploaded image.",
                "invalid_workload_parameters",
                400,
            )

        try:
            row = image_record(image_id)
        except sqlite3.Error:
            app.logger.exception("Database error while retrieving workload image.")
            return error_response("Could not retrieve the image.", "database_error", 500)
        if row is None:
            return error_response("Image was not found.", "image_not_found", 404)

        source_path = os.path.join(app.config["UPLOAD_FOLDER"], row["stored_filename"])
        started = time.perf_counter()
        try:
            result = workload_manager.run(
                source_path,
                row["width"],
                row["height"],
                iterations,
                workers,
            )
            result["total_duration"] = time.perf_counter() - started
            with database.database_connection(app.config["DATABASE"]) as connection:
                connection.execute(
                    """
                    INSERT INTO workload_runs
                        (id, image_id, iterations, workers, total_duration,
                         completed_jobs, status, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        result["id"],
                        image_id,
                        result["iterations"],
                        result["workers"],
                        result["total_duration"],
                        result["completed_jobs"],
                        result["status"],
                        datetime.now(timezone.utc).isoformat(),
                    ),
                )
        except sqlite3.Error:
            app.logger.exception("Database error while recording workload run.")
            return error_response("Could not record workload details.", "database_error", 500)
        except Exception:
            app.logger.exception("CPU workload failed.")
            return error_response("CPU workload failed.", "workload_failed", 500)

        if result["status"] == "failed":
            app.logger.error("CPU workload %s failed during image processing.", result["id"])
            return error_response("CPU workload failed.", "workload_failed", 500)
        return jsonify({"success": True, "data": result})

    @app.post("/api/workload/stop")
    def stop_workloads():
        stopped_ids = workload_manager.stop_all()
        return jsonify(
            {
                "success": True,
                "data": {
                    "stopped": bool(stopped_ids),
                    "workload_ids": stopped_ids,
                    "message": (
                        "Stop requested for active workloads."
                        if stopped_ids
                        else "No active workloads."
                    ),
                },
            }
        )

    return app


app = create_app()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, threaded=True)
