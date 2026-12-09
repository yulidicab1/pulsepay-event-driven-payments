import type { ButtonHTMLAttributes } from "react";
export function Button({ busy = false, variant = "primary", className = "", disabled, children, ...props }:
  ButtonHTMLAttributes<HTMLButtonElement> & { busy?: boolean; variant?: "primary" | "secondary" | "quiet" }) {
  return <button type="button" {...props} className={`button button-${variant} ${className}`} disabled={disabled || busy} aria-busy={busy || undefined}>
    {busy && <span className="button-spinner" aria-hidden="true" />}{children}
  </button>;
}
