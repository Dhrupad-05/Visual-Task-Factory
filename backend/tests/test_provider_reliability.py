import asyncio
import base64
import json
from pathlib import Path
import threading
import time

import httpx
import pytest

from vtf.eval.adapters import (
    AnthropicAdapter,
    AuthenticationError,
    GoogleAdapter,
    GroqAdapter,
    InvalidModelError,
    InvalidRequestError,
    MalformedResponseError,
    MockModelAdapter,
    OpenAIAdapter,
    ProviderResponse,
    ProviderTimeoutError,
    RateLimitError,
    TransientProviderError,
    UnsupportedImageError,
    build_real_adapter,
    validate_provider_model,
)
from vtf.eval.budget import Budget
from vtf.eval.cache import DiskCache
from vtf.eval.runner import EvaluationRunner, evaluate_multiple
from vtf.schemas import Task


def _task(image: Path, task_id: str, question: str = "What value?") -> Task:
    return Task(
        task_id=task_id,
        image_path=image,
        scene_id="s",
        skill="reading",
        subskill="exact_value",
        question=question,
        answer_type="numeric",
        reference_answer=42.0,
        tolerance=0.5,
    )


@pytest.mark.parametrize(
    ("adapter_type", "model", "payload_factory", "response", "expected_usage"),
    [
        (OpenAIAdapter, "gpt-4o-mini", lambda b64: {"choices": [{"message": {"content": "Answer: 42"}}], "usage": {"prompt_tokens": 7, "completion_tokens": 2}}, {"prompt_tokens": 7, "completion_tokens": 2}, (7, 2)),
        (AnthropicAdapter, "claude-3-5-haiku-latest", lambda b64: {"content": [{"type": "text", "text": "Answer: 42"}], "usage": {"input_tokens": 8, "output_tokens": 3}}, {"input_tokens": 8, "output_tokens": 3}, (8, 3)),
        (GoogleAdapter, "gemini-2.0-flash", lambda b64: {"candidates": [{"content": {"parts": [{"text": "Answer: 42"}]}}], "usageMetadata": {"promptTokenCount": 9, "candidatesTokenCount": 4}}, {"promptTokenCount": 9, "candidatesTokenCount": 4}, (9, 4)),
        (GroqAdapter, "qwen/qwen3.8-27b", lambda b64: {"choices": [{"message": {"content": "Answer: 42"}}], "usage": {"prompt_tokens": 10, "completion_tokens": 5}}, {"prompt_tokens": 10, "completion_tokens": 5}, (10, 5)),
    ],
)
def test_provider_payload_image_usage_and_structured_metadata(
    adapter_type, model, payload_factory, response, expected_usage, tmp_path: Path
) -> None:
    image = tmp_path / "chart.png"
    image.write_bytes(b"fake-png")
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["payload"] = __import__("json").loads(request.content)
        return httpx.Response(200, json=payload_factory(""))

    adapter = adapter_type(model=model, api_key="test-secret", transport=httpx.MockTransport(handler))
    result = adapter.ask_structured(image, "Question")
    payload = seen["payload"]
    if adapter_type is OpenAIAdapter:
        image_data = payload["messages"][0]["content"][1]["image_url"]["url"].split(",", 1)[1]
    elif adapter_type is AnthropicAdapter:
        image_data = payload["messages"][0]["content"][0]["source"]["data"]
    elif adapter_type is GoogleAdapter:
        image_data = payload["contents"][0]["parts"][1]["inline_data"]["data"]
    else:
        image_data = payload["messages"][0]["content"][1]["image_url"]["url"].split(",", 1)[1]
    assert base64.b64decode(image_data) == b"fake-png"
    assert result.text == "Answer: 42"
    assert (result.input_tokens, result.output_tokens) == expected_usage
    assert result.provider == adapter.provider
    assert result.model == model
    assert result.latency_ms is not None


def test_google_adapter_uses_generate_content_url_and_rest_request_shape(tmp_path: Path) -> None:
    image = tmp_path / "scene.png"
    image.write_bytes(b"actual-png-bytes")
    observed: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        observed["method"] = request.method
        observed["url"] = str(request.url)
        observed["content_type"] = request.headers.get("content-type")
        observed["api_key_header"] = request.headers.get("x-goog-api-key")
        observed["payload"] = json.loads(request.content)
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "Answer: 42"}]}}]})

    adapter = GoogleAdapter(
        model="gemini-2.5-flash",
        api_key="test-key",
        transport=httpx.MockTransport(handler),
    )
    try:
        response = adapter.ask_structured(image, "Question: What is shown?")
    finally:
        adapter.client.close()

    assert observed["method"] == "POST"
    assert observed["url"] == "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"
    assert observed["content_type"] == "application/json"
    assert observed["api_key_header"] == "test-key"
    payload = observed["payload"]
    assert payload == {
        "contents": [{"parts": [
            {"text": "Question: What is shown?"},
            {"inline_data": {"mime_type": "image/png", "data": base64.b64encode(b"actual-png-bytes").decode("ascii")}},
        ]}],
        "generationConfig": {"temperature": 0.0},
    }
    assert response.text == "Answer: 42"


def test_provider_model_capabilities_and_missing_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GOOGLE_API_KEY", "GEMINI_API_KEY", "GROQ_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert validate_provider_model("openai", "gpt-4o-mini").supports_image_input
    assert build_real_adapter("openai:gpt-4o-mini") is None
    assert validate_provider_model("groq", "qwen/qwen3.8-27b").supports_image_input
    assert build_real_adapter("groq:qwen/qwen3.8-27b") is None
    with pytest.raises(ValueError, match="unsupported provider"):
        validate_provider_model("other", "vision-model")
    with pytest.raises(ValueError, match="unsupported openai"):
        validate_provider_model("openai", "gpt-99-future")
    with pytest.raises(ValueError, match="unsupported groq"):
        validate_provider_model("groq", "qwen/unlisted-vision-model")
    with pytest.raises(ValueError, match="non-empty"):
        validate_provider_model("google", "")
    with pytest.raises(ValueError, match="unsupported"):
        build_real_adapter("anthropic:claude-invented")


def test_groq_adapter_uses_documented_image_url_request_and_structured_usage(tmp_path: Path) -> None:
    image = tmp_path / "groq.png"
    image.write_bytes(b"chart-png")
    observed = {}

    def handler(request: httpx.Request) -> httpx.Response:
        observed["url"] = str(request.url)
        observed["method"] = request.method
        observed["authorization"] = request.headers.get("authorization")
        observed["payload"] = json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "Answer: 42"}}], "usage": {"prompt_tokens": 2050, "completion_tokens": 3}}, headers={"x-request-id": "req-groq"})

    adapter = GroqAdapter(api_key="test-groq-key", transport=httpx.MockTransport(handler))
    try:
        result = adapter.ask_structured(image, "What value?")
    finally:
        adapter.client.close()
    assert observed["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert observed["method"] == "POST"
    assert observed["authorization"] == "Bearer test-groq-key"
    payload = observed["payload"]
    assert payload["model"] == "qwen/qwen3.8-27b"
    assert payload["messages"][0]["content"][0] == {"type": "text", "text": "What value?"}
    image_url = payload["messages"][0]["content"][1]["image_url"]["url"]
    assert image_url.startswith("data:image/png;base64,")
    assert base64.b64decode(image_url.split(",", 1)[1]) == b"chart-png"
    assert payload["max_completion_tokens"] == 256
    assert result.text == "Answer: 42"
    assert (result.input_tokens, result.output_tokens) == (2050, 3)
    assert result.request_id == "req-groq"
    assert result.latency_ms is not None


def test_groq_missing_key_and_provider_errors_are_safe(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="GROQ_API_KEY"):
        GroqAdapter()
    monkeypatch.setenv("GROQ_API_KEY", "configured-groq-key")
    assert isinstance(build_real_adapter("groq:qwen/qwen3.8-27b")[0], GroqAdapter)
    image = tmp_path / "groq.png"
    image.write_bytes(b"image")
    adapter = GroqAdapter(api_key="private-groq-key", transport=httpx.MockTransport(lambda request: httpx.Response(401, json={"error": {"code": "invalid_api_key", "message": "Bearer private-groq-key rejected"}})))
    with pytest.raises(AuthenticationError) as caught:
        adapter.ask(image, "Question")
    assert caught.value.status_code == 401
    assert "private-groq-key" not in str(caught.value)
    assert caught.value.provider_code == "invalid_api_key"
    adapter.client.close()


def test_groq_error_classification_uses_shared_retry_policy(tmp_path: Path) -> None:
    image = tmp_path / "groq-error.png"
    image.write_bytes(b"image")
    for status, expected, retryable in ((400, InvalidRequestError, False), (403, AuthenticationError, False), (429, RateLimitError, True), (500, Exception, True)):
        adapter = GroqAdapter(api_key="test", transport=httpx.MockTransport(lambda request, status=status: httpx.Response(status, json={"error": {"code": f"status_{status}", "message": "safe provider error"}})))
        with pytest.raises(expected) as caught:
            adapter.ask(image, "Question")
        assert caught.value.status_code == status
        assert caught.value.retryable is retryable
        assert "safe provider error" in str(caught.value)
        adapter.client.close()


def test_groq_token_estimate_is_task_specific_and_conservative() -> None:
    from vtf.eval.adapters import estimate_groq_call_cost_usd

    prompt = "Answer: <value>\nQuestion: Read chart"
    expected = ((len(prompt.encode("utf-8")) + 2048) * 0.80 + 256 * 4.00) / 1_000_000
    assert estimate_groq_call_cost_usd(prompt) == expected
    assert estimate_groq_call_cost_usd(prompt + " More text") > expected


@pytest.mark.parametrize(
    ("status", "body", "error_type"),
    [
        (401, {"error": {"message": "secret-token rejected"}}, AuthenticationError),
        (404, {"error": {"code": "model_not_found"}}, InvalidModelError),
        (400, {"error": {"message": "image input unsupported"}}, UnsupportedImageError),
        (400, {"error": {"message": "invalid temperature"}}, InvalidRequestError),
        (429, {"error": {"message": "rate"}}, RateLimitError),
        (503, {"error": {"message": "temporary"}}, Exception),
    ],
)
def test_http_error_classification_and_credential_safe_message(
    status: int, body: dict, error_type: type[Exception], tmp_path: Path
) -> None:
    image = tmp_path / "image.png"
    image.write_bytes(b"image")
    adapter = OpenAIAdapter(
        api_key="never-log-this-secret",
        transport=httpx.MockTransport(lambda request: httpx.Response(status, json=body, headers={"Retry-After": "2"})),
    )
    with pytest.raises(error_type) as caught:
        adapter.ask(image, "Question")
    assert "never-log-this-secret" not in str(caught.value)
    assert "secret-token" not in str(caught.value)
    if isinstance(caught.value, RateLimitError):
        assert caught.value.retry_after_s == 2.0


@pytest.mark.parametrize("status", [400, 403, 404, 429, 500])
def test_http_diagnostics_keep_status_code_provider_code_and_message(status: int, tmp_path: Path) -> None:
    image = tmp_path / "image.png"
    image.write_bytes(b"image")
    body = {"error": {"code": "INVALID_ARGUMENT", "status": "INVALID_ARGUMENT", "message": "Invalid image request"}}
    adapter = GoogleAdapter(model="gemini-2.5-flash", api_key="test", transport=httpx.MockTransport(lambda request: httpx.Response(status, json=body)))
    with pytest.raises(Exception) as caught:
        adapter.ask(image, "Question")
    error = caught.value
    assert error.status_code == status
    assert error.provider_code == "INVALID_ARGUMENT"
    assert "Invalid image request" in error.provider_message
    assert "HTTP" in str(error)


@pytest.mark.parametrize("content", [b"", b"not-json"])
def test_http_diagnostics_tolerate_missing_or_malformed_error_body(content: bytes, tmp_path: Path) -> None:
    image = tmp_path / "image.png"
    image.write_bytes(b"image")
    adapter = GoogleAdapter(model="gemini-2.5-flash", api_key="test", transport=httpx.MockTransport(lambda request: httpx.Response(400, content=content)))
    with pytest.raises(InvalidRequestError) as caught:
        adapter.ask(image, "Question")
    assert caught.value.status_code == 400
    assert caught.value.provider_code is None
    assert "HTTP 400" in str(caught.value)
    assert "Content-Type=" in str(caught.value)
    assert f"body_length={len(content)}" in str(caught.value)
    if content:
        assert "JSON parse failed (JSONDecodeError)" in str(caught.value)
        assert "excerpt=" in str(caught.value)
    else:
        assert "(empty body)" in str(caught.value)


def test_http_diagnostics_report_unrecognized_json_and_sanitized_excerpt(tmp_path: Path) -> None:
    image = tmp_path / "image.png"
    image.write_bytes(b"image")
    content = b'{"unexpected":"shape","trace":"provider trace"}'
    adapter = GoogleAdapter(model="gemini-2.5-flash", api_key="test", transport=httpx.MockTransport(lambda request: httpx.Response(400, content=content, headers={"Content-Type": "application/problem+json"})))
    with pytest.raises(InvalidRequestError) as caught:
        adapter.ask(image, "Question")
    diagnostic = str(caught.value)
    assert "HTTP 400" in diagnostic
    assert "Content-Type=application/problem+json" in diagnostic
    assert f"body_length={len(content)}" in diagnostic
    assert "JSON parsed" in diagnostic
    assert "JSON error structure was not recognized" in diagnostic
    assert "provider trace" in diagnostic


def test_malformed_body_excerpt_redacts_credentials(tmp_path: Path) -> None:
    image = tmp_path / "image.png"
    image.write_bytes(b"image")
    secret = "private-runtime-token-value"
    content = f'{{"authorization":"Bearer {secret}","x-goog-api-key":"{secret}",broken'.encode()
    adapter = GoogleAdapter(model="gemini-2.5-flash", api_key=secret, transport=httpx.MockTransport(lambda request: httpx.Response(400, content=content, headers={"Content-Type": "application/json"})))
    with pytest.raises(InvalidRequestError) as caught:
        adapter.ask(image, "Question")
    diagnostic = str(caught.value)
    assert secret not in diagnostic
    assert "[REDACTED]" in diagnostic
    assert "JSON parse failed (JSONDecodeError)" in diagnostic


def test_http_diagnostic_fallback_keeps_http_and_provider_status_without_message(tmp_path: Path) -> None:
    image = tmp_path / "image.png"
    image.write_bytes(b"image")
    body = {"error": {"code": 400, "status": "INVALID_ARGUMENT"}}
    adapter = GoogleAdapter(model="gemini-2.5-flash", api_key="test", transport=httpx.MockTransport(lambda request: httpx.Response(400, json=body)))
    with pytest.raises(InvalidRequestError) as caught:
        adapter.ask(image, "Question")
    assert caught.value.provider_message.startswith("provider error message unavailable")
    assert "HTTP 400" in str(caught.value)
    assert "INVALID_ARGUMENT" in str(caught.value)


def test_provider_diagnostic_redaction_and_message_bound(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    image = tmp_path / "image.png"
    image.write_bytes(b"image")
    monkeypatch.setenv("GOOGLE_API_KEY", "private-runtime-token-value")
    body = {"error": {"code": "INVALID_ARGUMENT", "message": "Bearer private-runtime-token-value " + "x" * 2000}}
    adapter = GoogleAdapter(model="gemini-2.5-flash", api_key="private-runtime-token-value", transport=httpx.MockTransport(lambda request: httpx.Response(400, json=body)))
    with pytest.raises(InvalidRequestError) as caught:
        adapter.ask(image, "Question")
    assert "private-runtime-token-value" not in str(caught.value)
    assert "private-runtime-token-value" not in (caught.value.provider_message or "")
    assert len(caught.value.provider_message or "") <= 500
    assert len(str(caught.value)) <= 600


@pytest.mark.parametrize(("status", "provider_status", "message"), [
    (400, "INVALID_ARGUMENT", "Invalid image payload"),
    (403, "PERMISSION_DENIED", "Permission denied for this API key"),
    (404, "NOT_FOUND", "Model was not found"),
])
def test_gemini_google_error_envelope_preserves_status_and_message(status, provider_status, message, tmp_path: Path) -> None:
    image = tmp_path / "gemini-error.png"
    image.write_bytes(b"fake image bytes")
    body = {"error": {"code": status, "message": message, "status": provider_status}}
    adapter = GoogleAdapter(model="gemini-2.5-flash", api_key="test", transport=httpx.MockTransport(lambda request: httpx.Response(status, json=body)))
    with pytest.raises(Exception) as caught:
        adapter.ask(image, "Question")
    assert caught.value.status_code == status
    assert caught.value.provider_code == provider_status
    assert caught.value.provider_message.startswith(message)
    assert message in str(caught.value)


@pytest.mark.parametrize("body", [
    {"error": {"error": {"code": 400, "message": "Nested invalid argument", "status": "INVALID_ARGUMENT"}}},
    {"details": [{"code": 403, "message": "Wrapped permission denied", "status": "PERMISSION_DENIED"}]},
    {"error": {"code": 404, "details": [{"reason": "NOT_FOUND", "message": "Wrapped model missing"}]}},
    {"error": None, "details": [{"reason": "INVALID_ARGUMENT", "message": "Wrapped error after null envelope"}]},
])
def test_gemini_nested_and_wrapped_error_envelopes_are_extracted(body, tmp_path: Path) -> None:
    image = tmp_path / "gemini-wrapped.png"
    image.write_bytes(b"fake image bytes")
    adapter = GoogleAdapter(model="gemini-2.5-flash", api_key="test", transport=httpx.MockTransport(lambda request: httpx.Response(400, json=body)))
    with pytest.raises(InvalidRequestError) as caught:
        adapter.ask(image, "Question")
    expected = body.get("error") or body["details"][0]
    if "error" in expected:
        expected = expected["error"]
    if "details" in expected:
        expected = expected["details"][0]
    assert expected.get("status", expected.get("reason", expected.get("code"))) in str(caught.value)
    assert expected["message"] in str(caught.value)


def test_malformed_success_payload_and_timeout_classification(tmp_path: Path) -> None:
    image = tmp_path / "image.png"
    image.write_bytes(b"image")
    malformed = OpenAIAdapter(
        api_key="test",
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"choices": []})),
    )
    with pytest.raises(MalformedResponseError):
        malformed.ask(image, "Question")

    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("authorization=secret", request=request)

    timed = OpenAIAdapter(api_key="test", transport=httpx.MockTransport(timeout))
    with pytest.raises(ProviderTimeoutError) as caught:
        timed.ask(image, "Question")
    assert "secret" not in str(caught.value)


def test_runner_retries_only_transient_and_preserves_partial_failures(tmp_path: Path) -> None:
    image = tmp_path / "image.png"
    image.write_bytes(b"image")
    tasks = [_task(image, "t1", "ok"), _task(image, "t2", "bad"), _task(image, "t3", "also ok")]

    class PartialAdapter:
        provider = "test"
        model = "partial"

        def ask_structured(self, image_path: Path, prompt: str) -> ProviderResponse:
            if "bad" in prompt:
                raise InvalidRequestError("rejected", provider=self.provider, model=self.model)
            return ProviderResponse("Answer: 42", self.provider, self.model, 3, 1)

        def ask(self, image_path: Path, prompt: str) -> str:
            raise AssertionError("structured method expected")

    run = asyncio.run(EvaluationRunner(
        adapter=PartialAdapter(), model_name="partial", cache=DiskCache(tmp_path / "cache"), retries=3
    ).evaluate(tasks))
    assert [outcome.succeeded for outcome in run.outcomes] == [True, False, True]
    assert run.outcomes[1].error_type == "InvalidRequestError"
    assert run.outcomes[1].attempts == 1
    assert run.api_calls == 3
    assert len(run.scores) == len(tasks)


def test_runner_budget_reserves_each_retry_and_returns_skipped_outcomes(tmp_path: Path) -> None:
    image = tmp_path / "image.png"
    image.write_bytes(b"image")

    class Flaky:
        def __init__(self) -> None:
            self.calls = 0

        def ask(self, image_path: Path, prompt: str) -> str:
            self.calls += 1
            raise TransientProviderError("transient", provider="test", model="flaky")

    budget = Budget(max_calls=1, max_spend_usd=0.01)
    run = asyncio.run(EvaluationRunner(
        adapter=Flaky(), model_name="flaky", cache=DiskCache(tmp_path / "cache"),
        budget=budget, retries=2, cost_per_call_usd=0.01, base_backoff_s=0,
    ).evaluate([_task(image, "t1"), _task(image, "t2")]))
    assert budget.calls == 1
    assert run.outcomes[0].error_type == "BudgetExceeded"
    assert run.outcomes[0].attempts == 1
    assert run.outcomes[0].retryable_errors == ("TransientProviderError",)
    assert run.outcomes[1].skipped_budget


@pytest.mark.parametrize("failure", [
    lambda: RateLimitError("limited", provider="test", model="retry", retry_after_s=0),
    lambda: ProviderTimeoutError("timed out", provider="test", model="retry"),
])
def test_runner_retries_rate_limits_and_timeouts(tmp_path: Path, failure) -> None:
    image = tmp_path / "image.png"
    image.write_bytes(b"image")

    class Recovering:
        def __init__(self) -> None:
            self.calls = 0

        def ask(self, image_path: Path, prompt: str) -> str:
            self.calls += 1
            if self.calls == 1:
                raise failure()
            return "Answer: 42"

    adapter = Recovering()
    outcome = asyncio.run(EvaluationRunner(
        adapter=adapter,
        model_name="retry",
        cache=DiskCache(tmp_path / "cache"),
        retries=1,
        base_backoff_s=0,
    ).evaluate([_task(image, "t1")])).outcomes[0]
    assert outcome.succeeded
    assert outcome.attempts == 2
    assert len(outcome.retryable_errors) == 1


def test_runner_does_not_retry_authentication_error(tmp_path: Path) -> None:
    image = tmp_path / "image.png"
    image.write_bytes(b"image")

    class Unauthorized:
        calls = 0

        def ask(self, image_path: Path, prompt: str) -> str:
            self.calls += 1
            raise AuthenticationError("unauthorized", provider="test", model="auth")

    adapter = Unauthorized()
    run = asyncio.run(EvaluationRunner(
        adapter=adapter,
        model_name="auth",
        cache=DiskCache(tmp_path / "cache"),
        retries=4,
    ).evaluate([_task(image, "t1")]))
    assert adapter.calls == 1
    assert run.outcomes[0].error_type == "AuthenticationError"
    assert run.outcomes[0].attempts == 1


def test_multiple_models_share_concurrency_limit(tmp_path: Path) -> None:
    image = tmp_path / "image.png"
    image.write_bytes(b"image")
    tasks = [_task(image, f"t{i}") for i in range(4)]

    class CountingAdapter:
        provider = "test"
        model = "counting"
        active_global = 0
        maximum_global = 0
        global_lock = threading.Lock()

        def __init__(self) -> None:
            self.calls = 0

        def ask(self, image_path: Path, prompt: str) -> str:
            with self.global_lock:
                type(self).active_global += 1
                type(self).maximum_global = max(type(self).maximum_global, type(self).active_global)
            time.sleep(0.02)
            with self.global_lock:
                type(self).active_global -= 1
            return "Answer: 42"

    adapters = [CountingAdapter(), CountingAdapter()]
    runners = {
        f"model-{idx}": EvaluationRunner(
            adapter=adapter,
            model_name=f"model-{idx}",
            cache=DiskCache(tmp_path / f"cache-{idx}"),
            retries=0,
            max_concurrency=4,
        )
        for idx, adapter in enumerate(adapters)
    }
    result = asyncio.run(evaluate_multiple(runners, tasks, max_concurrency=2))
    assert set(result) == {"model-0", "model-1"}
    assert all(len(run.outcomes) == 4 for run in result.values())
    assert CountingAdapter.maximum_global <= 2
