import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
from uuid import uuid4

from alembic import command, op
from alembic.config import Config
import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.schema import DropSchema

from app.core.secret_cipher import EncryptedSecret
from app.db.session import Base
from app.models.payment import Payment, PaymentEvent
from app.models.webhook import WebhookDelivery, WebhookSigningKey
from app.repositories.webhook_repository import SigningMaterial
from app.services.webhook_endpoint_service import decrypt_material, load_cipher
from app.webhook_secrets import maintenance
from test_queue_concurrency import pg_engine, session_factory
from test_postgres_auth import migrate
from test_postgres_stripe import migrated, owner
from test_webhooks import keyring
from test_webhook_concurrency import seeded, claim


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(
        socket.socket,
        "connect",
        lambda *args: pytest.fail("External connection attempted"),
    )


def verified_backup(engine, tmp_path, verify):
    raw = os.getenv("TEST_BACKUP_POSTGRES_URL")
    if not raw:
        pytest.skip("Explicit disposable restore database required")
    url = make_url(raw)
    assert (
        url.drivername in {"postgresql", "postgresql+psycopg"}
        and url.database.endswith("_test")
        and url.database != engine.url.database
    )
    bindir = Path(os.environ["TEST_POSTGRES_BIN"])
    with engine.connect() as c:
        schema = c.scalar(text("SELECT current_schema()"))
    assert schema.startswith("pulsepay_test_")

    def env(value):
        result = {
            "PATH": os.environ["PATH"],
            "PGHOST": value.host or "",
            "PGPORT": str(value.port or 5432),
            "PGUSER": value.username or "",
            "PGDATABASE": value.database,
            "PGPASSFILE": str(tmp_path / "no-pgpass"),
        }
        if value.password:
            result["PGPASSWORD"] = value.password
        return result

    backup = tmp_path / "synthetic-webhook-backup.dump"
    r = subprocess.run(
        [
            str(bindir / "pg_dump"),
            "--no-owner",
            "--no-privileges",
            "--format=custom",
            "--schema",
            schema,
            "--file",
            str(backup),
        ],
        env=env(engine.url),
        capture_output=True,
        timeout=30,
    )
    assert r.returncode == 0
    target = create_engine(
        url.set(drivername="postgresql+psycopg"), hide_parameters=True
    )
    restored = False
    try:
        with target.connect() as c:
            assert (
                c.scalar(text("SELECT to_regnamespace(:schema)"), {"schema": schema})
                is None
            )
        restored = True
        r = subprocess.run(
            [
                str(bindir / "pg_restore"),
                "--no-owner",
                "--no-privileges",
                "--exit-on-error",
                "--dbname",
                url.database,
                str(backup),
            ],
            env=env(url),
            capture_output=True,
            timeout=30,
        )
        assert r.returncode == 0
        with target.begin() as c:
            c.execute(text('SET LOCAL search_path TO "' + schema + '"'))
            verify(c)
        manifest = tmp_path / "verified-backup.json"
        manifest.write_text(
            json.dumps(
                {
                    "database": engine.url.database,
                    "schema": schema,
                    "backup_file": str(backup),
                    "sha256": hashlib.sha256(backup.read_bytes()).hexdigest(),
                    "restore_verified": True,
                }
            )
        )
        return manifest
    finally:
        if restored:
            with target.begin() as c:
                c.execute(DropSchema(schema, cascade=True, if_exists=True))
        target.dispose()


def test_additive_migration_interruption_preserves_old_payments(pg_engine, monkeypatch):
    Base.metadata.drop_all(pg_engine)
    migrate(pg_engine, "s002_stripe_execution_leases")
    identifier = uuid4()
    with pg_engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO payments(id,merchant_reference,amount,currency,customer_email,status,retry_count) VALUES(:id,'synthetic-unassigned',12,'EUR','synthetic@example.com','PENDING',0)"
            ),
            {"id": identifier},
        )
    execute = op.execute

    def interrupted(statement, *args, **kwargs):
        if "CREATE TABLE webhook_deliveries" in str(statement):
            raise RuntimeError("Synthetic webhook interruption")
        return execute(statement, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(op, "execute", interrupted)
        with pytest.raises(RuntimeError, match="Synthetic"):
            migrate(pg_engine, "head")
    with pg_engine.connect() as c:
        assert (
            c.scalar(text("SELECT version_num FROM alembic_version"))
            == "s002_stripe_execution_leases"
        )
        assert c.scalar(text("SELECT to_regclass('webhook_endpoints')")) is None
        assert (
            c.scalar(
                text("SELECT merchant_id FROM payments WHERE id=:id"),
                {"id": identifier},
            )
            is None
        )
    migrate(pg_engine, "head")
    with pg_engine.connect() as c:
        assert (
            c.scalar(text("SELECT version_num FROM alembic_version"))
            == "w001_secure_webhooks"
        )
        assert (
            c.scalar(
                text("SELECT processing_backend FROM payments WHERE id=:id"),
                {"id": identifier},
            )
            is None
        )


def test_backup_restore_and_aes_rotation_keep_hmac_secret_and_ids(
    migrated, pg_engine, keyring, tmp_path
):
    mid, eid, did, pid = seeded(migrated, keyring)
    operation = claim(migrated)
    with migrated() as session:
        key = session.scalar(select(WebhookSigningKey))
        key_id = key.id
        old_ciphertext = key.ciphertext
        secret = decrypt_material(
            load_cipher(keyring),
            SigningMaterial(
                key.id,
                EncryptedSecret(key.encryption_key_id, key.nonce, key.ciphertext),
            ),
            mid,
            eid,
        )

    def verify(c):
        row = c.execute(
            text(
                "SELECT id,encryption_key_id,nonce,ciphertext FROM webhook_signing_keys"
            )
        ).one()
        assert row.id == key_id and row.ciphertext == old_ciphertext
        assert (
            decrypt_material(
                load_cipher(keyring),
                SigningMaterial(
                    row.id,
                    EncryptedSecret(
                        row.encryption_key_id, bytes(row.nonce), bytes(row.ciphertext)
                    ),
                ),
                mid,
                eid,
            )
            == secret
        )
        assert (
            c.scalar(
                text("SELECT execution_token FROM webhook_deliveries WHERE id=:id"),
                {"id": did},
            )
            == operation.token
        )
        assert c.scalar(text("SELECT count(*) FROM webhook_delivery_attempts")) == 1
        assert (
            c.scalar(text("SELECT status FROM payments WHERE id=:id"), {"id": pid})
            == "COMPLETED"
        )

    manifest = verified_backup(pg_engine, tmp_path, verify)
    document = json.loads(keyring.read_text())
    document["active_key_id"] = "synthetic-aes-2"
    keyring.write_text(json.dumps(document))
    with migrated() as session:
        report = maintenance(
            session,
            load_cipher(keyring),
            action="reencrypt",
            apply=True,
            backup_manifest=manifest,
        )
        assert report["changed"] == 1
        key = session.get(WebhookSigningKey, key_id)
        assert (
            key.encryption_key_id == "synthetic-aes-2"
            and key.ciphertext != old_ciphertext
        )
        assert (
            decrypt_material(
                load_cipher(keyring),
                SigningMaterial(
                    key.id,
                    EncryptedSecret(key.encryption_key_id, key.nonce, key.ciphertext),
                ),
                mid,
                eid,
            )
            == secret
        )
        columns = {
            column["name"]
            for column in inspect(session.connection()).get_columns(
                "webhook_signing_keys"
            )
        }
        assert not columns.intersection({"master_key", "aes_key", "secret"})


def test_legacy_rows_are_preserved_paused_and_backfilled_only_explicitly(
    pg_engine, session_factory, keyring, tmp_path
):
    Base.metadata.drop_all(pg_engine)
    migrate(pg_engine, "s002_stripe_execution_leases")
    eid, did = uuid4(), uuid4()
    legacy_secret = "synthetic-legacy-signing-secret-32-bytes"
    with session_factory() as session:
        mid = owner(session)
    with pg_engine.begin() as c:
        c.execute(
            text(
                "CREATE TABLE webhook_endpoints(id uuid PRIMARY KEY,merchant_id uuid NOT NULL REFERENCES merchants(id) ON DELETE CASCADE,url varchar(2048) NOT NULL,secret varchar(255) NOT NULL,event_types jsonb NOT NULL,enabled boolean NOT NULL,created_at timestamptz NOT NULL DEFAULT now())"
            )
        )
        c.execute(
            text(
                "CREATE TYPE webhook_delivery_status AS ENUM ('PENDING','PROCESSING','COMPLETED','FAILED')"
            )
        )
        c.execute(
            text(
                "CREATE TABLE webhook_deliveries(id uuid PRIMARY KEY,endpoint_id uuid NOT NULL REFERENCES webhook_endpoints(id) ON DELETE CASCADE,event_type varchar(128) NOT NULL,payload jsonb NOT NULL,status webhook_delivery_status NOT NULL,attempts integer NOT NULL,available_at timestamptz NOT NULL DEFAULT now(),last_error text,response_status integer,created_at timestamptz NOT NULL DEFAULT now(),updated_at timestamptz NOT NULL DEFAULT now())"
            )
        )
        c.execute(
            text(
                "INSERT INTO webhook_endpoints VALUES(:id,:mid,'https://merchant.example/hook',:secret,'[]',true,now())"
            ),
            {"id": eid, "mid": mid, "secret": legacy_secret},
        )
        c.execute(
            text(
                "INSERT INTO webhook_deliveries(id,endpoint_id,event_type,payload,status,attempts) VALUES(:id,:eid,'payment.completed','{}','PROCESSING',2)"
            ),
            {"id": did, "eid": eid},
        )
    migrate(pg_engine, "head")
    with session_factory() as session:
        row = session.get(WebhookDelivery, did)
        assert (
            row.status == "PROCESSING"
            and row.attempts == 2
            and row.contract_version == 0
            and row.blocked_reason == "legacy_review_required"
            and row.payment_id is None
        )
        session.commit()
        assert (
            maintenance(session, load_cipher(keyring), action="legacy")["changed"] == 1
        )
        with pytest.raises(RuntimeError, match="backup"):
            maintenance(session, load_cipher(keyring), action="legacy", apply=True)

    def verify(c):
        assert (
            c.scalar(
                text("SELECT secret FROM webhook_endpoints WHERE id=:id"), {"id": eid}
            )
            == legacy_secret
        )
        assert c.scalar(text("SELECT count(*) FROM webhook_deliveries")) == 1

    manifest = verified_backup(pg_engine, tmp_path, verify)
    with session_factory() as session:
        assert (
            maintenance(
                session,
                load_cipher(keyring),
                action="legacy",
                apply=True,
                backup_manifest=manifest,
            )["changed"]
            == 1
        )
        assert (
            maintenance(
                session,
                load_cipher(keyring),
                action="legacy",
                apply=True,
                backup_manifest=manifest,
            )["changed"]
            == 0
        )
        key = session.scalar(select(WebhookSigningKey))
        assert (
            key.state == "pending"
            and decrypt_material(
                load_cipher(keyring),
                SigningMaterial(
                    key.id,
                    EncryptedSecret(key.encryption_key_id, key.nonce, key.ciphertext),
                ),
                mid,
                eid,
            )
            == legacy_secret
        )
        assert (
            session.scalar(
                text("SELECT secret FROM webhook_endpoints WHERE id=:id"), {"id": eid}
            )
            == legacy_secret
        )


def test_unknown_schema_is_rejected_without_overwrite(pg_engine):
    Base.metadata.drop_all(pg_engine)
    migrate(pg_engine, "s002_stripe_execution_leases")
    with pg_engine.begin() as c:
        c.execute(text("CREATE TABLE webhook_endpoints(id integer,private_data text)"))
    with pytest.raises(RuntimeError, match="Unknown webhook schema"):
        migrate(pg_engine, "head")
    with pg_engine.connect() as c:
        assert {col["name"] for col in inspect(c).get_columns("webhook_endpoints")} == {
            "id",
            "private_data",
        }
        assert (
            c.scalar(text("SELECT version_num FROM alembic_version"))
            == "s002_stripe_execution_leases"
        )


def test_downgrade_refuses_to_delete_webhook_evidence(migrated, pg_engine, keyring):
    seeded(migrated, keyring)
    backend = Path(__file__).resolve().parents[1]
    config = Config(str(backend / "alembic.ini"))
    config.set_main_option("script_location", str(backend / "migrations"))
    with pytest.raises(RuntimeError, match="recovery plan"):
        with pg_engine.begin() as c:
            config.attributes["connection"] = c
            command.downgrade(config, "s002_stripe_execution_leases")
    with pg_engine.connect() as c:
        assert c.scalar(text("SELECT count(*) FROM webhook_deliveries")) == 1
