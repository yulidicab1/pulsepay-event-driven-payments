import { Icon } from "./ui/Icon";
import { useEffect, useRef, useState } from "react";
export interface SecretReveal { endpointId: string; version: string; secret: string; rotating: boolean; }
interface Props { reveal: SecretReveal; busy: boolean; error: string | null;
  onClose: () => void; onActivate: (overlap: number) => Promise<boolean>; }
export function WebhookSecretDialog({ reveal, busy, error, onClose, onActivate }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [visible, setVisible] = useState(false);
  const [configured, setConfigured] = useState(false);
  const [overlap, setOverlap] = useState(86400);
  const [copyNotice, setCopyNotice] = useState<string | null>(null);
  useEffect(() => {
    const node = dialog.current; const previous = document.activeElement as HTMLElement | null;
    node?.showModal();
    return () => { node?.close(); previous?.focus(); };
  }, []);
  function close() {
    if (!busy && window.confirm("Forget this one-time secret? It cannot be shown again. An unactivated key can only be replaced.")) onClose();
  }
  return <dialog ref={dialog} className="panel webhook-secret-dialog" aria-labelledby="secret-title" aria-describedby="secret-help"
    onCancel={(event) => { event.preventDefault(); close(); }}>
    <p className="section-kicker"><Icon name="shield" /> Secure receiver setup</p>
    <h2 id="secret-title">New signing secret — one-time view</h2>
    <p id="secret-help">Configure your receiver securely before activation. Closing this view forgets the secret. It is never saved in browser storage.</p>
    <p className="form-helper">Version <code className="provider-reference">{reveal.version}</code></p>
    <label className="secret-field">Signing secret<input autoComplete="off" spellCheck={false} data-sensitive="true" readOnly type={visible ? "text" : "password"} value={reveal.secret} /></label>
    <div className="webhook-actions">
      <button type="button" onClick={() => setVisible((value) => !value)}>{visible ? "Hide secret" : "Show secret"}</button>
      <button type="button" onClick={async () => { try { await navigator.clipboard.writeText(reveal.secret); setCopyNotice("Copied. Your system clipboard is outside PulsePay; clear it after configuring your receiver."); } catch { setCopyNotice("Clipboard unavailable. Show the secret and copy it manually before activation."); } }}>Copy secret</button>
    </div>
    {copyNotice && <p role="status">{copyNotice}</p>}
    <p>Verify the timestamp and signature over the exact request bytes, check the signed event ID and deduplicate it durably. See the receiver guide in the README.</p>
    {reveal.rotating && <label className="secret-field">Previous key overlap<select value={overlap} disabled={busy} onChange={(event) => setOverlap(Number(event.target.value))}>
      <option value={86400}>24 hours (normal rotation)</option><option value={0}>No overlap (emergency revocation)</option>
    </select></label>}
    <label className="check-label"><input type="checkbox" checked={configured} disabled={busy} onChange={(event) => setConfigured(event.target.checked)} />I have securely configured the receiver with this secret.</label>
    {error && <p role="alert" className="form-error">{error}</p>}
    <div className="webhook-actions">
      <button type="button" disabled={!configured || busy} onClick={() => {
        if (window.confirm(overlap === 0 ? "Activate now and immediately revoke previous keys?" : "Activate this configured key? The previous active key remains valid for up to 24 hours.")) void onActivate(reveal.rotating ? overlap : 0);
      }}>{busy ? "Activating…" : "Activate signing key"}</button>
      <button type="button" disabled={busy} onClick={close}>Close and forget secret</button>
    </div>
  </dialog>;
}
