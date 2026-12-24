"""Integration adapters. Each integration has a mock that records calls and can be told to fail (for
the demo, tests and failure drills). EUR-Lex, Slack and the outbound webhooks also have live clients
(see api.live_adapters); the product logic never knows which one it has."""
import collections


class Adapter:
    name = "adapter"
    env = ()  # environment variables the live client needs

    def status(self):
        return {"name": self.name, "mode": "mock", "configured": True, "calls": 0}


class Mock(Adapter):
    """Records every call. fail_next(n, error) makes the next n calls raise, for retry drills."""

    def __init__(self, name, responses=None, mode="mock"):
        self.name, self.calls, self.responses, self._fail, self.mode = name, collections.deque(maxlen=500), responses or {}, [], mode

    def fail_next(self, n=1, error=ConnectionError("upstream timeout")):
        self._fail += [error] * n

    def call(self, op, **kw):
        self.calls.append({"op": op, **kw})
        if self._fail:
            raise self._fail.pop(0)
        r = self.responses.get(op)
        return r(**kw) if callable(r) else (r if r is not None else {"ok": True, "op": op})

    def status(self):
        return {"name": self.name, "mode": self.mode, "configured": True, "calls": len(self.calls)}
