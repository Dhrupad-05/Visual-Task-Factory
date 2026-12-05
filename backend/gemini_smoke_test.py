"""One-request, local Gemini smoke test for scene-100-reading.

Run from the backend directory with its virtual environment active. This script
does not create experiment records, use the evaluation cache, or retry calls.
"""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
import time

from vtf.api import resolve_data_dir
from vtf.eval.adapters import GoogleAdapter, ProviderCallError, _sanitize_diagnostic, format_prompt
from vtf.eval.experiments import ExperimentService
from vtf.eval.schemas import ExperimentRequest, ModelSelection, TaskSelection
from vtf.eval.storage import ExperimentStore


TASK_ID = "scene-100-reading"
MODEL_ID = "gemini-2.5-flash"
SAFE_RESPONSE_HEADERS = (
    "server",
    "via",
    "content-type",
    "x-google-gfe-request-trace",
    "x-google-request-id",
    "x-goog-request-id",
    "x-guploader-uploadid",
)
PROXY_ENV_NAMES = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")


def _print_transport_diagnostics(headers: dict[str, str], proxy_names: list[str]) -> None:
    print(f"Proxy environment: {'configured (' + ', '.join(proxy_names) + ')' if proxy_names else 'not configured'}")
    for name in SAFE_RESPONSE_HEADERS:
        value = headers.get(name)
        if value:
            print(f"Response header {name}: {_sanitize_diagnostic(value, limit=180)}")


def main() -> int:
    key_available = bool(os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY"))
    print(f"API key available: {'yes' if key_available else 'no'}")
    print(f"Model ID: {MODEL_ID}")
    proxy_names = [name for name in PROXY_ENV_NAMES if os.environ.get(name)]
    print(f"HTTPX proxy behavior: environment proxies are {'enabled' if proxy_names else 'not configured'} (trust_env default)")
    if not key_available:
        print("Failure: set GOOGLE_API_KEY or GEMINI_API_KEY in this PowerShell session.")
        return 2

    try:
        data_dir, _ = resolve_data_dir()
        request = ExperimentRequest(
            models=[ModelSelection(provider="google", model=MODEL_ID)],
            task_selection=TaskSelection(mode="ids", task_ids=[TASK_ID]),
            max_spend_usd=1.0,
            max_retries=0,
        )
        # _resolve is the same dataset/task/image resolution used by experiments.
        # The temporary store is required by the service constructor but is not
        # written by _resolve and is removed when this block exits.
        with tempfile.TemporaryDirectory(prefix="vtf-gemini-smoke-") as temp_dir:
            service = ExperimentService(
                data_dir=data_dir,
                store=ExperimentStore(Path(temp_dir) / "unused-store"),
            )
            tasks, _, _ = service._resolve(request)
            if len(tasks) != 1 or tasks[0].task_id != TASK_ID:
                raise RuntimeError("task resolver did not return exactly the requested task")
            task = tasks[0]
            if task.image_path.suffix.lower() != ".png" or not task.image_path.is_file():
                raise RuntimeError("the selected task PNG image is unavailable")

            adapter = GoogleAdapter(model=MODEL_ID)
            statuses: list[int] = []
            diagnostic_headers: dict[str, str] = {}

            def capture_response(response) -> None:
                statuses.append(response.status_code)
                for name in SAFE_RESPONSE_HEADERS:
                    value = response.headers.get(name)
                    if value:
                        diagnostic_headers[name] = value

            adapter.client.event_hooks["response"].append(capture_response)
            started = time.perf_counter()
            try:
                # Direct adapter invocation performs one HTTP request and has no
                # runner retry loop.
                result = adapter.ask_structured(task.image_path, format_prompt(task.question))
            except ProviderCallError as exc:
                elapsed_ms = round((time.perf_counter() - started) * 1000)
                status = exc.status_code if exc.status_code is not None else (statuses[-1] if statuses else "unavailable")
                print(f"HTTP status: {status}")
                _print_transport_diagnostics(diagnostic_headers, proxy_names)
                print(f"Provider error code: {exc.provider_code or 'unavailable'}")
                message = exc.provider_message or "provider returned no diagnostic message"
                print(f"Provider error message: {_sanitize_diagnostic(message, limit=500)}")
                print(f"Latency: {elapsed_ms} ms")
                return 1
            finally:
                adapter.client.close()

            elapsed_ms = result.latency_ms if result.latency_ms is not None else round((time.perf_counter() - started) * 1000)
            status = statuses[-1] if statuses else "unavailable"
            print(f"HTTP status: {status}")
            _print_transport_diagnostics(diagnostic_headers, proxy_names)
            print(f"Response: {_sanitize_diagnostic(result.text, limit=1000)}")
            print(f"Latency: {elapsed_ms} ms")
            return 0
    except Exception:
        # Do not print arbitrary exception text: it can contain sensitive paths
        # or provider details not passed through the adapter sanitizer.
        print("Failure: local task setup or smoke-test execution failed.")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
