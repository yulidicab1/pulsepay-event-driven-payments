import type { ReactNode } from "react";
import { Icon } from "./Icon";
export function Feedback({ children, tone = "error" }: { children: ReactNode; tone?: "error" | "warning" | "success" | "neutral" }) {
  return <div className={`feedback feedback-${tone}`} role={tone === "error" ? "alert" : "status"}>
    <Icon name={tone === "success" ? "check" : tone === "neutral" ? "clock" : "alert"} /><div>{children}</div>
  </div>;
}
export function EmptyState({ title, children }: { title: string; children: ReactNode }) {
  return <div className="empty-state"><span className="empty-state-icon"><Icon name="overview" /></span><h3>{title}</h3><div>{children}</div></div>;
}
