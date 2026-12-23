"""Accept authenticated jobs and run them in a warm execution process."""

import os

from flask import Flask, jsonify, request
from waitress import serve

from common import (
    MAX_REQUEST_BYTES, configure_api, enabled_catalog, json_object, require_internal, require_secret,
)
from execution import ExecutionProcess

app = Flask(__name__)
configure_api(app)
INTERNAL_TOKEN = require_secret("SOPM_INTERNAL_TOKEN")
FUNCTION_COUNT = sum(len(group) for group in enabled_catalog().values())
executor = ExecutionProcess()


@app.before_request
def authenticate():
    if request.path != "/health":
        require_internal(INTERNAL_TOKEN)


@app.get("/health")
def health():
    return jsonify(status="healthy", functions_loaded=FUNCTION_COUNT)


@app.post("/execute")
def execute():
    status, result = executor.run(json_object())
    return jsonify(result), status


if __name__ == "__main__":
    executor.start()
    try:
        serve(
            app, host="0.0.0.0", port=int(os.getenv("PORT", "8080")), threads=4,
            connection_limit=24, channel_timeout=30, max_request_body_size=MAX_REQUEST_BYTES,
        )
    finally:
        executor.close()
