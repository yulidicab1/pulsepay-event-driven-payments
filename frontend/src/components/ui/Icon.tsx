import type { CSSProperties } from "react";
type Name = "reconciliation" | "account" | "overview" | "payments" | "webhooks" | "arrow" | "clock" | "check" | "alert" | "logout" | "menu" | "close" | "shield";
const paths: Record<Name, string> = {
  reconciliation: "M4 5h16M4 12h10M4 19h8 M17 16l2 2 3-4",
  account: "M16 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0 M4 21v-2a7 7 0 0 1 14 0v2",
  overview: "M3 3h7v7H3z M14 3h7v11h-7z M3 14h7v7H3z M14 18h7v3h-7z",
  payments: "M4 7h15m-4-4 4 4-4 4 M20 17H5m4-4-4 4 4 4",
  webhooks: "M8 5a3 3 0 1 0-3 3 M16 19a3 3 0 1 0 3-3 M7 8l5 8h7 M17 6l-5 8H5",
  arrow: "M5 12h14m-5-5 5 5-5 5", clock: "M12 8v5l3 2 M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0",
  check: "m5 12 4 4L19 6", alert: "M12 8v5m0 4h.01 M10 3 2 19h20L14 3z",
  logout: "M9 4H4v16h5 M10 12h11m-4-4 4 4-4 4", menu: "M4 6h16M4 12h16M4 18h16",
  close: "m6 6 12 12M18 6 6 18", shield: "m12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6z m-4 9 3 3 5-6",
};
export function Icon({ name, style }: { name: Name; style?: CSSProperties }) {
  return <svg className="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false" style={style}><path d={paths[name]} /></svg>;
}
