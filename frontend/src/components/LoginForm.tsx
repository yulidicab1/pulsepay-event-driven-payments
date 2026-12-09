import { useEffect, useRef, useState, type FormEvent } from "react";
import { Brand } from "./AppShell";
import { Button } from "./ui/Button";
import { Feedback } from "./ui/Feedback";
import { Icon } from "./ui/Icon";
interface LoginFormProps { onSubmit: (email: string, password: string) => Promise<void>; }
export function LoginForm({ onSubmit }: LoginFormProps) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [visible, setVisible] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const locked = useRef(false);
  useEffect(() => { document.title = "Sign in · PulsePay"; }, []);
  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (locked.current) return;
    locked.current = true; setSubmitting(true); setError(null);
    try { await onSubmit(email, password); }
    catch (failure) { setError(failure instanceof Error ? failure.message : "Unable to sign in."); }
    finally { locked.current = false; setSubmitting(false); }
  }
  return <main className="login-page">
    <section className="login-introduction" aria-labelledby="login-product-title"><Brand /><div className="login-message"><p className="login-kicker">Built for clarity</p><h2 id="login-product-title">Every operation.<br />A clearer picture.</h2><p>Payments, provider follow-up and connected receivers. One focused workspace for your merchant operations.</p>
      <div className="login-principles"><span><Icon name="payments" />Payment operations</span><span><Icon name="clock" />Clear processing states</span><span><Icon name="webhooks" />Signed event delivery</span></div></div><p className="login-environment">Simulator &amp; Stripe test · No live payments</p></section>
    <section className="login-access" aria-labelledby="login-title"><div className="login-mobile-brand"><Brand /></div><div className="login-form-container"><span className="environment-badge">MERCHANT ACCESS</span><h1 id="login-title">Sign in</h1><p className="login-description">Welcome back. Access your payment workspace.</p>
      <form className="payment-form login-form" onSubmit={handleSubmit} aria-busy={submitting}>
        <label htmlFor="login-email">Email<input id="login-email" type="email" autoComplete="username" required disabled={submitting} value={email} onChange={(event) => setEmail(event.target.value)} placeholder="you@company.com" /></label>
        <div className="login-password-field"><label htmlFor="login-password">Password</label><div className="password-control"><input id="login-password" type={visible ? "text" : "password"} autoComplete="current-password" required maxLength={128} disabled={submitting} value={password} onChange={(event) => setPassword(event.target.value)} /><button type="button" className="password-toggle" disabled={submitting} aria-controls="login-password" aria-pressed={visible} onClick={() => setVisible((value) => !value)}>{visible ? "Hide password" : "Show password"}</button></div></div>
        {error && <Feedback>{error}</Feedback>}
        <Button type="submit" busy={submitting}>{submitting ? "Signing in..." : "Sign in"}<Icon name="arrow" /></Button>
      </form>
      <p className="login-access-note"><Icon name="shield" />Access is limited to your merchant's operations.</p>
    </div><p className="login-footer">PulsePay · Payment operations, clearly.</p></section>
  </main>;
}
