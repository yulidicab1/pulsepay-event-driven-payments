import type { SessionInfo } from "../types";
import { Button } from "./ui/Button";
import { Icon } from "./ui/Icon";
import { PageHeader } from "./ui/PageHeader";
export function Account({ session, onSignOut }: { session: SessionInfo; onSignOut: () => void }) {
  return <>
    <PageHeader title="Account" description="Your signed-in identity and merchant workspace." />
    <div className="account-grid"><section className="panel" aria-labelledby="identity-title"><div className="panel-heading"><div><p className="section-kicker">Current session</p><h2 id="identity-title">Merchant access</h2></div><Icon name="account" /></div>
      <dl className="metadata-list"><div><dt>Email</dt><dd>{session.email}</dd></div><div><dt>Merchant ID</dt><dd><code>{session.merchant_id}</code></dd></div><div><dt>Environment</dt><dd>Simulator &amp; Stripe test</dd></div></dl>
      <p className="section-footnote">This identity can view and operate only within its authenticated merchant. API keys are reserved for server integrations and are not displayed here.</p>
    </section><section className="panel" aria-labelledby="session-title"><div className="panel-heading"><div><p className="section-kicker">Browser access</p><h2 id="session-title">Session security</h2></div><Icon name="shield" /></div>
      <p className="form-helper">Sessions are managed by the backend. Expired or revoked access requires a new sign-in. Signing out hides this workspace immediately and requests session revocation.</p>
      <p className="section-footnote">Drafts and one-time secrets are discarded when you leave the session. Clear any secret you explicitly copied to your system clipboard.</p>
      <Button variant="secondary" onClick={onSignOut}><Icon name="logout" />Sign out of this session</Button>
    </section></div>
  </>;
}
