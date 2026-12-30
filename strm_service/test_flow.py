import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import httpx

from .pipeline import Config, Problem
from .web import create_app


class Flow(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.cfg = Config(base / "in", base / "out", base / "db", base / "src", "",
                          "/media/115", "https://emby.invalid/emby", "678",
                          frozenset({"protected"}), True)
        for folder in (self.cfg.mount, self.cfg.inbox, self.cfg.library):
            folder.mkdir()
        self.calls, self.emby_status = [], 204
        self.enterContext(patch.dict(os.environ, VENUS_ADMIN_KEY="A" * 20, VENUS_POLL_SECONDS="0",
                                     EMBY_API_KEY="localtest", VENUS_115_TOKEN="fake"))

    async def start(self):
        self.app = create_app(self.cfg, httpx.MockTransport(self.upstream))
        await self.enterAsyncContext(self.app.router.lifespan_context(self.app))
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url="http://test",
            headers={"Authorization": "Bearer " + "A" * 20}))

    def upstream(self, request):
        self.calls.append(request)
        if request.url.host == "emby.invalid":
            self.assertEqual(request.method, "POST")
            self.assertEqual(request.url.path, "/emby/Items/678/Refresh")
            self.assertEqual(request.headers["X-Emby-Token"], "localtest")
            self.assertEqual(request.url.params["Recursive"], "true")
            self.assertEqual(request.url.params["ReplaceAllMetadata"], "false")
            self.assertEqual(request.url.params["ReplaceAllImages"], "false")
            return httpx.Response(self.emby_status)
        self.assertEqual(request.method, "GET")
        self.assertEqual(request.url.host, "proapi.115.com")
        self.assertEqual(request.headers["Authorization"], "Bearer fake")
        if request.url.path == "/open/user/info":
            data = {"user_id": "1"}
        elif request.url.path == "/open/ufile/files":
            self.assertEqual(request.url.params["record_open_time"], "0")
            self.assertEqual(request.url.params["cid"], "88")
            if request.url.params["offset"] == "0":
                data = [dict(fn="Protected", fid="2", fc="0")]
            else:
                data = [dict(fn="sample.mp4", fid="9007199254740993", pc="demo", fc="1")]
        else:
            self.assertEqual(request.url.path, "/open/video/play")
            self.assertEqual(request.headers["User-Agent"], "Emby")
            self.assertEqual(request.url.params["pick_code"], "demo")
            self.assertEqual(request.url.params["local"], "1")
            data = {"file_id": "9007199254740993", "download_url": "https://cdn.invalid/current"}
        return httpx.Response(200, json={"state": True, "count": 2, "data": data})

    async def plan(self):
        result = await self.client.post("/api/preview")
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    async def publish(self, plan):
        result = await self.client.post("/api/publish", json={"id": plan["id"]})
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    async def sync(self, seconds):
        with patch("strm_service.pipeline.clock", return_value=seconds):
            return await self.client.post("/api/reconcile")

    async def test_batch_rename_nfo_emby_failure_and_restart(self):
        await self.start()
        for n in [1, 2]:
            (self.cfg.mount / f"星河-cd{n}.mkv").touch()
        plan = await self.plan()
        self.assertFalse(list(self.cfg.inbox.iterdir()))
        self.assertEqual((await self.publish(plan))["written"], 2)
        for n in [1, 2]:
            src = self.cfg.inbox / f"星河-cd{n}.strm"
            self.assertEqual(src.read_text(encoding="utf-8"), f"/media/115/星河-cd{n}.mkv\n")
            dst = self.cfg.library / f"星河 {n}"
            dst.mkdir()
            src.rename(dst / "new.strm")
            (dst / "movie.nfo").write_text("<movie>")
        await self.sync(1)
        self.assertFalse(self.calls)
        for nfo in self.cfg.library.rglob("*.nfo"):
            nfo.write_text("<movie><title>Test</title></movie>")
        await self.sync(2)
        await self.sync(3)
        self.assertFalse(self.calls)
        self.emby_status = 503
        self.assertEqual((await self.sync(6)).status_code, 502)
        self.emby_status = 204
        self.assertEqual((await self.sync(10)).json()["notified"], 2)
        self.assertEqual((await self.sync(15)).json()["notified"], 0)
        self.assertEqual(len(self.calls), 2)
        await self.start()
        self.assertEqual((await self.plan())["counts"], {"tracked": 2})
        self.assertEqual((await self.sync(20)).json()["notified"], 0)

    async def test_protected_and_conflicting_files(self):
        await self.start()
        (self.cfg.mount / "Protected").mkdir()
        (self.cfg.mount / "Protected/skip.mp4").touch()
        for name in ["a.mp4", "A.mkv", "old.mkv", "readme.txt", "a.strm"]:
            (self.cfg.mount / name).touch()
        (self.cfg.inbox / "old.strm").write_text("keep")
        plan = await self.plan()
        self.assertEqual(plan["counts"], {"conflict": 3})
        self.assertEqual((await self.publish(plan))["written"], 0)
        self.assertEqual((self.cfg.inbox / "old.strm").read_text(), "keep")

    async def test_late_conflict_and_retry(self):
        await self.start()
        (self.cfg.mount / "demo.mp4").touch()
        plan = await self.plan()
        target = self.cfg.inbox / "demo.strm"
        target.write_text("keep")
        self.assertEqual((await self.publish(plan))["failed"], 1)
        self.assertEqual(target.read_text(), "keep")
        self.assertEqual((await self.client.post("/api/retry/1")).status_code, 409)
        target.rename(self.cfg.inbox / "old.strm")
        self.assertEqual((await self.client.post("/api/retry/1")).status_code, 200)
        self.assertEqual(target.read_text().strip(), "/media/115/demo.mp4")

    async def test_open115_stable_link_and_private_api(self):
        self.cfg = replace(self.cfg, mount=None, cid="88", base="https://venus.invalid")
        await self.start()
        self.assertEqual((await self.client.get("/api/jobs", headers={"Authorization": ""})).status_code, 401)
        plan = await self.plan()
        await self.publish(plan)
        self.assertEqual(len(self.calls), 3)
        link = (self.cfg.inbox / "sample.strm").read_text().strip()
        self.assertTrue(link.startswith("https://venus.invalid/play/"))
        for hidden in ["fake", "cdn.invalid", "9007199254740993"]:
            self.assertNotIn(hidden, link)
        for method in ["GET", "HEAD"]:
            resp = await self.client.request(method, link, headers={"User-Agent": "Emby", "Authorization": ""})
            self.assertEqual(resp.status_code, 302)
            self.assertEqual(resp.headers["Location"], "https://cdn.invalid/current")
        self.assertEqual((await self.client.get("/play/nope/video.mp4")).status_code, 404)
        self.assertEqual((await self.plan())["counts"], {"tracked": 1})

    async def test_plan_replay_and_url_encoding(self):
        self.cfg = replace(self.cfg, base="https://mount.invalid/d")
        await self.start()
        (self.cfg.mount / "片 #1.mp4").touch()
        plan = await self.plan()
        await self.publish(plan)
        result = await self.client.post("/api/publish", json={"id": plan["id"]})
        self.assertEqual(result.status_code, 409)
        url = (self.cfg.inbox / "片 #1.strm").read_text().strip()
        self.assertEqual(url, "https://mount.invalid/d/%E7%89%87%20%231.mp4")

    async def test_overlap(self):
        with self.assertRaises(Problem):
            replace(self.cfg, inbox=self.cfg.mount / "incoming").validate()

    async def test_independent_previews_and_partial_publish(self):
        await self.start()
        for name in ["first", "second", "third"]:
            (self.cfg.mount / f"{name}.mkv").touch()
        mobile, desktop = await self.plan(), await self.plan()
        self.assertNotEqual(mobile["id"], desktop["id"])
        self.assertTrue(mobile["selection"])

        async def submit(plan, targets):
            return await self.client.post("/api/publish", json={"id": plan["id"], "targets": targets})

        for invalid in [[], ["../other.strm"], ["first.strm", "unknown.strm"]]:
            self.assertEqual((await submit(mobile, invalid)).status_code, 409)
        first = await submit(mobile, ["first.strm"])
        self.assertEqual(first.json()["written"], 1)
        second = await submit(desktop, ["first.strm", "second.strm"])
        self.assertEqual(second.json(), {"written": 1, "skipped": 1, "failed": 0})
        self.assertFalse((self.cfg.inbox / "third.strm").exists())
        self.assertEqual((await self.plan())["counts"], {"tracked": 2, "create": 1})

    async def test_expired_plan_cannot_write(self):
        await self.start()
        (self.cfg.mount / "film.mp4").touch()
        with patch("strm_service.pipeline.clock", return_value=1):
            plan = await self.plan()
        with patch("strm_service.pipeline.clock", return_value=1000):
            response = await self.client.post("/api/publish", json={"id": plan["id"]})
        self.assertEqual(response.status_code, 409)
        self.assertFalse(list(self.cfg.inbox.iterdir()))

    async def test_shared_nfo_only_for_same_title_parts(self):
        await self.start()
        for name in ["film-cd1", "film-cd2"]:
            (self.cfg.mount / f"{name}.mp4").touch()
        await self.publish(await self.plan())
        for part in self.cfg.inbox.glob("*.strm"):
            part.rename(self.cfg.library / part.name)
        (self.cfg.library / "movie.nfo").write_text("<movie/>")
        other = self.cfg.library / "another.strm"
        other.write_text("/other.mp4")
        await self.sync(10)
        await self.sync(20)
        self.assertFalse(self.calls)
        other.rename(self.cfg.inbox / other.name)
        await self.sync(30)
        self.assertEqual((await self.sync(40)).json()["notified"], 2)

    async def test_duplicate_results_do_not_notify(self):
        await self.start()
        (self.cfg.mount / "clip.mp4").touch()
        await self.publish(await self.plan())
        link = (self.cfg.inbox / "clip.strm").read_bytes()
        for tag in ["a", "b"]:
            (self.cfg.library / f"{tag}.strm").write_bytes(link)
            (self.cfg.library / f"{tag}.nfo").write_text("<movie/>")
        await self.sync(10)
        await self.sync(20)
        self.assertFalse(self.calls)
        self.assertEqual((await self.client.get("/api/jobs")).json()["jobs"][0]["status"], "duplicate")
