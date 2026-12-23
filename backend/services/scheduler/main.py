"""Persist jobs and dispatch them to warm workers using time-limited claims."""

import json
import logging
import os
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from threading import Thread

import psycopg2
import requests
from flask import Flask, g, jsonify, request
from psycopg2.extras import Json, RealDictCursor
from waitress import serve

from common import (
    ApiError, JOB_STATUSES, configure_api, enabled_catalog, json_bytes, json_object, json_size,
    require_internal, require_secret, validate_function, validate_payload, validate_steps,
)

app = Flask(__name__)
configure_api(app)
logging.basicConfig(level=logging.INFO)
INTERNAL_TOKEN = require_secret("SOPM_INTERNAL_TOKEN")
DB_PASSWORD = require_secret("POSTGRES_PASSWORD")
WORKER = os.getenv("SOPM_WORKER_URL", "http://worker:8080").rstrip("/")
FUNCTIONS = {item["name"] for group in enabled_catalog().values() for item in group}
MAX_OPEN_JOBS = 10
MAX_WORKFLOWS = 30
MAX_ATTEMPTS = 3
dispatcher = None


@contextmanager
def database():
    connection = psycopg2.connect(
        host=os.getenv("POSTGRES_HOST", "postgres"),
        port=os.getenv("POSTGRES_PORT", "5432"),
        dbname=os.getenv("POSTGRES_DB", "sopm"),
        user=os.getenv("POSTGRES_USER", "sopm"),
        password=DB_PASSWORD,
        connect_timeout=3,
        options="-c timezone=UTC -c statement_timeout=4000",
    )
    try:
        with connection, connection.cursor(cursor_factory=RealDictCursor) as cursor:
            yield cursor
    finally:
        connection.close()


def migrate():
    for attempt in range(20):
        try:
            with database() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(77842)")
                cursor.execute(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))
            return
        except psycopg2.OperationalError:
            if attempt == 19:
                raise
            app.logger.info("Waiting for PostgreSQL to initialize")
            time.sleep(2)


@app.before_request
def authenticate():
    if request.path in ("/health", "/ready"):
        return
    require_internal(INTERNAL_TOKEN)
    g.owner = request.headers.get("X-SOPM-Owner", "")
    if not g.owner:
        raise ApiError("Owner is required", 401)


@app.errorhandler(psycopg2.Error)
def database_error(error):
    app.logger.error("Database operation failed: %s", type(error).__name__)
    return jsonify(error="Database unavailable"), 503


@app.get("/health")
def health():
    return jsonify(status="healthy")


@app.get("/ready")
def ready():
    if dispatcher is None or not dispatcher.is_alive():
        raise ApiError("Dispatcher unavailable", 503)
    with database() as cursor:
        cursor.execute("SELECT 1")
    try:
        response = requests.get(f"{WORKER}/health", timeout=1, allow_redirects=False)
        if response.status_code == 200:
            return jsonify(status="ready")
    except requests.RequestException:
        pass
    raise ApiError("Worker unavailable", 503)


def lock_owner(cursor):
    # Serialize quota checks for the same owner without locking other owners.
    cursor.execute("SELECT pg_advisory_xact_lock(77843, hashtext(%s))", (g.owner,))


def enqueue(cursor, name, payload, steps, workflow_id=None):
    lock_owner(cursor)
    cursor.execute(
        "SELECT COUNT(*) AS total FROM jobs WHERE owner = %s AND status IN ('pending', 'running')",
        (g.owner,),
    )
    if cursor.fetchone()["total"] >= MAX_OPEN_JOBS:
        raise ApiError("Active job limit reached. Wait for a job to finish.", 429)
    cursor.execute(
        """INSERT INTO jobs (owner, function_name, payload, steps, workflow_id, status, created_at)
           VALUES (%s, %s, %s, %s, %s, 'pending', NOW() AT TIME ZONE 'UTC')
           RETURNING id""",
        (g.owner, name, Json(payload), Json(steps), workflow_id),
    )
    return jsonify(job_id=cursor.fetchone()["id"], status="queued", function_name=name), 201


@app.post("/submit")
def submit_job():
    data = json_object()
    name = validate_function(data.get("function_name"), FUNCTIONS)
    payload = validate_payload(data.get("payload", {}))
    with database() as cursor:
        return enqueue(cursor, name, payload, [{"function_name": name}])


def serialize_job(row):
    row["job_id"] = row.pop("id")
    for key in ("created_at", "started_at", "completed_at"):
        value = row.get(key)
        if value:
            row[key] = value.isoformat() if value.tzinfo else value.isoformat() + "Z"
    if row.get("result") is not None:
        row["result"] = json.loads(row["result"])
    return row


@app.get("/status/<int:job_id>")
def status(job_id):
    if job_id > 2_147_483_647:
        raise ApiError("Job not found", 404)
    with database() as cursor:
        cursor.execute(
            """SELECT id, function_name, status, result, execution_time_ms, workflow_id,
                      attempts, created_at, started_at, completed_at
               FROM jobs WHERE id = %s AND owner = %s""",
            (job_id, g.owner),
        )
        row = cursor.fetchone()
    if row is None:
        raise ApiError("Job not found", 404)
    return jsonify(serialize_job(row))


@app.get("/jobs")
def jobs():
    limit = request.args.get("limit", "25")
    status_filter = request.args.get("status")
    if len(limit) > 3 or not limit.isascii() or not limit.isdecimal() or not 1 <= int(limit) <= 100:
        raise ApiError("limit must be between 1 and 100")
    if status_filter is not None and status_filter not in JOB_STATUSES:
        raise ApiError("Invalid status filter")
    with database() as cursor:
        cursor.execute(
            """SELECT id, function_name, status, execution_time_ms, created_at
               FROM jobs WHERE owner = %s AND (%s::text IS NULL OR status = %s)
               ORDER BY id DESC LIMIT %s""",
            (g.owner, status_filter, status_filter, int(limit)),
        )
        rows = [serialize_job(row) for row in cursor.fetchall()]
    return jsonify(total=len(rows), jobs=rows)


@app.get("/stats")
def stats():
    with database() as cursor:
        cursor.execute(
            """SELECT status, COUNT(*) AS total, SUM(execution_time_ms) AS total_ms
               FROM jobs WHERE owner = %s GROUP BY status""",
            (g.owner,),
        )
        counts = {state: 0 for state in JOB_STATUSES}
        average = None
        for row in cursor.fetchall():
            counts[row["status"]] = row["total"]
            if row["status"] == "completed":
                average = round(row["total_ms"] / row["total"], 2)
        cursor.execute("SELECT COUNT(*) AS total FROM workflows WHERE owner = %s", (g.owner,))
        workflow_count = cursor.fetchone()["total"]
    return jsonify(status_counts=counts, average_execution_time_ms=average, workflows=workflow_count)


@app.route("/workflows", methods=["GET", "POST"])
def workflows():
    if request.method == "GET":
        with database() as cursor:
            cursor.execute(
                "SELECT id, name, created_at FROM workflows WHERE owner = %s ORDER BY created_at DESC",
                (g.owner,),
            )
            return jsonify(functions=cursor.fetchall())
    data = json_object()
    if data.keys() - {"name", "steps"}:
        raise ApiError("Workflows accept only name and steps")
    name = data.get("name")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100 or not name.isprintable():
        raise ApiError("name must contain 1 to 100 printable characters")
    json_size(name)
    steps = validate_steps(data.get("steps"), FUNCTIONS)
    try:
        with database() as cursor:
            lock_owner(cursor)
            cursor.execute("SELECT COUNT(*) AS total FROM workflows WHERE owner = %s", (g.owner,))
            if cursor.fetchone()["total"] >= MAX_WORKFLOWS:
                raise ApiError("Workflow limit reached", 429)
            cursor.execute(
                """INSERT INTO workflows (owner, name, steps) VALUES (%s, %s, %s)
                   RETURNING id, name, steps, created_at""",
                (g.owner, name.strip(), Json(steps)),
            )
            row = cursor.fetchone()
    except psycopg2.errors.UniqueViolation as error:
        raise ApiError("A workflow already has that name", 409) from error
    return jsonify(row), 201


def load_workflow(cursor, workflow_id):
    cursor.execute(
        "SELECT id, name, steps, created_at FROM workflows WHERE id = %s AND owner = %s",
        (str(workflow_id), g.owner),
    )
    row = cursor.fetchone()
    if row is None:
        raise ApiError("Workflow not found", 404)
    return row


@app.route("/workflows/<uuid:workflow_id>", methods=["GET", "DELETE"])
def workflow(workflow_id):
    with database() as cursor:
        if request.method == "GET":
            return jsonify(load_workflow(cursor, workflow_id))
        cursor.execute(
            "DELETE FROM workflows WHERE id = %s AND owner = %s RETURNING id",
            (str(workflow_id), g.owner),
        )
        if cursor.fetchone() is None:
            raise ApiError("Workflow not found", 404)
    return jsonify(deleted=True)


@app.post("/workflows/<uuid:workflow_id>/execute")
def submit_workflow(workflow_id):
    payload = validate_payload(json_object().get("payload", {}))
    with database() as cursor:
        row = load_workflow(cursor, workflow_id)
        validate_steps(row["steps"], FUNCTIONS)
        return enqueue(cursor, row["name"], payload, row["steps"], str(workflow_id))


def claim():
    claim_id = str(uuid.uuid4())
    with database() as cursor:
        cursor.execute(
            """UPDATE jobs
               SET status = 'failed', result = %s, completed_at = NOW() AT TIME ZONE 'UTC',
                   claim_id = NULL, lease_until = NULL
               WHERE owner IS NOT NULL AND status = 'running'
                 AND lease_until <= NOW() AND attempts >= %s""",
            (json.dumps({"error": "Dispatcher stopped before execution could finish"}), MAX_ATTEMPTS),
        )
        cursor.execute(
            """WITH next_job AS (
                   SELECT id FROM jobs
                   WHERE owner IS NOT NULL AND attempts < %s
                     AND (status = 'pending' OR (status = 'running' AND lease_until <= NOW()))
                   ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED
               )
               UPDATE jobs AS job
               SET status = 'running', attempts = attempts + 1, claim_id = %s,
                   lease_until = NOW() + INTERVAL '45 seconds',
                   started_at = COALESCE(started_at, NOW())
               FROM next_job WHERE job.id = next_job.id
               RETURNING job.id, job.steps, job.payload, job.claim_id""",
            (MAX_ATTEMPTS, claim_id),
        )
        return cursor.fetchone()


def dispatch(job):
    started = time.monotonic()
    state = "failed"
    try:
        response = requests.post(
            f"{WORKER}/execute",
            headers={"X-SOPM-Internal": INTERNAL_TOKEN, "Content-Type": "application/json"},
            data=json_bytes({"steps": job["steps"], "payload": job["payload"]}),
            timeout=(2, 15), allow_redirects=False,
        )
        if response.status_code == 200:
            state = "completed"
            result = response.json()
        elif response.status_code == 422:
            result = response.json()
        else:
            result = {"error": "Execution service rejected the job"}
    except requests.RequestException:
        result = {"error": "Execution service unavailable or timed out"}
    elapsed = round((time.monotonic() - started) * 1000, 2)
    with database() as cursor:
        # A former dispatcher cannot overwrite a newer claim's result.
        cursor.execute(
            """UPDATE jobs SET status = %s, result = %s, execution_time_ms = %s,
                   completed_at = NOW() AT TIME ZONE 'UTC', claim_id = NULL, lease_until = NULL
               WHERE id = %s AND claim_id = %s""",
            (state, json.dumps(result, allow_nan=False), elapsed, job["id"], job["claim_id"]),
        )


def dispatch_forever():
    while True:
        try:
            job = claim()
            if job is None:
                time.sleep(0.3)
            else:
                dispatch(job)
        except Exception:
            app.logger.exception("Dispatch iteration failed")
            time.sleep(2)


if __name__ == "__main__":
    migrate()
    dispatcher = Thread(target=dispatch_forever, name="dispatcher", daemon=True)
    dispatcher.start()
    serve(app, host="0.0.0.0", port=8000, threads=8, max_request_body_size=64 * 1024)
