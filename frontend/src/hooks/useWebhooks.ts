import { useCallback, useEffect, useState } from "react";
import { fetchWebhookEndpoints } from "../api/client";
import type { WebhookEndpoint } from "../types";
import { startPolling } from "./polling";

// Cancel obsolete reads and keep the last confirmed page on transient failures.
export function useWebhookPage<T>(load: (signal: AbortSignal) => Promise<T[]>, revision = 0) {
  const [items, setItems] = useState<T[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { setItems([]); setLoading(true); setError(null); }, [load]);
  useEffect(() => {
    return startPolling(async (signal) => {
      try {
        const next = await load(signal);
        if (!signal.aborted) { setItems(next); setError(null); }
      } catch (failure) {
        if (!signal.aborted) setError(failure instanceof Error ? failure.message : "Updates interrupted. Retrying shortly.");
      } finally {
        if (!signal.aborted) setLoading(false);
      }
    });
  }, [load, revision]);
  return { items, loading, error };
}

export function useWebhooks(initialId?: string) {
  const [revision, setRevision] = useState(0);
  const [selectedId, selectEndpoint] = useState<string | null>(initialId ?? null);
  const load = useCallback((signal: AbortSignal) => fetchWebhookEndpoints(signal), []);
  const { items: endpoints, loading, error } = useWebhookPage<WebhookEndpoint>(load, revision);
  useEffect(() => {
    // A failed refresh must not silently change the selected merchant resource.
    if (!loading && !error) selectEndpoint((id) => endpoints.some((item) => item.id === id) ? id : endpoints[0]?.id ?? null);
  }, [endpoints, loading, error]);
  return { endpoints, loading, error, selectedId, selectEndpoint,
    refresh: () => setRevision((value) => value + 1), revision };
}
