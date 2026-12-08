"""Public-only HTTPS policy and bounded DNS resolution, independent of HTTP."""

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
import ipaddress
import re
import socket
from threading import BoundedSemaphore
import time
from urllib.parse import urlsplit, urlunsplit

import idna


class UnsafeWebhookTarget(ValueError):
    def __init__(self):
        super().__init__("unsafe_target")


class WebhookDNSUnavailable(Exception):
    def __init__(self):
        super().__init__("dns_unavailable")


def canonical_url(value: str) -> str:
    try:
        if (
            not isinstance(value, str)
            or len(value) > 2048
            or any(ord(c) < 33 or ord(c) == 127 for c in value)
            or "\\" in value
        ):
            raise ValueError
        parsed = urlsplit(value)
        if (
            parsed.scheme != "https"
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or parsed.port not in {None, 443}
        ):
            raise ValueError
        host = (
            idna.encode(parsed.hostname or "", uts46=False, std3_rules=True)
            .decode("ascii")
            .lower()
        )
        if (
            "." not in host
            or host.endswith(".")
            or host.endswith((".localhost", ".local", ".internal", ".arpa"))
            or "%" in parsed.netloc
        ):
            raise ValueError
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            raise UnsafeWebhookTarget()
        # Reject alternative numeric forms even if a resolver accepts them.
        if all(
            re.fullmatch(r"(?:0x[0-9a-f]+|[0-9]+)", label) for label in host.split(".")
        ):
            raise ValueError
        return urlunsplit(("https", host, parsed.path or "/", "", ""))
    except (ValueError, UnicodeError, idna.IDNAError):
        raise UnsafeWebhookTarget() from None


def public_ip(value: str):
    try:
        ip = ipaddress.ip_address(value)
        if "%" in value or not ip.is_global or ip.is_multicast or ip.is_reserved:
            raise ValueError
        # Conservative registry ranges, independent of Python's version-specific
        # is_global fixes. IPv6 is restricted to public global unicast allocation.
        excluded = (
            "0.0.0.0/8",
            "10.0.0.0/8",
            "100.64.0.0/10",
            "127.0.0.0/8",
            "169.254.0.0/16",
            "172.16.0.0/12",
            "192.0.0.0/24",
            "192.0.2.0/24",
            "192.88.99.0/24",
            "192.168.0.0/16",
            "198.18.0.0/15",
            "198.51.100.0/24",
            "203.0.113.0/24",
            "224.0.0.0/4",
            "240.0.0.0/4",
        )
        if ip.version == 4 and any(
            ip in ipaddress.ip_network(network) for network in excluded
        ):
            raise ValueError
        if ip.version == 6 and (
            ip not in ipaddress.ip_network("2000::/3")
            or any(
                ip in ipaddress.ip_network(network)
                for network in ("2001::/23", "2001:db8::/32", "2002::/16", "3fff::/20")
            )
        ):
            raise ValueError
        if isinstance(ip, ipaddress.IPv6Address) and (
            ip.ipv4_mapped is not None
            or ip.sixtofour is not None
            or ip.teredo is not None
            or ip in ipaddress.ip_network("64:ff9b::/96")
            or ip in ipaddress.ip_network("64:ff9b:1::/48")
        ):
            raise ValueError
        return ip
    except ValueError:
        raise UnsafeWebhookTarget() from None


_DNS_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="webhook-dns")
_DNS_SLOTS = BoundedSemaphore(4)


def resolve_public(host: str, deadline: float) -> tuple[str, ...]:
    """All returned A/AAAA addresses must pass. Never resolve again in connect."""
    timeout = min(2.0, deadline - time.monotonic())
    if timeout <= 0 or not _DNS_SLOTS.acquire(timeout=timeout):
        raise WebhookDNSUnavailable()
    try:
        future = _DNS_POOL.submit(
            socket.getaddrinfo, host, 443, 0, socket.SOCK_STREAM, 0, socket.AI_CANONNAME
        )
    except RuntimeError:
        _DNS_SLOTS.release()
        raise WebhookDNSUnavailable() from None
    future.add_done_callback(lambda _: _DNS_SLOTS.release())
    try:
        answers = future.result(
            timeout=max(0.001, min(2.0, deadline - time.monotonic()))
        )
    except (FutureTimeout, OSError):
        raise WebhookDNSUnavailable() from None
    ips = tuple(dict.fromkeys(str(public_ip(answer[4][0])) for answer in answers))
    if not ips or len(ips) > 16:
        raise UnsafeWebhookTarget()
    return ips
