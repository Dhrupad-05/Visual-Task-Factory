import asyncio
import base64
from pathlib import Path
import threading
import time

import httpx
import pytest

from vtf.eval.adapters import (
    AnthropicAdapter,
    AuthenticationError,
    GoogleAdapter,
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
    else:
        image_data = payload["contents"][0]["parts"][1]["inline_data"]["data"]
    assert base64.b64decode(image_data) == b"fake-png"
    assert result.text == "Answer: 42"
    assert (result.input_tokens, result.output_tokens) == expected_usage
    assert result.provider == adapter.provider
    assert result.model == model
    assert result.latency_ms is not None


def test_provider_model_capabilities_and_missing_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GOOGLE_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert validate_provider_model("openai", "gpt-4o-mini").supports_image_input
    assert build_real_adapter("openai:gpt-4o-mini") is None
    with pytest.raises(ValueError, match="unsupported provider"):
        validate_provider_model("other", "vision-model")
    with pytest.raises(ValueError, match="unsupported openai"):
        validate_provider_model("openai", "gpt-99-future")
    with pytest.raises(ValueError, match="non-empty"):
        validate_provider_model("google", "")
    with pytest.raises(ValueError, match="unsupported"):
        build_real_adapter("anthropic:claude-invented")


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
