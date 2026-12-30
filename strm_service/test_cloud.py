"""Offline integration tests for the Docker console, using synthetic 115 accounts."""
import os
from dataclasses import replace
from urllib.parse import parse_qs, urlsplit
import unittest
import httpx

from . import test_flow


class CloudFlow(unittest.IsolatedAsyncioTestCase):
    start = test_flow.Flow.start
    plan = test_flow.Flow.plan
    publish = test_flow.Flow.publish

    async def asyncSetUp(self):
        await test_flow.Flow.asyncSetUp(self)
        os.environ.update(VENUS_115_TOKEN="", EMBY_API_KEY="")
        self.cfg = replace(self.cfg, mount=None, base="", emby="", library_id="")
        self.status, self.uid = 2, "12345"
        self.device = "os_linux"
        self.writes = []
        self.video = dict(fid="9007199254740993", cid="55", n="movie.mp4", s="123", pc="privatecode")
        self.folders = {"0": [dict(cid="55", pid=0, n="电影"), dict(cid="66", pid=0, n="备份")],
                        "55": [self.video, dict(cid="77", pid=55, n="素材")], "66": [], "77": [], "88": []}
        await self.start()

    def upstream(self, request):
        url = request.url
        self.calls.append(request)
        if url.host == "qrcodeapi.115.com":
            if url.path == "/api/1.0/web/1.0/token/":
                data = dict(qrcode="test-example", uid="test-ticket", time=123, sign="testsign")
            elif url.path == "/get/status/":
                self.assertEqual(url.params["uid"], "test-ticket")
                data = dict(status=self.status)
            else:
                self.assertEqual(request.method, "POST")
                self.assertEqual(url.path, f"/app/1.0/{self.device}/1.0/login/qrcode/")
                self.assertEqual(parse_qs(request.content.decode())["account"], ["test-ticket"])
                data = {"cookie": dict(UID=self.uid+"_P3_1", CID="testCID", SEID="testSESSION")}
            return httpx.Response(200, json={"data": data})
        if url.host == "emby.invalid":
            self.assertEqual(url.path, "/emby/Library/VirtualFolders")
            self.assertNotIn("cookie", request.headers)
            self.assertEqual(request.headers["X-Emby-Token"], "emby-secret")
            return httpx.Response(200, json=[{"ItemId": "678"}])
        self.assertEqual(url.host, "webapi.115.com")
        self.assertIn("SEID=testSESSION", request.headers["Cookie"])
        if request.method == "POST":
            self.writes.append((url.path, parse_qs(request.content.decode())))
        elif url.path in ("/files", "/files/search"):
            cid = url.params["cid"]
            path = ["0"] + (["55"] if cid == "77" else [])
            if cid not in ("0", "88"):
                path.append(cid)
            rows = self.folders[cid]
            if url.path == "/files/search":
                rows = [row for row in rows if url.params["search_value"] in row["n"]]
            start = int(url.params["offset"])
            return httpx.Response(200, json=dict(state=True, data=rows[start:start+int(url.params["limit"])],
                                                count=len(rows), path=[dict(cid=x, name={"55":"电影","77":"素材"}.get(x,"")) for x in path]))
        elif url.path == "/files/download":
            self.assertEqual(url.params["pickcode"], "privatecode")
            return httpx.Response(200, json=dict(state=True, file_url="https://cdn.invalid/test.mp4"))
        else:
            self.assertEqual(url.path, "/files/index_info")
        return httpx.Response(200, json={"state": True})

    async def qr(self):
        start = await self.client.post("/api/qr/start/" + self.device)
        self.assertEqual(start.status_code, 200)
        self.assertTrue(start.json()["image"].startswith("data:image/svg+xml;base64,"))
        self.assertNotIn("test-ticket", start.text)
        return "/api/qr/status/" + start.json()["id"]

    async def login(self):
        result = await self.client.post(await self.qr())
        self.assertEqual(result.json(), {"status": "connected", "account": self.uid})

    async def settings(self):
        return (await self.client.get("/api/settings")).json()

    async def save(self, **changes):
        result = await self.client.put("/api/settings", json=dict(await self.settings(), **changes))
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    async def test_qr_pending_cancel_replace_and_timeout(self):
        self.assertEqual((await self.client.post("/api/qr/start/web", headers={"Authorization": ""})).status_code, 401)
        self.assertEqual((await self.client.post("/api/qr/start/other")).status_code, 409)
        first, second = await self.qr(), await self.qr()
        self.assertEqual((await self.client.post(first)).json()["status"], "expired")
        for self.status, expected in [(0, "waiting"), (1, "scanned"), (-2, "cancelled")]:
            self.assertEqual((await self.client.post(second)).json()["status"], expected)
        pending = await self.qr()
        await self.client.post(pending.replace("/status/", "/cancel/"))
        self.assertEqual((await self.client.post(pending)).json()["status"], "expired")
        self.assertFalse((await self.settings())["account"])
        self.status, self.device = 2, "web"
        await self.login()
        self.assertEqual((await self.settings())["device"], "网页")

    async def test_secrets_restart_check_and_session_reset(self):
        await self.login()
        settings = await self.save(cid="55", base="http://test", writable=True, poll=10,
                                   emby="https://emby.invalid/emby", library_id="678", emby_key="emby-secret")
        self.assertEqual(settings["device"], "Linux")
        self.assertTrue(settings["has_key"])
        for secret in ("emby-secret", "testSESSION"):
            self.assertNotIn(secret, str(settings))
            self.assertNotIn(secret.encode(), (self.cfg.state / "venus.sqlite").read_bytes())
        await self.start()
        self.assertEqual(settings, await self.settings())
        self.assertTrue(all((await self.client.post("/api/check")).json().values()))
        for changed in (dict(emby="https://other.invalid"), dict(poll=3), dict(cid="0")):
            res = await self.client.put("/api/settings", json=dict(settings, **changed))
            self.assertEqual(res.status_code, 409)
        self.uid = "999"
        await self.login()
        self.assertEqual((await self.client.put("/api/settings", json=settings)).status_code, 409)
        settings = await self.settings()
        self.assertFalse(settings["writable"])
        self.assertFalse(settings["cid"])
        await self.client.post("/api/disconnect")
        self.assertEqual((await self.client.get("/api/files")).status_code, 409)
        self.assertFalse((await self.save(emby=""))["has_key"])

    async def test_review_recursive_duplicates_and_export_data(self):
        await self.login()
        await self.save(base="http://test")
        self.video.update(sha="a"*40, play_long="3680", vdi=5, s=1048576*450)
        self.folders["55"] += [dict(cid="78", pid="55", n="空目录"), dict(cid="79", pid="55", n="protected")]
        self.folders["78"] = []
        self.folders["77"] = [dict(self.video, fid="901", cid="77", n="副本.mp4"),
                              dict(fid="902", cid="77", n="movie.mp4", s=4096, pc="x"),
                              dict(fid="903", cid="77", n="=1+1.txt", s=400, sha="a"*40)]
        first = (await self.client.post("/api/review", json=dict(cid="55", account=self.uid))).json()
        self.assertFalse(first["done"])
        url = "/api/review/"+first["token"]
        self.assertEqual((await self.client.post(url+"/strm", json={"ids":["901"]})).status_code, 409)
        await self.client.post(url+"/next")
        result = await self.client.post(url+"/next")
        self.assertEqual(result.status_code, 200)
        data = result.json()
        self.assertTrue(data["done"])
        self.assertEqual((data["count"], data["skipped"], data["scanned"]), (4,1,3))
        self.assertEqual(data["empty"][0]["id"], "78")
        rows = {r["id"]:r for r in data["rows"]}
        self.assertEqual([rows[fid]["copies"] for fid in ("901","902","903")], [2,0,1])
        self.assertNotIn("privatecode", result.text)
        self.assertEqual((rows["901"]["quality"], rows["901"]["seconds"]), ("4K",3680))
        for bad in ["903", "123"]:
            self.assertEqual((await self.client.post(url+"/strm", json={"ids":[bad]})).status_code,409)
        res = await self.client.post(url+"/strm", json={"ids":["901"]})
        self.assertEqual(res.json()["rows"][0]["target"], "素材/副本.strm")
        self.assertEqual(list(self.cfg.inbox.iterdir()), [])
        await self.publish(res.json())
        self.assertTrue((self.cfg.inbox/"素材"/"副本.strm").is_file())
        await self.client.post("/api/disconnect")
        self.assertEqual((await self.client.post(url+"/strm", json={"ids":["901"]})).status_code,409)
        self.assertFalse(self.writes)

    async def test_file_page_and_authenticated_playback(self):
        await self.login()
        view = dict(cid="55", limit=1)
        page = await self.client.get("/api/files", params=view)
        self.assertEqual(len(page.json()["rows"]), 1)
        self.assertEqual(page.json()["crumbs"], [dict(id="55", name="电影")])
        for limit in (0, 101):
            self.assertEqual((await self.client.get("/api/files", params=dict(view, limit=limit))).status_code, 422)
        url = "/api/files/play"
        body = dict(account=self.uid, query=view, id=self.video["fid"])
        self.assertEqual((await self.client.post(url, json=body, headers={"Authorization":""})).status_code, 401)
        for patch in [dict(id="77"), dict(query=dict(view, offset=1)), dict(account="999"), dict(review="bad")]:
            self.assertEqual((await self.client.post(url, json=dict(body, **patch))).status_code, 409)
        response = await self.client.post(url, json=body, headers={"User-Agent":"TestPlayer"})
        self.assertEqual(response.json(), {"url":"https://cdn.invalid/test.mp4"})
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(self.calls[-1].headers["user-agent"], "TestPlayer")
        self.assertFalse(self.writes)

    async def test_recursive_empty_and_review_playback(self):
        await self.login()
        self.folders["77"] = [dict(cid="79", pid="77", n="空")]
        self.folders["79"] = []
        self.folders["55"].append(dict(cid="80", pid="55", n="protected"))
        review = (await self.client.post("/api/review", json=dict(account=self.uid, cid="55"))).json()
        body = dict(account=self.uid, review=review["token"], id=self.video["fid"])
        play = "/api/files/play"
        self.assertEqual((await self.client.post(play, json=body)).status_code, 409)
        while not review["done"]:
            review = (await self.client.post("/api/review/"+body["review"]+"/next")).json()
        self.assertEqual([(d["id"], d["outer"]) for d in review["empty"]], [("77",True), ("79",False)])
        self.assertEqual((await self.client.post(play, json=body)).status_code, 200)
        self.assertEqual((await self.client.post(play, json=dict(body,id="79"))).status_code, 409)
        self.folders["55"] = [dict(cid="80", pid="55", n="protected")]
        review = (await self.client.post("/api/review", json=dict(account=self.uid, cid="55"))).json()
        self.assertEqual(review["empty"], [])
        self.assertEqual((await self.client.post(play, json=body)).status_code, 409)
        self.assertFalse(self.writes)

    async def test_review_filter_limits_and_account(self):
        await self.login()
        for bad in [dict(account="999",cid="55"),dict(account=self.uid,cid="0")]:
            self.assertEqual((await self.client.post("/api/review", json=bad)).status_code,409)
        await self.save(cid="55",base="http://test",min_mb=1,max_mb=5,extensions=["MP4",".mkv"])
        await self.start()
        self.assertEqual((await self.settings())["extensions"], [".mkv",".mp4"])
        for size, count in [(0,0),(1048576,1),(5242880,1),(5242881,0)]:
            self.video["s"]=size
            plan = await self.plan()
            self.assertEqual(len(plan["rows"]),count)
            self.assertEqual(plan["filtered"],1-count)
        await self.save(extensions=["mkv"])
        self.video["s"]=1048576
        self.assertEqual((await self.plan())["filtered"],1)
        for bad in [dict(max_mb=2,min_mb=3),dict(extensions=["exe"])]:
            result = await self.client.put("/api/settings", json=dict(await self.settings(),**bad))
            self.assertEqual(result.status_code,409)
        result = await self.client.post("/api/review",json=dict(account=self.uid,cid="55",recursive=False))
        self.assertTrue(result.json()["done"])
        self.assertEqual(result.json()["empty"],[])

    async def test_quick_preview_pins_and_filters(self):
        await self.login()
        await self.save(base="http://test")
        url = "/api/files/strm"
        view = dict(cid="55", kind="video", sort="size", asc=False, first=False)
        result = await self.client.get("/api/files", params=view)
        self.assertTrue(result.json()["rows"][0]["video"])
        args = self.calls[-1].url.params
        self.assertEqual([args[x] for x in ("o", "asc", "type", "cur", "fc_mix")],
                         ["file_size", "0", "4", "1", "1"])
        pin = dict(account=self.uid, id="55", name="电影", pinned=True)
        await self.client.put("/api/pins", json=pin)
        await self.start()
        self.assertEqual((await self.client.get("/api/pins")).json()[0]["id"], "55")
        body = dict(account=self.uid, query=view, ids=[])
        self.assertEqual((await self.client.post(url, json=body)).json()["counts"]["create"], 1)
        self.assertEqual((await self.settings())["cid"], "")
        for bad in (dict(ids=["77"]), dict(account="123"), dict(query=dict(cid="0"))):
            self.assertEqual((await self.client.post(url, json=dict(body, **bad))).status_code, 409)
        body["ids"] = [self.video["fid"]]
        preview = await self.client.post(url, json=body)
        self.assertNotIn("privatecode", preview.text)
        self.assertEqual((await self.publish(preview.json()))["written"], 1)
        link = (self.cfg.inbox / "movie.strm").read_text().strip()
        self.assertEqual((await self.client.get(urlsplit(link).path)).status_code, 302)
        self.uid = "999"
        await self.login()
        self.assertEqual((await self.client.get("/api/pins")).json(), [])
        self.assertFalse(self.writes)

    async def test_search_and_strm(self):
        await self.login()
        result = await self.client.get("/api/files?cid=55&q=movie")
        self.assertEqual(result.json()["rows"][0]["id"], self.video["fid"])
        self.assertNotIn("privatecode", result.text)
        self.assertFalse((await self.client.get("/api/files?cid=55&offset=50")).json()["rows"])
        await self.save(cid="55", base="http://test")
        plan = await self.plan()
        self.assertEqual((await self.publish(plan))["written"], 1)
        link = (self.cfg.inbox / "movie.strm").read_text().strip()
        self.assertNotIn("privatecode", link)
        res = await self.client.get(urlsplit(link).path)
        self.assertEqual(res.headers["location"], "https://cdn.invalid/test.mp4")
        self.assertFalse(self.writes)

    async def test_writes_need_preview_and_confirmation(self):
        await self.login()
        video = dict(name=self.video["n"], id=self.video["fid"], target="new.mp4")
        base = dict(cid="55", account=self.uid)
        url = "/api/files/preview"
        self.assertEqual((await self.client.post(url, json=dict(base, op="mkdir", name="目录"))).status_code, 409)
        await self.save(writable=True)
        for op, fields, path, field, value in [
            ("mkdir", dict(name="新目录"), "add", "cname", "新目录"),
            ("rename", dict(items=[video]), "batch_rename", "files_new_name[9007199254740993]", "new.mp4"),
            ("move", dict(items=[video], destination="66"), "move", "pid", "66")
        ]:
            res = await self.client.post(url, json=dict(base, op=op, **fields))
            self.assertEqual(res.status_code, 200, res.text)
            self.assertFalse(self.writes)
            confirm = "/api/files/confirm/" + res.json()["id"]
            self.assertEqual((await self.client.post(confirm)).json()["submitted"], 1)
            self.assertEqual((await self.client.post(confirm)).status_code, 409)
            route, form = self.writes.pop()
            self.assertEqual(route, "/files/" + path)
            self.assertEqual(form[field], [value])
            if op == "move":
                self.assertIn("keep_both", form["conflict_policy"][0])

    async def test_stale_item_duplicate_bad_destination_and_extension(self):
        await self.login()
        await self.save(writable=True)
        url = "/api/files/preview"
        video = dict(name=self.video["n"], id=self.video["fid"], target="new.mp4")
        base = dict(cid="55", account=self.uid, op="rename", items=[video])
        for changed in [dict(items=[dict(video, target="x.txt")]), dict(account="999"),
                        dict(op="mkdir", name="素材", items=[]), dict(op="move", destination="88"),
                        dict(op="move", cid="0", destination="77", items=[dict(id="55", name="电影")])]:
            res = await self.client.post(url, json=dict(base, **changed))
            self.assertEqual(res.status_code, 409, res.text)
        proposal = (await self.client.post(url, json=base)).json()
        self.video["n"] = "changed.mp4"
        self.assertEqual((await self.client.post("/api/files/confirm/"+proposal["id"])).status_code, 409)
        self.assertFalse(self.writes)
