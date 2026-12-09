import { useEffect, useRef, useState } from "react";

import { fetchPaymentEvents, fetchPayments } from "../api/client";
import type { PaymentEventItem, PaymentRecord, PaymentFilter } from "../types";

import { needsReconciliation } from "../paymentPresentation";

import { startPolling } from "./polling";

export function usePayments(enabled = true, requestedId?: string, detailsEnabled = true, followUpOnly = false, filter: PaymentFilter = "ALL", query = "") {
  const [payments, setPayments] = useState<PaymentRecord[]>([]);
  const [selectedId, selectPayment] = useState<string | null>(null);
  const [events, setEvents] = useState<PaymentEventItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [detailError, setDetailError] = useState<string | null>(null);
  const revision = useRef(0);
  const [refresh, setRefresh] = useState(0);
  const [lastReadAt, setLastReadAt] = useState<Date | null>(null);
  const scoped = followUpOnly ? payments.filter(needsReconciliation) : payments;
  const candidates = scoped.filter((payment) => filter === "ALL" ||
    (["UNKNOWN", "REVIEW_REQUIRED"].includes(filter) ? payment.provider_state === filter.toLowerCase() : payment.status === filter))
    .filter((payment) => !query.trim() || [payment.merchant_reference, payment.id, payment.provider_reference ?? ""].some((value) => value.toLowerCase().includes(query.trim().toLowerCase())));
  const detailId = requestedId ?? (candidates.some((payment) => payment.id === selectedId) ? selectedId : candidates[0]?.id ?? null);

  useEffect(() => {
    if (!enabled) return;
    const generation = revision.current;
    return startPolling(async (signal) => {
      try {
        const next = await fetchPayments(signal);
        if (signal.aborted || generation !== revision.current) return;
        setPayments(next);
        setLastReadAt(new Date());
        selectPayment((current) => next.some((payment) => payment.id === current) ? current : next[0]?.id ?? null);
        setError(null);
      } catch (failure) {
        if (!signal.aborted && generation === revision.current) {
          setError(failure instanceof Error ? failure.message : "Unable to load payments.");
        }
      } finally {
        if (!signal.aborted && generation === revision.current) setLoading(false);
      }
    });
  }, [refresh, enabled]);

  useEffect(() => {
    setEvents([]);
    setDetailError(null);
    setDetailLoading(enabled && detailsEnabled && Boolean(detailId));
    if (!enabled || !detailsEnabled || !detailId) return;
    return startPolling(async (signal) => {
      try {
        const next = await fetchPaymentEvents(detailId, signal);
        if (!signal.aborted) { setEvents(next); setDetailError(null); }
      } catch (failure) {
        if (!signal.aborted) setDetailError(failure instanceof Error ? failure.message : "Unable to load queue history.");
      } finally {
        if (!signal.aborted) setDetailLoading(false);
      }
    });
  }, [detailId, enabled, detailsEnabled]);

  function recordCreated(payment: PaymentRecord) {
    // Invalidate an older list response before React runs effect cleanup.
    revision.current += 1;
    setPayments((current) => [payment, ...current.filter((item) => item.id !== payment.id)]);
    selectPayment(payment.id);
    setRefresh((current) => current + 1);
  }

  return { payments, visiblePayments: candidates, selectedId: detailId, selectPayment, events, loading, detailLoading, error, detailError,
    selectedPayment: payments.find((payment) => payment.id === detailId) ?? null, recordCreated, lastReadAt, refreshPayments: () => setRefresh((value) => value + 1) };
}
