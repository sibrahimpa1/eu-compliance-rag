"""Append-only audit log. Each entry carries the hash of the one before it, so editing or deleting
a past entry breaks every hash after it and verify() names the first broken entry. The hash of the
newest entry is kept apart, so cutting entries off the end shows too. The hashes are not keyed: a
person who can write to the database can also rebuild the chain, so copy the head hash elsewhere
if you need proof against that."""
import hashlib
import json

GENESIS = "0" * 64
HEAD = "audit_head"   # hash of the newest entry


def _hash(prev, at, actor, role, action, target, detail):
    raw = json.dumps([prev, round(at, 6), actor, role, action, target, detail], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


class Audit:
    def __init__(self, store):
        self.s = store

    def record(self, actor, action, target=None, detail=None, role=None):
        with self.s.tx():
            last = self.s.x("SELECT hash FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
            prev = last[0] if last else GENESIS
            at = self.s.clock()
            d = json.dumps(detail or {}, sort_keys=True, ensure_ascii=False)
            h = _hash(prev, at, actor, role, action, target, d)
            self.s.x("INSERT INTO audit (at, actor, role, action, target, detail, prev_hash, hash) VALUES (?,?,?,?,?,?,?,?)",
                     (at, actor, role, action, target, d, prev, h))
            self.s.set_setting(HEAD, h)
            return h

    def entries(self, target=None, limit=200):
        q, a = "SELECT * FROM audit", []
        if target:
            q, a = q + " WHERE target=?", [target]
        rows = self.s.x(q + " ORDER BY seq DESC LIMIT ?", a + [limit]).fetchall()
        return [dict(r, detail=json.loads(r["detail"])) for r in rows]

    def verify(self):
        prev = GENESIS
        with self.s.lock:
            rows, head = self.s.x("SELECT * FROM audit ORDER BY seq").fetchall(), self.s.setting(HEAD)
        for r in rows:
            if r["prev_hash"] != prev or _hash(prev, r["at"], r["actor"], r["role"], r["action"], r["target"], r["detail"]) != r["hash"]:
                return {"ok": False, "broken_at": r["seq"]}
            prev = r["hash"]
        if head is not None and head != prev:
            return {"ok": False, "broken_at": (rows[-1]["seq"] if rows else 0) + 1}
        return {"ok": True, "broken_at": None}
