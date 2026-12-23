"""Shared API contracts for the gateway, scheduler, and warm workers."""

import hmac
import json
import os
from pathlib import Path

from flask import jsonify, request
from werkzeug.exceptions import HTTPException

PUBLIC_MODE = os.getenv("SOPM_PUBLIC_MODE") == "1"
MAX_REQUEST_BYTES = 64 * 1024
MAX_INPUT_BYTES = 24 * 1024
MAX_RESULT_BYTES = 256 * 1024
MAX_STEPS = 5
JOB_STATUSES = ("pending", "running", "completed", "failed")
CATALOG = json.loads(Path(__file__).with_name("catalog.json").read_text(encoding="utf-8"))
DEMO_CASES = json.loads(Path(__file__).with_name("demo_cases.json").read_text(encoding="utf-8"))
NETWORK_FUNCTIONS = {
    item["name"] for item in CATALOG["api_integrations"]
    if item["name"] != "url_shortener_info"
}
# These providers previously sent input over cleartext HTTP.
RETIRED_FUNCTIONS = {"ip_geolocation", "number_facts", "university_search"}


def enabled_catalog():
    network_enabled = not PUBLIC_MODE and os.getenv("SOPM_ENABLE_EXTERNAL_APIS") == "1"
    return {
        category: [
            item for item in items
            if item["name"] not in RETIRED_FUNCTIONS and item["name"] != "password_generator"
            and (network_enabled or item["name"] not in NETWORK_FUNCTIONS)
            and (not PUBLIC_MODE or item["name"] != "url_shortener_info")
        ]
        for category, items in CATALOG.items()
    }


class ApiError(Exception):
    def __init__(self, message, status=400, *, retry_after=None):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


def configure_api(app):
    app.config["MAX_CONTENT_LENGTH"] = MAX_REQUEST_BYTES
    app.json.ensure_ascii = False

    @app.errorhandler(ApiError)
    def api_error(error):
        headers = {"Retry-After": str(error.retry_after)} if error.retry_after is not None else {}
        return jsonify(error=str(error)), error.status, headers

    @app.errorhandler(HTTPException)
    def http_error(error):
        return jsonify(error=error.name), error.code

    @app.errorhandler(Exception)
    def unexpected_error(error):
        app.logger.exception("Unhandled service error")
        return jsonify(error="Internal service error"), 500


def service_url(name, default):
    address = os.getenv(f"SOPM_{name}_URL") or os.getenv(f"SOPM_{name}_ADDRESS") or default
    return (address if "://" in address else f"http://{address}").rstrip("/")


def require_secret(name):
    value = os.environ.get(name, "")
    if len(value) < 32 or not value.isascii() or any(char.isspace() for char in value):
        raise RuntimeError(f"{name} must contain at least 32 non-whitespace ASCII characters")
    return value


def require_internal(secret):
    supplied = request.headers.get("X-SOPM-Internal", "")
    if not hmac.compare_digest(supplied.encode(), secret.encode()):
        raise ApiError("Unauthorized", 401)


def json_object():
    try:
        data = request.get_json()
    except (RecursionError, ValueError) as error:
        raise ApiError("Expected valid JSON") from error
    if not isinstance(data, dict):
        raise ApiError("Expected a JSON object")
    json_bytes(data)
    return data


def json_bytes(value):
    pending = [(value, 0)]
    while pending:
        item, depth = pending.pop()
        if depth > 32:
            raise ApiError("JSON may contain at most 32 levels")
        if isinstance(item, str) and "\x00" in item:
            raise ApiError("JSON strings cannot contain null characters")
        if isinstance(item, dict):
            pending.extend((key, depth + 1) for key in item)
            pending.extend((entry, depth + 1) for entry in item.values())
        if isinstance(item, (list, tuple)):
            pending.extend((entry, depth + 1) for entry in item)
    try:
        return json.dumps(value, allow_nan=False, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError, RecursionError, UnicodeError) as error:
        raise ApiError("Expected valid JSON") from error


def json_size(value):
    return len(json_bytes(value))


def validate_payload(payload):
    if not isinstance(payload, dict):
        raise ApiError("payload must be a JSON object")
    if json_size(payload) > MAX_INPUT_BYTES:
        raise ApiError("payload exceeds 24 KiB", 413)
    return payload


def validate_function(name, functions):
    if not isinstance(name, str) or name not in functions:
        raise ApiError("Unknown or disabled function", 404)
    return name


def validate_steps(steps, functions):
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
        raise ApiError("A workflow must contain 1 to 5 steps")
    for index, step in enumerate(steps):
        if not isinstance(step, dict) or step.keys() - {"function_name", "payload", "from_previous"}:
            raise ApiError(f"Invalid workflow step {index + 1}")
        name = validate_function(step.get("function_name"), functions)
        if name in NETWORK_FUNCTIONS or name == "password_generator":
            raise ApiError("Workflows accept local, non-secret-producing functions")
        validate_payload(step.get("payload", {}))
        mapping = step.get("from_previous", {})
        if not isinstance(mapping, dict) or (index == 0 and mapping):
            raise ApiError("Only steps after the first may map previous result fields")
        for target, source in mapping.items():
            if not isinstance(source, str) or not 1 <= len(source) <= 80 or not 1 <= len(target) <= 80:
                raise ApiError("Mapped field names must contain 1 to 80 characters")
    if json_size(steps) > MAX_INPUT_BYTES:
        raise ApiError("Workflow steps exceed 24 KiB", 413)
    return steps
