import type { PaymentEventItem, PaymentRecord } from "../types";
import { formatCurrency, formatDateTime } from "../format";
import { describePayment, providerNotice } from "../paymentPresentation";
import { StatusBadge } from "./StatusBadge";
import { EmptyState, Feedback } from "./ui/Feedback";
interface Props { payment: PaymentRecord | null; error: string | null; events: PaymentEventItem[]; loading: boolean; }
export function PaymentDetailPanel({ payment, error, events, loading }: Props) {
  if (!payment) return <aside id="payment-detail" className="panel detail-panel" tabIndex={-1} aria-label="Payment details">
    {loading ? <p role="status">Loading payment details...</p> : <EmptyState title="Inspect an operation"><p>Select a reference to view its financial state, provider information and processing history.</p></EmptyState>}
  </aside>;
  const notice = providerNotice(payment);
  return <aside id="payment-detail" className="panel detail-panel" tabIndex={-1} aria-labelledby="payment-detail-title" aria-busy={loading}>
    <div className="panel-heading"><div><p className="section-kicker">Operation details</p><h2 id="payment-detail-title">{payment.merchant_reference}</h2></div><StatusBadge status={payment.status} /></div>
    <div className="detail-amount">{formatCurrency(payment.amount, payment.currency)}<span>{payment.processing_backend === "stripe" ? "Stripe test" : payment.processing_backend === "simulator" ? "Simulator" : "Historical record"}</span></div>
    {error && <Feedback>{error}</Feedback>}
    {notice && <section className="detail-section provider-notice" role="status"><h3>{notice.title}</h3><StatusBadge status={notice.label} /></section>}
    <section className="detail-section"><h3>What this means</h3><p>{describePayment(payment)}</p></section>
    <dl className="metadata-list"><div><dt>Customer</dt><dd>{payment.customer_email}</dd></div><div><dt>Payment ID</dt><dd><code>{payment.id}</code></dd></div><div><dt>Created</dt><dd>{formatDateTime(payment.created_at)}</dd></div><div><dt>Last updated</dt><dd>{formatDateTime(payment.updated_at)}</dd></div><div><dt>Retries used</dt><dd>{payment.retry_count}</dd></div><div><dt>Latest queue status</dt><dd>{payment.provider_state === "review_required" ? "Paused for review" : events[0]?.status ?? (error ? "Unavailable" : loading ? "Loading…" : "Awaiting queue activity")}</dd></div></dl>
    {payment.description && <section className="detail-section"><h3>Description</h3><p>{payment.description}</p></section>}
    {payment.provider_reference && <section className="detail-section"><h3>Stripe reference</h3><code className="provider-reference">{payment.provider_reference}</code></section>}
    {payment.provider_status && <section className="detail-section"><h3>Last provider status</h3><p>{payment.provider_status.replace(/_/g, " ")}</p></section>}
    {payment.failure_reason && <section className={`detail-section ${payment.status === "FAILED" ? "danger-callout" : "provider-notice"}`}><h3>{payment.status === "FAILED" ? "Failure information" : "Processing note"}</h3><p>{payment.failure_reason}</p></section>}
    <section className="detail-section"><h3>Worker queue history</h3><p className="form-helper">Queue processing is separate from the provider's financial result.</p>
      {loading && <p role="status">Loading queue history...</p>}
      <ol className="timeline">{!events.length ? <li className="timeline-empty">{error ? "Queue history is unavailable until a read succeeds." : loading ? "Reading queue events…" : "No queue events recorded yet."}</li> : events.map((event) => <li key={event.id} className="timeline-item"><div className="timeline-topline"><strong>{event.event_type}</strong><StatusBadge status={payment.provider_state === "review_required" && event.status === "FAILED" ? "REVIEW_REQUIRED" : event.status} /></div><p>Attempt {event.attempts} · queued for {formatDateTime(event.available_at)}</p>{event.last_error && <p className="timeline-error">{event.last_error}</p>}</li>)}</ol>
    </section>
  </aside>;
}
