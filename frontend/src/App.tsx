import { useEffect, useRef, useState } from "react";
import { ApiError, fetchSession, login, logout } from "./api/client";
import { AppShell, Brand } from "./components/AppShell";
import { Account } from "./components/Account";
import { Reconciliation } from "./components/Reconciliation";
import { needsReconciliation } from "./paymentPresentation";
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
  const [query, setQuery] = useState("");
  const followUp = route.view === "reconciliation";
  const payments = usePayments(["overview", "payments", "reconciliation"].includes(route.view), route.view === "payments" || followUp ? route.id : undefined, route.view === "payments" || followUp, followUp, route.filter, route.view === "payments" ? query : "");
  const creation = usePaymentCreation((record) => {
    payments.recordCreated(record);
    if (routeRef.current.view === "payments") navigate("payments", record.id, routeRef.current.filter);
  });
  const filtered = payments.visiblePayments;
  const missing = (route.view === "payments" || followUp) && route.id && !payments.loading && !payments.error && !payments.selectedPayment;
  return <AppShell session={session} view={route.view} onSignOut={onSignOut}>
    {route.view === "overview" ? <Overview payments={payments.payments} loading={payments.loading} error={payments.error} lastReadAt={payments.lastReadAt} onRefresh={payments.refreshPayments} /> : null}
    {route.view === "payments" ? <section className="payments-workspace">
      <PageHeader title="Payments" description="Create simulated payments and inspect your existing operations." />
      {payments.error && <Feedback>{payments.error}</Feedback>}
      {route.id && payments.selectedPayment && !filtered.some((payment) => payment.id === route.id) && <p className="read-only-notice">The selected operation is outside the current filter or search. Its own reference and state remain shown in the details.</p>}

        <PaymentForm draft={creation.draft} onDraftChange={creation.setDraft} submitting={creation.submitting} error={creation.error} confirmation={creation.confirmation} onSubmit={creation.submit} />
      <div className="ledger-grid"><PaymentTable query={query} onQueryChange={setQuery} payments={filtered} loading={payments.loading} unavailable={Boolean(payments.error) && payments.lastReadAt === null} activeStatus={route.filter} selectedPaymentId={payments.selectedId}
          onStatusChange={(filter) => navigate("payments", route.id, filter)} onSelectPayment={(id) => navigate("payments", id, route.filter)} />
      {missing ? <aside className="panel"><h2>Payment not found</h2><p>This payment is unavailable in your workspace.</p><a href="#/payments">Return to your payments</a></aside> : <PaymentDetailPanel payment={payments.selectedPayment} events={payments.events} error={payments.detailError} loading={payments.loading || payments.detailLoading} />}</div>
    </section> : null}
    {followUp ? <>
      {payments.error && <Feedback>{payments.error}</Feedback>}
      {missing && <Feedback>This payment is unavailable in your workspace.</Feedback>}
      {payments.selectedPayment && !needsReconciliation(payments.selectedPayment) && <p className="read-only-notice">This operation is no longer in the follow-up list. Its confirmed state is shown below.</p>}
      <Reconciliation payments={payments.payments} known={!payments.loading && (!payments.error || payments.lastReadAt !== null)}
        table={{ payments: filtered, loading: payments.loading, unavailable: Boolean(payments.error) && payments.lastReadAt === null, activeStatus: route.filter, selectedPaymentId: payments.selectedId, onStatusChange: (filter) => navigate("reconciliation", route.id, filter), onSelectPayment: (id) => navigate("reconciliation", id, route.filter) }}
        detail={{ payment: payments.selectedPayment, events: payments.events, error: payments.detailError, loading: payments.loading || payments.detailLoading }} />
    </> : null}
    {route.view === "account" ? <Account session={session} onSignOut={onSignOut} /> : null}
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
