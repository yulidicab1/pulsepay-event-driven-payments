import type { ComponentProps } from "react";
import type { PaymentRecord } from "../types";
import { needsReconciliation } from "../paymentPresentation";
import { PaymentDetailPanel } from "./PaymentDetailPanel";
import { PaymentTable } from "./PaymentTable";
import { SummaryCard } from "./SummaryCard";
import { PageHeader } from "./ui/PageHeader";
export function Reconciliation({ payments, known, table, detail }: { payments: PaymentRecord[]; known: boolean; table: ComponentProps<typeof PaymentTable>; detail: ComponentProps<typeof PaymentDetailPanel> }) {
  const followUp = payments.filter(needsReconciliation);
  const unknown = followUp.filter((p) => p.provider_state === "unknown").length;
  const review = followUp.filter((p) => p.provider_state === "review_required").length;
  return <>
    <PageHeader title="Reconciliation" description="Understand provider uncertainty and operations that need verification." />
    <div className="read-only-notice"><strong>Read-only follow-up</strong><span>The worker reconciles existing operations when safe. This workspace cannot force a charge or resolve a financial state.</span></div>
    <section className="metrics-row reconciliation-metrics" aria-label="Reconciliation totals">
      <SummaryCard label="Result not confirmed" value={known ? unknown : "—"} hint="Provider outcome remains uncertain" tone="warning" />
      <SummaryCard label="Review required" value={known ? review : "—"} hint="Automatic processing is paused" tone="warning" />
      <SummaryCard label="Other follow-up" value={known ? followUp.length - unknown - review : "—"} hint="Pending, action needed or historical" tone="neutral" />
    </section>
    <div className="ledger-grid"><PaymentTable {...table} followUp /><PaymentDetailPanel {...detail} /></div>
  </>;
}
