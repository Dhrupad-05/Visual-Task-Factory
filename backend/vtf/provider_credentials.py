"""OS-backed provider credential storage and runtime resolution.

Website-managed credentials are stored only in a recognized operating-system
credential manager. Environment variables remain the deployment fallback.
"""

from __future__ import annotations

import os
from typing import Any, Protocol


SUPPORTED_PROVIDERS = ("groq", "google", "openai", "anthropic")
PROVIDER_DISPLAY_NAMES = {
    "groq": "Groq",
    "google": "Google Gemini",
    "openai": "OpenAI",
    "anthropic": "Anthropic",
}
PROVIDER_ENV_VARS = {
    "groq": ("GROQ_API_KEY",),
    "google": ("GOOGLE_API_KEY", "GEMINI_API_KEY"),
    "openai": ("OPENAI_API_KEY",),
    "anthropic": ("ANTHROPIC_API_KEY",),
}
KEYRING_SERVICE_PREFIX = "visual-task-factory/provider"
KEYRING_ACCOUNT_PREFIX = "vtf/provider-api-key"


class CredentialError(RuntimeError):
    """Safe base error for provider credential operations."""


class CredentialStorageUnavailable(CredentialError):
    """The OS credential manager is missing, insecure, or inaccessible."""


class InvalidProvider(CredentialError):
    """A provider identifier is not in the fixed allowlist."""


class CredentialStore(Protocol):
    def get(self, provider: str) -> str | None: ...
    def set(self, provider: str, api_key: str) -> None: ...
    def delete(self, provider: str) -> None: ...


def validate_provider(provider: str) -> str:
    if provider not in SUPPORTED_PROVIDERS:
        raise InvalidProvider("unsupported provider")
    return provider


def _keyring_identifiers(provider: str) -> tuple[str, str]:
    validate_provider(provider)
    return f"{KEYRING_SERVICE_PREFIX}/{provider}", f"{KEYRING_ACCOUNT_PREFIX}/{provider}"


def _is_os_credential_backend(backend: Any) -> bool:
    """Reject null, fail, file, and third-party plaintext keyring backends."""
    module = type(backend).__module__
    name = type(backend).__name__
    try:
        if float(backend.priority) <= 0:
            return False
    except (AttributeError, TypeError, ValueError):
        return False
    return (
        (module == "keyring.backends.Windows" and name == "WinVaultKeyring")
        or (module == "keyring.backends.macOS" and name == "Keyring")
        or (module == "keyring.backends.SecretService" and name == "Keyring")
        or (module.startswith("keyring.backends.kwallet") and name in {"DBusKeyring", "KWalletKeyring"})
    )


class KeyringCredentialStore:
    """CredentialStore using Python keyring's OS credential-manager backend."""

    def __init__(self, keyring_api: Any | None = None) -> None:
        self._keyring_api = keyring_api

    def _api(self) -> Any:
        try:
            api = self._keyring_api
            if api is None:
                import keyring as api  # type: ignore[no-redef,import-not-found]
            backend = api.get_keyring()
            if not _is_os_credential_backend(backend):
                raise CredentialStorageUnavailable("OS secure credential storage is unavailable or unsupported.")
            return api
        except CredentialStorageUnavailable:
            raise
        except Exception:
            raise CredentialStorageUnavailable("OS secure credential storage is unavailable or inaccessible.") from None

    def get(self, provider: str) -> str | None:
        service, account = _keyring_identifiers(provider)
        try:
            return self._api().get_password(service, account)
        except CredentialStorageUnavailable:
            raise
        except Exception:
            raise CredentialStorageUnavailable("OS secure credential storage could not read this provider credential.") from None

    def set(self, provider: str, api_key: str) -> None:
        service, account = _keyring_identifiers(provider)
        try:
            api = self._api()
            api.set_password(service, account, api_key)
            if api.get_password(service, account) != api_key:
                raise CredentialStorageUnavailable("OS secure credential storage could not verify the saved credential.")
        except CredentialStorageUnavailable:
            raise
        except Exception:
            raise CredentialStorageUnavailable("OS secure credential storage could not save this provider credential.") from None

    def delete(self, provider: str) -> None:
        service, account = _keyring_identifiers(provider)
        try:
            api = self._api()
            if api.get_password(service, account) is not None:
                api.delete_password(service, account)
        except CredentialStorageUnavailable:
            raise
        except Exception:
            raise CredentialStorageUnavailable("OS secure credential storage could not remove this provider credential.") from None


def environment_credential(provider: str, environ: dict[str, str] | os._Environ[str] | None = None) -> tuple[str | None, str | None]:
    names = PROVIDER_ENV_VARS[validate_provider(provider)]
    source = os.environ if environ is None else environ
    for name in names:
        value = source.get(name)
        if value:
            return value, name
    return None, None


def resolve_provider_credential(provider: str, store: CredentialStore | None = None) -> tuple[str | None, str | None]:
    """Return website credential first, then the provider's env fallback.

    If the OS keyring cannot be used, a configured deployment environment
    variable remains usable; otherwise no credential is available for use.
    """
    validate_provider(provider)
    active_store = store or KeyringCredentialStore()
    try:
        website_key = active_store.get(provider)
    except CredentialStorageUnavailable:
        environment_key, environment_name = environment_credential(provider)
        if environment_key:
            return environment_key, f"environment:{environment_name}"
        return None, None
    if website_key:
        return website_key, "website"
    environment_key, environment_name = environment_credential(provider)
    if environment_key:
        return environment_key, f"environment:{environment_name}"
    return None, None

