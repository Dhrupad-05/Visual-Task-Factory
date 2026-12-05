"""Provider credential status and lightweight authentication checks."""

from __future__ import annotations

import httpx

from vtf.eval.adapters import (
    AuthenticationError,
    InvalidModelError,
    ProviderCallError,
    ProviderTimeoutError,
    RateLimitError,
    TransientProviderError,
    TransientServerError,
    _safe_provider_error,
)
from vtf.provider_credentials import (
    CredentialStore,
    CredentialStorageUnavailable,
    InvalidProvider,
    PROVIDER_DISPLAY_NAMES,
    SUPPORTED_PROVIDERS,
    environment_credential,
    resolve_provider_credential,
    validate_provider,
)

TEST_ENDPOINTS = {
    "groq": ("GET", "https://api.groq.com/openai/v1/models"),
    "google": ("GET", "https://generativelanguage.googleapis.com/v1beta/models"),
    "openai": ("GET", "https://api.openai.com/v1/models"),
    "anthropic": ("GET", "https://api.anthropic.com/v1/models?limit=1"),
}


class ProviderSettingsError(RuntimeError):
    """Safe provider-settings operation error."""


class ProviderSettingsService:
    def __init__(self, store: CredentialStore, *, transport: httpx.BaseTransport | None = None) -> None:
        self.store = store
        self.transport = transport

    @staticmethod
    def _provider(provider: str) -> str:
        try:
            return validate_provider(provider)
        except InvalidProvider:
            raise ProviderSettingsError("unsupported provider") from None

    def statuses(self) -> dict[str, object]:
        providers = []
        storage_available = True
        for provider in SUPPORTED_PROVIDERS:
            try:
                website_key = self.store.get(provider)
            except CredentialStorageUnavailable:
                website_key = None
                storage_available = False
            environment_key, _ = environment_credential(provider)
            if website_key:
                source = "website"
            elif environment_key:
                source = "environment"
            else:
                source = None
            providers.append({
                "provider": provider,
                "name": PROVIDER_DISPLAY_NAMES[provider],
                "configured": bool(website_key or environment_key),
                "credential_source": source,
                "has_saved_credential": bool(website_key),
            })
        return {"providers": providers, "credential_storage": "available" if storage_available else "unavailable"}

    def save(self, provider: str, api_key: str) -> dict[str, object]:
        provider = self._provider(provider)
        if not isinstance(api_key, str) or not api_key.strip() or any(ord(character) < 32 or ord(character) == 127 for character in api_key):
            raise ProviderSettingsError("API key must be non-empty and contain no control characters")
        self.store.set(provider, api_key.strip())
        return {
            "provider": provider,
            "configured": True,
            "credential_source": "website",
            "has_saved_credential": True,
            "message": "Credential saved securely.",
        }

    def delete(self, provider: str) -> dict[str, object]:
        provider = self._provider(provider)
        self.store.delete(provider)
        environment_key, _ = environment_credential(provider)
        return {
            "provider": provider,
            "configured": bool(environment_key),
            "credential_source": "environment" if environment_key else None,
            "has_saved_credential": False,
            "message": "Website-managed credential removed.",
        }

    def test(self, provider: str) -> dict[str, object]:
        provider = self._provider(provider)
        try:
            api_key, source = resolve_provider_credential(provider, self.store)
        except CredentialStorageUnavailable:
            raise
        if not api_key or not source:
            raise ProviderSettingsError("No credential is configured for this provider.")
        method, url = TEST_ENDPOINTS[provider]
        headers = {"Accept": "application/json"}
        if provider in {"groq", "openai"}:
            headers["Authorization"] = f"Bearer {api_key}"
        elif provider == "google":
            headers["x-goog-api-key"] = api_key
        else:
            headers.update({"x-api-key": api_key, "anthropic-version": "2023-06-01"})
        try:
            with httpx.Client(timeout=8.0, transport=self.transport) as client:
                response = client.request(method, url, headers=headers)
        except httpx.TimeoutException:
            return self._failure(provider, source, "provider_unavailable", "Provider connection timed out.")
        except httpx.TransportError:
            return self._failure(provider, source, "provider_unavailable", "Could not reach the provider.")
        if response.status_code < 400:
            return {
                "provider": provider,
                "success": True,
                "category": "success",
                "credential_source": "website" if source == "website" else "environment",
                "message": "Provider authentication succeeded.",
            }
        error = _safe_provider_error(response, provider=provider, model="credential-test", secrets=(api_key,))
        if isinstance(error, AuthenticationError):
            category, message = "authentication_failure", "The provider rejected this credential."
        elif isinstance(error, RateLimitError):
            category, message = "rate_limited", "The provider rate-limited the connection test."
        elif isinstance(error, InvalidModelError) or "model" in str(error).lower() and response.status_code in {400, 404}:
            category, message = "invalid_model", "The provider rejected a model-related request during authentication."
        elif isinstance(error, (ProviderTimeoutError, TransientServerError, TransientProviderError)):
            category, message = "provider_unavailable", "The provider is temporarily unavailable."
        elif isinstance(error, ProviderCallError):
            category, message = "provider_error", "The provider rejected the connection test."
        else:
            category, message = "provider_unavailable", "The provider connection test failed."
        safe_details = "; ".join(part for part in (error.provider_code, error.provider_message) if part)
        message = f"{message} (HTTP {response.status_code})"
        if safe_details:
            message = f"{message} {safe_details}"[:500]
        result = self._failure(provider, source, category, message)
        result["http_status"] = response.status_code
        return result

    @staticmethod
    def _failure(provider: str, source: str, category: str, message: str) -> dict[str, object]:
        return {
            "provider": provider,
            "success": False,
            "category": category,
            "credential_source": "website" if source == "website" else "environment",
            "message": message[:500],
        }

