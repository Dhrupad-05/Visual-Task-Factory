from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
import httpx

from vtf.api import create_app
from vtf.provider_credentials import KeyringCredentialStore
from vtf.provider_settings import ProviderSettingsService


ORIGIN = {"Origin": "http://localhost:5173"}


class _SecureBackend:
    priority = 5


_SecureBackend.__module__ = "keyring.backends.Windows"
_SecureBackend.__name__ = "WinVaultKeyring"


class FakeKeyring:
    def __init__(self):
        self.backend = _SecureBackend()
        self.values = {}

    def get_keyring(self):
        return self.backend

    def get_password(self, service, account):
        return self.values.get((service, account))

    def set_password(self, service, account, password):
        self.values[(service, account)] = password

    def delete_password(self, service, account):
        del self.values[(service, account)]


def _client(tmp_path: Path, *, transport: httpx.BaseTransport | None = None):
    keyring = FakeKeyring()
    store = KeyringCredentialStore(keyring)
    service = ProviderSettingsService(store, transport=transport)
    return TestClient(_with_client_address(create_app(data_dir=tmp_path, credential_store=store, provider_settings_service=service))), keyring


def _with_client_address(app, address=("127.0.0.1", 12345)):
    async def wrapped(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": address}
        await app(scope, receive, send)
    return wrapped


def test_settings_api_save_status_and_delete_never_return_keys(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "env-only-secret")
    client, keyring = _client(tmp_path)
    submitted = "website-secret-that-must-not-return"
    try:
        saved = client.put("/api/settings/providers/groq", headers=ORIGIN, json={"api_key": submitted})
        assert saved.status_code == 200
        assert saved.json()["credential_source"] == "website"
        assert submitted not in saved.text
        assert "env-only-secret" not in saved.text

        status = client.get("/api/settings/providers")
        assert status.status_code == 200
        groq = next(row for row in status.json()["providers"] if row["provider"] == "groq")
        assert {row["provider"] for row in status.json()["providers"]} == {"groq", "google", "openai", "anthropic"}
        assert groq["credential_source"] == "website"
        assert groq["has_saved_credential"] is True
        assert submitted not in status.text

        removed = client.delete("/api/settings/providers/groq", headers=ORIGIN)
        assert removed.status_code == 200
        assert removed.json()["credential_source"] == "environment"
        assert removed.json()["has_saved_credential"] is False
        assert submitted not in removed.text
        assert "env-only-secret" not in removed.text
        assert not keyring.values
    finally:
        client.close()


def test_settings_api_rejects_invalid_provider_empty_key_and_disallowed_origin(tmp_path: Path):
    client, _ = _client(tmp_path)
    try:
        invalid_provider = client.put("/api/settings/providers/not-real", headers=ORIGIN, json={"api_key": "secret"})
        empty_key = client.put("/api/settings/providers/groq", headers=ORIGIN, json={"api_key": "   "})
        missing_key = client.put("/api/settings/providers/groq", headers=ORIGIN, json={})
        control_char_key = client.put("/api/settings/providers/groq", headers=ORIGIN, json={"api_key": "bad\nkey"})
        forbidden = client.put("/api/settings/providers/groq", headers={"Origin": "https://attacker.example"}, json={"api_key": "secret"})
        assert invalid_provider.status_code == 404
        assert empty_key.status_code == 422
        assert missing_key.status_code == 422
        assert control_char_key.status_code == 422
        assert forbidden.status_code == 403
        assert "secret" not in invalid_provider.text + empty_key.text + missing_key.text + control_char_key.text + forbidden.text
    finally:
        client.close()


def test_settings_api_rejects_non_loopback_client(tmp_path: Path):
    keyring = FakeKeyring()
    store = KeyringCredentialStore(keyring)
    service = ProviderSettingsService(store)
    client = TestClient(_with_client_address(create_app(data_dir=tmp_path, credential_store=store, provider_settings_service=service), ("192.0.2.10", 1234)))
    try:
        response = client.get("/api/settings/providers")
        assert response.status_code == 403
    finally:
        client.close()


def test_settings_api_reports_unavailable_secure_storage_and_rejects_saving(tmp_path: Path):
    from vtf.provider_credentials import KeyringCredentialStore

    class NullBackend:
        priority = 0

    class NullApi:
        def get_keyring(self):
            return NullBackend()

    store = KeyringCredentialStore(NullApi())
    client = TestClient(_with_client_address(create_app(data_dir=tmp_path, credential_store=store)))
    try:
        response = client.get("/api/settings/providers")
        assert response.status_code == 200
        assert response.json()["credential_storage"] == "unavailable"
        save = client.put("/api/settings/providers/groq", headers=ORIGIN, json={"api_key": "never-return-this"})
        assert save.status_code == 503
        assert save.json()["detail"]["code"] == "secure_storage_unavailable"
        assert "secure credential storage" in save.json()["detail"]["message"]
        assert "never-return-this" not in save.text
    finally:
        client.close()


def test_provider_connection_test_success_and_sanitized_failures(tmp_path: Path):
    keyring = FakeKeyring()
    store = KeyringCredentialStore(keyring)
    store.set("groq", "groq-test-secret")
    seen = []

    def success(request: httpx.Request) -> httpx.Response:
        seen.append((str(request.url), request.headers.get("authorization")))
        return httpx.Response(200, json={"data": []})

    client = TestClient(_with_client_address(create_app(data_dir=tmp_path, credential_store=store, provider_settings_service=ProviderSettingsService(store, transport=httpx.MockTransport(success)))))
    try:
        response = client.post("/api/settings/providers/groq/test", headers=ORIGIN)
        assert response.status_code == 200
        assert response.json()["success"] is True
        assert response.json()["category"] == "success"
        assert response.json()["credential_source"] == "website"
        assert "groq-test-secret" not in response.text
        assert seen[0][0] == "https://api.groq.com/openai/v1/models"
        assert seen[0][1] == "Bearer groq-test-secret"
    finally:
        client.close()

    store.set("groq", "sensitive-provider-key")

    def rejected(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"code": "invalid_api_key", "message": "Rejected key sensitive-provider-key"}})

    client = TestClient(_with_client_address(create_app(data_dir=tmp_path, credential_store=store, provider_settings_service=ProviderSettingsService(store, transport=httpx.MockTransport(rejected)))))
    try:
        response = client.post("/api/settings/providers/groq/test", headers=ORIGIN)
        assert response.status_code == 200
        assert response.json()["success"] is False
        assert response.json()["category"] == "authentication_failure"
        assert "sensitive-provider-key" not in response.text
        assert "invalid_api_key" in response.json()["message"]
    finally:
        client.close()


def test_provider_connection_test_classifies_rate_limit_model_and_network_failures(tmp_path: Path):
    store = KeyringCredentialStore(FakeKeyring())
    store.set("openai", "test-key")
    for response, expected in (
        (httpx.Response(429, json={"error": {"code": "rate_limit", "message": "Too many requests"}}), "rate_limited"),
        (httpx.Response(400, json={"error": {"code": "model_not_found", "message": "Unknown model identifier"}}), "invalid_model"),
        (httpx.Response(503, json={"error": {"message": "temporary provider outage"}}), "provider_unavailable"),
    ):
        client = TestClient(_with_client_address(create_app(data_dir=tmp_path, credential_store=store, provider_settings_service=ProviderSettingsService(store, transport=httpx.MockTransport(lambda _request, response=response: response)))))
        try:
            result = client.post("/api/settings/providers/openai/test", headers=ORIGIN).json()
            assert result["success"] is False
            assert result["category"] == expected
        finally:
            client.close()

    def network_error(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection failed")

    client = TestClient(_with_client_address(create_app(data_dir=tmp_path, credential_store=store, provider_settings_service=ProviderSettingsService(store, transport=httpx.MockTransport(network_error)))))
    try:
        result = client.post("/api/settings/providers/openai/test", headers=ORIGIN).json()
        assert result["success"] is False
        assert result["category"] == "provider_unavailable"
        assert "connection failed" not in result["message"]
    finally:
        client.close()


def test_connection_test_uses_lightweight_provider_auth_endpoints(tmp_path: Path):
    expected = {
        "groq": ("https://api.groq.com/openai/v1/models", "authorization", "Bearer groq-test-key"),
        "google": ("https://generativelanguage.googleapis.com/v1beta/models", "x-goog-api-key", "google-test-key"),
        "openai": ("https://api.openai.com/v1/models", "authorization", "Bearer openai-test-key"),
        "anthropic": ("https://api.anthropic.com/v1/models?limit=1", "x-api-key", "anthropic-test-key"),
    }
    for provider, (expected_url, header_name, expected_header) in expected.items():
        store = KeyringCredentialStore(FakeKeyring())
        store.set(provider, f"{provider}-test-key")
        observed = {}

        def handler(request: httpx.Request) -> httpx.Response:
            observed["url"] = str(request.url)
            observed["auth"] = request.headers.get(header_name)
            return httpx.Response(200, json={"data": []})

        app = create_app(data_dir=tmp_path, credential_store=store, provider_settings_service=ProviderSettingsService(store, transport=httpx.MockTransport(handler)))
        client = TestClient(_with_client_address(app))
        try:
            result = client.post(f"/api/settings/providers/{provider}/test", headers=ORIGIN)
            assert result.status_code == 200
            assert result.json()["success"] is True
            assert observed == {"url": expected_url, "auth": expected_header}
            assert f"{provider}-test-key" not in result.text
        finally:
            client.close()


def test_connection_test_without_any_credential_returns_conflict(tmp_path: Path):
    client, _ = _client(tmp_path)
    try:
        response = client.post("/api/settings/providers/groq/test", headers=ORIGIN)
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "credential_not_configured"
    finally:
        client.close()

