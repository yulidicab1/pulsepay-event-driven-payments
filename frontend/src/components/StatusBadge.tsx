import type { WebhookDelivery } from "../types";
import type { PaymentStatus, QueueMessageStatus } from "../types";

interface StatusBadgeProps {
  label?: string;
  status: PaymentStatus | QueueMessageStatus | "UNKNOWN" | "REVIEW_REQUIRED" | "REQUIRES_ACTION";
}

export function StatusBadge({ status, label }: StatusBadgeProps) {
  return <span className={`status-badge status-${status.toLowerCase()}`}>{label ?? status.replace(/_/g, " ")}</span>;
}

export function DeliveryStatusBadge({ delivery }: { delivery: Pick<WebhookDelivery, "status" | "blocked_reason"> }) {
  const labels = { PENDING: "Waiting / retry scheduled", PROCESSING: "Awaiting acknowledgement", COMPLETED: "Acknowledged", FAILED: "Delivery failed" };
  return <StatusBadge status={delivery.status} label={delivery.blocked_reason ? "Paused for review" : labels[delivery.status]} />;
}
