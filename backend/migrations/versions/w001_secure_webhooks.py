"""Durable encrypted outgoing webhooks; no historical payment backfill.

Schema definitions below are frozen SQL, independent of future ORM changes.
Only a recognized legacy webhook shape on the current revision is expandable.
Unknown Alembic branches must be recovered explicitly, never stamped forward.
"""

from alembic import op
import sqlalchemy as sa

revision = "w001_secure_webhooks"
down_revision = "s002_stripe_execution_leases"
branch_labels = None
depends_on = None

FROZEN = {
    "webhook_endpoints": {
        "create": """CREATE TABLE webhook_endpoints (
	id UUID NOT NULL,
	merchant_id UUID NOT NULL,
	url VARCHAR(2048) NOT NULL,
	event_types JSONB NOT NULL,
	enabled BOOLEAN NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_webhook_endpoint_owner UNIQUE (id, merchant_id),
	CONSTRAINT fk_webhook_endpoints_0 FOREIGN KEY(merchant_id) REFERENCES merchants (id) ON DELETE RESTRICT
)""",
        "indexes": {
            "ix_webhook_endpoints_merchant_id": """CREATE INDEX ix_webhook_endpoints_merchant_id ON webhook_endpoints (merchant_id)""",
        },
        "constraints": [
            """ALTER TABLE webhook_endpoints ADD CONSTRAINT uq_webhook_endpoint_owner UNIQUE (id, merchant_id)""",
            """ALTER TABLE webhook_endpoints ADD CONSTRAINT fk_webhook_endpoints_0 FOREIGN KEY(merchant_id) REFERENCES merchants (id) ON DELETE RESTRICT""",
        ],
    },
    "webhook_signing_keys": {
        "create": """CREATE TABLE webhook_signing_keys (
	id UUID NOT NULL,
	endpoint_id UUID NOT NULL,
	merchant_id UUID NOT NULL,
	state VARCHAR(16) NOT NULL,
	encryption_key_id VARCHAR(64) NOT NULL,
	nonce BYTEA NOT NULL,
	ciphertext BYTEA NOT NULL,
	format_version INTEGER NOT NULL,
	valid_until TIMESTAMP WITH TIME ZONE,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT fk_webhook_signing_keys_3 FOREIGN KEY(endpoint_id, merchant_id) REFERENCES webhook_endpoints (id, merchant_id) ON DELETE RESTRICT,
	CONSTRAINT uq_webhook_key_owner UNIQUE (id, endpoint_id, merchant_id),
	CONSTRAINT uq_webhook_key_nonce UNIQUE (encryption_key_id, nonce),
	CONSTRAINT ck_webhook_key_state CHECK (state IN ('pending','active','previous','retired')),
	CONSTRAINT ck_webhook_key_envelope CHECK (format_version = 1 AND length(nonce) = 12 AND length(ciphertext) >= 16),
	CONSTRAINT ck_webhook_key_grace CHECK ((state = 'previous' AND valid_until IS NOT NULL) OR (state <> 'previous' AND valid_until IS NULL))
)""",
        "indexes": {
            "uq_webhook_key_active": """CREATE UNIQUE INDEX uq_webhook_key_active ON webhook_signing_keys (endpoint_id) WHERE state = 'active'""",
            "uq_webhook_key_pending": """CREATE UNIQUE INDEX uq_webhook_key_pending ON webhook_signing_keys (endpoint_id) WHERE state = 'pending'""",
            "ix_webhook_signing_keys_endpoint_id": """CREATE INDEX ix_webhook_signing_keys_endpoint_id ON webhook_signing_keys (endpoint_id)""",
            "ix_webhook_signing_keys_merchant_id": """CREATE INDEX ix_webhook_signing_keys_merchant_id ON webhook_signing_keys (merchant_id)""",
        },
        "constraints": [
            """ALTER TABLE webhook_signing_keys ADD CONSTRAINT fk_webhook_signing_keys_3 FOREIGN KEY(endpoint_id, merchant_id) REFERENCES webhook_endpoints (id, merchant_id) ON DELETE RESTRICT""",
            """ALTER TABLE webhook_signing_keys ADD CONSTRAINT ck_webhook_key_envelope CHECK (format_version = 1 AND length(nonce) = 12 AND length(ciphertext) >= 16)""",
            """ALTER TABLE webhook_signing_keys ADD CONSTRAINT uq_webhook_key_owner UNIQUE (id, endpoint_id, merchant_id)""",
            """ALTER TABLE webhook_signing_keys ADD CONSTRAINT ck_webhook_key_state CHECK (state IN ('pending','active','previous','retired'))""",
            """ALTER TABLE webhook_signing_keys ADD CONSTRAINT uq_webhook_key_nonce UNIQUE (encryption_key_id, nonce)""",
            """ALTER TABLE webhook_signing_keys ADD CONSTRAINT ck_webhook_key_grace CHECK ((state = 'previous' AND valid_until IS NOT NULL) OR (state <> 'previous' AND valid_until IS NULL))""",
        ],
    },
    "webhook_deliveries": {
        "create": """CREATE TABLE webhook_deliveries (
	id UUID NOT NULL,
	endpoint_id UUID NOT NULL,
	merchant_id UUID NOT NULL,
	payment_id UUID,
	event_id UUID,
	event_type VARCHAR(128) NOT NULL,
	payload JSONB NOT NULL,
	body TEXT,
	contract_version INTEGER NOT NULL,
	status VARCHAR(16) NOT NULL,
	attempts INTEGER NOT NULL,
	available_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	execution_token UUID,
	lease_until TIMESTAMP WITH TIME ZONE,
	blocked_reason VARCHAR(64),
	last_error VARCHAR(64),
	response_status INTEGER,
	manual_retry BOOLEAN NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT fk_webhook_deliveries_5 FOREIGN KEY(endpoint_id, merchant_id) REFERENCES webhook_endpoints (id, merchant_id) ON DELETE RESTRICT,
	CONSTRAINT fk_webhook_deliveries_4 FOREIGN KEY(payment_id, merchant_id) REFERENCES payments (id, merchant_id) ON DELETE RESTRICT,
	CONSTRAINT uq_webhook_delivery_owner UNIQUE (id, endpoint_id, merchant_id),
	CONSTRAINT uq_webhook_delivery_event UNIQUE (endpoint_id, event_id),
	CONSTRAINT ck_webhook_delivery_status CHECK (status IN ('PENDING','PROCESSING','COMPLETED','FAILED')),
	CONSTRAINT ck_webhook_attempt_count CHECK (attempts >= 0),
	CONSTRAINT ck_webhook_delivery_contract CHECK (contract_version = 0 OR (contract_version = 1 AND event_id IS NOT NULL AND payment_id IS NOT NULL AND body IS NOT NULL)),
	CONSTRAINT ck_webhook_delivery_lease CHECK (contract_version = 0 OR ((status = 'PROCESSING' AND execution_token IS NOT NULL AND lease_until IS NOT NULL) OR (status <> 'PROCESSING' AND execution_token IS NULL AND lease_until IS NULL)))
)""",
        "indexes": {
            "ix_webhook_delivery_claim": """CREATE INDEX ix_webhook_delivery_claim ON webhook_deliveries (status, available_at, lease_until)""",
            "ix_webhook_deliveries_merchant_id": """CREATE INDEX ix_webhook_deliveries_merchant_id ON webhook_deliveries (merchant_id)""",
            "ix_webhook_deliveries_endpoint_id": """CREATE INDEX ix_webhook_deliveries_endpoint_id ON webhook_deliveries (endpoint_id)""",
            "ix_webhook_deliveries_payment_id": """CREATE INDEX ix_webhook_deliveries_payment_id ON webhook_deliveries (payment_id)""",
        },
        "constraints": [
            """ALTER TABLE webhook_deliveries ADD CONSTRAINT uq_webhook_delivery_owner UNIQUE (id, endpoint_id, merchant_id)""",
            """ALTER TABLE webhook_deliveries ADD CONSTRAINT ck_webhook_attempt_count CHECK (attempts >= 0)""",
            """ALTER TABLE webhook_deliveries ADD CONSTRAINT ck_webhook_delivery_lease CHECK (contract_version = 0 OR ((status = 'PROCESSING' AND execution_token IS NOT NULL AND lease_until IS NOT NULL) OR (status <> 'PROCESSING' AND execution_token IS NULL AND lease_until IS NULL)))""",
            """ALTER TABLE webhook_deliveries ADD CONSTRAINT fk_webhook_deliveries_5 FOREIGN KEY(endpoint_id, merchant_id) REFERENCES webhook_endpoints (id, merchant_id) ON DELETE RESTRICT""",
            """ALTER TABLE webhook_deliveries ADD CONSTRAINT ck_webhook_delivery_status CHECK (status IN ('PENDING','PROCESSING','COMPLETED','FAILED'))""",
            """ALTER TABLE webhook_deliveries ADD CONSTRAINT uq_webhook_delivery_event UNIQUE (endpoint_id, event_id)""",
            """ALTER TABLE webhook_deliveries ADD CONSTRAINT ck_webhook_delivery_contract CHECK (contract_version = 0 OR (contract_version = 1 AND event_id IS NOT NULL AND payment_id IS NOT NULL AND body IS NOT NULL))""",
            """ALTER TABLE webhook_deliveries ADD CONSTRAINT fk_webhook_deliveries_4 FOREIGN KEY(payment_id, merchant_id) REFERENCES payments (id, merchant_id) ON DELETE RESTRICT""",
        ],
    },
    "webhook_delivery_attempts": {
        "create": """CREATE TABLE webhook_delivery_attempts (
	id UUID NOT NULL,
	delivery_id UUID NOT NULL,
	endpoint_id UUID NOT NULL,
	merchant_id UUID NOT NULL,
	key_id UUID NOT NULL,
	previous_key_id UUID,
	number INTEGER NOT NULL,
	outcome VARCHAR(16) NOT NULL,
	error_code VARCHAR(64),
	response_status INTEGER,
	started_at TIMESTAMP WITH TIME ZONE NOT NULL,
	finished_at TIMESTAMP WITH TIME ZONE,
	PRIMARY KEY (id),
	CONSTRAINT fk_webhook_delivery_attempts_3 FOREIGN KEY(delivery_id, endpoint_id, merchant_id) REFERENCES webhook_deliveries (id, endpoint_id, merchant_id) ON DELETE RESTRICT,
	CONSTRAINT fk_webhook_delivery_attempts_5 FOREIGN KEY(key_id, endpoint_id, merchant_id) REFERENCES webhook_signing_keys (id, endpoint_id, merchant_id) ON DELETE RESTRICT,
	CONSTRAINT fk_webhook_delivery_attempts_4 FOREIGN KEY(previous_key_id, endpoint_id, merchant_id) REFERENCES webhook_signing_keys (id, endpoint_id, merchant_id) ON DELETE RESTRICT,
	CONSTRAINT uq_webhook_attempt_number UNIQUE (delivery_id, number),
	CONSTRAINT ck_webhook_attempt_number CHECK (number > 0),
	CONSTRAINT ck_webhook_attempt_outcome CHECK (outcome IN ('IN_FLIGHT','DELIVERED','RETRY','FAILED','UNKNOWN','BLOCKED')),
	CONSTRAINT ck_webhook_attempt_finished CHECK ((outcome = 'IN_FLIGHT' AND finished_at IS NULL) OR (outcome <> 'IN_FLIGHT' AND finished_at IS NOT NULL))
)""",
        "indexes": {
            "ix_webhook_delivery_attempts_merchant_id": """CREATE INDEX ix_webhook_delivery_attempts_merchant_id ON webhook_delivery_attempts (merchant_id)""",
            "ix_webhook_delivery_attempts_delivery_id": """CREATE INDEX ix_webhook_delivery_attempts_delivery_id ON webhook_delivery_attempts (delivery_id)""",
        },
        "constraints": [
            """ALTER TABLE webhook_delivery_attempts ADD CONSTRAINT uq_webhook_attempt_number UNIQUE (delivery_id, number)""",
            """ALTER TABLE webhook_delivery_attempts ADD CONSTRAINT fk_webhook_delivery_attempts_3 FOREIGN KEY(delivery_id, endpoint_id, merchant_id) REFERENCES webhook_deliveries (id, endpoint_id, merchant_id) ON DELETE RESTRICT""",
            """ALTER TABLE webhook_delivery_attempts ADD CONSTRAINT fk_webhook_delivery_attempts_4 FOREIGN KEY(previous_key_id, endpoint_id, merchant_id) REFERENCES webhook_signing_keys (id, endpoint_id, merchant_id) ON DELETE RESTRICT""",
            """ALTER TABLE webhook_delivery_attempts ADD CONSTRAINT ck_webhook_attempt_finished CHECK ((outcome = 'IN_FLIGHT' AND finished_at IS NULL) OR (outcome <> 'IN_FLIGHT' AND finished_at IS NOT NULL))""",
            """ALTER TABLE webhook_delivery_attempts ADD CONSTRAINT ck_webhook_attempt_number CHECK (number > 0)""",
            """ALTER TABLE webhook_delivery_attempts ADD CONSTRAINT fk_webhook_delivery_attempts_5 FOREIGN KEY(key_id, endpoint_id, merchant_id) REFERENCES webhook_signing_keys (id, endpoint_id, merchant_id) ON DELETE RESTRICT""",
            """ALTER TABLE webhook_delivery_attempts ADD CONSTRAINT ck_webhook_attempt_outcome CHECK (outcome IN ('IN_FLIGHT','DELIVERED','RETRY','FAILED','UNKNOWN','BLOCKED'))""",
        ],
    },
}

PROTECT = """
CREATE OR REPLACE FUNCTION pulsepay_webhook_no_truncate() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'Webhook evidence requires a recovery plan'; END $$;
CREATE OR REPLACE FUNCTION pulsepay_webhook_protect() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Webhook evidence requires a recovery plan'; END IF;
 IF TG_TABLE_NAME='webhook_endpoints' THEN
  IF ROW(NEW.id,NEW.merchant_id,NEW.url,NEW.created_at) IS DISTINCT FROM ROW(OLD.id,OLD.merchant_id,OLD.url,OLD.created_at) THEN
   RAISE EXCEPTION 'Immutable webhook endpoint identity';
  END IF;
 ELSIF TG_TABLE_NAME='webhook_signing_keys' THEN
  IF ROW(NEW.id,NEW.endpoint_id,NEW.merchant_id,NEW.created_at) IS DISTINCT FROM ROW(OLD.id,OLD.endpoint_id,OLD.merchant_id,OLD.created_at) THEN
   RAISE EXCEPTION 'Immutable webhook key identity';
  END IF;
 ELSIF TG_TABLE_NAME='webhook_deliveries' THEN
  IF ROW(NEW.id,NEW.endpoint_id,NEW.merchant_id,NEW.payment_id,NEW.event_id,NEW.event_type,NEW.body,NEW.payload::text,NEW.contract_version,NEW.created_at)
     IS DISTINCT FROM ROW(OLD.id,OLD.endpoint_id,OLD.merchant_id,OLD.payment_id,OLD.event_id,OLD.event_type,OLD.body,OLD.payload::text,OLD.contract_version,OLD.created_at)
     OR NEW.attempts < OLD.attempts OR (OLD.status='COMPLETED' AND NEW IS DISTINCT FROM OLD) THEN
   RAISE EXCEPTION 'Immutable webhook event evidence';
  END IF;
 ELSE
  IF OLD.outcome <> 'IN_FLIGHT' OR ROW(NEW.id,NEW.delivery_id,NEW.endpoint_id,NEW.merchant_id,NEW.number,NEW.key_id,NEW.previous_key_id,NEW.started_at)
     IS DISTINCT FROM ROW(OLD.id,OLD.delivery_id,OLD.endpoint_id,OLD.merchant_id,OLD.number,OLD.key_id,OLD.previous_key_id,OLD.started_at) THEN
   RAISE EXCEPTION 'Immutable webhook attempt evidence';
  END IF;
 END IF;
 RETURN NEW;
END $$;
"""


def upgrade():
    connection = op.get_bind()
    inspector = sa.inspect(connection)
    present = set(inspector.get_table_names()) & set(FROZEN)
    legacy = bool(present)
    if legacy:
        shapes = {
            "webhook_endpoints": {
                "id",
                "merchant_id",
                "url",
                "secret",
                "event_types",
                "enabled",
                "created_at",
            },
            "webhook_deliveries": {
                "id",
                "endpoint_id",
                "event_type",
                "payload",
                "status",
                "attempts",
                "available_at",
                "last_error",
                "response_status",
                "created_at",
                "updated_at",
            },
        }
        if present != set(shapes) or any(
            {c["name"] for c in inspector.get_columns(t)} != fields
            for t, fields in shapes.items()
        ):
            raise RuntimeError(
                "Unknown webhook schema; an approved recovery plan is required."
            )
        op.alter_column("webhook_endpoints", "secret", nullable=True)
        for table in shapes:
            for fk in inspector.get_foreign_keys(table):
                op.drop_constraint(fk["name"], table, type_="foreignkey")
        op.create_foreign_key(
            "fk_webhook_merchant",
            "webhook_endpoints",
            "merchants",
            ["merchant_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        for name, kind, kwargs in [
            ("merchant_id", sa.Uuid(), {}),
            ("payment_id", sa.Uuid(), {}),
            ("event_id", sa.Uuid(), {}),
            ("body", sa.Text(), {}),
            (
                "contract_version",
                sa.Integer(),
                {"nullable": False, "server_default": "0"},
            ),
            ("execution_token", sa.Uuid(), {}),
            ("lease_until", sa.DateTime(timezone=True), {}),
            (
                "blocked_reason",
                sa.String(64),
                {"server_default": "legacy_review_required"},
            ),
            (
                "manual_retry",
                sa.Boolean(),
                {"nullable": False, "server_default": sa.false()},
            ),
        ]:
            op.add_column("webhook_deliveries", sa.Column(name, kind, **kwargs))
        op.execute(
            "UPDATE webhook_deliveries d SET merchant_id=e.merchant_id FROM webhook_endpoints e WHERE e.id=d.endpoint_id"
        )
        op.alter_column("webhook_deliveries", "merchant_id", nullable=False)
        for table in ["webhook_endpoints", "webhook_deliveries"]:
            for constraint in FROZEN[table]["constraints"]:
                if table == "webhook_endpoints" and "FOREIGN KEY" in constraint:
                    continue
                op.execute(constraint)
    for table in [
        "webhook_endpoints",
        "webhook_signing_keys",
        "webhook_deliveries",
        "webhook_delivery_attempts",
    ]:
        if not (legacy and table in {"webhook_endpoints", "webhook_deliveries"}):
            op.execute(FROZEN[table]["create"])
        existing = {
            index["name"] for index in sa.inspect(connection).get_indexes(table)
        }
        for name, statement in FROZEN[table]["indexes"].items():
            if name not in existing:
                op.execute(statement)
    op.execute(PROTECT)
    for table in FROZEN:
        op.execute(
            f"CREATE TRIGGER webhook_identity BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION pulsepay_webhook_protect()"
        )
        op.execute(
            f"CREATE TRIGGER webhook_no_truncate BEFORE TRUNCATE ON {table} FOR EACH STATEMENT EXECUTE FUNCTION pulsepay_webhook_no_truncate()"
        )


def downgrade():
    connection = op.get_bind()
    if any(
        connection.scalar(sa.text(f"SELECT EXISTS(SELECT 1 FROM {table})"))
        for table in FROZEN
    ):
        raise RuntimeError("Webhook evidence requires a verified recovery plan.")
    if "secret" in {
        c["name"] for c in sa.inspect(connection).get_columns("webhook_endpoints")
    }:
        raise RuntimeError("Legacy webhook schema requires a verified recovery plan.")
    for table in [
        "webhook_delivery_attempts",
        "webhook_deliveries",
        "webhook_signing_keys",
        "webhook_endpoints",
    ]:
        op.drop_table(table)
    op.execute("DROP FUNCTION pulsepay_webhook_protect()")
    op.execute("DROP FUNCTION pulsepay_webhook_no_truncate()")
