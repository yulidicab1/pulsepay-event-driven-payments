import { useEffect, useRef, useState } from "react";
import { ApiError, createPayment } from "../api/client";
import type { CreatePaymentInput, PaymentRecord } from "../types";
const initialDraft: CreatePaymentInput = { merchant_reference: "", amount: "", currency: "USD", customer_email: "", description: "" };
// One merchant-scoped instance survives ordinary navigation, never logout.
export function usePaymentCreation(onCreated: (payment: PaymentRecord) => void) {
  const [draft, setDraft] = useState<CreatePaymentInput>(initialDraft);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmation, setConfirmation] = useState<string | null>(null);
  const locked = useRef(false);
  const creation = useRef<{ payload: string; key: string } | null>(null);
  const active = useRef(false);
  const controller = useRef<AbortController | null>(null);
  useEffect(() => { active.current = true; return () => { active.current = false; controller.current?.abort(); }; }, []);
  async function submit(payload: CreatePaymentInput): Promise<boolean> {
    if (locked.current) return false;
    locked.current = true;
    setSubmitting(true); setError(null); setConfirmation(null);
    const fingerprint = JSON.stringify(payload);
    if (creation.current?.payload !== fingerprint) creation.current = { payload: fingerprint, key: crypto.randomUUID() };
    const request = new AbortController(); controller.current = request;
    try {
      const created = await createPayment(payload, creation.current.key, request.signal);
      if (!active.current || request.signal.aborted) return false;
      onCreated(created); creation.current = null; setDraft(initialDraft);
      setConfirmation("Payment saved. Follow its status in the payment list.");
      return true;
    } catch (failure) {
      if (active.current && !request.signal.aborted) setError(failure instanceof ApiError && (failure.status === 0 || failure.status >= 500)
        ? "Creation could not be confirmed. Retry this unchanged form to check the same request."
        : failure instanceof Error ? failure.message : "Unable to create payment.");
      return false;
    } finally {
      locked.current = false;
      if (active.current && !request.signal.aborted) setSubmitting(false);
    }
  }
  return { draft, setDraft, submitting, error, confirmation, submit };
}
