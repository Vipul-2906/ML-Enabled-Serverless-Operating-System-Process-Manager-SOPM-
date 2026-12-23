"""Serve the dashboard and authenticate public API requests."""

import hmac
import json
import os
import re
from pathlib import Path

import requests
from flask import Flask, g, jsonify, request
from waitress import serve

from common import ApiError, configure_api, enabled_catalog, json_bytes, json_object, require_secret

app = Flask(__name__, static_folder=str(Path(__file__).resolve().parents[3] / "frontend"), static_url_path="/assets")
configure_api(app)
SCHEDULER = os.getenv("SOPM_SCHEDULER_URL", "http://scheduler:8000").rstrip("/")
INTERNAL_TOKEN = require_secret("SOPM_INTERNAL_TOKEN")
USER_TOKENS = {"demo": require_secret("SOPM_API_TOKEN")}
extra_tokens = json.loads(os.getenv("SOPM_API_TOKENS") or "{}")
if not isinstance(extra_tokens, dict) or "demo" in extra_tokens:
    raise RuntimeError("SOPM_API_TOKENS must map additional owner names to tokens")
for owner, token in extra_tokens.items():
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", owner):
        raise RuntimeError("Invalid owner name in SOPM_API_TOKENS")
    if not isinstance(token, str) or not re.fullmatch(r"[!-~]{32,}", token):
        raise RuntimeError("Additional API tokens must contain at least 32 printable ASCII characters")
    USER_TOKENS[owner] = token
if len(set(USER_TOKENS.values()) | {INTERNAL_TOKEN}) != len(USER_TOKENS) + 1:
    raise RuntimeError("API tokens and the internal token must be distinct")


@app.before_request
def authenticate():
    if not request.path.startswith("/api/"):
        return
    scheme, _, candidate = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() == "bearer":
        for owner, token in USER_TOKENS.items():
            if hmac.compare_digest(candidate.encode(), token.encode()):
                g.owner = owner
                return
    return jsonify(error="Enter a valid SOPM API token"), 401, {"WWW-Authenticate": "Bearer"}


@app.after_request
def response_headers(response):
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


def forward(path, *, body=None, params=None):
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
            return jsonify(response.json()), response.status_code
    except requests.Timeout as error:
        raise ApiError("Scheduler timed out", 504) from error
    except requests.RequestException as error:
        app.logger.warning("Scheduler unavailable: %s", type(error).__name__)
    raise ApiError("Scheduler unavailable", 503)


@app.get("/")
def dashboard():
    return app.send_static_file("dash.html")


@app.get("/health")
def health():
    return jsonify(status="healthy", service="gateway")


@app.get("/ready")
def ready():
    try:
        response = requests.get(f"{SCHEDULER}/ready", timeout=2, allow_redirects=False)
        if response.status_code == 200:
            return jsonify(status="ready")
    except requests.RequestException:
        pass
    return jsonify(status="unavailable"), 503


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
    serve(app, host="0.0.0.0", port=8080, threads=8, max_request_body_size=64 * 1024)
