"""Posting to a URL a person typed into a setting, without letting it reach the inside of the network.

Only https, no credentials in the URL. The host is resolved once, every address it resolves to must be
public, and the connection goes to that address (so DNS can't change between the check and the call).
Redirects are not followed. A 4xx answer won't get better on retry, so it is permanent."""
import http.client
import ipaddress
import json
import socket
import ssl
from urllib.parse import urlsplit

from .adapters import Adapter
from .jobs import Permanent

TIMEOUT = 10


class UnsafeUrl(ValueError):
    pass


def _public(ip):
    a = ipaddress.ip_address(ip)
    a = getattr(a, "ipv4_mapped", None) or a
    return a.is_global and not a.is_multicast


def check_url(url):
    """The parts of an outbound URL, or UnsafeUrl. No network: names are checked again when they resolve."""
    try:
        u = urlsplit(url)
        host, port = (u.hostname or "").rstrip("."), u.port or 443
    except ValueError:
        raise UnsafeUrl("this isn't a valid URL")
    if u.scheme != "https" or not host:
        raise UnsafeUrl("the URL must start with https://")
    if u.username or u.password:
        raise UnsafeUrl("the URL can't carry a user name or password")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if "." not in host or host.endswith((".localhost", ".local", ".internal")) or host.replace(".", "").isdigit():
            raise UnsafeUrl("the host must be a public name") from None
    else:
        if not _public(host):
            raise UnsafeUrl("the host is a private address")
    return host, port, (u.path or "/") + (f"?{u.query}" if u.query else "")


class _Pinned(http.client.HTTPSConnection):
    def __init__(self, host, port, ip):
        super().__init__(host, port, timeout=TIMEOUT, context=ssl.create_default_context())
        self._ip = ip

    def connect(self):
        self.sock = self._context.wrap_socket(socket.create_connection((self._ip, self.port), TIMEOUT), server_hostname=self.host)


def post_json(url, body, headers=None, resolve=socket.getaddrinfo, connect=_Pinned):
    host, port, path = check_url(url)
    try:
        ips = [r[4][0] for r in resolve(host, port, type=socket.SOCK_STREAM)]
    except OSError as e:
        raise ConnectionError(f"{host} does not resolve") from e
    if not ips or not all(_public(ip) for ip in ips):
        raise Permanent(f"{host} resolves to a private address")
    conn = connect(host, port, ips[0])
    try:
        conn.request("POST", path, body=body, headers={"Content-Type": "application/json", "User-Agent": "clause", **(headers or {})})
        status = conn.getresponse().status
    except (OSError, http.client.HTTPException) as e:
        raise ConnectionError(f"{host}: {type(e).__name__}") from e
    finally:
        conn.close()
    if 200 <= status < 300:
        return {"status": status}
    if 400 <= status < 500 and status not in (408, 425, 429):
        raise Permanent(f"{host} answered {status}")
    raise ConnectionError(f"{host} answered {status}")


class LivePost(Adapter):
    """Outbound webhooks and Slack notices over the guarded client. Slack gets only the text."""

    def __init__(self, name, url=None, post=post_json):
        self.name, self.url, self.post, self.sent = name, url, post, 0

    def call(self, op, url=None, body=None, text=None, headers=None, **_):
        payload = body if body is not None else json.dumps({"text": text})
        out = self.post(self.url or url, payload.encode(), headers)
        self.sent += 1
        return out

    def status(self):
        return {"name": self.name, "mode": "live", "configured": True, "calls": self.sent}
