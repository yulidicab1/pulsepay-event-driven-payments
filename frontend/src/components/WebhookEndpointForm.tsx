import { Button } from "./ui/Button";
import { useState } from "react";
import type { WebhookEndpoint, WebhookEventType } from "../types";

interface Props {
  endpoint?: WebhookEndpoint; busy: boolean;
  onSave: (url: string, events: WebhookEventType[]) => Promise<boolean>;
  onCancel?: () => void;
}
const events: WebhookEventType[] = ["payment.completed", "payment.failed"];
export function WebhookEndpointForm({ endpoint, busy, onSave, onCancel }: Props) {
  const [url, setUrl] = useState(endpoint?.url ?? "");
  const [subscriptions, setSubscriptions] = useState<WebhookEventType[]>(endpoint?.event_types.length ? endpoint.event_types : events);
  return <form className="payment-form webhook-form" aria-label={endpoint ? "Edit webhook subscriptions" : "Register webhook endpoint"}
    onSubmit={async (event) => { event.preventDefault(); if (!busy && await onSave(url, subscriptions) && !endpoint) setUrl(""); }}>
    <label className="form-field-wide">HTTPS endpoint URL
      <input type="url" required maxLength={2048} value={url} readOnly={Boolean(endpoint)} disabled={busy}
        placeholder="https://receiver.example.com/events" onChange={(event) => setUrl(event.target.value)} aria-describedby="webhook-url-help" />
    </label>
    <p id="webhook-url-help" className="form-helper form-field-wide">Public HTTPS, port 443, without credentials or query parameters.
      {endpoint ? " To change this immutable URL, register a replacement endpoint." : " New endpoints stay paused until you configure and activate their signing secret."}</p>
    <fieldset className="form-field-wide" disabled={busy}>
      <legend>Subscriptions</legend>
      {events.map((name) => <label key={name} className="check-label"><input type="checkbox" checked={subscriptions.includes(name)}
        onChange={(event) => setSubscriptions((current) => event.target.checked ? [...current, name] : current.filter((value) => value !== name))} />{name}</label>)}
    </fieldset>
    <div className="form-footer">
      <p className="form-helper">Select at least one event. Subscription changes apply to future events; existing deliveries remain recorded.</p>
      <Button type="submit" busy={busy} disabled={subscriptions.length === 0}>{busy ? "Saving…" : endpoint ? "Save subscriptions" : "Register endpoint"}</Button>
      {onCancel && <Button variant="quiet" disabled={busy} onClick={onCancel}>Cancel editing</Button>}
    </div>
  </form>;
}
