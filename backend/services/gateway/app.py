"""Serve the dashboard and forward owner-scoped calls to the scheduler."""

import os
from pathlib import Path
from threading import BoundedSemaphore
from uuid import uuid4

import requests
from flask import Flask, g, jsonify, request, session
from waitress import serve

from auth import configure_auth
from common import (
    ApiError, DEMO_CASES, MAX_REQUEST_BYTES, PUBLIC_MODE, configure_api,
    enabled_catalog, json_bytes, json_object, require_secret, service_url,
)

app = Flask(__name__, static_folder=str(Path(__file__).resolve().parents[3] / "frontend"), static_url_path="/assets")
configure_api(app)
SCHEDULER = service_url("SCHEDULER", "scheduler:8000")
INTERNAL_TOKEN = require_secret("SOPM_INTERNAL_TOKEN")
configure_auth(app, INTERNAL_TOKEN)
upstream_slots = BoundedSemaphore(6)


@app.after_request
def response_headers(response):
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if PUBLIC_MODE:
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    if request.path.startswith(("/api/", "/auth/")):
        response.headers["Cache-Control"] = "no-store"
    return response


def forward(path, *, body=None, params=None):
    if not upstream_slots.acquire(blocking=False):
        return jsonify(error="The service is busy. Try again shortly."), 503, {"Retry-After": "3"}
    try:
        response = requests.request(
            request.method, f"{SCHEDULER}{path}",
            headers={
                "X-SOPM-Internal": INTERNAL_TOKEN, "X-SOPM-Owner": g.owner,
                "Content-Type": "application/json",
            },
            data=json_bytes(body) if body is not None else None,
            params=params, timeout=(2, 5), allow_redirects=False,
        )
        if 200 <= response.status_code < 300 or 400 <= response.status_code < 500:
            headers = {}
            if response.status_code == 429:
                headers["Retry-After"] = response.headers.get("Retry-After", "60")
            return jsonify(response.json()), response.status_code, headers
    except requests.Timeout as error:
        raise ApiError("Scheduler timed out. Try again shortly.", 504) from error
    except requests.RequestException as error:
        app.logger.warning("Scheduler unavailable: %s", type(error).__name__)
    finally:
        upstream_slots.release()
    raise ApiError("Scheduler unavailable. Try again shortly.", 503)


@app.get("/")
def dashboard():
    return app.send_static_file("dash.html")


@app.get("/health")
def health():
    return jsonify(status="healthy", service="gateway")


@app.get("/ready")
def ready():
    try:
        response = requests.get(f"{SCHEDULER}/ready", timeout=3, allow_redirects=False)
        if response.status_code == 200:
            return jsonify(status="ready")
    except requests.RequestException:
        pass
    return jsonify(status="unavailable"), 503


if PUBLIC_MODE:
    @app.get("/api/demo/cases")
    def demo_cases():
        return jsonify(cases=[{"id": key, **case} for key, case in DEMO_CASES.items()])

    @app.post("/api/demo/jobs/<case_id>")
    def submit_demo(case_id):
        if case_id not in DEMO_CASES:
            raise ApiError("Demo case not found", 404)
        if request.get_data(cache=False):
            raise ApiError("Demo cases use their published input")
        g.owner = session.get("guest") or f"guest-{uuid4().hex}"
        response = forward(f"/demo/{case_id}")
        if response[1] == 201:
            session["guest"] = g.owner
        return response

    @app.get("/api/demo/jobs/<int:job_id>")
    def demo_status(job_id):
        return forward(f"/status/{job_id}")


@app.get("/api/functions")
def list_functions():
    categories = enabled_catalog()
    return jsonify(
        categories=categories, type="pre-loaded",
        total_functions=sum(len(items) for items in categories.values()),
    )


@app.post("/api/execute")
def submit_job():
    return forward("/submit", body=json_object())


@app.get("/api/status/<int:job_id>")
def get_status(job_id):
    return forward(f"/status/{job_id}")


@app.get("/api/jobs")
def list_jobs():
    return forward("/jobs", params=request.args)


@app.get("/api/stats")
def get_stats():
    return forward("/stats")


@app.route("/api/user-functions", methods=["GET", "POST"])
def workflows():
    return forward("/workflows", body=json_object() if request.method == "POST" else None)


@app.route("/api/user-functions/<uuid:workflow_id>", methods=["GET", "DELETE"])
def workflow(workflow_id):
    return forward(f"/workflows/{workflow_id}")


@app.post("/api/user-functions/<uuid:workflow_id>/execute")
def submit_workflow(workflow_id):
    return forward(f"/workflows/{workflow_id}/execute", body=json_object())


if __name__ == "__main__":
    serve(
        app, host="0.0.0.0", port=int(os.getenv("PORT", "8080")), threads=8,
        connection_limit=96, channel_timeout=20, max_request_body_size=MAX_REQUEST_BYTES,
    )
