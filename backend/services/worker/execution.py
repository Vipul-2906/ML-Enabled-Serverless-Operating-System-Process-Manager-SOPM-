"""Keep one warm execution process and replace it after a hard deadline."""

import logging
import math
import multiprocessing
import sys
from threading import Lock
from time import monotonic

from common import (
    ApiError, DEMO_CASES, MAX_RESULT_BYTES, enabled_catalog, json_size,
    validate_function, validate_payload, validate_steps,
)

logger = logging.getLogger(__name__)
EXECUTION_SECONDS = 9
STARTUP_SECONDS = 12


def json_result(value):
    """Represent missing pandas values as JSON null."""
    if isinstance(value, dict):
        return {str(key): json_result(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [json_result(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def execute_steps(data, functions):
    steps = data.get("steps")
    payload = validate_payload(data.get("payload", {}))
    if isinstance(steps, list) and len(steps) == 1 and isinstance(steps[0], dict) and steps[0].keys() == {"function_name"}:
        validate_function(steps[0]["function_name"], functions)
    else:
        validate_steps(steps, functions)

    started = monotonic()
    results = []
    previous = {}
    for index, step in enumerate(steps):
        name = step["function_name"]
        inputs = {**(payload if index == 0 else {}), **step.get("payload", {})}
        for target, source in step.get("from_previous", {}).items():
            if source not in previous:
                raise ApiError(f"Step {index + 1} cannot find previous result field {source!r}", 422)
            inputs[target] = previous[source]
        try:
            validate_payload(inputs)
            result = json_result(functions[name](inputs))
            results.append({"function_name": name, "result": result})
            if json_size(results) > MAX_RESULT_BYTES:
                raise ApiError("Execution output exceeds 256 KiB")
        except ApiError as error:
            raise ApiError(str(error), 422) from error
        except MemoryError as error:
            raise ApiError("Function exceeded its memory allowance", 422) from error
        except Exception as error:
            logger.warning("Function %s failed: %s", name, type(error).__name__)
            raise ApiError("Function could not process the input", 422) from error
        if result.get("success") is False:
            raise ApiError(result.get("error", "Function failed"), 422)
        previous = result

    duration = round((monotonic() - started) * 1000, 2)
    if len(steps) == 1:
        output = {**results[0], "execution_time_ms": duration}
    else:
        output = {"result": previous, "steps": results, "execution_time_ms": duration}
    if json_size(output) > MAX_RESULT_BYTES:
        raise ApiError("Execution output exceeds 256 KiB", 422)
    return output


def execution_process(channel):
    """Load modules once inside the process that handles functional inputs."""
    from functions import api_integrations, data_processing, math_compute, text_analysis, utilities

    modules = {
        "api_integrations": api_integrations,
        "data_processing": data_processing,
        "math_compute": math_compute,
        "text_analysis": text_analysis,
        "utilities": utilities,
    }
    functions = {
        item["name"]: getattr(modules[category], item["name"])
        for category, items in enabled_catalog().items() for item in items
    }
    if sys.platform == "linux":
        import resource

        memory_limit = 384 * 1024 * 1024
        _, hard_limit = resource.getrlimit(resource.RLIMIT_AS)
        if hard_limit != resource.RLIM_INFINITY:
            memory_limit = min(memory_limit, hard_limit)
        resource.setrlimit(resource.RLIMIT_AS, (memory_limit, memory_limit))
    if not text_analysis.language_detector(DEMO_CASES["language"]["payload"]).get("success"):
        raise RuntimeError("Could not preload the language detector")
    channel.send(True)
    while True:
        try:
            data = channel.recv()
        except EOFError:
            return
        try:
            output = execute_steps(data, functions)
            channel.send((200, output))
        except ApiError as error:
            channel.send((error.status, {"error": str(error)[:300]}))
        except MemoryError:
            channel.send((422, {"error": "Function exceeded its memory allowance"}))


class ExecutionProcess:
    """Keep blocked or crashed functions inside a restartable process."""

    def __init__(self):
        self.context = multiprocessing.get_context("spawn")
        self.lock = Lock()
        self.process = None
        self.channel = None

    def start(self):
        if self.process is not None and self.process.is_alive():
            return
        self.close()
        channel, child_channel = self.context.Pipe()
        process = self.context.Process(target=execution_process, args=(child_channel,), daemon=True)
        try:
            process.start()
        except OSError:
            channel.close()
            raise
        finally:
            child_channel.close()
        self.process = process
        self.channel = channel
        try:
            if not channel.poll(STARTUP_SECONDS) or channel.recv() is not True:
                raise ApiError("The execution process could not start", 503)
        except (ApiError, EOFError, OSError) as error:
            self.close()
            raise ApiError("The execution process could not start", 503) from error

    def close(self):
        if self.channel is not None:
            self.channel.close()
            self.channel = None
        if self.process is not None:
            if self.process.is_alive():
                self.process.terminate()
                self.process.join(timeout=1)
                if self.process.is_alive():
                    self.process.kill()
            self.process.join(timeout=1)
            if not self.process.is_alive():
                self.process.close()
            self.process = None

    def run(self, data):
        if not self.lock.acquire(blocking=False):
            raise ApiError("The execution service is busy", 503)
        try:
            self.start()
            self.channel.send(data)
            if not self.channel.poll(EXECUTION_SECONDS):
                self.close()
                raise ApiError("Function exceeded its execution deadline", 422)
            return self.channel.recv()
        except (EOFError, OSError) as error:
            self.close()
            raise ApiError("The execution process stopped", 503) from error
        finally:
            self.lock.release()
