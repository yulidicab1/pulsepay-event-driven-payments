# PulsePay

**Merchant payment operations, with clear states and durable processing.**

PulsePay is a full-stack fintech application built with FastAPI, PostgreSQL and React. It combines merchant-scoped access, asynchronous payment processing, recoverable Stripe test operations and signed outgoing webhooks in one operations workspace.

The dashboard keeps financial outcomes separate from provider uncertainty and notification delivery. New dashboard and HTTP API payments use the simulator. Stripe is test-only; the application does not collect card details or support live charges.

![PulsePay merchant overview with synthetic data](docs/screenshots/overview-desktop.png)

## Workspace

| Area | Capabilities |
| --- | --- |
| Overview | Real payment counts, recent operations, provider follow-up and activity for a selected webhook endpoint. |
| Payments | Simulated payment creation, status filters, in-memory search, provider references, financial explanations and queue history. |
| Reconciliation | Read-only inspection of uncertain, pending, action-required and unclassified historical operations. No force-charge or manual-resolution controls. |
| Webhooks | Endpoint subscriptions, one-time secret setup, key rotation, activation, pause/resume and paginated deliveries and attempts. |
| Account | Authenticated merchant context and session sign-out. No integration credentials or user-management controls. |

Navigation supports direct links, browser history and reloads. Drafts and HTTP idempotency keys survive ordinary navigation within a session; logout discards merchant state. Search text stays in memory rather than URLs or browser storage.

<details>
<summary>Explore the interface</summary>

### Payments

![Searchable payment ledger and provider detail](docs/screenshots/payments-desktop.png)

### Reconciliation

![Read-only provider reconciliation](docs/screenshots/reconciliation-desktop.png)

### Webhooks

![Endpoint administration and delivery history](docs/screenshots/webhooks-desktop.png)

### Account

![Authenticated merchant account and session controls](docs/screenshots/account-desktop.png)

### Mobile

| Overview | Payments |
| --- | --- |
| ![Mobile overview](docs/screenshots/overview-mobile.png) | ![Mobile payment details](docs/screenshots/payments-mobile.png) |

[View mobile webhook administration](docs/screenshots/webhooks-mobile.png).

All screenshots show synthetic data. Signing-secret views are excluded.

</details>

## Architecture

```mermaid
flowchart LR
    UI[React merchant workspace] --> API[FastAPI]
    API --> DB[(PostgreSQL)]
    DB --> PW[Payment worker]
    PW --> SIM[Deterministic simulator]
    PW --> ST[Stripe test gateway]
    PW --> DB
    DB --> WW[Webhook worker]
    WW --> RX[Approved public HTTPS receiver]
```

Routes validate and authorize requests; services coordinate business operations; repositories own scoped persistence and locking. PostgreSQL stores payment operations, queue messages, sessions and the webhook outbox. Independent workers perform external I/O outside SQL transactions and use leases and fencing tokens when recording results.

| Layer | Technologies |
| --- | --- |
| API and services | Python 3.11+, FastAPI, Pydantic |
| Persistence | PostgreSQL 16, SQLAlchemy 2, Alembic |
| Security | Argon2id, AES-256-GCM, HMAC-SHA256 |
| Provider adapter | Stripe Python SDK 15.3.1, API v1 |
| Frontend | React 18, TypeScript, Vite, locally hosted Inter |
| Verification | pytest, Playwright, axe-core, pip-audit, npm audit, Docker |

Source is organized under `backend/app/{api,services,repositories,models,schemas,core,queue}` and `frontend/src/{components,hooks,api}`. Runtime configuration lives on the server. No merchant API key, Stripe credential or AES master key is bundled into React.

## Integrity and security

- **Merchant isolation:** session users and integration keys are bound to one merchant. API queries and repository operations enforce ownership; foreign resource identifiers return 404.
- **Sessions:** random identifiers are hashed at rest, passwords use Argon2id, and successful sign-in replaces the pre-session. HttpOnly cookies use Secure and the `__Host-` prefix with HTTPS. Server-side expiry, revocation and shared login-attempt limits are enforced. Defaults are eight hours absolute and thirty minutes of request inactivity.
- **Browser requests:** cookie-authenticated mutations require the configured Origin and a session CSRF token. CORS permits only the configured public origin. API responses use `Cache-Control: no-store`; the application does not use localStorage or sessionStorage.
- **Payment idempotency:** client HTTP keys and provider keys are separate. A Stripe key, immutable request and merchant/account/test context are committed before provider I/O. Database constraints reject changed parameters and mismatched associations.
- **Uncertain outcomes:** known PaymentIntent references are retrieved, never recreated. Identical creation replay is bounded to a conservative 23-hour window. Unsafe or expired replay requires review. Completion requires coherent provider evidence; a timeout is not proof of failure.
- **Concurrency:** row locks, leases and fencing reject stale writes. Provider idempotency handles overlapping transport attempts; this is not a distributed exactly-once transaction.
- **Outgoing webhooks:** terminal financial state and immutable outbox entries commit together. AES master keys remain external. HMAC signatures authenticate exact payload bytes and timestamps; stable event IDs support receiver deduplication. Delivery is at least once.
- **SSRF protection:** the transport validates all resolved IPv4/IPv6 addresses, connects only to approved numeric addresses and preserves the original TLS hostname/SNI. Private destinations, redirects and implicit proxies are refused.

Financial states are `PENDING`, `PROCESSING`, `COMPLETED` and `FAILED`. Provider flags such as `unknown`, `requires_action` and `review_required` qualify nonterminal states; they do not imply a successful charge. A webhook acknowledgement means HTTP 2xx, not proof of the receiver's business effect.

## Run locally

### Requirements

Docker with Compose, or Python 3.11+, PostgreSQL 16 and Node.js 24. CI and the backend image use Python 3.11; frontend builds use Node.js 24.

### Configure private runtime files

Copy `.env.example` to an untracked `.env` for Compose and replace its example paths. Keep actual files outside the repository and every Docker build context.

| Setting | Purpose |
| --- | --- |
| `PULSEPAY_POSTGRES_PASSWORD_FILE` | Private password file consumed by the PostgreSQL image. |
| `PULSEPAY_DATABASE_URL_FILE` | Private SQLAlchemy connection URL for containers, using hostname `postgres`. |
| `DATABASE_URL_FILE` | Connection URL file for a directly started backend; use the host's PostgreSQL address. Alternatively use `DATABASE_URL`, exclusively. |
| `APP_ENV`, `PUBLIC_ORIGIN` | `development` and `http://localhost:5173` locally. Production requires PostgreSQL and an exact HTTPS origin. |
| `PULSEPAY_WEBHOOK_KEYRING_FILE` | Optional external keyring mounted only into the API and webhook worker. |
| `WEBHOOK_KEYRING_FILE` | Keyring path for direct backend/dispatcher execution. |
| `ADMIN_API_TOKEN_FILE` | Optional server-only token for administrative merchant provisioning; panel sessions cannot use that endpoint. |

All tunable defaults are defined in [Settings](backend/app/core/config.py).

The keyring contains `active_key_id` and a `keys` map of version IDs to Base64-encoded random 32-byte AES keys. Without it, payment/authentication remain available while webhook secret operations fail closed. See [runtime provisioning, rotation and recovery](docs/operations.md).

### Docker Compose

These setup commands are for a **new local database**. For existing data, verify backups, revision history and an independent restore before approving migrations.

```bash
cp .env.example .env
# Edit .env to point to private files provisioned outside this repository.
docker compose build backend worker frontend
docker compose up -d postgres
docker compose run --rm --no-deps backend alembic upgrade head
docker compose run --rm --no-deps backend python -m app.manage_users create --new-merchant "My merchant" --email owner@example.com
docker compose up -d backend worker frontend
```

The user command prompts privately for a 15–128 character password. Open [localhost:5173](http://localhost:5173) and sign in. The API health endpoint is [localhost:8000/api/v1/health](http://localhost:8000/api/v1/health); OpenAPI is available at `/docs`.

Application startup performs neither migrations nor seeding. Compose uses no source bind mounts and preserves its PostgreSQL volume. Replacing a password file does not rotate a password already stored in PostgreSQL.

### Host development

Provision a fresh PostgreSQL database and export `DATABASE_URL_FILE` with its private host connection file. Then:

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
python -m app.manage_users create --new-merchant "My merchant" --email owner@example.com
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

In another terminal, with the same backend environment, run `python -m app.worker` from `backend/`. For the frontend:

```bash
cd frontend
npm ci
npm run dev
```

Vite proxies relative `/api` requests to `http://127.0.0.1:8000`. Set the server-side `API_PROXY_TARGET` when needed. Custom environment values are not exposed through Vite.

## Use the workflows

**Simulator.** Create a payment with a unique merchant reference. A reference containing `retry` simulates an initial transient failure; `fail` or an amount of at least 5000 simulates a terminal failure. A successful creation response confirms persistence, not final processing. Follow the list and queue history.

**Stripe test.** The server can prepare durable test operations through `PaymentService`; public payment creation remains simulated. Worker opt-in requires `STRIPE_WORKER_ENABLED=true`, an explicit `STRIPE_ACCOUNT_ID` and either `STRIPE_SECRET_KEY_FILE` or a server-only test secret. The worker verifies the key's account. EUR, USD and GBP are supported without silent monetary rounding. No live mode, card collection, Connect onboarding or manual confirmation/capture is provided. External test calls require a separately authorized test environment; setting a key alone does not enable public Stripe payments.

**Reconciliation.** Inspect uncertain outcomes, provider-action requirements and preserved historical records. Read the operation's evidence and queue history. The panel cannot create a replacement charge or manually override financial states.

**Webhooks.** Register a public HTTPS receiver, securely configure its one-time HMAC secret, activate the version and separately enable the endpoint. Rotate with a bounded 24-hour overlap or explicit emergency revocation. Closed secret views cannot be retrieved again. Pause/resume and delivery retries require confirmation; retries preserve the same event and never retry a financial charge. See the [receiver protocol and operational guide](docs/operations.md#receiver-verification).

With external keys and receiver access configured, the optional dispatcher is started explicitly:

```bash
docker compose --profile webhooks up -d --build backend worker frontend webhook-worker
```

This enables only outgoing delivery. It performs no migrations and does not enable Stripe live mode.

## Verify

Use independent disposable PostgreSQL databases whose names end in `_test`. Tests must never use the development Compose database or production credentials. Database tests are skipped when explicit test configuration is absent and fail safely if it is invalid. CI requires **zero skipped tests**.

From the repository root, with backend dependencies installed:

```bash
export TEST_POSTGRES_URL='postgresql+psycopg://pulsepay_test@127.0.0.1:5432/pulsepay_test'
export TEST_BACKUP_POSTGRES_URL='postgresql+psycopg://pulsepay_test@127.0.0.1:5432/pulsepay_restore_test'
export TEST_POSTGRES_BIN=/usr/lib/postgresql/16/bin
backend/.venv/bin/python -m pytest --junitxml=/tmp/pulsepay-tests.xml
```

These URLs are credential-free examples for a restricted local test role. Provision the databases explicitly. The restore database must be separate, and compatible PostgreSQL 16 `pg_dump`/`pg_restore` tools must be available. The suite combines fast SQLite tests with PostgreSQL migration, restore, integrity and concurrency cases; SQLite does not provide equivalent database guarantees.

Browser checks use synthetic users, fake Stripe responses and local fake webhook receivers. The fixture creates its own schema, ignores development credentials and never calls Stripe or real receivers.

```bash
cd frontend
npm ci
npm run build
npm audit --audit-level=high
npx playwright install chromium
E2E_PYTHON=../backend/.venv/bin/python E2E_POSTGRES_URL='postgresql+psycopg://pulsepay_test@127.0.0.1:5432/pulsepay_browser_test' npm run test:e2e
```

For an installed Chrome use `E2E_BROWSER_CHANNEL=chrome`. Optional `E2E_FRONTEND_PORT` and `E2E_API_PORT` select unused local ports. Existing servers are never reused. Secret-view tests disable traces, automatic screenshots and DOM failure snapshots; explicit product captures refuse an open secret view.

From the repository root:

```bash
python3 .github/scripts/verify_docker_contexts.py --report-dir /tmp/pulsepay-docker-check
```

This checks both build contexts and images with sensitive-file canaries, validates Compose without starting the stack, imports both workers and runs backend image tests without network access. It removes its own temporary containers and tags. Dependency audits use the frontend lockfile and the exact installed Python image versions.

GitHub Actions runs backend tests with PostgreSQL and restore, frontend build/audit, browser integration and Docker security checks. The browser suite includes keyboard, responsive and automated accessibility checks targeting WCAG 2.2 AA. Automated scans alone do not establish full conformance.

## Operational boundaries

- **Stripe remains test-only.** Mocks verify application behavior, not real provider interoperability or production readiness.
- **Deployment needs separate validation:** same-origin HTTPS, secure cookies, trusted reverse proxies, TLS, network egress, database privileges, clocks, backups and authorized external receivers. The frontend Docker image runs Vite for development; serve `dist/` through a hardened static host for production.
- **Historical data is retained.** Unassigned payments are not guessed into a merchant, and unclassified provider records are not automatically dispatched. Evidence-preserving migrations may refuse downgrade; use verified recovery rather than destructive rollback.
- **Legacy plaintext needs controlled cleanup.** An obsolete secret column and retained old backups may still contain plaintext. Current delivery never falls back to it. Cleanup requires its own approved migration and verified restore; see the [recovery runbook](docs/operations.md#legacy-plaintext-retirement).
- **Credential history matters.** A development database password existed in earlier Git history. Rotate any credentials that reused it; deleting current literals does not revoke them or erase history.
- **Lists are unpaginated for payments.** Search and totals use the complete merchant response. Large deployments need server pagination and corresponding aggregate endpoints. Webhook deliveries and attempts are already paginated.
- **Browser state is temporary.** Drafts do not survive reload or logout. One-time secrets are released from application state on closure; JavaScript cannot guarantee immediate memory erasure. Explicit copies remain on the operating system clipboard until cleared.
- **Compatibility warnings remain visible.** Current tests report 116 deprecations from Alembic path parsing, Starlette's test client, AnyIO and FastAPI/OpenTelemetry. They pass with the pinned stack; upgrades require compatibility testing rather than suppression.
