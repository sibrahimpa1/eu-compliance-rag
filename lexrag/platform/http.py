"""Request guards for the API, as plain ASGI: a body limit that also counts chunked uploads, and
response headers that stop sniffing, framing and caching."""

HEADERS = [(b"x-content-type-options", b"nosniff"), (b"x-frame-options", b"DENY"), (b"referrer-policy", b"no-referrer"),
           (b"cache-control", b"no-store")]
CSP = (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'")


class _TooLarge(Exception):
    pass


class Guards:
    def __init__(self, app, max_body=1_000_000):
        self.app, self.max_body = app, max_body

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        docs = scope["path"] in ("/docs", "/redoc", "/docs/oauth2-redirect")   # these pages load scripts
        size, started = 0, False

        async def counted():
            nonlocal size
            msg = await receive()
            size += len(msg.get("body", b""))
            if size > self.max_body:
                raise _TooLarge
            return msg

        async def guarded(msg):
            nonlocal started
            if msg["type"] == "http.response.start":
                started = True
                msg = dict(msg, headers=list(msg.get("headers", [])) + HEADERS + ([] if docs else [CSP]))
            await send(msg)

        length = dict(scope["headers"]).get(b"content-length", b"0")
        try:
            if length.isdigit() and int(length) > self.max_body:
                raise _TooLarge
            await self.app(scope, counted, guarded)
        except _TooLarge:
            if started:
                raise
            body = b'{"detail":"The request is larger than 1 MB."}'
            await guarded({"type": "http.response.start", "status": 413,
                           "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
            await send({"type": "http.response.body", "body": body})
