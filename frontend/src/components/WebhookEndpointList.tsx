import { Button } from "./ui/Button";
import { EmptyState, Feedback } from "./ui/Feedback";
import { formatDateTime } from "../format";
import type { WebhookEndpoint } from "../types";
interface Props {
  endpoints: WebhookEndpoint[]; selectedId: string | null; busy: boolean; loading: boolean; error: string | null;
  onSelect: (id: string) => void; onEdit: (endpoint: WebhookEndpoint) => void;
  onToggle: (endpoint: WebhookEndpoint) => void; onRotate: (endpoint: WebhookEndpoint) => void;
}
export function WebhookEndpointList({ endpoints, selectedId, busy, loading, error, onSelect, onEdit, onToggle, onRotate }: Props) {
  return <section className="panel" aria-labelledby="endpoints-heading" aria-busy={loading}>
    <div className="panel-heading"><div><p className="section-kicker">Connected receivers</p><h2 id="endpoints-heading">Your endpoints</h2></div><span className="result-count">{loading || (error && !endpoints.length) ? "Awaiting data" : `${endpoints.length} ${endpoints.length === 1 ? "endpoint" : "endpoints"}`}</span></div><p className="form-helper">Pausing prevents new events and dispatch. A request already in flight may finish.</p>
    {error && <Feedback>{error} Last confirmed data is shown when available. Reads retry automatically.</Feedback>}
    {loading ? <p role="status">Loading endpoints…</p> : !error && !endpoints.length ? <EmptyState title="No receivers connected"><p>Register a public HTTPS endpoint, configure its one-time secret and activate it before enabling deliveries.</p></EmptyState> : null}
    <ul className="webhook-endpoint-list">
      {endpoints.map((endpoint) => <li key={endpoint.id} className={selectedId === endpoint.id ? "selected" : ""}>
        <button type="button" className="reference-button" aria-pressed={selectedId === endpoint.id} onClick={() => onSelect(endpoint.id)}><strong>{endpoint.url}</strong><span className="sr-only"> delivery history</span></button>
        <div className="endpoint-state"><span className={`status-badge ${endpoint.enabled ? "status-completed" : "status-pending"}`}>{endpoint.enabled ? "Enabled" : "Paused"}</span><span>{endpoint.active_version ? "Signing key active" : "Activation required"}{endpoint.pending_version ? " · New key pending" : ""}</span></div>
        <p className="form-helper">{(endpoint.event_types.length ? endpoint.event_types : ["payment.completed", "payment.failed"]).join(", ")} · Registered {formatDateTime(endpoint.created_at)}</p>
        <div className="webhook-actions">
          <Button variant="secondary" disabled={busy} onClick={() => onEdit(endpoint)}>Edit subscriptions</Button>
          <Button variant="secondary" disabled={busy || (!endpoint.enabled && !endpoint.active_version)} onClick={() => onToggle(endpoint)}>{endpoint.enabled ? "Pause endpoint" : "Enable endpoint"}</Button>
          <Button variant="secondary" disabled={busy} onClick={() => onRotate(endpoint)}>{endpoint.pending_version ? "Replace pending secret" : "Rotate signing secret"}</Button>
        </div>
      </li>)}
    </ul>
  </section>;
}
