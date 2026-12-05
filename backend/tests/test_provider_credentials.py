from __future__ import annotations

import pytest

from vtf.eval.adapters import GroqAdapter, build_real_adapter
from vtf.provider_credentials import (
    CredentialStorageUnavailable,
    InvalidProvider,
    KeyringCredentialStore,
    resolve_provider_credential,
)
from vtf.provider_settings import ProviderSettingsError, ProviderSettingsService


class SecureBackend:
    priority = 5


SecureBackend.__module__ = "keyring.backends.Windows"
SecureBackend.__name__ = "WinVaultKeyring"


class FakeKeyring:
    def __init__(self):
        self.backend = SecureBackend()
        self.values = {}
        self.identifiers = []

    def get_keyring(self):
        return self.backend

    def get_password(self, service, account):
        self.identifiers.append((service, account))
        return self.values.get((service, account))

    def set_password(self, service, account, password):
        self.identifiers.append((service, account))
        self.values[(service, account)] = password

    def delete_password(self, service, account):
        self.identifiers.append((service, account))
        del self.values[(service, account)]


class FailKeyring(FakeKeyring):
    def get_keyring(self):
        backend = type("NullKeyring", (), {"priority": 0})()
        backend.__class__.__module__ = "keyring.backends.fail"
        return backend


def test_keyring_store_save_read_delete_and_provider_specific_identifiers():
    keyring = FakeKeyring()
    store = KeyringCredentialStore(keyring)
    store.set("groq", "groq-secret")
    assert store.get("groq") == "groq-secret"
    assert store.get("openai") is None
    store.set("google", "google-secret")
    store.delete("groq")
    assert store.get("groq") is None
    service_ids = {service for service, _ in keyring.identifiers}
    account_ids = {account for _, account in keyring.identifiers}
    assert "visual-task-factory/provider/groq" in service_ids
    assert "visual-task-factory/provider/google" in service_ids
    assert "vtf/provider-api-key/groq" in account_ids
    assert "vtf/provider-api-key/google" in account_ids


def test_invalid_provider_and_empty_credentials_are_rejected():
    store = KeyringCredentialStore(FakeKeyring())
    with pytest.raises(InvalidProvider):
        store.get("not-a-provider")
    service = ProviderSettingsService(store)
    with pytest.raises(ProviderSettingsError, match="non-empty"):
        service.save("groq", "  ")
    with pytest.raises(ProviderSettingsError, match="unsupported"):
        service.save("other", "value")


def test_unavailable_or_plaintext_backend_fails_safely():
    store = KeyringCredentialStore(FailKeyring())
    with pytest.raises(CredentialStorageUnavailable, match="OS secure credential storage"):
        store.set("groq", "secret")

    plaintext_backend = type("PlaintextKeyring", (), {"priority": 5})()
    plaintext_backend.__class__.__module__ = "keyring.backends.file"
    unsafe_api = type("Api", (), {"get_keyring": lambda self: plaintext_backend})()
    with pytest.raises(CredentialStorageUnavailable):
        KeyringCredentialStore(unsafe_api).get("groq")


def test_environment_fallback_and_website_precedence(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("GROQ_API_KEY", "env-key")
    store = KeyringCredentialStore(FakeKeyring())
    assert resolve_provider_credential("groq", store) == ("env-key", "environment:GROQ_API_KEY")
    store.set("groq", "website-key")
    assert resolve_provider_credential("groq", store) == ("website-key", "website")
    store.delete("groq")
    assert resolve_provider_credential("groq", store) == ("env-key", "environment:GROQ_API_KEY")


def test_google_environment_alias_precedence(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "primary-google-key")
    monkeypatch.setenv("GEMINI_API_KEY", "legacy-gemini-key")
    key, source = resolve_provider_credential("google", KeyringCredentialStore(FakeKeyring()))
    assert key == "primary-google-key"
    assert source == "environment:GOOGLE_API_KEY"


def test_environment_key_remains_usable_when_os_store_is_unavailable(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("GROQ_API_KEY", "deployment-key")
    assert resolve_provider_credential("groq", KeyringCredentialStore(FailKeyring())) == (
        "deployment-key", "environment:GROQ_API_KEY"
    )


def test_provider_status_never_returns_credentials_and_shows_active_source(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("GROQ_API_KEY", "env-key-never-return")
    store = KeyringCredentialStore(FakeKeyring())
    store.set("groq", "website-key-never-return")
    result = ProviderSettingsService(store).statuses()
    groq = next(provider for provider in result["providers"] if provider["provider"] == "groq")
    assert groq["configured"] is True
    assert groq["credential_source"] == "website"
    assert groq["has_saved_credential"] is True
    assert "website-key-never-return" not in repr(result)
    assert "env-key-never-return" not in repr(result)


def test_runtime_adapter_observes_save_update_delete_without_restart(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("GROQ_API_KEY", "env-key")
    store = KeyringCredentialStore(FakeKeyring())
    settings = ProviderSettingsService(store)
    settings.save("groq", "first-website-key")
    first = build_real_adapter("groq:qwen/qwen3.8-27b", credential_store=store)
    assert isinstance(first[0], GroqAdapter)
    assert first[0].api_key == "first-website-key"
    first[0].client.close()
    settings.save("groq", "updated-website-key")
    updated = build_real_adapter("groq:qwen/qwen3.8-27b", credential_store=store)
    assert updated[0].api_key == "updated-website-key"
    updated[0].client.close()
    settings.delete("groq")
    fallback = build_real_adapter("groq:qwen/qwen3.8-27b", credential_store=store)
    assert fallback[0].api_key == "env-key"
    fallback[0].client.close()

