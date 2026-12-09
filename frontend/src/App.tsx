import { useEffect, useRef, useState } from "react";
import { ApiError, fetchSession, login, logout } from "./api/client";
import { AppShell, Brand } from "./components/AppShell";
import { Overview } from "./components/Overview";
import { PaymentDetailPanel } from "./components/PaymentDetailPanel";
import { PaymentForm } from "./components/PaymentForm";
import { PaymentTable } from "./components/PaymentTable";
import { LoginForm } from "./components/LoginForm";
import { WebhookPanel } from "./components/WebhookPanel";
import { Button } from "./components/ui/Button";
import { Feedback } from "./components/ui/Feedback";
import { PageHeader } from "./components/ui/PageHeader";
import { useNavigation, clearWorkspaceRoute } from "./hooks/useNavigation";
import { usePaymentCreation } from "./hooks/usePaymentCreation";
import { usePayments } from "./hooks/usePayments";
import type { SessionInfo } from "./types";

function Workspace({ session, onSignOut }: { session: SessionInfo; onSignOut: () => void }) {
  const { route, navigate } = useNavigation();
  const routeRef = useRef(route); routeRef.current = route;
  const payments = usePayments(route.view === "overview" || route.view === "payments", route.view === "payments" ? route.id : undefined, route.view === "payments");
  const creation = usePaymentCreation((record) => {
    payments.recordCreated(record);
    if (routeRef.current.view === "payments") navigate("payments", record.id, routeRef.current.filter);
  });
  const filtered = payments.payments.filter((payment) => route.filter === "ALL" ||
    (["UNKNOWN", "REVIEW_REQUIRED"].includes(route.filter) ? payment.provider_state === route.filter.toLowerCase() : payment.status === route.filter));
  const missing = route.view === "payments" && route.id && !payments.loading && !payments.error && !payments.selectedPayment;
  return <AppShell session={session} view={route.view} onSignOut={onSignOut}>
    {route.view === "overview" ? <Overview payments={payments.payments} loading={payments.loading} error={payments.error} lastReadAt={payments.lastReadAt} onRefresh={payments.refreshPayments} /> : null}
    {route.view === "payments" ? <section className="payments-workspace">
      <PageHeader title="Payments" description="Create simulated payments and inspect your existing operations." />
      {payments.error && <Feedback>{payments.error}</Feedback>}
      <div className="dashboard-grid"><div className="left-column">
        <PaymentForm draft={creation.draft} onDraftChange={creation.setDraft} submitting={creation.submitting} error={creation.error} confirmation={creation.confirmation} onSubmit={creation.submit} />
        <PaymentTable payments={filtered} loading={payments.loading} unavailable={Boolean(payments.error) && !payments.payments.length} activeStatus={route.filter} selectedPaymentId={payments.selectedId}
          onStatusChange={(filter) => navigate("payments", route.id, filter)} onSelectPayment={(id) => navigate("payments", id, route.filter)} />
      </div>{missing ? <aside className="panel"><h2>Payment not found</h2><p>This payment is unavailable in your workspace.</p><a href="#/payments">Return to your payments</a></aside> : <PaymentDetailPanel payment={payments.selectedPayment} events={payments.events} error={payments.detailError} loading={payments.loading || payments.detailLoading} />}</div>
    </section> : null}
    {route.view === "webhooks" ? <WebhookPanel key={route.id ?? "all"} initialEndpointId={route.id} /> : null}
    {route.view === "not-found" ? <section className="panel"><h1>Page not found</h1><p>Choose an available section in your workspace.</p><a className="button button-primary" href="#/overview">Return to overview</a></section> : null}
  </AppShell>;
}

export default function App() {
  const authenticated = useRef(false);
  const [connectionAttempt, setConnectionAttempt] = useState(0);
  const [session, setSession] = useState<SessionInfo | null>(null);
  const [signingOut, setSigningOut] = useState(false);
  const [logoutUnconfirmed, setLogoutUnconfirmed] = useState(false);
  const [checking, setChecking] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setChecking(true); setError(null);
    const controller = new AbortController();
    const expired = () => { if (authenticated.current) clearWorkspaceRoute(); authenticated.current = false; setSession(null); setError(null); };
    window.addEventListener("session-expired", expired);
    fetchSession(controller.signal).then((next) => {
      if (active) { authenticated.current = true; setSession(next); }
    }).catch((failure) => {
      if (active && (!(failure instanceof ApiError) || failure.status !== 401)) {
        setError("Unable to connect. Refresh the page to try again.");
      }
    }).finally(() => {
      if (active) setChecking(false);
    });
    return () => {
      active = false;
      controller.abort();
      window.removeEventListener("session-expired", expired);
    };
  }, [connectionAttempt]);

  async function handleSignOut() {
    // Hide merchant data immediately, even if the revocation response is lost.
    authenticated.current = false;
    clearWorkspaceRoute();
    setSession(null);
    setError(null);
    setSigningOut(true);
    try {
      await logout();
      setLogoutUnconfirmed(false);
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) {
        setLogoutUnconfirmed(false);
      } else {
        setLogoutUnconfirmed(true);
        setError("Sign out could not be confirmed. Retry to revoke this browser session.");
      }
    } finally {
      setSigningOut(false);
    }
  }

  if (checking || signingOut) return <main className="session-shell"><Brand /><div className="session-progress" role="status"><span className="button-spinner" aria-hidden="true" />{signingOut ? "Signing out..." : "Checking your session..."}</div></main>;
  if (error && !session) return <main className="session-shell"><Brand /><section className="panel session-error">
    <Feedback>{error}</Feedback>
    {logoutUnconfirmed ? <Button onClick={() => void handleSignOut()}>Retry sign out</Button> : <Button onClick={() => setConnectionAttempt((value) => value + 1)}>Retry connection</Button>}
  </section></main>;
  if (!session) return <LoginForm onSubmit={async (email, password) => { const next = await login(email, password); authenticated.current = true; setSession(next); }} />;

  return <Workspace key={session.merchant_id} session={session} onSignOut={() => void handleSignOut()} />;
}
