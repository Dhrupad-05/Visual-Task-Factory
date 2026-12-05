import { useCallback, useEffect, useState } from "react";
import { apiClient } from "../api/client";
import type { ProviderConnectionTestResult, ProviderCredentialStatus, ProviderSettingsResponse } from "../api/types";
import { Badge, GlassPanel } from "../components/ui";

const inputClass = "block w-full bg-surface-quiet border border-hairline rounded-sm px-3 py-2 text-sm text-ink";
const allowedProviders = ["groq", "google", "openai", "anthropic"] as const;

function testLabel(result: ProviderConnectionTestResult): string {
  switch (result.category) {
    case "authentication_failure": return "Authentication failed";
    case "rate_limited": return "Rate limited";
    case "invalid_model": return "Invalid or unsupported model";
    case "provider_unavailable": return "Network or provider unavailable";
    case "provider_error": return "Provider rejected the test";
    default: return "Connection verified";
  }
}

export function ProviderSettingsPage() {
  const [settings, setSettings] = useState<ProviderSettingsResponse | null>(null);
  const [keys, setKeys] = useState<Record<string, string>>({});
  const [messages, setMessages] = useState<Record<string, { ok: boolean; text: string }>>({});
  const [busyProvider, setBusyProvider] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [pageError, setPageError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    const result = await apiClient.getProviderSettings();
    setSettings(result);
    setPageError(null);
  }, []);

  useEffect(() => {
    let active = true;
    apiClient.getProviderSettings().then((result) => {
      if (active) setSettings(result);
    }).catch((error: unknown) => {
      if (active) setPageError(error instanceof Error ? error.message : "Could not load provider settings.");
    }).finally(() => {
      if (active) setLoading(false);
    });
    return () => { active = false; };
  }, []);

  async function runAction(provider: string, action: () => Promise<void>) {
    if (busyProvider) return;
    setBusyProvider(provider);
    setMessages((old) => ({ ...old, [provider]: { ok: true, text: "Working…" } }));
    try {
      await action();
      await refresh();
    } catch (error: unknown) {
      setMessages((old) => ({
        ...old,
        [provider]: { ok: false, text: error instanceof Error ? error.message : "Provider settings action failed." },
      }));
    } finally {
      setBusyProvider(null);
    }
  }

  function save(provider: string) {
    const value = keys[provider] ?? "";
    if (!value.trim() || busyProvider) return;
    void runAction(provider, async () => {
      const result = await apiClient.saveProviderCredential(provider as ProviderCredentialStatus["provider"], value);
      setKeys((old) => ({ ...old, [provider]: "" }));
      setMessages((old) => ({ ...old, [provider]: { ok: true, text: result.message } }));
    });
  }

  function test(provider: ProviderCredentialStatus["provider"]) {
    void runAction(provider, async () => {
      const result = await apiClient.testProviderCredential(provider);
      setMessages((old) => ({ ...old, [provider]: { ok: result.success, text: `${testLabel(result)}. ${result.message}` } }));
    });
  }

  function remove(provider: ProviderCredentialStatus["provider"]) {
    if (!window.confirm(`Remove the website-managed ${provider} credential? Any environment-variable credential will remain available.`)) return;
    void runAction(provider, async () => {
      const result = await apiClient.removeProviderCredential(provider);
      setMessages((old) => ({ ...old, [provider]: { ok: true, text: result.message } }));
    });
  }

  const statuses = settings?.providers ?? [];
  const sorted = [...statuses].sort((a, b) => allowedProviders.indexOf(a.provider) - allowedProviders.indexOf(b.provider));

  if (loading) return <p className="text-sm text-muted">Loading secure provider settings…</p>;

  return <div className="space-y-7 vtf-enter">
    <header>
      <h1 className="font-serif text-3xl sm:text-4xl">Provider Settings</h1>
      <p className="text-sm text-muted mt-1">Manage server-side credentials for multimodal model providers.</p>
    </header>
    {pageError && <div role="alert" className="p-4 rounded-sm bg-wrong-soft border border-wrong text-wrong text-sm space-y-2"><p>{pageError}</p><button className="underline" onClick={() => { setLoading(true); void refresh().catch((error: unknown) => setPageError(error instanceof Error ? error.message : "Could not load provider settings.")).finally(() => setLoading(false)); }}>Retry</button></div>}
    <GlassPanel className="p-4 text-sm text-muted space-y-1">
      <p>Website credentials are stored in the operating system credential manager and take precedence over environment variables.</p>
      <p>Removing a website credential restores the environment fallback. Connection tests verify provider authentication only; they do not send chart images.</p>
      <p>Keys are sent only to this local backend and are never saved in browser storage or returned to the page.</p>
    </GlassPanel>
    {settings?.credential_storage === "unavailable" && <div role="alert" className="p-4 rounded-sm border border-wrong text-wrong text-sm">The OS secure credential manager is unavailable. Environment credentials can still be used, but website credentials cannot be saved, updated, or removed.</div>}
    <div className="grid lg:grid-cols-2 gap-5">
      {sorted.map((provider) => {
        const message = messages[provider.provider];
        const working = busyProvider === provider.provider;
        return <GlassPanel key={provider.provider} className="p-5 space-y-4">
          <div className="flex items-start justify-between gap-3">
            <div><h2 className="font-serif text-2xl">{provider.name}</h2><p className="font-mono text-xs text-muted mt-1">{provider.provider}</p></div>
            <Badge tone={provider.configured ? "correct" : "accent"}>{provider.configured ? "Configured" : "Not configured"}</Badge>
          </div>
          <div className="text-sm">
            <span className="text-muted">Credential source: </span>
            <span>{provider.credential_source === "website" ? "Website" : provider.credential_source === "environment" ? "Environment" : "None"}</span>
          </div>
          {provider.has_saved_credential && <p className="text-xs font-mono text-muted">•••••••• · saved securely (value hidden)</p>}
          {provider.credential_source === "environment" && <p className="text-xs text-muted">Using an environment variable. Saving a website key will take precedence.</p>}
          <label className="block text-sm">API key
            <input
              type="password"
              autoComplete="new-password"
              spellCheck={false}
              className={`${inputClass} mt-1`}
              value={keys[provider.provider] ?? ""}
              onChange={(event) => setKeys((old) => ({ ...old, [provider.provider]: event.target.value }))}
              placeholder={provider.has_saved_credential ? "Enter a new key to update" : "Paste provider API key"}
              disabled={busyProvider !== null}
            />
          </label>
          <div className="flex flex-wrap gap-2">
            <button type="button" onClick={() => save(provider.provider)} disabled={working || busyProvider !== null || settings?.credential_storage !== "available" || !(keys[provider.provider] ?? "").trim()} className="px-3 py-2 rounded-sm bg-accent text-white text-sm disabled:opacity-40">{working ? "Working…" : provider.has_saved_credential ? "Update key" : "Save key"}</button>
            <button type="button" onClick={() => test(provider.provider)} disabled={busyProvider !== null || !provider.configured} className="px-3 py-2 rounded-sm border border-hairline text-sm disabled:opacity-40">Test connection</button>
            {provider.has_saved_credential && <button type="button" onClick={() => remove(provider.provider)} disabled={busyProvider !== null} className="px-3 py-2 rounded-sm border border-wrong text-wrong text-sm disabled:opacity-40">Remove website key</button>}
          </div>
          {message && <p role="status" className={`text-sm ${message.ok ? "text-correct" : "text-wrong"}`}>{message.text}</p>}
        </GlassPanel>;
      })}
    </div>
    {!pageError && sorted.length === 0 && <p className="text-muted text-sm">No provider configuration is available.</p>}
  </div>;
}

