import sqlite3
from contextlib import contextmanager


def connect(database_path):
    connection = sqlite3.connect(database_path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


@contextmanager
def database_connection(database_path):
    connection = connect(database_path)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize_database(database_path):
    with database_connection(database_path) as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS images (
                id TEXT PRIMARY KEY,
                original_filename TEXT NOT NULL,
                stored_filename TEXT NOT NULL,
                width INTEGER NOT NULL,
                height INTEGER NOT NULL,
                file_size INTEGER NOT NULL,
                upload_timestamp TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS processing_jobs (
                id TEXT PRIMARY KEY,
                image_id TEXT NOT NULL,
                operation TEXT NOT NULL,
                processing_time REAL NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                output_filename TEXT,
                FOREIGN KEY (image_id) REFERENCES images(id)
            );

            CREATE TABLE IF NOT EXISTS workload_runs (
                id TEXT PRIMARY KEY,
                image_id TEXT NOT NULL,
                iterations INTEGER NOT NULL,
                workers INTEGER NOT NULL,
                total_duration REAL NOT NULL,
                completed_jobs INTEGER NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (image_id) REFERENCES images(id)
            );
            """
        )

        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(processing_jobs)")
        }
        if "output_filename" not in columns:
            connection.execute(
                "ALTER TABLE processing_jobs ADD COLUMN output_filename TEXT"
            )
