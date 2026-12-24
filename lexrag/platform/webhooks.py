"""Signed webhooks, both ways.

Inbound: a document source (Google Drive, SharePoint, Confluence) posts a change. The request
carries `X-Clause-Signature: t=<unix time>,v1=<hex HMAC-SHA256 of "t.body">`. It is accepted only
with a valid signature, inside a five-minute window, and once per event id.

Outbound: approvals, stale answers and flagged policy clauses are posted to the client's endpoint
with the same signature scheme, so the receiver can check them the same way."""
import hashlib
import hmac
import json


class BadSignature(ValueError):
    pass


def sign(secret, ts, body):
    mac = hmac.new(secret.encode(), f"{int(ts)}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={int(ts)},v1={mac}"


def verify(header, body, secret, now, tolerance=300):
    try:
        parts = dict(p.split("=", 1) for p in (header or "").split(","))
        ts = int(parts["t"])
    except (ValueError, KeyError):
        raise BadSignature("missing or malformed signature header")
    if abs(now - ts) > tolerance:
        raise BadSignature("timestamp outside the five-minute window")
    if not hmac.compare_digest(sign(secret, ts, body).encode(), f"t={ts},v1={parts.get('v1', '')}".encode("utf-8", "replace")):
        raise BadSignature("signature does not match")
    return ts


def envelope(event, data, at):
    """The body of one event. Its id is the same on every retry, so a receiver can drop repeats."""
    raw = {"event": event, "at": int(at), "data": data}
    eid = hashlib.sha256(json.dumps(raw, sort_keys=True).encode()).hexdigest()[:20]
    return json.dumps(dict(raw, id=eid), sort_keys=True, ensure_ascii=False).encode()
