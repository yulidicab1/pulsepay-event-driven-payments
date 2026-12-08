import { formatDateTime } from "../format";
import type { WebhookEndpoint } from "../types";
interface Props {
  endpoints: WebhookEndpoint[]; selectedId: string | null; busy: boolean; loading: boolean; error: string | null;
  onSelect: (id: string) => void; onEdit: (endpoint: WebhookEndpoint) => void;
  onToggle: (endpoint: WebhookEndpoint) => void; onRotate: (endpoint: WebhookEndpoint) => void;
}
export function WebhookEndpointList({ endpoints, selectedId, busy, loading, error, onSelect, onEdit, onToggle, onRotate }: Props) {
  return <section className="panel" aria-labelledby="endpoints-heading" aria-busy={loading}>
    <div className="panel-heading"><h2 id="endpoints-heading">Your endpoints</h2><p className="section-note">Pausing prevents new events and dispatch. A request already in flight may finish.</p></div>
    {error && <p role="alert" className="form-error">{error} Last confirmed data is shown when available. Reads retry automatically.</p>}
    {loading ? <p role="status">Loading endpoints…</p> : !error && !endpoints.length ? <p>No endpoints yet. Register a receiver above.</p> : null}
    <ul className="webhook-endpoint-list">
      {endpoints.map((endpoint) => <li key={endpoint.id} className={selectedId === endpoint.id ? "selected" : ""}>
        <button type="button" className="reference-button" aria-pressed={selectedId === endpoint.id} onClick={() => onSelect(endpoint.id)}><strong>{endpoint.url}</strong><span className="sr-only"> delivery history</span></button>
        <p>{endpoint.enabled ? "Enabled" : "Paused"} · {endpoint.active_version ? "Signing key active" : "Activation required"}{endpoint.pending_version ? " · New key pending" : ""}</p>
        <p className="form-helper">{(endpoint.event_types.length ? endpoint.event_types : ["payment.completed", "payment.failed"]).join(", ")} · Registered {formatDateTime(endpoint.created_at)}</p>
        <div className="webhook-actions">
          <button type="button" disabled={busy} onClick={() => onEdit(endpoint)}>Edit subscriptions</button>
          <button type="button" disabled={busy || (!endpoint.enabled && !endpoint.active_version)} onClick={() => onToggle(endpoint)}>{endpoint.enabled ? "Pause endpoint" : "Enable endpoint"}</button>
          <button type="button" disabled={busy} onClick={() => onRotate(endpoint)}>{endpoint.pending_version ? "Replace pending secret" : "Rotate signing secret"}</button>
        </div>
      </li>)}
    </ul>
  </section>;
}
