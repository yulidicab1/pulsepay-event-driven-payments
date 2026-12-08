"""No DNS/HTTP leaves these tests: real transport logic, fake sockets/streams."""

from datetime import datetime
import json
import socket
import ssl
import threading
import time

import httpcore
import pytest

from app.core.config import Settings
from app.services.webhook_sender import (
    DeadlineStream,
    PinnedNetworkBackend,
    SecureWebhookSender,
)
from app.services.webhook_target import (
    UnsafeWebhookTarget,
    WebhookDNSUnavailable,
    canonical_url,
    public_ip,
    resolve_public,
)


@pytest.fixture(autouse=True)
def reset_database():
    return None


@pytest.mark.parametrize(
    "url",
    [
        "http://public.example/hook",
        "ftp://public.example/hook",
        "https://127.0.0.1/hook",
        "https://[::1]/hook",
        "https://user:password@public.example/hook",
        "https://public.example:8443/hook",
        "https://public.example/hook?token=synthetic",
        "https://public.example/#fragment",
        "https://public.example./hook",
        "https://localhost/hook",
        "https://service.local/hook",
        "https://metadata.internal/hook",
        "https://2130706433/hook",
        "https://0x7f.0.0.1/hook",
        "https://0177.0.0.1/hook",
        "https://public.example\\@127.0.0.1/hook",
        "https://public.example/\r\nAuthorization:synthetic",
        "https://[::ffff:127.0.0.1]/hook",
    ],
)
def test_unsafe_urls_rejected(url):
    with pytest.raises(UnsafeWebhookTarget):
        canonical_url(url)


@pytest.mark.parametrize(
    "ip",
    [
        "0.0.0.0",
        "127.0.0.1",
        "10.0.0.1",
        "172.16.0.1",
        "192.168.1.1",
        "169.254.169.254",
        "100.64.0.1",
        "224.0.0.1",
        "192.0.2.1",
        "::",
        "::1",
        "fc00::1",
        "fe80::1",
        "ff02::1",
        "::ffff:8.8.8.8",
        "2002:0808:0808::1",
        "64:ff9b::a00:1",
        "2001:db8::1",
    ],
)
def test_non_public_and_transition_addresses_rejected(ip):
    with pytest.raises(UnsafeWebhookTarget):
        public_ip(ip)


def answers(*ips):
    return [
        (
            socket.AF_INET6 if ":" in ip else socket.AF_INET,
            socket.SOCK_STREAM,
            6,
            "canonical.example",
            (ip, 443),
        )
        for ip in ips
    ]


def test_dns_rejects_mixed_public_private_answers_and_rebinding(monkeypatch):
    calls = []

    def lookup(*args):
        calls.append(args[0])
        return (
            answers("8.8.8.8") if len(calls) == 1 else answers("8.8.8.8", "127.0.0.1")
        )

    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    assert resolve_public("merchant.example", time.monotonic() + 1) == ("8.8.8.8",)
    with pytest.raises(UnsafeWebhookTarget):
        resolve_public("merchant.example", time.monotonic() + 1)


def test_dns_timeout_and_capacity_are_bounded(monkeypatch):
    gate = threading.Event()

    def lookup(*args):
        gate.wait(2)
        return answers("8.8.8.8")

    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    start = time.monotonic()
    try:
        with pytest.raises(WebhookDNSUnavailable):
            resolve_public("merchant.example", start + 0.03)
        assert time.monotonic() - start < 0.5
    finally:
        gate.set()


class Socket:
    def __init__(self, *args):
        self.connected = None
        self.closed = False
        self.receives = []
        self.writes = []

    def settimeout(self, value):
        assert value > 0

    def setsockopt(self, *args):
        pass

    def connect(self, target):
        self.connected = target

    def getpeername(self):
        return self.connected

    def close(self):
        self.closed = True

    def recv(self, n):
        return self.receives.pop(0) if self.receives else b""

    def sendall(self, data):
        self.writes.append(data)


def test_pinned_connection_does_not_resolve_again_and_preserves_tls_hostname(
    monkeypatch,
):
    sock = Socket()
    monkeypatch.setattr(socket, "socket", lambda *args: sock)
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *a: pytest.fail("second DNS lookup")
    )
    backend = PinnedNetworkBackend(
        "merchant.example", ("8.8.8.8",), time.monotonic() + 1
    )
    stream = backend.connect_tcp("merchant.example", 443)
    assert sock.connected == ("8.8.8.8", 443)

    class Context:
        check_hostname = True
        verify_mode = ssl.CERT_REQUIRED

        def wrap_socket(self, source, server_hostname):
            assert source is sock and server_hostname == "merchant.example"
            return source

    assert stream.start_tls(Context(), server_hostname="merchant.example") is stream
    with pytest.raises(UnsafeWebhookTarget):
        stream.start_tls(Context(), server_hostname="other.example")
    with pytest.raises(UnsafeWebhookTarget):
        backend.connect_tcp("other.example", 443)


def test_peer_mismatch_is_rejected(monkeypatch):
    sock = Socket()
    sock.getpeername = lambda: ("127.0.0.1", 443)
    monkeypatch.setattr(socket, "socket", lambda *args: sock)
    with pytest.raises(UnsafeWebhookTarget):
        PinnedNetworkBackend(
            "merchant.example", ("8.8.8.8",), time.monotonic() + 1
        ).connect_tcp("merchant.example", 443)
    assert sock.closed


def test_deadline_and_response_size_are_total_limits():
    sock = Socket()
    stream = DeadlineStream(sock, "merchant.example", time.monotonic() - 1)
    with pytest.raises(httpcore.ReadTimeout):
        stream.read(1, timeout=30)
    stream = DeadlineStream(sock, "merchant.example", time.monotonic() + 1)
    sock.receives = [b"x" * 32768, b"x" * 32768, b"x"]
    stream.read(32768)
    stream.read(32768)
    with pytest.raises(httpcore.ProtocolError):
        stream.read(1)


def test_transport_does_not_follow_redirects_read_body_or_use_environment_proxy(
    monkeypatch,
):
    seen = []
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9999")
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9999")
    monkeypatch.setenv("NETRC", "/synthetic-do-not-read")

    class Stream:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        status = 302
        headers = [(b"Location", b"http://169.254.169.254/latest/meta-data")]

        def read(self):
            pytest.fail("response body must not be read")

    class Pool:
        def __init__(self, **kwargs):
            assert kwargs["retries"] == 0 and kwargs["ssl_context"].check_hostname
            assert isinstance(kwargs["network_backend"], PinnedNetworkBackend)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def stream(self, method, url, **kwargs):
            seen.append((method, url))
            return Stream()

    monkeypatch.setattr(httpcore, "ConnectionPool", Pool)
    sender = SecureWebhookSender(resolver=lambda host, deadline: ("8.8.8.8",))
    result = sender.send(
        url="https://merchant.example/hook",
        headers={"Content-Type": "application/json"},
        body=b"{}",
    )
    assert result.status_code == 302 and seen == [
        ("POST", "https://merchant.example/hook")
    ]


def test_tls_errors_are_sanitized_and_unsafe_addresses_never_reach_socket(monkeypatch):
    monkeypatch.setattr(
        socket,
        "socket",
        lambda *args: pytest.fail("socket attempted for a private destination"),
    )
    result = SecureWebhookSender(resolver=lambda *args: ("127.0.0.1",)).send(
        url="https://merchant.example/hook", headers={}, body=b"{}"
    )
    assert result.error_code == "unsafe_target"
    result = SecureWebhookSender().send(
        url="https://user:synthetic@merchant.example/hook", headers={}, body=b"{}"
    )
    assert "synthetic" not in repr(result)


def test_settings_fail_closed_on_invalid_delivery_budgets():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Settings(_env_file=None, webhook_lease_seconds=20, webhook_timeout_seconds=20)
    assert Settings(_env_file=None).webhook_worker_enabled is False


def test_real_httpcore_sends_exact_bytes_and_never_consumes_response_body(monkeypatch):
    writes = []
    names = []
    reads = []

    class Stream(httpcore.NetworkStream):
        def write(self, buffer, timeout=None):
            writes.append(bytes(buffer))

        def read(self, max_bytes, timeout=None):
            reads.append(1)
            assert len(reads) == 1, "response body was read"
            return b"HTTP/1.1 200 OK\r\nContent-Length: 999999\r\n\r\n"

        def start_tls(self, ssl_context, server_hostname=None, timeout=None):
            assert (
                ssl_context.check_hostname
                and ssl_context.verify_mode == ssl.CERT_REQUIRED
            )
            names.append(server_hostname)
            return self

        def get_extra_info(self, info):
            return None

        def close(self):
            pass

    def connect(backend, host, port, **kwargs):
        assert (
            host == "merchant.example" and port == 443 and backend.ips == ("8.8.8.8",)
        )
        return Stream()

    monkeypatch.setattr(PinnedNetworkBackend, "connect_tcp", connect)
    body = '{"text":"España 日本語"}'.encode()
    result = SecureWebhookSender(resolver=lambda *args: ("8.8.8.8",)).send(
        url="https://merchant.example/hook",
        headers={"Content-Type": "application/json"},
        body=body,
    )
    assert result.is_success() and names == ["merchant.example"] and len(reads) == 1
    assert b"".join(writes).endswith(
        body
    ) and b"Host: merchant.example\r\n" in b"".join(writes)


@pytest.mark.parametrize(
    "trusted,hostname",
    [(True, "merchant.example"), (False, "merchant.example"), (True, "wrong.example")],
)
def test_real_tls_certificate_verification_and_sni_over_local_socketpair(
    tmp_path, trusted, hostname
):
    # Local AF_UNIX socketpair: real TLS, no DNS or external TCP destination.
    from datetime import UTC, datetime, timedelta
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "merchant.example")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName("merchant.example")]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    certfile = tmp_path / "synthetic.pem"
    keyfile = tmp_path / "synthetic.key"
    certfile.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    keyfile.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(certfile, keyfile)
    names = []
    server.set_servername_callback(lambda sock, name, context: names.append(name))
    left, right = socket.socketpair()
    left.settimeout(2)
    right.settimeout(2)

    def serve():
        try:
            with server.wrap_socket(right, server_side=True) as secured:
                secured.recv(1)
        except (ssl.SSLError, OSError):
            pass

    thread = threading.Thread(target=serve)
    thread.start()
    stream = DeadlineStream(left, hostname, time.monotonic() + 3)
    client = ssl.create_default_context(cafile=str(certfile) if trusted else None)
    try:
        if trusted and hostname == "merchant.example":
            stream.start_tls(client, server_hostname=hostname)
            stream.write(b"x")
        else:
            with pytest.raises(httpcore.ConnectError, match="tls_verification_failed"):
                stream.start_tls(client, server_hostname=hostname)
        assert names == [hostname]
    finally:
        stream.close()
        right.close()
        thread.join(3)
    assert not thread.is_alive()
