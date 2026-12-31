"""Offline proxy regression tests. The Emby client has no administrator credentials."""
import unittest
from contextlib import closing
from unittest.mock import patch

import httpx

from . import test_cloud
from .proxy import cache_lifetime


class Proxy(unittest.IsolatedAsyncioTestCase):
    start = test_cloud.CloudFlow.start
    qr = test_cloud.CloudFlow.qr
    login = test_cloud.CloudFlow.login
    path = "/emby/Videos/7/stream.mp4?Static=true&MediaSourceId=v7&api_key=user"
    settings = "/api/emby-proxy"

    async def asyncSetUp(self):
        await test_cloud.CloudFlow.asyncSetUp(self)
        await self.login()
        self.requests = []
        self.source = dict(Path="/library/电影/movie.mp4", Id="v7", Size=123)
        self.options = dict(origin="http://emby.test:8096/emby", enabled=True, account=self.uid,
                            mappings=[dict(prefix="/library", cid="0")])
        self.player = await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app.state.proxy), base_url="http://proxy",
            headers={"user-agent": "TV"}))

    def upstream(self, request):
        if request.url.host != "emby.test":
            return test_cloud.CloudFlow.upstream(self, request)
        self.requests.append(request)
        url = request.url
        if url.path == "/emby/System/Info/Public":
            return httpx.Response(200, json={"Id": "abc", "Version": "4.10"})
        if url.path == "/emby/Items/7/PlaybackInfo":
            self.assertEqual(url.params["api_key"], "user")
            return httpx.Response(200, json={"MediaSources": [self.source]})
        if url.path.startswith("/emby/Videos/7/"):
            if url.params.get("api_key") != "user":
                return httpx.Response(401)
            return httpx.Response(206, content=b"xyz", headers={"Content-Range": "bytes 0-2/123"})
        return httpx.Response(200, content=request.content, headers=[
            ("set-cookie", "a=1"), ("set-cookie", "b=2"), ("connection", "close"),
            ("location", "http://emby.test:8096/web/index.html")])

    async def enable(self, **kw):
        res = await self.client.put(self.settings, json=self.options | kw)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    async def test_independent_settings_and_disabled_listener(self):
        self.assertEqual((await self.player.get("/")).status_code, 503)
        r = await self.client.get(self.settings, headers={"authorization": ""})
        self.assertEqual(r.status_code, 401)
        for origin in ["http://foo:pass@emby.test", "ftp://foo", "http://foo/path", "http://foo?token=x"]:
            r = await self.client.put(self.settings, json=self.options | dict(origin=origin))
            self.assertEqual(r.status_code, 409)
        r = await self.client.put(self.settings, json=self.options | dict(account="other"))
        self.assertEqual(r.status_code, 409)
        self.assertTrue((await self.enable())["bound"])
        self.assertEqual((await self.player.get("/api/settings")).content, b"")
        await self.start()
        self.assertTrue((await self.client.get(self.settings)).json()["enabled"])

    async def test_pass_through_body_query_cookies_and_location(self):
        await self.enable()
        r = await self.player.post("/Users/AuthenticateByName?x=1&x=a%2Fb", content=b"login",
                                   headers={"X-Forwarded-For":"spoof", "X-Emby-Token":"token"})
        req = self.requests[-1]
        self.assertEqual(req.url.query, b"x=1&x=a%2Fb")
        self.assertEqual(req.headers["x-emby-token"], "token")
        self.assertNotEqual(req.headers.get("x-forwarded-for"), "spoof")
        self.assertEqual(r.content, b"login")
        self.assertEqual(r.headers["location"], "/web/index.html")
        self.assertNotIn("connection", r.headers)
        self.assertEqual(len(r.headers.get_list("set-cookie")), 2)
        self.assertEqual((await self.player.get("/", headers={"x-venus-proxy":"1"})).status_code, 503)

    async def test_head_range_cache_agent_and_reauthorization(self):
        await self.enable()
        r = await self.player.head(self.path)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r.headers["location"], "https://cdn.invalid/test.mp4")
        self.assertIn("no-store", r.headers["cache-control"])
        def downloads():
            return [r for r in self.calls if r.url.path == "/files/download"]
        self.assertEqual((await self.player.get(self.path, headers={"Range":"bytes=1-"})).status_code, 302)
        self.assertEqual(len(downloads()), 1)
        self.assertEqual(len([r for r in self.requests if r.method == "HEAD"]), 2)
        self.assertEqual((await self.player.get(self.path.replace("user", "bad"))).status_code, 401)
        await self.player.get(self.path, headers={"User-Agent":"Other"})
        await self.player.get(self.path, headers={"Cache-Control":"no-cache"})
        self.assertEqual(len(downloads()), 3)
        self.assertEqual(downloads()[1].headers["user-agent"], "Other")
        self.assertNotIn("api_key", downloads()[1].url.params)
        self.assertLess(cache_lifetime("https://cdn.invalid/v?t=1000000000", 60), 0)
        await self.client.post("/api/disconnect")
        self.assertEqual((await self.player.get(self.path)).status_code, 206)
        await self.login()
        self.assertEqual((await self.player.get(self.path)).status_code, 302)
        self.assertEqual(len(downloads()), 4)

    async def test_safe_fallback(self):
        await self.enable()
        for path in ("/library/../movie.mp4", "/library2/电影/movie.mp4", "/library/电影/missing.mp4"):
            self.source["Path"] = path
            r = await self.player.get(self.path, headers={"Range":"bytes=0-2"})
            self.assertEqual(r.status_code, 206)
            self.assertEqual(r.content, b"xyz")
            self.assertEqual(r.headers["content-range"], "bytes 0-2/123")
            self.assertEqual(self.requests[-1].headers["range"], "bytes=0-2")
        self.source["Path"] = "/library/电影/movie.mp4"
        self.source["Size"] = 999
        self.assertEqual((await self.player.get(self.path)).status_code, 206)
        self.source["Size"] = 123
        with patch.object(self.app.state.cloud, "resolve", side_effect=httpx.ReadTimeout("private")):
            self.assertEqual((await self.player.get(self.path)).status_code, 206)
        self.assertEqual((await self.player.get(self.path.replace("v7", "v8"))).status_code, 206)

    async def test_transcode_subtitles_and_proxy_only(self):
        await self.enable()
        for part in ("master.m3u8", "Subtitles/1/Stream.srt", "stream.mp4?Static=false&x=1"):
            await self.player.get("/emby/Videos/7/"+part+"?api_key=user")
        self.assertFalse(any(r.method == "HEAD" for r in self.requests))
        await self.enable(direct=False)
        self.assertEqual((await self.player.get(self.path)).status_code, 206)
        await self.enable(enabled=False)
        self.assertEqual((await self.player.get(self.path)).status_code, 503)

    async def test_longest_mapping_and_venus_link(self):
        await self.enable(mappings=[dict(prefix="/library", cid="66"),dict(prefix="/library/电影",cid="55")])
        self.assertEqual((await self.player.get(self.path)).status_code, 302)
        self.source["Path"] = "http://venus/play/test/video.mp4"
        with closing(self.app.state.jobs.db()) as db:
            db.execute("INSERT INTO jobs(source,link,pc,size) VALUES(?,?,?,?)",
                       ("115:12345:9007199254740993", self.source["Path"], "privatecode", 123))
        self.assertEqual((await self.player.get(self.path)).status_code, 302)
