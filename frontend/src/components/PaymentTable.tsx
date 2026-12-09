import type { PaymentRecord, PaymentFilter } from "../types";
import { formatCurrency, formatDateTime } from "../format";
import { providerNotice } from "../paymentPresentation";
import { StatusBadge } from "./StatusBadge";
interface Props {
  payments: PaymentRecord[]; loading: boolean; unavailable: boolean; activeStatus: PaymentFilter;
  selectedPaymentId: string | null; onStatusChange: (status: PaymentFilter) => void; onSelectPayment: (id: string) => void;
  query?: string; onQueryChange?: (query: string) => void; followUp?: boolean;
}
const filters: PaymentFilter[] = ["ALL", "PENDING", "PROCESSING", "COMPLETED", "FAILED", "UNKNOWN", "REVIEW_REQUIRED"];
export function PaymentTable({ payments, loading, unavailable, activeStatus, selectedPaymentId, onStatusChange, onSelectPayment, query = "", onQueryChange, followUp = false }: Props) {
  return <section className="panel payments-panel" aria-busy={loading} aria-labelledby="payment-list-title">
    <div className="panel-heading"><div><p className="section-kicker">{followUp ? "Provider follow-up" : "Payment ledger"}</p><h2 id="payment-list-title">{followUp ? "Operations to follow up" : "Your operations"}</h2></div>
      <span className="result-count">{loading || unavailable ? "Awaiting data" : `${payments.length} ${payments.length === 1 ? "operation" : "operations"}`}</span></div>
    {onQueryChange && <div className="payment-search"><label htmlFor="payment-search">Search payments</label><input id="payment-search" aria-describedby="payment-search-help" type="search" value={query} maxLength={128} autoComplete="off" placeholder="Reference, payment ID or provider ID" onChange={(e) => onQueryChange(e.target.value)} /><span id="payment-search-help">Searches your merchant's loaded operations. Search text stays in memory.</span></div>}
    <div className="filter-row" role="group" aria-label="Filter payments by status">{filters.filter((status) => !followUp || !["COMPLETED", "FAILED"].includes(status)).map((status) =>
      <button key={status} type="button" className={`filter-chip${activeStatus === status ? " active" : ""}`} aria-pressed={activeStatus === status} onClick={() => onStatusChange(status)}>{status === "ALL" ? followUp ? "All follow-up" : "All payments" : status.replace(/_/g, " ")}</button>)}</div>
    <div className="table-navigation"><p className="form-helper">Select a reference to inspect the operation. Scroll the table horizontally on smaller screens.</p>
      {selectedPaymentId && <a href="#payment-detail" onClick={(event) => { event.preventDefault(); document.getElementById("payment-detail")?.focus(); }}>Read selected details</a>}</div>
    <div className="table-wrapper" role="region" aria-label="Payments table" tabIndex={0}>
      <table className="payments-table"><caption className="sr-only">Payments for your merchant. Select a reference to view details.</caption>
        <thead><tr><th scope="col">Reference / provider</th><th scope="col">Financial state</th><th scope="col">Customer</th><th scope="col" className="amount-cell">Amount / retries</th><th scope="col">Created</th></tr></thead>
        <tbody>{!payments.length ? <tr><td colSpan={5} className="empty-state-cell">{loading ? "Loading payments..." : unavailable ? "Payment data is currently unavailable." : followUp ? "No follow-up operations match this filter." : "No payments match this filter or search."}</td></tr> : payments.map((payment) => {
          const notice = providerNotice(payment);
          return <tr key={payment.id} className={payment.id === selectedPaymentId ? "selected" : undefined} onClick={() => onSelectPayment(payment.id)}>
            <td><div className="reference-cell"><button type="button" className="reference-button" aria-label={`View payment ${payment.merchant_reference}`} aria-pressed={payment.id === selectedPaymentId} onClick={(e) => { e.stopPropagation(); onSelectPayment(payment.id); }}><strong>{payment.merchant_reference}</strong></button>
              <span>{payment.processing_backend === "stripe" ? "Stripe test" : payment.processing_backend === "simulator" ? "Simulator" : "Historical record"}</span>
              {payment.description && <span>{payment.description}</span>}{payment.provider_reference && <code className="provider-reference">{payment.provider_reference}</code>}</div></td>
            <td><StatusBadge status={payment.status} />{notice && <div className="provider-summary"><StatusBadge status={notice.label} /></div>}</td>
            <td className="customer-cell">{payment.customer_email}</td><td className="amount-cell"><strong>{formatCurrency(payment.amount, payment.currency)}</strong><span className="cell-secondary">{payment.retry_count} {payment.retry_count === 1 ? "retry" : "retries"}</span></td><td>{formatDateTime(payment.created_at)}</td>
          </tr>;
        })}</tbody>
      </table>
    </div>
  </section>;
}
