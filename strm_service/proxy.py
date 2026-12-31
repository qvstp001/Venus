"""Emby-only ASGI listener. Never elevate a player's requests to a server API key."""
import asyncio
import re
import sqlite3
from collections import OrderedDict
from contextlib import closing, suppress
from pathlib import Path
from time import monotonic, time
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi import HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.requests import Request, ClientDisconnect
from starlette.responses import Response, RedirectResponse, StreamingResponse
from starlette.websockets import WebSocket, WebSocketDisconnect
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from .pipeline import Problem, http_url

HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
       "te", "trailer", "transfer-encoding", "upgrade", "proxy-connection"}
VIDEO = re.compile(r"/(?:emby/)?videos/([a-z0-9_-]{1,100})/(stream|original)(?:\.[a-z0-9]+)?", re.I)
ERRORS = (httpx.HTTPError, httpx.InvalidURL, ValueError, TypeError, KeyError,
          AttributeError, OSError, sqlite3.Error, Problem)


class Mapping(BaseModel):
    prefix: str = Field(min_length=1, max_length=512)
    cid: str = Field(pattern=r"^(0|[1-9][0-9]{0,19})$")


class Settings(BaseModel):
    enabled: bool = False
    origin: str = Field(default="", max_length=512)
    direct: bool = True
    ttl: int = Field(default=60, ge=0, le=600)
    mappings: list[Mapping] = Field(default_factory=list, max_length=32)
    account: str = ""


def normalize(opts):
    origin = opts.origin.strip().rstrip("/")
    opts.origin = origin
    if origin or opts.enabled:
        try:
            u = urlsplit(origin)
            if (not http_url(origin) or u.path.lower() not in ("", "/emby")
                    or u.query or u.fragment or "@" in u.netloc or "\\" in origin
                    or u.port == 0):
                raise ValueError
            opts.origin = str(httpx.URL(f"{u.scheme}://{u.netloc}")).rstrip("/")
        except (ValueError, httpx.InvalidURL):
            raise Problem("请填写 Emby 服务器根地址，例如 http://emby:8096。") from None
    seen = set()
    for rule in opts.mappings:
        prefix = rule.prefix.strip().replace("\\", "/").rstrip("/")
        if (not re.match(r"^(?:/|[A-Za-z]:/)", prefix)
                or any(p in ("", ".", "..") for p in prefix.split("/")[1:])
                or prefix in seen):
            raise Problem("映射需使用唯一的绝对目录路径，不能包含相对路径或根目录。")
        rule.prefix = prefix
        seen.add(prefix)
    opts.mappings.sort(key=lambda r: -len(r.prefix))
    return opts


def filtered(headers, inbound=False):
    skip = HOP | {s.strip().lower() for s in headers.get("connection", "").split(",")}
    if inbound:
        skip |= {"host", "forwarded", "x-real-ip", "expect"}
    return [(k, v) for k, v in headers.raw if k.decode("latin1").lower() not in skip
            and not (inbound and k.lower().startswith((b"x-forwarded-", b"sec-websocket-")))]


def upstream_headers(request):
    headers = filtered(request.headers, True)
    if request.client:
        headers.append((b"x-forwarded-for", request.client.host.encode()))
    headers.append((b"x-forwarded-proto", b"https" if request.scope["scheme"] in ("https", "wss") else b"http"))
    headers.append((b"x-venus-proxy", b"1"))
    return headers


def target(request, origin):
    # Build only the path from the client. Never resolve a client URL against the origin.
    raw = request.scope["raw_path"]
    if not raw.startswith(b"/") or raw.startswith(b"//") or b"\\" in raw or b"#" in raw:
        raise ValueError
    query = request.scope["query_string"]
    return httpx.URL(origin).copy_with(raw_path=raw + (b"?" + query if query else b""))


def candidate(request):
    if request.method not in ("GET", "HEAD"):
        return
    match = VIDEO.fullmatch(request.scope["path"])
    if not match:
        return
    query = {}
    for k, v in request.query_params.multi_items():
        if k.lower() in query:
            return
        query[k.lower()] = v
    if query.get("static", "true" if match[2].lower() == "original" else "").lower() not in ("true", "1"):
        return
    if query.get("starttimeticks", "0") != "0" or any(k in query for k in (
                                "videocodec", "audiocodec", "subtitlemethod",
                                "livestreamid", "transcodingprotocol", "segmentcontainer")):
        return
    if not (query.get("api_key") or query.get("x-emby-token") or
            any(request.headers.get(h) for h in ("x-emby-token", "x-mediabrowser-token",
                                                  "x-emby-authorization", "authorization"))):
        return
    return match[1], query


def by_path(cloud, rule, path, size):
    session = cloud.account
    deadline = monotonic() + 10
    parts = path[len(rule.prefix)+1:].split("/")
    if len(parts) > 32 or any(x in ("", ".", "..") for x in parts):
        return
    cid = rule.cid
    pages = 0
    for depth, name in enumerate(parts):
        offset = 0
        found = None
        while True:
            pages += 1
            if pages > 64 or monotonic() > deadline or cloud.account is not session:
                return
            page = cloud.listing(cid, offset=offset, limit=500)
            for row in page["rows"]:
                if row["name"] == name and row["parent"] == cid:
                    if found:
                        return
                    found = row
            offset += len(page["rows"])
            if offset >= page["total"]:
                break
            if not page["rows"]:
                return
        if not found or found["folder"] != (depth < len(parts)-1):
            return
        cid = found["id"]
    if found["video"] and found["pc"] and (not size or found["size"] == size):
        return (f"115:{session['id']}:{cid}", found["pc"], found["size"])


def lookup(cloud, opts, item, path, size):
    service = cloud.service
    if path.startswith(("http://", "https://")):
        with closing(service.db()) as db:
            row = db.execute("SELECT source,pc,size FROM jobs WHERE link=? AND pc!=''", (path,)).fetchone()
            return tuple(row) if row else None
    path = path.replace("\\", "/")
    if path.lower().endswith(".strm"):
        if (not service.emby_path or service.cfg.emby.rstrip("/") not in
                (opts.origin, opts.origin + "/emby") or not path.startswith(service.emby_path + "/")):
            return
        with closing(service.db()) as db:
            row = db.execute("""SELECT source,pc,size FROM jobs WHERE emby_item=? AND emby_target=?
                                AND result=? AND status='indexed' AND pc!=''""",
                             (item, service.emby_target(), path[len(service.emby_path)+1:])).fetchone()
            return tuple(row) if row else None
    for rule in opts.mappings:
        if path.startswith(rule.prefix + "/"):
            return by_path(cloud, rule, path, size)


def cache_lifetime(url, ttl):
    params = parse_qs(urlsplit(url).query)
    for key in ("t", "exp", "expires"):
        value = params.get(key, [""])[0]
        if value.isdecimal() and len(value) == 10:
            ttl = min(ttl, int(value) - time() - 15)
    return ttl


class EmbyProxy:
    def __init__(self, cloud, transport=None):
        self.cloud = cloud
        self.transport = transport
        self.options = Settings(**cloud.vault.read("emby_proxy"))
        self.cache = OrderedDict()
        self.stats = dict(redirects=0, hits=0, fallbacks=0)
        self.slots = asyncio.Semaphore(8)

    def status(self):
        opts = self.options
        return dict(opts.model_dump(exclude={"account"}), bound=bool(
            opts.account and opts.account == self.cloud.account.get("id")), **self.stats)

    async def check(self, opts):
        if not opts.origin:
            raise Problem("请先填写 Emby 地址。")
        try:
            async with httpx.AsyncClient(transport=self.transport, trust_env=False, timeout=5) as client:
                res = await client.get(opts.origin + "/emby/System/Info/Public", headers={"X-Venus-Proxy": "1"})
                data = res.raise_for_status().json()
                if data.get("Id") and data.get("Version"):
                    return {"version": str(data["Version"])[:40]}
        except ERRORS:
            pass
        raise Problem("无法读取 Emby 服务器信息，请确认容器可访问该地址、端口及证书。")

    async def media(self, client, request, url, opts, item, query):
        # Check the exact route with the player's own credentials, even on cache hits.
        headers = httpx.Headers(upstream_headers(request))
        for key in ("range", "if-range", "if-none-match", "if-modified-since", "content-length",
                    "accept-encoding"):
            headers.pop(key, None)
        headers["connection"] = "close"
        head = await client.send(httpx.Request("HEAD", url, headers=headers))
        if head.status_code not in (200, 206, 302, 307):
            return
        params = {k: query[k] for k in ("api_key", "x-emby-token") if k in query}
        info = await client.send(httpx.Request("GET", f"{opts.origin}/emby/Items/{item}/PlaybackInfo",
                                               headers=headers, params=params))
        data = info.raise_for_status().json()
        if data.get("ErrorCode"):
            return
        sources = data["MediaSources"]
        if query.get("mediasourceid"):
            sources = [s for s in sources if s.get("Id") == query["mediasourceid"]]
        if len(sources) == 1 and sources[0].get("SupportsDirectPlay") is not False:
            return sources[0]

    async def direct(self, client, request, url, opts, item, query):
        session = self.cloud.account
        generation = self.cloud.session_generation
        if not session or session["id"] != opts.account:
            return
        src = await self.media(client, request, url, opts, item, query)
        if not src or not src.get("Path"):
            return
        agent = request.headers.get("user-agent", "Venus")
        if len(agent) > 1024 or not agent.isascii():
            return
        if self.cloud.account is not session or self.options is not opts:
            return
        key = (generation, item, src.get("Id"), src["Path"], src.get("Size"), agent)
        now = monotonic()
        for old_key, entry in list(self.cache.items()):
            if old_key[0] != generation or entry[0] <= now:
                del self.cache[old_key]
        cached = self.cache.get(key)
        if (cached and
                "no-cache" not in request.headers.get("cache-control", "").lower()):
            self.stats["hits"] += 1
            return cached[1]
        self.cache.pop(key, None)
        def resolve():
            row = lookup(self.cloud, opts, item, src["Path"], src.get("Size"))
            if row and self.cloud.account is session:
                return self.cloud.resolve(row[0], row[1], agent, row[2])
        async with self.slots:
            link = await asyncio.to_thread(resolve)
        if not link or self.cloud.account is not session or opts is not self.options:
            return
        ttl = cache_lifetime(link, opts.ttl)
        if ttl > 0:
            self.cache[key] = (monotonic()+ttl, link)
            if len(self.cache) > 256:
                self.cache.popitem(last=False)
        return link

    async def relay(self, client, request, url, opts, send):
        headers = upstream_headers(request)
        has_body = "content-length" in request.headers or "transfer-encoding" in request.headers
        content = request.stream() if has_body else None
        upstream = await client.send(httpx.Request(request.method, url, headers=headers,
                                                   content=content), stream=True)
        try:
            async def chunks():
                if upstream.is_stream_consumed:
                    yield upstream.content
                else:
                    async for chunk in upstream.aiter_raw():
                        yield chunk
            response = StreamingResponse(chunks(), status_code=upstream.status_code)
            response.raw_headers = filtered(upstream.headers)
            location = response.headers.get("location", "")
            if location.startswith(opts.origin + "/"):
                # Do not turn a double slash into a protocol-relative redirect.
                response.headers["location"] = "/" + location[len(opts.origin):].lstrip("/")
            await response(request.scope, request.receive, send)
        finally:
            await upstream.aclose()

    async def http(self, scope, receive, send, opts):
        req = Request(scope, receive)
        if not opts.enabled or "x-venus-proxy" in req.headers:
            return await Response("Emby proxy disabled or loop detected", 503)(scope, receive, send)
        started = False
        async def forward(message):
            nonlocal started
            started = True
            await send(message)
        try:
            url = target(req, opts.origin)
            # One cookie jar per incoming request. Do not share Emby sessions with other clients.
            async with httpx.AsyncClient(transport=self.transport, trust_env=False,
                                         timeout=httpx.Timeout(120, connect=6)) as client:
                video = candidate(req) if opts.direct else None
                if video:
                    link = None
                    try:
                        async with asyncio.timeout(12):
                            link = await self.direct(client, req, url, opts, *video)
                    except ERRORS:
                        pass  # Mapping, auth or provider unavailable. Preserve the original request.
                    if link and self.options is opts:
                        self.stats["redirects"] += 1
                        response = RedirectResponse(link, 302, headers={
                            "Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer"})
                        return await response(scope, receive, forward)
                    self.stats["fallbacks"] += 1
                await self.relay(client, req, url, opts, forward)
        except ClientDisconnect:
            return
        except ERRORS:
            if started:
                raise RuntimeError("Emby stream interrupted") from None
            await Response("Emby upstream unavailable", 502)(scope, receive, send)

    async def websocket(self, scope, receive, send, opts):
        ws = WebSocket(scope, receive, send)
        if not opts.enabled or "x-venus-proxy" in ws.headers:
            return await ws.close(code=1008)
        try:
            uri = str(target(ws, opts.origin)).replace("http", "ws", 1)
            headers = [(k.decode(), v.decode("latin1")) for k, v in upstream_headers(ws)
                       if k.lower() != b"origin"]
            async with connect(uri, additional_headers=headers, origin=ws.headers.get("origin"),
                               subprotocols=scope.get("subprotocols") or None, proxy=None,
                               open_timeout=6, close_timeout=3) as remote:
                await ws.accept(subprotocol=remote.subprotocol)
                async def upload():
                    while True:
                        message = await ws.receive()
                        if message["type"] == "websocket.disconnect":
                            return
                        await remote.send(message.get("text", message.get("bytes")))

                async def download():
                    async for value in remote:
                        if isinstance(value, str):
                            await ws.send_text(value)
                        else:
                            await ws.send_bytes(value)

                tasks = [asyncio.create_task(fn()) for fn in (upload, download)]
                try:
                    await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                finally:
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)
        except (WebSocketException, WebSocketDisconnect, ValueError, OSError):
            with suppress(RuntimeError, OSError):
                await ws.close(code=1011)
            return
        with suppress(RuntimeError, OSError):
            await ws.close()

    async def __call__(self, scope, receive, send):
        handler = self.websocket if scope["type"] == "websocket" else self.http
        await handler(scope, receive, send, self.options)


def install_proxy(app, auth):
    @app.get("/proxy.js")
    def script():
        return FileResponse(Path(__file__).with_name("proxy.js"), media_type="text/javascript")

    @app.get("/api/emby-proxy", dependencies=auth)
    async def status():
        return app.state.proxy.status()

    @app.post("/api/emby-proxy/test", dependencies=auth)
    async def probe(opts: Settings):
        try:
            return await app.state.proxy.check(normalize(opts))
        except Problem as exc:
            raise HTTPException(409, str(exc)) from None

    @app.put("/api/emby-proxy", dependencies=auth)
    async def save(opts: Settings):
        proxy = app.state.proxy
        try:
            normalize(opts)
            if opts.enabled:
                await proxy.check(opts)
            account = proxy.cloud.account.get("id", "")
            if opts.enabled and opts.direct and opts.account != account:
                raise Problem("115 账号已变更，请重新打开设置。")
            opts.account = account if opts.enabled and opts.direct else ""
            proxy.cloud.vault.save("emby_proxy", opts.model_dump())
            proxy.options = opts
            proxy.cache.clear()
            return proxy.status()
        except Problem as exc:
            raise HTTPException(409, str(exc)) from None
        except sqlite3.Error:
            raise HTTPException(409, "反代设置未写入，请检查状态卷。") from None
