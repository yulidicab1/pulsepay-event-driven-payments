import { useCallback } from "react";
import { fetchWebhookDeliveries } from "../api/client";
import { formatCurrency, formatDateTime } from "../format";
import { workspaceHref } from "../hooks/useNavigation";
import { useWebhookPage, useWebhooks } from "../hooks/useWebhooks";
import { providerNotice } from "../paymentPresentation";
import type { PaymentRecord, WebhookEndpoint } from "../types";
import { SummaryCard } from "./SummaryCard";
import { DeliveryStatusBadge, StatusBadge } from "./StatusBadge";
import { Button } from "./ui/Button";
import { EmptyState, Feedback } from "./ui/Feedback";
import { Icon } from "./ui/Icon";
import { PageHeader } from "./ui/PageHeader";
function PaymentLink({ payment }: { payment: PaymentRecord }) {
  return <a className="operation-link" href={workspaceHref("payments", payment.id)}><span className="operation-symbol"><Icon name="payments" /></span><span className="operation-reference"><strong>{payment.merchant_reference}</strong><span>{payment.processing_backend === "stripe" ? "Stripe test" : payment.processing_backend === "simulator" ? "Simulator" : "Historical record"} · {formatDateTime(payment.created_at)}</span></span><span className="operation-amount">{formatCurrency(payment.amount, payment.currency)}<StatusBadge status={payment.status} /></span><Icon name="arrow" /></a>;
}
function RecentDeliveries({ endpoint }: { endpoint: WebhookEndpoint }) {
  const load = useCallback((signal: AbortSignal) => fetchWebhookDeliveries(endpoint.id, 0, 3, signal), [endpoint.id]);
  const { items, loading, error } = useWebhookPage(load);
  return <div className="webhook-activity" aria-busy={loading}>
    <div className="activity-context"><span>Latest deliveries for this endpoint</span><a href={workspaceHref("webhooks", endpoint.id)}>View delivery history <Icon name="arrow" /></a></div>
    {error && <Feedback>{error} Reads retry automatically.</Feedback>}
    {loading && <p role="status" className="loading-copy">Loading delivery activity…</p>}
    {!loading && !error && !items.length && <EmptyState title="No deliveries yet"><p>Future subscribed events are queued while this endpoint is enabled.</p></EmptyState>}
    {!!items.length && <ul className="delivery-preview">{items.map((delivery) => <li key={delivery.id}><span className={`event-marker event-${delivery.status.toLowerCase()}`}><Icon name={delivery.status === "COMPLETED" ? "check" : delivery.status === "FAILED" ? "alert" : "clock"} /></span><span><strong>{delivery.event_type}</strong><span className="preview-date">{formatDateTime(delivery.created_at)}</span></span><DeliveryStatusBadge delivery={delivery} /><span className="preview-attempts">{delivery.attempts} {delivery.attempts === 1 ? "attempt" : "attempts"}</span></li>)}</ul>}
  </div>;
}
function WebhookOverview() {
  const { endpoints, loading, error, selectedId, selectEndpoint } = useWebhooks();
  const selected = endpoints.find((endpoint) => endpoint.id === selectedId);
  const enabled = endpoints.filter((endpoint) => endpoint.enabled).length;
  return <section className="panel overview-webhooks" aria-labelledby="webhook-overview-title" aria-busy={loading}>
    <div className="panel-heading"><div><p className="section-kicker">Connected receivers</p><h2 id="webhook-overview-title">Webhook activity</h2></div><a className="text-link" href={workspaceHref("webhooks")}>Manage endpoints <Icon name="arrow" /></a></div>
    {error && <Feedback>{error} Reads retry automatically.</Feedback>}
    {loading ? <p role="status" className="loading-copy">Loading webhook endpoints…</p> : !error && !endpoints.length ? <EmptyState title="Connect your first receiver"><p>Register and activate an endpoint to receive signed payment events.</p><a className="button button-secondary" href={workspaceHref("webhooks")}>Set up webhooks</a></EmptyState> : null}
    {!!endpoints.length && <><div className="endpoint-overview-bar"><div className="endpoint-counts"><span><strong>{enabled}</strong> enabled</span><span><strong>{endpoints.length - enabled}</strong> paused</span><span><strong>{endpoints.filter((endpoint) => endpoint.pending_version).length}</strong> pending activation</span></div>
      <div className="endpoint-picker"><label htmlFor="overview-endpoint">Endpoint</label><select id="overview-endpoint" value={selectedId ?? ""} onChange={(event) => selectEndpoint(event.target.value)}>{endpoints.map((endpoint) => <option key={endpoint.id} value={endpoint.id}>{endpoint.url}</option>)}</select></div></div>
      {selected && <RecentDeliveries key={selected.id} endpoint={selected} />}</>}
    <p className="section-footnote">Delivery status is independent of payment status. An acknowledgement confirms an HTTP 2xx response.</p>
  </section>;
}
export function Overview({ payments, loading, error, lastReadAt, onRefresh }: { payments: PaymentRecord[]; loading: boolean; error: string | null; lastReadAt: Date | null; onRefresh: () => void }) {
  const recent = [...payments].sort((a, b) => b.created_at.localeCompare(a.created_at)).slice(0, 5);
  const attention = payments.filter((payment) => providerNotice(payment) || (payment.processing_backend === null && ["PENDING", "PROCESSING"].includes(payment.status)));
  const counts = payments.reduce((total, payment) => { total[payment.status] += 1; return total; }, { PENDING: 0, PROCESSING: 0, COMPLETED: 0, FAILED: 0 });
  const unavailable = loading || (Boolean(error) && lastReadAt === null);
  const value = (count: number) => unavailable ? "—" : count;
  return <>
    <PageHeader title="Overview" description="A clear view of your payments and connected receivers." action={<a className="button button-primary" href={workspaceHref("payments")}><span className="plus-sign" aria-hidden="true">+</span>Create simulated payment</a>} />
    <div className="overview-sync"><span><Icon name="clock" />{error ? (lastReadAt ? "Updates interrupted · last confirmed data shown" : "Updates interrupted · awaiting a confirmed read") : loading ? "Reading your operations…" : lastReadAt ? `Last read ${lastReadAt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}` : "Waiting for data"}</span><span>Simulator &amp; Stripe test records</span></div>
    {error && <Feedback>{error} <Button variant="secondary" onClick={onRefresh}>Retry reading operations</Button></Feedback>}
    <section className="metrics-row" aria-label="Payment totals" aria-busy={loading}>
      <SummaryCard label="Total operations" value={value(payments.length)} hint="Payments in your workspace" tone="neutral" />
      <SummaryCard label="Completed" value={value(counts.COMPLETED)} hint="Confirmed completed payments" tone="success" />
      <SummaryCard label="In progress" value={value(counts.PENDING + counts.PROCESSING)} hint="Pending or processing" tone="warning" />
      <SummaryCard label="Confirmed failures" value={value(counts.FAILED)} hint="Terminal payment failures" tone="danger" />
    </section>
    <div className="overview-grid"><section className="panel recent-operations" aria-labelledby="recent-title" aria-busy={loading}>
      <div className="panel-heading"><div><p className="section-kicker">Your workspace</p><h2 id="recent-title">Recent payments</h2></div><a className="text-link" href={workspaceHref("payments")}>View all <Icon name="arrow" /></a></div>
      {loading ? <div className="skeleton-list" role="status" aria-label="Loading recent payments"><span /><span /><span /></div> : !payments.length && !error ? <EmptyState title="Your first operation starts here"><p>Create a simulated payment to follow its processing and events.</p><a className="button button-secondary" href={workspaceHref("payments")}>Create a payment</a></EmptyState> : !payments.length ? <p>Operations are unavailable until a read succeeds.</p> : <ul className="operation-list">{recent.map((payment) => <li key={payment.id}><PaymentLink payment={payment} /></li>)}</ul>}
    </section><section className="panel attention-panel" aria-labelledby="attention-title" aria-busy={loading}>
      <div className="panel-heading"><div><p className="section-kicker">Provider follow-up</p><h2 id="attention-title">Needs attention</h2></div><span className="attention-count">{unavailable ? "—" : attention.length}</span></div>
      {unavailable ? <p className="loading-copy">{loading ? "Checking operation states…" : "Operation states are currently unavailable."}</p> : attention.length ? <ul className="attention-list">{attention.slice(0, 4).map((payment) => {
        const notice = providerNotice(payment);
        return <li key={payment.id}><a href={workspaceHref("reconciliation", payment.id)}><span className="attention-symbol"><Icon name={notice?.label === "UNKNOWN" ? "clock" : "alert"} /></span><span><strong>{notice?.title ?? "Historical record"}</strong><span>{payment.merchant_reference}</span></span><Icon name="arrow" /></a></li>;
      })}</ul> : <EmptyState title="No follow-up flags"><p>No current operation requires provider follow-up.</p></EmptyState>}
      <p className="section-footnote">An uncertain result is not a confirmed failure. Inspect the existing operation before taking action.</p>
    </section></div>
    <WebhookOverview />
  </>;
}
