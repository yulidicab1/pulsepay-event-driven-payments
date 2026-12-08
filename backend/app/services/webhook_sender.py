"""HTTP transport: pinned public IPs, hostname TLS, no proxies or redirects."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
import ipaddress
import socket
import ssl
import time
from urllib.parse import urlsplit

import httpcore

from app.services.webhook_target import (
    UnsafeWebhookTarget,
    WebhookDNSUnavailable,
    canonical_url,
    public_ip,
    resolve_public,
)


@dataclass(frozen=True)
class SendResult:
    status_code: int | None = None
    error_code: str | None = None
    retry_after_seconds: int | None = None

    def is_success(self) -> bool:
        return type(self.status_code) is int and 200 <= self.status_code < 300


class WebhookSender(ABC):
    @abstractmethod
    def send(self, *, url: str, headers: dict[str, str], body: bytes) -> SendResult:
        raise NotImplementedError


class DeadlineStream(httpcore.NetworkStream):
    def __init__(self, sock, host: str, deadline: float):
        self.sock, self.host, self.deadline = sock, host, deadline
        self.received = 0

    def budget(self, timeout=None):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise httpcore.ReadTimeout("delivery_unconfirmed")
        return min(remaining, timeout) if timeout is not None else remaining

    def read(self, max_bytes, timeout=None):
        try:
            self.sock.settimeout(self.budget(timeout))
            data = self.sock.recv(min(max_bytes, 65536))
            self.received += len(data)
            if self.received > 65536:
                raise httpcore.ProtocolError("response_too_large")
            return data
        except TimeoutError:
            raise httpcore.ReadTimeout("delivery_unconfirmed") from None
        except OSError:
            raise httpcore.ReadError("delivery_unconfirmed") from None

    def write(self, buffer, timeout=None):
        try:
            self.sock.settimeout(self.budget(timeout))
            self.sock.sendall(buffer)
        except TimeoutError:
            raise httpcore.WriteTimeout("delivery_unconfirmed") from None
        except OSError:
            raise httpcore.WriteError("delivery_unconfirmed") from None

    def start_tls(self, ssl_context, server_hostname=None, timeout=None):
        if (
            server_hostname != self.host
            or not ssl_context.check_hostname
            or ssl_context.verify_mode != ssl.CERT_REQUIRED
        ):
            self.close()
            raise UnsafeWebhookTarget()
        try:
            self.sock.settimeout(self.budget(timeout))
            self.sock = ssl_context.wrap_socket(self.sock, server_hostname=self.host)
            return self
        except ssl.SSLCertVerificationError:
            self.close()
            raise httpcore.ConnectError("tls_verification_failed") from None
        except (OSError, ssl.SSLError, httpcore.TimeoutException):
            self.close()
            raise httpcore.ConnectError("delivery_unconfirmed") from None

    def get_extra_info(self, info):
        if info == "ssl_object" and isinstance(self.sock, ssl.SSLSocket):
            return self.sock
        if info == "server_addr":
            return self.sock.getpeername()
        return None

    def close(self):
        self.sock.close()


class PinnedNetworkBackend(httpcore.NetworkBackend):
    def __init__(self, host: str, ips: tuple[str, ...], deadline: float):
        self.host, self.ips, self.deadline = (
            host,
            tuple(str(public_ip(ip)) for ip in ips),
            deadline,
        )

    def connect_tcp(
        self, host, port, timeout=None, local_address=None, socket_options=None
    ):
        if host != self.host or port != 443 or local_address is not None:
            raise UnsafeWebhookTarget()
        for value in self.ips:
            remaining = self.deadline - time.monotonic()
            if remaining <= 0:
                break
            ip = public_ip(value)
            sock = socket.socket(
                socket.AF_INET6 if ip.version == 6 else socket.AF_INET,
                socket.SOCK_STREAM,
            )
            try:
                sock.settimeout(
                    min(remaining, timeout) if timeout is not None else remaining
                )
                for option in socket_options or []:
                    sock.setsockopt(*option)
                # Numeric sockaddr: socket.connect does no DNS lookup.
                sock.connect(
                    (str(ip), 443, 0, 0) if ip.version == 6 else (str(ip), 443)
                )
                if public_ip(sock.getpeername()[0]) != ip:
                    raise UnsafeWebhookTarget()
                return DeadlineStream(sock, host, self.deadline)
            except UnsafeWebhookTarget:
                sock.close()
                raise
            except OSError:
                sock.close()
        raise httpcore.ConnectTimeout("delivery_unconfirmed")


def retry_after(value: bytes) -> int | None:
    if len(value) > 128:
        return None
    try:
        raw = value.decode("ascii")
        seconds = (
            int(raw)
            if raw.isdigit()
            else int((parsedate_to_datetime(raw) - datetime.now(UTC)).total_seconds())
        )
        return min(3600, max(0, seconds))
    except (ValueError, TypeError, UnicodeError, OverflowError):
        return None


class SecureWebhookSender(WebhookSender):
    def __init__(self, *, timeout: float = 10.0, resolver=resolve_public):
        if not 0 < timeout <= 30:
            raise ValueError("Invalid webhook timeout.")
        self.timeout, self.resolver = timeout, resolver

    def send(self, *, url: str, headers: dict[str, str], body: bytes) -> SendResult:
        try:
            target = canonical_url(url)
            if not isinstance(body, bytes) or len(body) > 65536:
                return SendResult(error_code="invalid_payload")
            if set(headers) - {
                "Content-Type",
                "X-PulsePay-Timestamp",
                "X-PulsePay-Signature",
                "X-PulsePay-Event-Id",
            }:
                return SendResult(error_code="invalid_headers")
            host = urlsplit(target).hostname
            deadline = time.monotonic() + self.timeout
            ips = self.resolver(host, deadline)
            backend = PinnedNetworkBackend(host, ips, deadline)
            context = ssl.create_default_context()
            with httpcore.ConnectionPool(
                network_backend=backend,
                ssl_context=context,
                retries=0,
                max_connections=1,
                max_keepalive_connections=0,
                http2=False,
            ) as pool:
                # httpcore neither follows redirects nor reads environment proxies.
                with pool.stream(
                    "POST",
                    target,
                    headers=headers,
                    content=body,
                    extensions={
                        "timeout": {
                            key: self.timeout
                            for key in ("connect", "read", "write", "pool")
                        }
                    },
                ) as response:
                    delay = next(
                        (
                            retry_after(value)
                            for name, value in response.headers
                            if name.lower() == b"retry-after"
                        ),
                        None,
                    )
                    return SendResult(
                        status_code=response.status, retry_after_seconds=delay
                    )
        except UnsafeWebhookTarget:
            return SendResult(error_code="unsafe_target")
        except WebhookDNSUnavailable:
            return SendResult(error_code="dns_unavailable")
        except httpcore.ConnectError as exc:
            return SendResult(
                error_code="tls_verification_failed"
                if str(exc) == "tls_verification_failed"
                else "delivery_unconfirmed"
            )
        except (httpcore.NetworkError, httpcore.TimeoutException):
            return SendResult(error_code="delivery_unconfirmed")
        except (httpcore.ProtocolError, ValueError):
            return SendResult(error_code="invalid_response")
