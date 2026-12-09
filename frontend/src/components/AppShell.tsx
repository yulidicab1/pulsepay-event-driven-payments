import { useEffect, useRef, type ReactNode } from "react";
import type { SessionInfo } from "../types";
import { workspaceHref, type View } from "../hooks/useNavigation";
import { Button } from "./ui/Button";
import { Icon } from "./ui/Icon";
const sections = [{ view: "overview", label: "Overview" }, { view: "payments", label: "Payments" }, { view: "reconciliation", label: "Reconciliation" }, { view: "webhooks", label: "Webhooks" }, { view: "account", label: "Account" }] as const;
export function Brand() {
  return <span className="brand"><svg viewBox="0 0 32 32" aria-hidden="true" focusable="false"><rect width="32" height="32" rx="9" fill="currentColor" /><path d="M6 17h5l3-7 4 13 3-6h5" fill="none" stroke="#0B1F33" strokeWidth="2.3" strokeLinecap="round" strokeLinejoin="round" /></svg><span>PulsePay<span className="brand-caption">PAYMENT OPERATIONS</span></span></span>;
}
function Navigation({ view, onNavigate }: { view: View; onNavigate?: () => void }) {
  return <nav aria-label="Workspace" className="primary-navigation">{sections.map((section) => <a key={section.view} href={workspaceHref(section.view)} aria-current={view === section.view ? "page" : undefined} onClick={onNavigate}>
    <Icon name={section.view} /><span>{section.label}</span><Icon name="arrow" />
  </a>)}</nav>;
}
export function AppShell({ session, view, onSignOut, children }: { session: SessionInfo; view: View; onSignOut: () => void; children: ReactNode }) {
  const drawer = useRef<HTMLDialogElement>(null);
  const toggle = useRef<HTMLButtonElement>(null);
  const previousView = useRef<View | null>(null);
  const title = sections.find((section) => section.view === view)?.label ?? "Page not found";
  function closeDrawer() { drawer.current?.close(); toggle.current?.focus(); }
  useEffect(() => {
    document.title = `${title} · PulsePay`;
    if (previousView.current !== view) document.getElementById("main-content")?.focus({ preventScroll: true });
    previousView.current = view;
    drawer.current?.close();
  }, [title, view]);
  useEffect(() => {
    const desktop = window.matchMedia("(min-width: 1100px)");
    const resize = () => { if (desktop.matches) drawer.current?.close(); };
    desktop.addEventListener("change", resize);
    return () => desktop.removeEventListener("change", resize);
  }, []);
  return <div className="workspace-shell">
    <a className="skip-link" href="#main-content" onClick={(event) => { event.preventDefault(); document.getElementById("main-content")?.focus(); }}>Skip to main content</a>
    <aside className="sidebar" aria-label="Application"><a className="brand-link" href={workspaceHref("overview")}><Brand /><span className="sr-only"> overview</span></a>
      <p className="navigation-label">Workspace</p><Navigation view={view} />
      <div className="sidebar-footer"><Icon name="shield" /><div><strong>Test environment</strong><p>Simulator &amp; Stripe test</p></div></div>
    </aside>
    <div className="workspace-body">
      <header className="workspace-topbar"><div className="topbar-context">
        <button ref={toggle} type="button" className="icon-button mobile-menu-toggle" aria-label="Open workspace navigation" aria-haspopup="dialog" onClick={() => drawer.current?.showModal()}><Icon name="menu" /></button>
        <span className="topbar-merchant">Merchant workspace <span className="topbar-divider">/</span> <strong>{title}</strong></span>
      </div><div className="topbar-account"><span className="environment-badge">TEST MODE</span><span className="account-email">{session.email}</span><Button variant="quiet" onClick={onSignOut}><Icon name="logout" />Sign out</Button></div></header>
      <main id="main-content" className="workspace-content" tabIndex={-1}>{children}</main>
      <footer className="workspace-footer"><span>PulsePay · Payment operations</span><span>All payment amounts retain their original currency.</span></footer>
    </div>
    <dialog ref={drawer} className="navigation-drawer" aria-labelledby="navigation-title" onCancel={(event) => { event.preventDefault(); closeDrawer(); }}>
      <div className="drawer-heading"><h2 id="navigation-title">Navigation</h2><button type="button" className="icon-button" aria-label="Close workspace navigation" onClick={closeDrawer}><Icon name="close" /></button></div>
      <Brand /><Navigation view={view} onNavigate={closeDrawer} /><p className="drawer-note">Simulator &amp; Stripe test</p>
    </dialog>
  </div>;
}
