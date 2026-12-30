"""Synthetic 115 sessions, MDC-NG Web API, shared folders and Emby library."""
import json
from contextlib import closing
import sqlite3
import unittest
from urllib.parse import urlsplit
from unittest.mock import patch

import httpx

from . import test_cloud, test_flow


class Media(unittest.IsolatedAsyncioTestCase):
    start = test_cloud.CloudFlow.start
    plan = test_cloud.CloudFlow.plan
    publish = test_cloud.CloudFlow.publish
    login = test_cloud.CloudFlow.login
    qr = test_cloud.CloudFlow.qr
    save = test_cloud.CloudFlow.save
    settings = test_cloud.CloudFlow.settings
    sync = test_flow.Flow.sync

    async def asyncSetUp(self):
        self.submits = self.refreshes = 0
        self.fail = self.timeout = self.indexed = False
        self.origin = "https://mdc.invalid"
        self.opts = dict(cid="55", base="http://test", poll=60, mdc=self.origin,
                         mdc_user="operator", mdc_password="scraper-secret", mdc_inbox="/queue",
                         emby="http://emby.invalid/emby", emby_key="test-token",
                         library_id="678", emby_path="/movies")
        await test_cloud.CloudFlow.asyncSetUp(self)
        await self.login()
        self.video["s"] = str(12 * 1024**3 + 123)
        self.file = self.cfg.inbox / "movie.strm"

    def upstream(self, req):
        url = req.url
        if url.host == "proapi.115.com":
            self.assertEqual(url.path, "/app/chrome/downurl")
            self.assertEqual(req.method, "POST")
            self.assertIn("SEID=testSESSION", req.headers["cookie"])
            self.assertNotIn("authorization", req.headers)
            self.assertNotIn("range", req.headers)
            self.assertEqual(req.headers["user-agent"], "Player/1.0")
            self.assertTrue(req.content.startswith(b"data="))
            return httpx.Response(200, json=dict(state=True, data="test"))
        if url.host == "mdc.invalid":
            self.assertNotIn("testSESSION", req.headers.get("cookie", ""))
            logged = req.headers.get("cookie") == "sid=scraper"
            if url.path == "/api/auth/session":
                return httpx.Response(200, json=dict(authenticated=logged, csrfToken="new" if logged else "old"))
            if url.path == "/api/auth/login":
                self.assertEqual(req.headers["X-CSRF-Token"], "old")
                self.assertEqual(json.loads(req.content)["password"], "scraper-secret")
                return httpx.Response(200, headers={"Set-Cookie": "sid=scraper; Path=/"})
            self.assertTrue(logged)
            if url.path == "/api/config/common":
                return httpx.Response(200, json=dict(target_folder="/sorted"))
            path = "/queue/movie.strm"
            if url.path == "/api/tasks/scrape-file":
                self.assertEqual(req.headers["X-CSRF-Token"], "new")
                self.assertEqual(json.loads(req.content), {"path": path})
                self.assertTrue(self.file.is_file())
                self.submits += 1
                if self.timeout:
                    raise httpx.ReadTimeout("private details")
                return httpx.Response(200, json=dict(source_path=path, task_id=self.submits))
            self.assertEqual(url.path, "/api/tasks/" + str(self.submits))
            return httpx.Response(200, json=dict(id=self.submits, source_path=path, status=-1 if self.fail else 0))
        if url.host == "emby.invalid":
            self.assertNotIn("cookie", req.headers)
            self.assertEqual(req.headers["X-Emby-Token"], "test-token")
            if url.path == "/emby/Items/678/Refresh":
                self.refreshes += 1
                return httpx.Response(204)
            if url.path == "/emby/Library/VirtualFolders":
                return httpx.Response(200, json=[{"ItemId": "678"}])
            self.assertEqual(url.path, "/emby/Items")
            self.assertEqual(url.params["ParentId"], "678")
            root = "/movies" if self.indexed else "/different"
            return httpx.Response(200, json=dict(Items=[dict(Path=root + "/renamed.strm", Id="900")],
                                                 TotalRecordCount=1))
        return test_cloud.CloudFlow.upstream(self, req)

    async def job(self):
        response = await self.client.get("/api/jobs")
        self.assertNotIn("private", response.text)
        return response.json()["jobs"][0]

    async def test_large_file_head_range_account_binding_and_legacy(self):
        await self.save(cid="55", base="http://test")
        await self.publish(await self.plan())
        path = urlsplit(self.file.read_text().strip()).path
        with closing(sqlite3.connect(self.cfg.state / "venus.sqlite")) as db:
            self.assertEqual(db.execute("SELECT size FROM jobs").fetchone()[0], int(self.video["s"]))
        url = "https://cdn.invalid/large?f=1&v=1"
        def packet(fid, link):
            return json.dumps({fid: {"url": {"url": link}}}).encode()
        headers = {"User-Agent": "Player/1.0", "Range": "bytes=6442450944-"}
        with patch("strm_service.cloud.rsa_decrypt", side_effect=[
                packet(self.video["fid"], url), packet(self.video["fid"], url+"2"),
                packet("123", url), packet(self.video["fid"], url.replace("f=1", "f=3")), b"invalid"]):
            head = await self.client.head(path, headers=headers)
            self.assertEqual(head.status_code, 302)
            self.assertEqual(head.headers["location"], url)
            with closing(sqlite3.connect(self.cfg.state / "venus.sqlite")) as db:
                db.execute("ALTER TABLE jobs DROP COLUMN size")
            await self.start()
            res = await self.client.get(path, headers=headers)
            self.assertEqual(res.status_code, 302)
            self.assertEqual(res.headers["location"], url+"2")
            self.assertIn("no-store", res.headers["cache-control"])
            self.assertNotIn("set-cookie", res.headers)
            for _ in range(3):
                self.assertEqual((await self.client.get(path, headers=headers)).status_code, 409)
            self.app.state.cloud.account["id"] = "234"
            self.assertEqual((await self.client.get(path, headers=headers)).status_code, 409)

    async def test_player_follows_redirect_and_seeks_beyond_4gib(self):
        await self.save(cid="55", base="http://test")
        await self.publish(await self.plan())
        path = urlsplit(self.file.read_text().strip()).path
        size = int(self.video["s"])
        offset = 6 * 1024**3

        def cdn(request):
            self.assertNotIn("cookie", request.headers)
            self.assertNotIn("authorization", request.headers)
            self.assertEqual(request.headers["User-Agent"], "Player/1.0")
            self.assertEqual(request.headers["Range"], f"bytes={offset}-{offset + 7}")
            return httpx.Response(206, content=b"abcdefgh", headers={
                "Content-Range": f"bytes {offset}-{offset + 7}/{size}"})

        payload = {self.video["fid"]: {"url": {"url": "https://cdn.invalid/sample?f=1"}}}
        with patch("strm_service.cloud.rsa_decrypt", return_value=json.dumps(payload).encode()):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),
                                         mounts={"https://cdn.invalid": httpx.MockTransport(cdn)},
                                         follow_redirects=True, trust_env=False) as player:
                response = await player.get("http://test" + path, headers={
                    "Range": f"bytes={offset}-{offset + 7}", "User-Agent": "Player/1.0"})
        self.assertEqual([r.status_code for r in response.history], [302])
        self.assertEqual(response.status_code, 206)
        self.assertEqual(response.content, b"abcdefgh")

    async def test_increment_restart_reconcile_and_confirm(self):
        await self.save(**self.opts)
        self.assertTrue(all((await self.client.post("/api/check")).json().values()))
        self.assertEqual((await self.client.post("/api/increment")).json()["written"], 1)
        self.assertEqual((await self.job())["status"], "scraping")
        await self.start()
        self.assertTrue((await self.settings())["has_mdc_password"])
        await self.sync(1)
        self.assertEqual(self.submits, 1)
        self.file.rename(self.cfg.library / "renamed.strm")
        await self.sync(2)
        self.assertEqual((await self.job())["status"], "nfo")
        (self.cfg.library / "renamed.nfo").write_text("<movie/>")
        await self.sync(3)
        self.assertFalse(self.refreshes)
        await self.sync(7)
        self.assertEqual((await self.job())["status"], "sent")
        await self.sync(9)
        self.assertEqual((await self.job())["status"], "sent")
        self.indexed = True
        await self.sync(12)
        self.assertEqual((await self.job())["emby_item"], "900")
        self.assertEqual((await self.job())["status"], "indexed")
        self.assertEqual(self.refreshes, 1)

    async def test_failed_task_and_uncertain_post_require_confirmation(self):
        await self.save(**self.opts)
        self.timeout = True
        await self.publish(await self.plan())
        original = self.file.read_bytes()
        await self.sync(1)
        self.assertEqual(self.submits, 1)
        self.assertEqual((await self.job())["status"], "uncertain")
        self.timeout, self.fail = False, True
        await self.client.post("/api/scrape/1")
        self.assertEqual(self.submits, 2)
        self.assertEqual((await self.client.post("/api/scrape/1")).status_code, 409)
        await self.sync(3)
        self.assertEqual((await self.job())["status"], "scrape_failed")
        self.assertEqual(self.file.read_bytes(), original)
        self.file.write_text("replacement")
        await self.client.post("/api/scrape/1")
        self.assertEqual((await self.job())["status"], "missing")
        self.assertEqual(self.submits, 2)
        self.assertFalse(self.refreshes)

    async def test_discover_libraries_without_saving_or_forwarding_secret(self):
        address = self.opts["emby"]
        endpoint = "/api/emby/libraries"
        result = await self.client.post(endpoint, json=dict(address=address, key="test-token"))
        self.assertEqual(result.json()[0]["id"], "678")
        self.assertFalse((await self.settings())["has_key"])
        await self.save(**self.opts)
        self.assertEqual((await self.client.post(endpoint, json=dict(address=address))).status_code, 200)
        other = await self.client.post(endpoint, json=dict(address="http://other.invalid/emby"))
        self.assertEqual(other.status_code, 409)

    async def test_secret_scope_and_mapping_validation(self):
        opts = await self.save(**self.opts)
        self.assertNotIn("scraper-secret", str(opts))
        for changes in [dict(mdc="https://other.invalid"), dict(mdc_user="other"), dict(mdc_inbox="/a/../b"),
                        dict(emby_path="relative"), dict(poll=0), dict(mdc="http://user:pass@host")]:
            result = await self.client.put("/api/settings", json=dict(opts, **changes))
            self.assertEqual(result.status_code, 409)
        self.assertFalse((await self.save(mdc=""))["has_mdc_password"])
