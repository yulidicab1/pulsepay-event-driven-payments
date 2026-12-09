import { useCallback, useState } from "react";
import { fetchWebhookAttempts, fetchWebhookDeliveries } from "../api/client";
import { formatDateTime } from "../format";
import { useWebhookPage } from "../hooks/useWebhooks";
import type { WebhookDelivery } from "../types";
import { DeliveryStatusBadge } from "./StatusBadge";
const SIZE = 10;
const messages: Record<string, string> = {
  unsafe_target: "Destination blocked by network policy. Review its DNS and public HTTPS configuration.",
  dns_unavailable: "DNS unavailable. Delivery will be retried within its retry budget.",
  delivery_unconfirmed: "No acknowledgement confirmed. The receiver may already have processed this event.",
  tls_verification_failed: "TLS verification failed. Fix the receiver certificate before re-enabling.",
  signing_key_unavailable: "Signing key unavailable. An administrator must restore the external encryption key.",
  redirect_refused: "Receiver redirected the request. Redirects are never followed.",
  retry_budget_exhausted: "Automatic retry budget exhausted.",
  legacy_review_required: "Historical delivery quarantined for operator review. It will not be replayed automatically.",
  http_error: "Receiver returned a non-success HTTP status.",
  lease_budget_exhausted: "Dispatch lease expired. Recovery preserves the same event.",
  invalid_payload: "Payload rejected by the delivery safety checks.",
  invalid_headers: "Headers rejected by the delivery safety checks.",
  invalid_response: "Receiver response could not be validated.",
};
function explanation(code: string | null) { return code ? messages[code] ?? "Delivery requires review." : "—"; }
function Pager({ page, more, loading, onPage, label }: { page: number; more: boolean; loading: boolean; onPage: (page: number) => void; label: string }) {
  return <nav className="webhook-actions pagination" aria-label={`${label} pagination`}>
    <button type="button" disabled={loading || page === 0} onClick={() => onPage(page - 1)}>Previous {label}</button>
    <span aria-live="polite">Page {page + 1}</span>
    <button type="button" disabled={loading || !more || (page + 1) * SIZE > 10000} onClick={() => onPage(page + 1)}>Next {label}</button>
  </nav>;
}
function Attempts({ deliveryId, revision }: { deliveryId: string; revision: number }) {
  const [page, setPage] = useState(0);
  const load = useCallback((signal: AbortSignal) => fetchWebhookAttempts(deliveryId, page * SIZE, SIZE + 1, signal), [deliveryId, page]);
  const { items, loading, error } = useWebhookPage(load, revision);
  return <section aria-labelledby="attempts-heading" aria-busy={loading}>
    <h3 id="attempts-heading">Delivery attempts</h3>
    {loading && <p role="status">Loading attempts…</p>}
    {error && <p role="alert" className="form-error">{error} Updates retry automatically.</p>}
    {!loading && !error && !items.length && <p>No attempts yet. This event is waiting for dispatch.</p>}
    <ol className="timeline" aria-label="Attempt history">
      {items.slice(0, SIZE).map((attempt) => <li className="timeline-item" key={attempt.number}>
        <strong>Attempt {attempt.number} · {attempt.outcome.replace(/_/g, " ")}</strong>
        <p>Started {formatDateTime(attempt.started_at)} · {attempt.finished_at ? `Finished ${formatDateTime(attempt.finished_at)}` : "Awaiting confirmation or lease recovery"}</p>
        <p>HTTP {attempt.response_status ?? "not confirmed"} · {explanation(attempt.error_code)}</p>
      </li>)}
    </ol>
    <Pager page={page} more={items.length > SIZE} loading={loading} onPage={setPage} label="attempts" />
  </section>;
}
export function WebhookDeliveryHistory({ endpointId, revision, busy, onRetry }: { endpointId: string; revision: number; busy: boolean; onRetry: (delivery: WebhookDelivery) => void }) {
  const [page, setPage] = useState(0);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const load = useCallback((signal: AbortSignal) => fetchWebhookDeliveries(endpointId, page * SIZE, SIZE + 1, signal), [endpointId, page]);
  const { items, loading, error } = useWebhookPage(load, revision);
  const visible = items.slice(0, SIZE);
  const selected = visible.find((item) => item.id === selectedId);
  return <section className="panel" aria-labelledby="deliveries-heading" aria-busy={loading}>
    <div className="panel-heading"><div><p className="section-kicker">Notification evidence</p><h2 id="deliveries-heading">Delivery history</h2></div><span className="environment-badge">AT LEAST ONCE</span></div>
    <p className="form-helper">Delivery failures never change a payment's financial status. Acknowledged means the receiver returned HTTP 2xx; it does not certify its internal processing. Delivery is at least once: deduplicate by event ID.</p>
    {loading && <p role="status">Loading deliveries…</p>}
    {error && <p role="alert" className="form-error">{error} Last confirmed history is retained. Reads retry automatically.</p>}
    {!loading && !error && !items.length && <p>No deliveries yet. Only subscribed events created while the endpoint is enabled are queued.</p>}
    {items.length > 0 && <div className="table-wrapper" tabIndex={0} role="region" aria-label="Webhook deliveries">
      <table className="payments-table webhook-table"><caption className="sr-only">Notifications for the selected endpoint. Delivery state is independent of payment state.</caption><thead><tr><th scope="col">Event / payment</th><th scope="col">Delivery state</th><th scope="col">Attempts / HTTP</th><th scope="col">Created / next eligible attempt</th><th scope="col">Actions</th></tr></thead>
        <tbody>{visible.map((delivery) => <tr key={delivery.id} className={selectedId === delivery.id ? "selected" : ""}>
          <td><button type="button" className="reference-button" aria-pressed={selectedId === delivery.id} onClick={() => setSelectedId(delivery.id)}>{delivery.event_type}<span className="sr-only"> view attempts</span></button>
            <code className="provider-reference">{delivery.event_id ?? "Historical event without stable ID"}</code>
            <span className="provider-reference">Payment {delivery.payment_id ?? "historical reference unavailable"}</span></td>
          <td><DeliveryStatusBadge delivery={delivery} />
            <p className="form-helper">{explanation(delivery.blocked_reason ?? delivery.last_error)}</p></td>
          <td>{delivery.attempts} / {delivery.response_status ?? "not confirmed"}</td>
          <td>{formatDateTime(delivery.created_at)}<br />{delivery.status === "PENDING" ? formatDateTime(delivery.available_at) : "—"}</td>
          <td>{delivery.status === "FAILED" && delivery.event_id && delivery.attempts < 20 && <button type="button" className="button button-secondary" disabled={busy} onClick={() => onRetry(delivery)}>Retry same event</button>}</td>
        </tr>)}</tbody>
      </table>
    </div>}
    <Pager page={page} more={items.length > SIZE} loading={loading} onPage={(next) => { setSelectedId(null); setPage(next); }} label="deliveries" />
    <p className="form-helper">Manual retries retain the original event and payload, are limited to 20 total attempts, and require a 30-second cooldown. Security blocks require configuration review.</p>
    {selected && <Attempts key={selected.id} deliveryId={selected.id} revision={revision} />}
  </section>;
}
