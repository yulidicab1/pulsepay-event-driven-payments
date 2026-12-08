"""Build real images from credential-canary contexts, without real secrets or services.

Only public package downloads are used. No application stack or persistent DB is
started. Disposable containers/tags created here are always removed on exit.
"""
import argparse
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import tarfile
import tempfile

REPO = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report-dir", type=Path, required=True)
    parser.add_argument("--context-only", action="store_true")
    args = parser.parse_args()
    args.report_dir.mkdir(parents=True, exist_ok=True)
    names = subprocess.check_output(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=REPO).decode().split("\0")
    images, containers, results = [], [], {}
    marker = ("SYNTHETIC_CONTEXT_CANARY_" + secrets.token_hex(16)).encode()

    def run(command, label, env=None):
        result = subprocess.run(command, cwd=REPO, env=env, capture_output=True)
        (args.report_dir / (label + ".log")).write_bytes(result.stdout + result.stderr)
        if result.returncode:
            raise RuntimeError(f"{label} failed; inspect its build log.")
        return result.stdout

    def clean(command):
        subprocess.run(command, cwd=REPO, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def verify_file(stream):
        tail = b""
        while block := stream.read(1024 * 1024):
            if marker in tail + block:
                raise RuntimeError("Sensitive canary reached a Docker context or final image.")
            tail = block[-len(marker):]

    try:
        with tempfile.TemporaryDirectory(prefix="pulsepay-docker-check-") as temporary:
            root = Path(temporary)
            configuration = root / "external-config"
            configuration.mkdir()
            for name in ["postgres-password", "database-url", "webhook-keyring", "empty.env"]:
                (configuration / name).write_text("" if name == "empty.env" else "synthetic-only")
            env = {key: value for key, value in os.environ.items() if key in {"PATH", "HOME", "DOCKER_CONFIG", "DOCKER_HOST", "DOCKER_CONTEXT"}}
            env.update(PULSEPAY_POSTGRES_PASSWORD_FILE=str(configuration / "postgres-password"),
                       PULSEPAY_DATABASE_URL_FILE=str(configuration / "database-url"),
                       PULSEPAY_WEBHOOK_KEYRING_FILE=str(configuration / "webhook-keyring"),
                       APP_ENV="test", PUBLIC_ORIGIN="http://localhost:5173")
            compose = json.loads(run(["docker", "compose", "--env-file", str(configuration / "empty.env"),
                                      "--project-directory", str(REPO), "--profile", "webhooks", "config", "--format", "json"], "compose-config", env))
            services = compose["services"]
            assert set(services) == {"postgres", "backend", "worker", "webhook-worker", "frontend"}
            for name, service in services.items():
                has_keyring = any(secret["source"] == "webhook_keyring" for secret in service.get("secrets", []))
                assert has_keyring == (name in {"backend", "webhook-worker"})
                assert not service.get("volumes") or (name == "postgres" and all(volume["type"] == "volume" for volume in service["volumes"]))
                if name in {"backend", "worker", "webhook-worker"}:
                    assert Path(service["build"]["context"]).resolve() == REPO / "backend"
            assert services["worker"]["command"] == ["python", "-m", "app.worker"]
            assert services["webhook-worker"]["command"] == ["python", "-m", "app.webhook_worker"]
            assert services["webhook-worker"]["profiles"] == ["webhooks"]
            assert services["webhook-worker"]["environment"]["WEBHOOK_WORKER_ENABLED"] == "true"
            for key, filename in [("postgres_password", "postgres-password"), ("database_url", "database-url"), ("webhook_keyring", "webhook-keyring")]:
                assert Path(compose["secrets"][key]["file"]) == configuration / filename
            results["compose"] = {"configuration": "passed", "keyring_isolation": "passed", "services_started": False}
            audit = root / "context.Dockerfile"
            audit.write_text("FROM scratch\nCOPY . /context/\n")
            for component, nested in [("backend", "app"), ("frontend", "src")]:
                context = root / component
                context.mkdir()
                for name in set(names):
                    if name.startswith(component + "/") and (REPO / name).is_file():
                        target = context / Path(name).relative_to(component)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(REPO / name, target)
                for name in [".env", f"{nested}/nested/.env.production", f"{nested}/nested/credentials.json",
                             f"{nested}/private.pem", f"{nested}/nested/keyring.json", f"{nested}/nested/secrets.yaml"]:
                    target = context / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(marker)
                export = root / (component + "-context")
                run(["docker", "build", "--network=none", "--output", "type=local,dest=" + str(export), "-f", str(audit), str(context)], component + "-context")
                for path in export.rglob("*"):
                    if path.is_file():
                        with path.open("rb") as stream:
                            verify_file(stream)
                required = (["requirements.txt", "alembic.ini", "app/main.py", "migrations/versions/w001_secure_webhooks.py"] if component == "backend"
                            else ["package.json", "package-lock.json", "index.html", "tsconfig.json", "vite.config.ts", "src/App.tsx"])
                if not all((export / "context" / name).is_file() for name in required):
                    raise RuntimeError("Required application/build files were excluded.")
                results[component] = {"context": "passed", "required_files": "present"}
                if args.context_only:
                    continue
                image = "pulsepay-webhook-check-" + component + ":" + secrets.token_hex(6)
                images.append(image)
                run(["docker", "build", "--tag", image, str(context)], component + "-build")
                container = run(["docker", "create", image], component + "-create").decode().strip()
                containers.append(container)
                archive = root / (component + ".tar")
                with archive.open("wb") as stream:
                    subprocess.run(["docker", "export", container], stdout=stream, check=True)
                with tarfile.open(archive) as filesystem:
                    for entry in filesystem:
                        if entry.isfile():
                            with filesystem.extractfile(entry) as stream:
                                verify_file(stream)
                config = json.loads(run(["docker", "image", "inspect", image], component + "-inspect"))[0]["Config"]
                if any(value.split("=", 1)[0] in {"STRIPE_SECRET_KEY", "DATABASE_URL", "WEBHOOK_KEYRING_FILE", "ADMIN_API_TOKEN"} for value in config.get("Env", [])):
                    raise RuntimeError("A runtime secret setting was embedded in an image.")
                if component == "backend":
                    run(["docker", "run", "--rm", "--network=none", "--env", "APP_ENV=test", "--env", "DATABASE_URL=sqlite://", "--entrypoint", "python", image,
                         "-c", "import app.worker, app.webhook_worker; print('Financial and webhook workers import successfully')"], "backend-worker-imports")
                    results[component]["worker_imports"] = "passed"
                    run(["docker", "run", "--rm", "--network=none", "--env", "APP_ENV=test", "--env", "DATABASE_URL=sqlite://", "--entrypoint", "python", image,
                         "-m", "pytest", "-p", "no:cacheprovider", "-q", "tests/test_webhooks.py", "tests/test_webhook_dashboard.py", "tests/test_webhook_security.py", "tests/test_secret_cipher.py", "tests/test_stripe_gateway.py"], "backend-image-tests")
                    freeze = "import importlib.metadata; print('\\n'.join(sorted(d.metadata['Name']+'=='+d.version for d in importlib.metadata.distributions())))"
                    (args.report_dir / "backend-image-requirements.txt").write_bytes(run(["docker", "run", "--rm", "--network=none", "--entrypoint", "python", image, "-c", freeze], "backend-image-freeze"))
                else:
                    run(["docker", "run", "--rm", "--network=none", "--entrypoint", "node", image, "-e", "const fs=require('fs'); if(!fs.existsSync('/app/dist/index.html'))process.exit(1); console.log('Frontend build artifact present')"], "frontend-image-check")
                results[component].update(image_build="passed", final_image_canary_scan="passed")
        (args.report_dir / "summary.json").write_text(json.dumps(results, indent=2))
        print(json.dumps(results))
    finally:
        for container in containers:
            clean(["docker", "rm", "--force", container])
        for image in images:
            clean(["docker", "image", "rm", image])


if __name__ == "__main__":
    main()
