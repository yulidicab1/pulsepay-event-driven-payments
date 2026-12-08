import type { PaymentStatus, QueueMessageStatus } from "../types";

interface StatusBadgeProps {
  label?: string;
  status: PaymentStatus | QueueMessageStatus | "UNKNOWN" | "REVIEW_REQUIRED" | "REQUIRES_ACTION";
}

export function StatusBadge({ status, label }: StatusBadgeProps) {
  return <span className={`status-badge status-${status.toLowerCase()}`}>{label ?? status.replace(/_/g, " ")}</span>;
}
