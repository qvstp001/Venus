"""Stateful 115 simulator and end-to-end HTTP tests. No external requests."""
import asyncio
import unittest
from urllib.parse import parse_qs
from xml.etree import ElementTree as ET

import httpx

from . import test_cloud


class Services(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = test_cloud.CloudFlow.asyncSetUp
    start = test_cloud.CloudFlow.start
    qr = test_cloud.CloudFlow.qr
    login = test_cloud.CloudFlow.login
    settings = test_cloud.CloudFlow.settings
    save = test_cloud.CloudFlow.save
    password = "fixture-only-password"

    def upstream(self, request):
        if request.url.host == "cdn.invalid":
            self.assertNotIn("authorization", request.headers)
            self.assertNotIn("cookie", request.headers)
            if request.headers.get("Range"):
                return httpx.Response(206, headers={"Content-Range":"bytes 0-2/123"}, content=b"abc")
            return httpx.Response(200, content=b"a"*123)
        response = test_cloud.CloudFlow.upstream(self, request)
        if request.method == "POST" and request.url.host == "webapi.115.com":
            form = parse_qs(request.content.decode())
            if request.url.path == "/files/add":
                self.folders[form["pid"][0]].append(dict(cid="91", pid=form["pid"][0], n=form["cname"][0]))
                self.folders["91"] = []
            else:
                for parent, entries in list(self.folders.items()):
                    for row in entries[:]:
                        fid = str(row.get("fid") or row["cid"])
                        if request.url.path == "/files/batch_rename" and f"files_new_name[{fid}]" in form:
                            row["n"] = form[f"files_new_name[{fid}]"][0]
                        if request.url.path == "/files/move" and [fid] in [v for k,v in form.items() if k.startswith("fid[")]:
                            dest = form["pid"][0]
                            if dest != parent:
                                entries.remove(row)
                                row["cid" if row.get("fid") else "pid"] = dest
                                self.folders[dest].append(row)
        return response

    async def dav(self, method, path="", **kwargs):
        return await self.client.request(method, "/dav/"+path, auth=("venus",self.password), **kwargs)

    async def test_dav_access_tree_and_ranges(self):
        await self.login()
        self.assertEqual((await self.dav("OPTIONS")).status_code,404)
        saved = await self.save(dav=True,dav_key=self.password,dav_cid="55")
        self.assertNotIn(self.password, str(saved))
        await self.start()
        self.assertEqual((await self.client.request("PROPFIND","/dav/")).status_code,401)
        self.assertEqual((await self.client.get("/dav/",auth=("venus","bad"))).status_code,401)
        self.assertNotIn("MOVE",(await self.dav("OPTIONS")).headers["allow"])
        self.assertEqual((await self.dav("MKCOL","目录")).status_code,403)
        self.assertEqual((await self.dav("DELETE","movie.mp4")).status_code,405)
        self.assertEqual((await self.dav("PUT","movie.mp4")).status_code,405)
        res = await self.dav("PROPFIND",headers={"Depth":"1"})
        self.assertEqual(res.status_code,207,res.text)
        self.assertNotIn("privatecode",res.text)
        root = ET.fromstring(res.content)
        self.assertEqual(len(root),3)
        self.assertIn("素材",res.text)
        self.assertNotIn("备份",res.text)
        res = await self.dav("PROPFIND","movie.mp4",headers={"Depth":"0"},
                             content='<propfind xmlns="DAV:"><prop><getetag/><unknown/></prop></propfind>')
        self.assertIn("404 Not Found",res.text)
        self.assertIn("getetag",res.text)
        self.assertEqual((await self.dav("HEAD","movie.mp4")).headers["content-length"],"123")
        res = await self.dav("GET","movie.mp4",headers={"Range":"bytes=0-2"})
        self.assertEqual((res.status_code,res.content),(206,b"abc"))
        self.assertEqual(res.headers["content-range"],"bytes 0-2/123")
        self.assertEqual((await self.dav("PROPFIND",content="<!DOCTYPE t><t/>")).status_code,400)
        self.assertEqual((await self.dav("PROPFIND",headers={"Depth":"infinity"})).status_code,403)
        self.assertEqual((await self.dav("GET","%2E%2E/备份")).status_code,400)
        self.assertFalse(self.writes)

    async def test_dav_restrictions_and_account_changes(self):
        await self.login()
        for key in ["", "short", "A"*20]:
            body = dict(await self.settings(), dav=True, dav_key=key)
            self.assertEqual((await self.client.put("/api/settings", json=body)).status_code,409)
        config = await self.save(dav=True, dav_key=self.password, dav_write=True, dav_cid="55")
        self.assertFalse(config["dav_write"])
        await self.save(writable=True, dav_write=True)
        self.assertEqual((await self.dav("MOVE","movie.mp4",headers={"Destination":"/dav/%E7%B4%A0%E6%9D%90/abc.mp4"})).status_code,409)
        await self.login()
        self.assertEqual((await self.dav("MKCOL","new/")).status_code,403)
        self.assertFalse(self.writes)
        saved = await self.save(dav=False)
        self.assertFalse(saved["has_dav_key"])
        self.assertEqual((await self.dav("OPTIONS")).status_code,404)

    async def test_dav_writes_and_persisted_undo(self):
        await self.login()
        await self.save(writable=True,dav=True,dav_write=True,dav_key=self.password)
        self.assertIn("MOVE",(await self.dav("OPTIONS")).headers["allow"])
        self.assertEqual((await self.dav("MKCOL","test/")).status_code,201)
        async def move(path,dest):
            return await self.dav("MOVE",path,headers={"Destination":dest})
        source = "电影/movie.mp4"
        for dest in ["http://other/dav/abc", "/state/x", "/dav/%2e%2e/x", "/dav/%2Fetc", "/dav/test/"]:
            self.assertGreaterEqual((await move(source,dest)).status_code,400)
        res = await move(source,"http://test/dav/%E7%94%B5%E5%BD%B1/new.mp4")
        self.assertEqual(res.status_code,201,res.text)
        res = await move("电影/new.mp4","/dav/test/new.mp4")
        self.assertEqual(res.status_code,201,res.text)
        self.assertEqual(self.video["cid"],"91")
        await self.start()
        record = (await self.client.get("/api/moves")).json()[0]
        self.assertEqual(record["origin"], "WebDAV")
        undo = "/api/moves/"+record["id"]+"/undo"
        reverse = (await self.client.post(undo)).json()
        self.assertEqual(reverse["destination"],"55")
        confirm = "/api/files/confirm/"+reverse["id"]
        self.assertEqual((await self.client.post(confirm)).status_code,200)
        self.assertEqual(self.video["cid"],"55")
        self.assertEqual((await self.client.post(undo)).status_code,409)
        self.assertEqual((await self.client.post(confirm)).status_code,409)
        self.assertEqual((await self.client.get("/api/moves")).json()[0]["status"],"undone")
        self.uid="777"
        await self.login()
        self.assertFalse((await self.settings())["dav"])
        self.assertEqual((await self.dav("OPTIONS")).status_code,404)
        self.assertFalse((await self.client.get("/api/moves")).json())

    async def test_web_undo_revalidates_conflicts(self):
        await self.login()
        await self.save(writable=True)
        req=dict(op="move",cid="55",destination="66",account=self.uid,
                 items=[dict(id=self.video["fid"],name=self.video["n"])])
        original=(await self.client.post("/api/files/preview",json=req)).json()
        self.assertFalse(self.writes)
        await self.client.post("/api/files/confirm/"+original["id"])
        record=(await self.client.get("/api/moves")).json()[0]
        undo="/api/moves/"+record["id"]+"/undo"
        preview=(await self.client.post(undo)).json()
        self.folders["55"].append(dict(cid="55",fid="903",n="movie.mp4"))
        self.assertEqual((await self.client.post("/api/files/confirm/"+preview["id"])).status_code,409)
        self.video["n"]="changed.mp4"
        self.assertEqual((await self.client.post(undo)).status_code,409)
        self.assertEqual(len(self.writes),1)

    async def test_scheduler_logs_errors_and_retries_on_next_interval(self):
        await self.login()
        await self.save(base="http://test",cid="55",sync_minutes=60,recursive=False)
        self.video["pc"] = ""
        self.assertEqual((await self.client.post("/api/increment")).status_code,409)
        status = (await self.client.get("/api/increment")).json()
        self.assertTrue(status["rows"][0]["error"])
        self.assertGreater(status["due"],status["rows"][0]["at"])
        self.assertFalse(list(self.cfg.inbox.iterdir()))
        self.video["pc"]="test"
        self.assertEqual((await self.client.post("/api/increment")).json()["written"],1)
        self.assertFalse(self.writes)

    async def test_scheduler_and_increment(self):
        await self.login()
        await self.save(base="http://test",cid="55",sync_minutes=1,recursive=False)
        due=(await self.client.get("/api/increment")).json()["due"]
        self.assertGreater(due,0)
        cloud=self.app.state.cloud
        cloud.options["next_run"]=1
        self.app.state.wake.set()
        for _ in range(100):
            await asyncio.sleep(0.05)
            state=(await self.client.get("/api/increment")).json()
            if state["rows"]:
                break
        self.assertEqual(state["rows"][0]["written"],1)
        self.assertFalse(state["rows"][0]["manual"])
        link=(self.cfg.inbox/"movie.strm").read_bytes()
        self.folders["55"].append(dict(fid="333",cid="55",n="extra.mp4",s=99,pc="second"))
        self.folders["55"].append(dict(fid="334",cid="55",n="movie.mkv",s=99,pc="second"))
        res=(await self.client.post("/api/increment")).json()
        self.assertEqual([res[k] for k in ("tracked","conflicts","written")],[1,1,1])
        self.assertEqual((self.cfg.inbox/"movie.strm").read_bytes(),link)
        await self.start()
        self.assertEqual(len((await self.client.get("/api/increment")).json()["rows"]),2)
        self.assertEqual((await self.client.post("/api/increment")).json()["written"],0)
        await self.client.post("/api/disconnect")
        self.assertEqual((await self.client.get("/api/increment")).json()["due"],0)
        self.assertFalse(self.writes)
