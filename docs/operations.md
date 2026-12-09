# Operational guide

This guide describes runtime provisioning, provider reconciliation, outgoing webhook verification and evidence-preserving recovery. Use a disposable environment for validation. Changes to a database with existing data require a reviewed backup and recovery procedure.

## Private runtime files

Provision files outside source directories, Docker contexts and the frontend. Restrict filesystem permissions and distribute secrets only to the processes that need them. Compose does not inherit arbitrary settings from `.env` into containers; its explicit environment and secret mappings are authoritative.

The following example creates a **new local development** secret directory and refuses to overwrite an existing one. It generates values privately without printing them:

```bash
export PULSEPAY_SECRET_DIR="$HOME/.config/pulsepay"
python3 - <<'PY'
import base64
import json
import os
import secrets
from pathlib import Path

os.umask(0o077)
directory = Path(os.environ["PULSEPAY_SECRET_DIR"])
directory.mkdir(mode=0o700, parents=True)
password = secrets.token_urlsafe(32)
files = {
    "postgres-password": password,
    "database-url": f"postgresql+psycopg://pulsepay:{password}@postgres:5432/pulsepay",
    "webhook-keyring.json": json.dumps({
        "active_key_id": "local-v1",
        "keys": {"local-v1": base64.b64encode(secrets.token_bytes(32)).decode("ascii")},
    }),
}
for name, content in files.items():
    with (directory / name).open("x", encoding="utf-8") as target:
        target.write(content + "\n")
PY
```

Set `PULSEPAY_POSTGRES_PASSWORD_FILE`, `PULSEPAY_DATABASE_URL_FILE` and, when needed, `PULSEPAY_WEBHOOK_KEYRING_FILE` to those absolute paths in the untracked Compose `.env`. For a directly started backend, create a separate private database URL file with the host's address and export `DATABASE_URL_FILE`. The container hostname `postgres` is not a host-development address.

Do not regenerate files as a credential-rotation mechanism. PostgreSQL retains its initialized password in the data volume. A real rotation must coordinate the database role, application configuration and recovery copies. A previously published development password must be revoked anywhere it was reused; current configuration changes do not erase Git history.

Dashboard users are provisioned with `python -m app.manage_users` from `backend/`:

```bash
python -m app.manage_users create --new-merchant "My merchant" --email owner@example.com
python -m app.manage_users reset-password --email owner@example.com
python -m app.manage_users disable --email owner@example.com
```

Create can instead use `--merchant-id` for an explicitly chosen existing merchant. Password reset and disable revoke that user's sessions. Passwords are accepted through a private prompt. The development seed is disabled by default, requires explicit development configuration and refuses production use. Administrative API onboarding is independently gated by an external admin token; it is not a dashboard permission.

## Stripe operation guarantees

`STRIPE_MODE` accepts only `test`. The gateway uses `stripe==15.3.1`, `StripeClient.v1.payment_intents` and API version `2026-06-24.dahlia`. Server-side test secrets are required; live and publishable keys are rejected before I/O. SDK verbose logging is refused. No secret, raw provider response, card data or `client_secret` belongs in logs or public DTOs.

Internal service callers can prepare a test operation with a merchant, explicit account context, Decimal amount, EUR/USD/GBP currency and a test PaymentMethod reference. The public payment API and dashboard still create simulator payments. The application does not implement Connect onboarding, card collection or interactive SCA/capture flows.

The stored request, hash, provider idempotency key and account/test context are immutable. They are separate from HTTP client idempotency. Amounts must be exactly representable in minor units; floating-point input and silent rounding are rejected. Payment, request and queue event commit before provider execution.

Worker activation requires `STRIPE_WORKER_ENABLED=true`, `STRIPE_ACCOUNT_ID` and a private `STRIPE_SECRET_KEY_FILE` or server-only `STRIPE_SECRET_KEY`, exclusively. The worker verifies the key's current account before PaymentIntent requests. Compose's base configuration does not enable this worker mode or mount a Stripe credential; an explicit reviewed runtime configuration is needed.

Known PaymentIntent references always use GET. Without one, identical POST replay uses the original key and parameters only within a conservative 23-hour deadline anchored to the first emission. The deadline is never extended by retries or lease renewal. An unsafe deadline or inconsistent evidence produces review, not another charge. Timeouts, network errors, 409/429/5xx and incomplete results are uncertain.

A successful terminal result requires a verified reference, exact received amount/currency, matching merchant/payment metadata, account and test mode. Verified terminal evidence is frozen. Leases and matching unexpired tokens fence database writes, but cannot cancel a provider request already in flight; provider idempotency remains the external deduplication boundary.

## Outgoing webhook setup

The merchant-scoped API is rooted at `/api/v1/webhook-endpoints`. It supports endpoint creation/list/read, settings, pending-secret rotation, activation, delivery history, attempt history and eligible delivery retry. Cookie mutations require Origin and CSRF; integration callers use merchant Bearer keys. Foreign IDs return 404. URLs are immutable, and no destructive endpoint deletion route is exposed.

Supported events are `payment.completed` and `payment.failed`. Uncertainty and review never become failure notifications. Public payloads exclude customer email, provider account, idempotency keys, execution tokens and leases.

1. Register a canonical public HTTPS DNS destination on port 443, without userinfo, query or fragment. IP literals and non-public resolution results are rejected.
2. Securely configure the receiver with the one-time signing secret, then activate its version and enable the endpoint separately. Closing the view discards it; a lost pending secret must be replaced explicitly.
3. Prepare HMAC rotation while the active key continues signing. Activate after receiver configuration with up to 24 hours of overlap, or zero overlap for emergency revocation. Revoke a compromised credential at the receiver as well. In-flight requests cannot be recalled.
4. Pause/resume with awareness that already dispatched HTTP requests can finish. Subscription changes apply to future events; they do not subscribe retroactively.
5. Inspect delivery attempts and fixed error codes. A lost response may follow successful receiver processing. Manual retry preserves event/body identity, requires a 30-second cooldown and stops at 20 total attempts. Historical quarantined deliveries are not automatically replayed.

The default automatic budget is eight attempts within 24 hours, with exponential backoff, jitter and bounded Retry-After. Network uncertainty, 408, 429 and 5xx are retryable. Redirects are refused; other 4xx are terminal. Unsafe destinations and key failures block dispatch for configuration review.

### Receiver verification

Requests carry:

```text
X-PulsePay-Signature: t=<unix_seconds>,v1=<hex_sha256>[,v1=<previous_signature>]
X-PulsePay-Timestamp: <unix_seconds>
X-PulsePay-Event-Id: <event_uuid>
```

HMAC-SHA256 covers `timestamp.encode("ascii") + b"." + raw_body`. Use the exact received bytes; reserializing JSON changes the signature. The signed JSON `id` must match the event-ID header. The repeated timestamp must agree with the signed timestamp. Each attempt receives a fresh timestamp/signature; event ID, original body and occurrence time stay stable.

`app.services.webhook_signing.verify_signature` demonstrates constant-time comparison, strict header/ID parsing and a five-minute freshness window including future timestamps. Receivers must also check the repeated timestamp and durably deduplicate event IDs in their business transaction. Return 2xx after durable receipt. Retain deduplication through all retries/manual replays; the freshness window does not replace it. This is the PulsePay v1 protocol, not a claim of Standard Webhooks header compatibility.

Logical terminal event IDs are stable UUIDv5 values using namespace `dd073fd0-1c98-5b49-a80b-095128f634b8` and name `v1/{merchant_id}/{payment_id}/{event_type}`. Unique `(endpoint_id,event_id)` constraints prevent duplicate enqueue. No cross-endpoint ordering or exactly-once effect is promised.

### Encryption and transport

HMAC signing keys are versioned encrypted records. AES master keys exist only in the external keyring. AES-256-GCM draws a fresh random 96-bit nonce; `(encryption_key_id, nonce)` is unique. AAD is exactly:

```python
b"PulsePay/webhook-secret/v1\0" + encryption_key_id.encode("ascii") + b"\0" + merchant_id.bytes + endpoint_id.bytes
```

UUIDs use their 16-byte big-endian representation. Authenticated plaintext additionally binds the signing-version UUID. Missing keys, invalid envelopes and authentication failures never fall back to plaintext.

The delivery worker resolves A/AAAA afresh for every attempt, rejects any unsafe address and pins its connection to an approved numeric address. It retains the original Host/SNI and strict TLS verification without a second DNS lookup. Redirects, inherited proxies, netrc and ambient authentication are not used. Resolution and HTTP share a bounded monotonic deadline; receiver bodies are not consumed.

The terminal financial update and immutable outbox insert commit atomically. HTTP uses an independent worker with no open SQL transaction during network I/O. A matching unexpired lease/token is required to record a result. Expired attempts are retained as unknown and can be reclaimed. Delivery failures cannot change the payment's committed financial state.

For direct local execution from `backend/`, with the external keyring and database configured:

```bash
WEBHOOK_WORKER_ENABLED=true python -m app.webhook_worker
```

Compose's `webhooks` profile mounts the keyring only into the API and dispatcher, not the financial worker, PostgreSQL or frontend. Provision network egress controls separately from application SSRF checks.

## Migration and recovery

The additive revision chain is ownership expansion, `a001_dashboard_sessions`, `s001_stripe_payment_operations`, `s002_stripe_execution_leases`, then `w001_secure_webhooks`. Do not edit/stamp published revisions to bypass an unknown schema.

Unowned historical payments retain IDs, amounts, references and states. They are excluded from merchant APIs until an explicit ownership decision. Unclassified provider rows remain paused. Recognized legacy webhook records are preserved and quarantined with contract version 0; unknown shapes require recovery assessment. Database triggers protect immutable financial, event and attempt evidence; populated downgrades may be refused.

Before a persistent upgrade, produce an encrypted external backup and independently restore it. Compare owners, IDs, financial states, event bodies, delivery/attempt evidence and row counts. Restore the external AES versions as well; a database backup alone cannot decrypt signing secrets. Use separate database and keyring backup access controls.

### AES rotation

Distribute a keyring containing old and new independent AES versions and restart the API/dispatchers. Activate the new write-key ID only after all readers can decrypt both. Never reuse retired material under a different ID. Re-encrypt in bounded maintenance batches, retaining old AES versions while live records or retained backups need them.

From `backend/`, these commands are dry-run by default:

```bash
python -m app.webhook_secrets legacy --batch-size 100
python -m app.webhook_secrets reencrypt --batch-size 100
```

`--after <uuid>` resumes batches. Applying additionally requires `--apply --backup-manifest /private/path/verified-backup.json`. The external manifest must contain `database`, `schema`, `backup_file`, its `sha256` and `restore_verified: true`. That attestation must correspond to an actual independent restore; the command checks the manifest, not the truth of an operator's statement. It authenticates every new envelope before committing and never runs on startup.

### Legacy plaintext retirement

An obsolete secret column and retained old backups may contain plaintext. The column is not mapped or published, and delivery never reads it. Current migration/maintenance does not remove it.

1. Inventory schema/revisions, quarantined deliveries, credential versions, replicas and retained backups. Do not infer missing ownership.
2. Produce an encrypted external backup; independently restore it with the required AES versions. Verify all financial/event evidence and exact credential bytes/context.
3. Verify that API/dispatcher use only authenticated envelopes. Resolve missing envelopes and weak credentials through controlled rotation.
4. Review a separate cleanup migration on a disposable restored clone. Prove that only obsolete plaintext is removed, with financial and delivery evidence intact. Recovery must use the verified backup rather than reconstructing plaintext automatically.
5. Obtain operational authorization before touching a persistent database. Recheck revision compatibility and recovery immediately before execution.
6. Apply the retention policy to old dumps/replicas. Column removal does not erase their plaintext. Keep AES recovery versions until all retained encrypted backups are recoverable.

## Deployment validation

The included Compose/frontend server targets development, not an audited production deployment. Serve the built `dist/` behind a hardened static host and route `/api` through the same HTTPS origin. Validate Secure cookies, forwarding-header trust, CORS, source-rate limits behind the actual proxy/NAT, TLS/SNI and outbound egress controls. HttpOnly does not stop XSS from issuing requests in an active browser; session theft remains a revocation/expiry concern.

Use a synchronized trustworthy database clock, minimum database privileges, monitored worker recovery and independently verified backups. Validate external Stripe test accounts and authorized receivers separately before any deployment decision. Live mode remains unsupported.

Current regression reports 116 non-blocking deprecations with pinned versions: 113 Alembic path-separator warnings and one each from Starlette/httpx, AnyIO's BlockingPortal alias and FastAPI/OpenTelemetry. Keep them visible and address them with tested configuration/framework upgrades. Dependency audits do not certify operating-system packages, browser extensions or deployment infrastructure.
