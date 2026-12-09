import { useEffect, useRef, useState } from "react";
import { ApiError, activateWebhookSecret, configureWebhookEndpoint, createWebhookEndpoint, retryWebhookDelivery, rotateWebhookSecret } from "../api/client";
import { PageHeader } from "./ui/PageHeader";
import { Feedback } from "./ui/Feedback";
import { useWebhooks } from "../hooks/useWebhooks";
import type { WebhookCredential, WebhookEndpoint, WebhookEventType } from "../types";
import { WebhookDeliveryHistory } from "./WebhookDeliveryHistory";
import { WebhookEndpointForm } from "./WebhookEndpointForm";
import { WebhookEndpointList } from "./WebhookEndpointList";
import { WebhookSecretDialog, type SecretReveal } from "./WebhookSecretDialog";

export function WebhookPanel({ initialEndpointId }: { initialEndpointId?: string }) {
  const { endpoints, loading, error, selectedId, selectEndpoint, refresh, revision } = useWebhooks(initialEndpointId);
  const [editing, setEditing] = useState<WebhookEndpoint | null>(null);
  const [reveal, setReveal] = useState<SecretReveal | null>(null);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [confirmation, setConfirmation] = useState<string | null>(null);
  const controller = useRef<AbortController | null>(null);
  const locked = useRef(false);
  const active = useRef(false);
  useEffect(() => {
    active.current = true;
    return () => { active.current = false; controller.current?.abort(); };
  }, []);
  useEffect(() => {
    if (!busy && reveal && endpoints.some((endpoint) => endpoint.id === reveal.endpointId && endpoint.active_version === reveal.version)) {
      setReveal(null); setActionError(null);
      setConfirmation("Activation confirmed from the server. The one-time secret has been forgotten.");
    }
  }, [busy, reveal, endpoints]);
  async function mutate<T>(operation: (signal: AbortSignal) => Promise<T>, apply: (result: T) => void, message: string) {
    if (locked.current) return false;
    locked.current = true;
    const request = new AbortController(); controller.current = request;
    setBusy(true); setActionError(null); setConfirmation(null);
    try {
      const result = await operation(request.signal);
      if (!active.current || request.signal.aborted) return false;
      // Do not lose a one-time credential if the following metadata refresh fails.
      apply(result); setConfirmation(message); return true;
    } catch (failure) {
      if (active.current && !request.signal.aborted) setActionError(failure instanceof ApiError && (failure.status === 0 || failure.status >= 500)
        ? "This change could not be confirmed. Check the refreshed endpoint state before repeating it. If a pending secret was lost, replace it explicitly; it cannot be revealed again."
        : failure instanceof Error ? failure.message : "Unable to confirm this change.");
      return false;
    } finally {
      locked.current = false;
      if (active.current && !request.signal.aborted) { setBusy(false); refresh(); }
    }
  }
  function showCredential(value: WebhookCredential, rotating: boolean) {
    selectEndpoint(value.id);
    // Keep only this one-view credential, never the secret-bearing API object in a list.
    setReveal({ endpointId: value.id, version: value.version, secret: value.secret, rotating });
  }
  function save(url: string, events: WebhookEventType[]) {
    if (editing) {
      const endpoint = endpoints.find((item) => item.id === editing.id);
      if (!endpoint) return Promise.resolve(false);
      if (!window.confirm("Update subscriptions for future events? Existing delivery evidence is preserved.")) return Promise.resolve(false);
      return mutate((signal) => configureWebhookEndpoint(endpoint.id, endpoint.enabled, events, signal), () => setEditing(null), "Subscriptions saved.");
    }
    return mutate((signal) => createWebhookEndpoint(url, events, signal), (result) => showCredential(result, false), "Endpoint registered and paused. Configure and activate its secret before enabling deliveries.");
  }
  if (initialEndpointId && !loading && !error && !endpoints.some((endpoint) => endpoint.id === initialEndpointId)) return <section className="panel"><h1>Endpoint not found</h1><p>This endpoint is unavailable in your workspace.</p><a href="#/webhooks">Return to your endpoints</a></section>;
  return <section className="app-shell webhook-workspace">
    <PageHeader title="Webhooks" description="Manage signed payment notifications and follow each delivery independently." />
    <div className="read-only-notice"><strong>Notifications, not payment actions</strong><span>Delivery is at least once. Receivers must verify signatures and deduplicate event IDs. A delivery failure never changes a payment.</span></div>
    {actionError && !reveal && <Feedback>{actionError}</Feedback>}
    {confirmation && <p className="form-confirmation" role="status">{confirmation}</p>}
    <div className="webhook-management-grid"><section className="panel endpoint-editor" aria-labelledby="webhook-form-title">
      <p className="section-kicker">{editing ? "Subscriptions" : "Connect a receiver"}</p>
      <h2 id="webhook-form-title">{editing ? "Edit endpoint subscriptions" : "Register a webhook endpoint"}</h2>
      <WebhookEndpointForm key={editing?.id ?? "new"} endpoint={editing ?? undefined} busy={busy || Boolean(reveal)} onSave={save} onCancel={editing ? () => setEditing(null) : undefined} />
    </section>
    <WebhookEndpointList endpoints={endpoints} selectedId={selectedId} busy={busy || Boolean(reveal)} loading={loading} error={error} onSelect={selectEndpoint}
      onEdit={setEditing} onToggle={(endpoint) => {
        if (window.confirm(endpoint.enabled ? "Pause this endpoint? A request already in flight may finish." : "Enable this endpoint for future subscribed events and resume eligible deliveries?"))
          void mutate((signal) => configureWebhookEndpoint(endpoint.id, !endpoint.enabled, endpoint.event_types, signal), () => {}, endpoint.enabled ? "Endpoint paused." : "Endpoint enabled.");
      }} onRotate={(endpoint) => {
        if (window.confirm(endpoint.pending_version ? "Replace the unrecoverable pending secret? The currently active key remains unchanged until activation." : "Prepare a new secret? The current key remains active until you confirm activation."))
          void mutate((signal) => rotateWebhookSecret(endpoint.id, Boolean(endpoint.pending_version), signal), (result) => showCredential(result, Boolean(endpoint.active_version)), "New signing secret prepared. Configure your receiver before activating it.");
      }} />
    </div>
    {selectedId && <WebhookDeliveryHistory key={selectedId} endpointId={selectedId} revision={revision} busy={busy || Boolean(reveal)} onRetry={(delivery) => {
      if (window.confirm("Retry delivery of this same event? The receiver may have processed it already and must deduplicate its event ID. This does not retry or charge the payment."))
        void mutate((signal) => retryWebhookDelivery(delivery.id, signal), () => {}, "The same event is queued for delivery. The payment is unchanged.");
    }} />}
    {reveal && <WebhookSecretDialog key={reveal.version} reveal={reveal} busy={busy} error={actionError} onClose={() => { setReveal(null); setActionError(null); }} onActivate={(overlap) =>
      mutate((signal) => activateWebhookSecret(reveal.endpointId, reveal.version, overlap, signal), () => setReveal(null), "Signing key activated and one-time secret forgotten. Enable the endpoint when ready.")} />}
  </section>;
}
