import { useEffect, useState } from "react";
import type { PaymentFilter } from "../types";
export type View = "overview" | "payments" | "webhooks" | "reconciliation" | "account" | "not-found";
export interface WorkspaceRoute { view: View; id?: string; filter: PaymentFilter; }
const filters: PaymentFilter[] = ["ALL", "PENDING", "PROCESSING", "COMPLETED", "FAILED", "UNKNOWN", "REVIEW_REQUIRED"];
function readRoute(): WorkspaceRoute {
  const [path, query] = (window.location.hash.slice(1) || "/overview").split("?");
  const match = /^\/(overview|payments|webhooks|reconciliation|account)(?:\/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}))?$/.exec(path);
  const filter = new URLSearchParams(query).get("status") as PaymentFilter | null;
  if (!match || (["overview", "account"].includes(match[1]) && match[2]) || (filter !== null && !filters.includes(filter))) return { view: "not-found", filter: "ALL" };
  return { view: match[1] as View, id: match[2], filter: filter ?? "ALL" };
}
export function workspaceHref(view: Exclude<View, "not-found">, id?: string, filter: PaymentFilter = "ALL") {
  return `#/${view}${id ? "/" + encodeURIComponent(id) : ""}${filter !== "ALL" ? "?status=" + filter : ""}`;
}
export function useNavigation() {
  const [route, setRoute] = useState(readRoute);
  useEffect(() => {
    const update = () => setRoute(readRoute());
    window.addEventListener("hashchange", update);
    return () => window.removeEventListener("hashchange", update);
  }, []);
  return { route, navigate: (view: Exclude<View, "not-found">, id?: string, filter: PaymentFilter = "ALL") => { window.location.hash = workspaceHref(view, id, filter); } };
}
export function clearWorkspaceRoute() {
  window.history.replaceState(null, "", window.location.pathname + window.location.search + "#/overview");
}
