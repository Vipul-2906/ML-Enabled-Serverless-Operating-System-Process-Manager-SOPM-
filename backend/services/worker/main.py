"""Execute registered functions in a preloaded worker process."""

import math
from time import monotonic

from flask import Flask, jsonify, request
from waitress import serve

from common import (
    ApiError, MAX_RESULT_BYTES, configure_api, enabled_catalog, json_object, json_size,
    require_internal, require_secret, validate_function, validate_payload, validate_steps,
)
from functions import api_integrations, data_processing, math_compute, text_analysis, utilities

app = Flask(__name__)
configure_api(app)
INTERNAL_TOKEN = require_secret("SOPM_INTERNAL_TOKEN")
MODULES = {
    "api_integrations": api_integrations,
    "data_processing": data_processing,
    "math_compute": math_compute,
    "text_analysis": text_analysis,
    "utilities": utilities,
}
FUNCTIONS = {
    item["name"]: getattr(MODULES[category], item["name"])
    for category, items in enabled_catalog().items() for item in items
}


@app.before_request
def authenticate():
    if request.path != "/health":
        require_internal(INTERNAL_TOKEN)


@app.get("/health")
def health():
    return jsonify(status="healthy", functions_loaded=len(FUNCTIONS))


def json_result(value):
    """Represent missing pandas values as JSON null."""
    if isinstance(value, dict):
        return {str(key): json_result(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [json_result(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


@app.post("/execute")
def execute():
    data = json_object()
    steps = data.get("steps")
    payload = validate_payload(data.get("payload", {}))
    if isinstance(steps, list) and len(steps) == 1 and isinstance(steps[0], dict) and steps[0].keys() == {"function_name"}:
        validate_function(steps[0]["function_name"], FUNCTIONS)
    else:
        validate_steps(steps, FUNCTIONS)

    started = monotonic()
    results = []
    previous = {}
    for index, step in enumerate(steps):
        name = step["function_name"]
        inputs = {**(payload if index == 0 else {}), **step.get("payload", {})}
        for target, source in step.get("from_previous", {}).items():
            if source not in previous:
                return jsonify(error=f"Step {index + 1} cannot find previous result field {source!r}"), 422
            inputs[target] = previous[source]
        try:
            validate_payload(inputs)
            result = json_result(FUNCTIONS[name](inputs))
            entry = {"function_name": name, "result": result}
            results.append(entry)
            if json_size(results) > MAX_RESULT_BYTES:
                return jsonify(error="Execution output exceeds 256 KiB", function_name=name), 422
        except ApiError as error:
            return jsonify(error=str(error), function_name=name), 422
        except Exception:
            app.logger.exception("Execution failed for %s", name)
            return jsonify(error="Function could not process the input", function_name=name), 422
        if result.get("success") is False:
            return jsonify(error=result.get("error", "Function failed"), function_name=name), 422
        previous = result

    duration = round((monotonic() - started) * 1000, 2)
    if len(steps) == 1:
        return jsonify(**results[0], execution_time_ms=duration)
    output = {"result": previous, "steps": results, "execution_time_ms": duration}
    if json_size(output) > MAX_RESULT_BYTES:
        return jsonify(error="Execution output exceeds 256 KiB"), 422
    return jsonify(output)


if __name__ == "__main__":
    # Preload the local language profile before advertising health.
    text_analysis.language_detector({"text": "The language model is ready for incoming text."})
    serve(app, host="0.0.0.0", port=8080, threads=2, max_request_body_size=64 * 1024)
