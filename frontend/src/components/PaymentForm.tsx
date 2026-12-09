import { type Dispatch, type SetStateAction, type FormEvent } from "react";
import type { CreatePaymentInput } from "../types";
import { Button } from "./ui/Button";
import { Feedback } from "./ui/Feedback";
interface Props {
  draft: CreatePaymentInput; onDraftChange: Dispatch<SetStateAction<CreatePaymentInput>>;
  submitting: boolean; error: string | null; confirmation: string | null;
  onSubmit: (payload: CreatePaymentInput) => Promise<boolean>;
}
export function PaymentForm({ draft, onDraftChange, submitting, error, confirmation, onSubmit }: Props) {
  function update(field: keyof CreatePaymentInput, value: string) { onDraftChange((current) => ({ ...current, [field]: value })); }
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await onSubmit({ ...draft, currency: draft.currency.toUpperCase(), description: draft.description?.trim() || undefined });
  }
  return <section className="panel payment-form-panel" aria-labelledby="create-payment-title">
    <div className="panel-heading"><div><p className="section-kicker">Simulator</p><h2 id="create-payment-title">Create a simulated payment</h2></div><p className="section-note">No card or live payment is charged. Results update asynchronously.</p></div>
    <form className="payment-form payment-create-form" onSubmit={submit} aria-busy={submitting}>
      <label>Merchant reference<input required minLength={3} maxLength={64} disabled={submitting} value={draft.merchant_reference} onChange={(e) => update("merchant_reference", e.target.value)} placeholder="order-2026-001" /></label>
      <label>Amount<input required type="number" min="0.01" step="0.01" disabled={submitting} value={draft.amount} onChange={(e) => update("amount", e.target.value)} placeholder="149.99" /></label>
      <label>Currency<input required minLength={3} maxLength={3} disabled={submitting} value={draft.currency} onChange={(e) => update("currency", e.target.value)} placeholder="USD" /></label>
      <label>Customer email<input required type="email" disabled={submitting} value={draft.customer_email} onChange={(e) => update("customer_email", e.target.value)} placeholder="buyer@example.com" /></label>
      <label className="form-field-wide">Description <span className="optional-label" aria-hidden="true">Optional</span><textarea rows={2} disabled={submitting} value={draft.description} onChange={(e) => update("description", e.target.value)} placeholder="A short description of this operation" /></label>
      <div className="form-footer"><p className="form-helper">Use <code>retry</code> in the reference for a transient failure or <code>fail</code> for a terminal failure. A saved request is not a confirmed payment.</p><Button type="submit" busy={submitting}>{submitting ? "Creating..." : "Create payment"}</Button></div>
      {error && <Feedback>{error}</Feedback>}
      {confirmation && <p className="form-confirmation" role="status">{confirmation}</p>}
    </form>
  </section>;
}
