"""Synthetic 115 responses, no network access or real offline jobs."""
import json
from time import time
import unittest
from urllib.parse import parse_qs
from unittest.mock import patch

import httpx

from .offline import parse_links
from .pipeline import Problem
from . import test_cloud


class DownloadTests(unittest.IsolatedAsyncioTestCase):
    start = test_cloud.CloudFlow.start
    login = test_cloud.CloudFlow.login
    qr = test_cloud.CloudFlow.qr
    save = test_cloud.CloudFlow.save
    settings = test_cloud.CloudFlow.settings

    async def asyncSetUp(self):
        await test_cloud.CloudFlow.asyncSetUp(self)
        self.requests = []
        self.answer = dict(state=True)
        await self.login()

    def upstream(self, request):
        if request.url.host != "clouddownload.115.com":
            result = test_cloud.CloudFlow.upstream(self, request)
            if request.method=="POST" and request.url.path=="/files/move":
                if getattr(self, "interrupt_move", False):
                    raise httpx.ReadTimeout("interrupted")
                form = parse_qs(request.content.decode())
                if form["fid[0]"] == [self.video["fid"]]:
                    self.folders[self.video["cid"]].remove(self.video)
                    self.video["cid"]=form["pid"][0]
                    self.folders[self.video["cid"]].append(self.video)
            if request.method=="POST" and request.url.path=="/files/batch_rename":
                form = parse_qs(request.content.decode())
                self.video["n"]=form["files_new_name["+self.video["fid"]+"]"][0]
            return result
        self.assertIn("SEID=testSESSION", request.headers["cookie"])
        self.assertNotIn("authorization", request.headers)
        self.requests.append(request)
        if request.url.params.get("ac") == "get_quota_info":
            return httpx.Response(200, json=dict(state=True, data=dict(surplus=90, count=100)))
        if isinstance(self.answer, Exception):
            raise self.answer
        return httpx.Response(200, json=self.answer)

    def test_parse_links(self):
        text = "\n".join(["0"*40, "magnet:?xt=urn:btih:"+"A"*32, "ftp://example.org/f",
                          "ed2k://|file|sample.zip|123|"+"a"*32+"|/", "https://example.org/"])
        links, duplicates = parse_links(text)
        self.assertEqual(duplicates, 1)
        self.assertEqual([kind for _,kind,_ in links], ["magnet","ftp","ed2k","https"])
        for invalid in (" ", "magnet:?dn=file", "file:///etc/passwd", "https://a:b@example.org",
                        "https://[bad", "\n".join(f"https://example.org/{i}" for i in range(51))):
            with self.assertRaises(Problem):
                parse_links(invalid)

    async def test_list_quota_filter_and_auth(self):
        self.answer = dict(state=True, page_count=3, count=64, tasks=[
            dict(name="sample", status=1, info_hash="a"*40, wp_path_id=9007199254740993,
                 percentDone=48.2, rateDownload=12345, url="https://private.invalid/token"),
            dict(status=2), dict(status=-1), dict(status=0)])
        url = "/api/offline?account=12345&status=running&page=2&quota=true"
        self.assertEqual((await self.client.get(url, headers={"Authorization":""})).status_code, 401)
        self.assertEqual((await self.client.get(url.replace("12345","99"))).status_code, 409)
        self.assertFalse(self.requests)
        res = await self.client.get(url)
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        self.assertEqual([body[k] for k in ("pages","total","left","limit")], [3,64,90,100])
        self.assertEqual(body["rows"][0]["cid"], "9007199254740993")
        self.assertEqual([r["status"] for r in body["rows"]], ["running","done","failed","waiting"])
        self.assertNotIn("private", res.text)
        self.assertEqual(self.requests[0].url.params["stat"], "12")
        self.assertEqual(self.requests[0].url.params["page"], "2")

    async def test_preview_confirm_once_and_partial_results(self):
        body = dict(account=self.uid, cid="55", text="https://example.org/a\nhttps://example.org/a\n"+"a"*40)
        url = "/api/offline/preview"
        self.assertEqual((await self.client.post(url, json=body)).status_code, 409)
        await self.save(writable=True)
        self.assertEqual((await self.client.post(url, json=dict(body, cid="88"))).status_code, 409)
        preview = (await self.client.post(url, json=body)).json()
        self.assertEqual(preview["duplicates"], 1)
        self.assertEqual(preview["target"]["name"], "电影")
        self.assertFalse(self.requests)
        self.answer = dict(state=True, result=[dict(state=True), dict(state=False, errcode=10008)])
        confirm = dict(account=self.uid, token=preview["token"])
        with patch("strm_service.offline.rsa_encrypt", return_value=b"encoded") as encrypt:
            result = await self.client.post("/api/offline/confirm", json=confirm)
            payload = json.loads(encrypt.call_args.args[0])
        self.assertEqual(payload["wp_path_id"], "55")
        self.assertEqual(payload["url[1]"], "magnet:?xt=urn:btih:"+"a"*40)
        self.assertEqual(payload["ac"], "add_task_urls")
        self.assertEqual(self.requests[0].url.path, "/lixianssp/")
        self.assertEqual([row["status"] for row in result.json()["rows"]], ["accepted","failed"])
        self.assertEqual((await self.client.post("/api/offline/confirm", json=confirm)).status_code, 409)
        self.assertEqual(len(self.requests), 1)

    async def test_timeout_session_and_defaults(self):
        await self.save(writable=True)
        body = dict(account=self.uid, cid="55")
        res = await self.client.put("/api/offline/default", json=body)
        self.assertEqual(res.status_code, 200)
        self.assertEqual((await self.settings())["offline_dir"]["cid"], "55")
        preview = await self.client.post("/api/offline/preview", json=dict(body, text="https://example.org/a"))
        confirm = dict(account=self.uid, token=preview.json()["token"])
        self.answer = httpx.ReadTimeout("timeout")
        result = await self.client.post("/api/offline/confirm", json=confirm)
        self.assertIn("核对", result.json()["detail"])
        self.assertEqual(len(self.requests), 1)
        self.uid="999"
        await self.login()
        self.assertEqual((await self.settings())["offline_dir"], {})
        self.assertEqual((await self.client.post("/api/offline/confirm", json=confirm)).status_code, 409)

    async def test_task_controls_preserve_files(self):
        url = "/api/offline/action"
        body = dict(account=self.uid, action="remove", hash="a"*40)
        self.assertEqual((await self.client.post(url, json=body)).status_code, 409)
        await self.save(writable=True)
        for action, ac in [("pause","pause_task"),("resume","resume_task"),("retry","restart"),("remove","task_del")]:
            res = await self.client.post(url, json=dict(body, action=action))
            self.assertEqual(res.status_code, 200)
            form = parse_qs(self.requests[-1].content.decode())
            self.assertEqual(form["ac"], [ac])
        self.assertEqual(form["flag"], ["0"])
        self.assertEqual(form["hash[0]"], ["a"*40])
        self.assertEqual((await self.client.post(url, json=dict(body, action="clear"))).status_code, 422)
        self.assertEqual(len(self.requests), 4)

    async def test_unknown_result_and_upstream_error(self):
        await self.save(writable=True)
        async def submit(text):
            draft = await self.client.post("/api/offline/preview", json=dict(account=self.uid, text=text))
            return await self.client.post("/api/offline/confirm", json=dict(
                account=self.uid, token=draft.json()["token"]))
        self.answer = dict(state=True, data=dict(state=False, errcode=911))
        res = await submit("https://example.org/1")
        self.assertEqual(res.status_code, 409)
        self.assertIn("验证", res.json()["detail"])
        self.answer = dict(state=True, result=[dict(state=True, url="https://example.org/2")])
        res = await submit("https://example.org/1\nhttps://example.org/2")
        self.assertEqual([r["status"] for r in res.json()["rows"]], ["unknown","accepted"])

    async def test_expired_preview_and_readonly_confirmation(self):
        await self.save(writable=True)
        draft = await self.client.post("/api/offline/preview", json=dict(account=self.uid, text="b"*40))
        confirm = dict(account=self.uid, token=draft.json()["token"])
        await self.save(writable=False)
        self.assertEqual((await self.client.post("/api/offline/confirm", json=confirm)).status_code, 409)
        await self.save(writable=True)
        with patch("strm_service.offline.monotonic", return_value=float("inf")):
            self.assertEqual((await self.client.post("/api/offline/confirm", json=confirm)).status_code, 409)
        self.assertFalse(self.requests)

    async def configure(self, **kwargs):
        options = dict(account=self.uid, mode="preview", archive="66")
        options.update(kwargs)
        res = await self.client.put("/api/offline/rules", json=options)
        self.assertEqual(res.status_code, 200, res.text)

    async def webhook(self):
        await self.save(writable=True)
        result = await self.client.post("/api/offline/token", json=dict(action="rotate",account=self.uid))
        self.assertEqual(result.status_code, 200)
        token = result.json()["token"]
        self.assertNotIn(token, str(await self.settings()))
        await self.configure(hook=True)
        return {"Authorization":"Bearer "+token}

    async def submit_video(self):
        self.answer = dict(state=True, info_hash="a"*40)
        res = await self.client.post("/api/offline/preview", json=dict(account=self.uid,cid="55",text="a"*40))
        self.assertEqual(res.status_code, 200, res.text)
        res = await self.client.post("/api/offline/confirm", json=dict(account=self.uid,token=res.json()["token"]))
        self.assertEqual(res.status_code, 200, res.text)
        self.completed()

    def completed(self):
        self.answer = dict(state=True,tasks=[dict(info_hash="a"*40,status=2,add_time=int(time()),
                          file_id=self.video["fid"],name=self.video["n"],wp_path_id="55")])

    async def check_job(self, action="check", key=""):
        res = await self.client.post("/api/offline/history", json=dict(account=self.uid,action=action,id=key))
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["rows"][0]

    async def test_torrent_subset(self):
        await self.save(writable=True)
        item = dict(account=self.uid, cid="55", text="magnet:?xt=urn:btih:"+"f"*40, file_count=4)
        for wanted in [[],[-1],[4],[0,0],None]:
            res = await self.client.post("/api/offline/preview",json=dict(item,wanted=wanted))
            self.assertIn(res.status_code,[409,422])
        res = await self.client.post("/api/offline/preview",json=dict(item,wanted=[3,0]))
        token = res.json()["token"]
        with patch("strm_service.offline.rsa_encrypt",return_value=b"encoded") as encrypt:
            result = await self.client.post("/api/offline/confirm",json=dict(account=self.uid,token=token))
            payload = json.loads(encrypt.call_args.args[0])
        self.assertEqual(result.status_code, 200)
        self.assertEqual(payload["wanted"], "0,3")
        self.assertEqual(payload["info_hash"], "f"*40)
        self.assertEqual(payload["ac"], "add_task_bt")
        self.assertNotIn("url",payload)

    async def test_webhook_idempotency_and_status(self):
        headers = await self.webhook()
        data = dict(request_id="demo",urls=["https://example.org/abc"])
        url = "/webhook/offline"
        self.assertEqual((await self.client.post(url,json=data)).status_code,401)
        self.assertEqual((await self.client.post(url,json=dict(data,save_dir_id="66"),headers=headers)).status_code,403)
        self.answer=dict(state=True,info_hash="a"*40)
        for _ in range(2):
            res = await self.client.post(url,json=data,headers=headers)
            self.assertEqual(res.status_code,200,res.text)
            self.assertNotIn("example.org",res.text)
            self.assertEqual(res.json()["status"],"submitted")
            await self.start()
        self.assertEqual(len(self.requests),1)
        res=await self.client.post(url,json=dict(data,urls=["https://example.org/xyz"]),headers=headers)
        self.assertEqual(res.status_code,409)
        self.completed()
        job=await self.check_job()
        self.assertEqual(job["state"],"review")
        self.assertFalse(self.writes)
        res=await self.client.get(url+"?request_id=demo",headers=headers)
        self.assertEqual(res.json()["progress"][0]["state"],"review")
        self.assertNotIn("movie.mp4",res.text)
        self.assertEqual((await self.check_job("apply",job["id"]))["state"],"done")
        self.assertEqual(self.writes[0][0],"/files/move")
        self.assertEqual(self.writes[0][1]["pid"],["66"])
        self.assertEqual((await self.client.get("/api/moves")).json()[0]["origin"],"云下载")
        await self.save(writable=False)
        await self.save(writable=True)
        self.assertEqual((await self.client.get(url,headers=headers)).status_code,401)

    async def test_webhook_timeout_revoke_and_rotation(self):
        headers = await self.webhook()
        self.answer=httpx.ReadTimeout("upstream")
        body = dict(request_id="timeout-01",urls=["https://example.org/movie"])
        url="/webhook/offline"
        self.assertEqual((await self.client.post(url,headers=headers,json=body)).status_code,409)
        response=await self.client.post(url,headers=headers,json=body)
        self.assertEqual(response.json()["status"],"unknown")
        self.assertEqual(len(self.requests),1)
        new=await self.webhook()
        self.assertEqual((await self.client.get(url,headers=headers)).status_code,401)
        await self.client.post("/api/offline/token",json=dict(action="revoke",account=self.uid))
        self.assertEqual((await self.client.get(url,headers=new)).status_code,401)

    async def test_auto_rename_exact_match_and_restart(self):
        await self.save(writable=True)
        await self.configure(mode="auto", archive="", template="{code}", extensions="mp4, mkv")
        self.video["n"]="Travel ABC-123 sample.mp4"
        await self.submit_video()
        await self.start()
        self.answer["tasks"][0]["info_hash"]="b"*40
        self.assertEqual((await self.check_job())["state"],"waiting")
        self.assertFalse(self.writes)
        self.completed()
        self.assertEqual((await self.check_job())["state"],"done")
        self.assertEqual(self.writes[0][0],"/files/batch_rename")
        self.assertEqual(self.writes[0][1]["files_new_name["+self.video["fid"]+"]"],["ABC-123.mp4"])
        await self.check_job()
        self.assertEqual(len(self.writes),1)

    async def test_auto_skip_wrong_directory_time_and_conflicts(self):
        await self.save(writable=True)
        await self.configure(mode="auto")
        for changes in [dict(wp_path_id="66"),dict(add_time=1),dict(file_id="")]:
            await self.submit_video()
            self.answer["tasks"][0].update(changes)
            self.assertEqual((await self.check_job())["state"],"skipped")
        self.folders["66"]=[dict(self.video,fid="888",cid="66")]
        await self.submit_video()
        self.assertEqual((await self.check_job())["state"],"failed")
        self.assertFalse(self.writes)

    async def test_auto_off_and_preview_account_reset(self):
        await self.save(writable=True)
        await self.submit_video()
        self.assertFalse((await self.client.get("/api/offline/history?account=12345")).json())
        await self.configure()
        await self.submit_video()
        await self.configure(mode="off")
        self.assertEqual((await self.check_job())["state"],"skipped")
        await self.webhook()
        await self.login()
        rules=(await self.settings())["automation"]
        self.assertFalse(rules["has_token"])
        self.assertEqual(rules["mode"],"off")
        self.assertFalse(self.writes)

    async def test_uncertain_move_is_not_replayed(self):
        await self.save(writable=True)
        await self.configure(mode="auto",template="Film - {name}")
        await self.submit_video()
        self.interrupt_move=True
        self.assertEqual((await self.check_job())["state"],"uncertain")
        await self.start()
        self.assertEqual((await self.check_job())["state"],"uncertain")
        self.assertEqual(len(self.writes),1)

    async def test_archive_then_rename_and_verify(self):
        await self.save(writable=True)
        await self.configure(mode="auto",template="Film - {name}")
        await self.submit_video()
        self.assertEqual((await self.check_job())["state"],"done")
        self.assertEqual([path for path,_ in self.writes],["/files/move","/files/batch_rename"])
        self.assertEqual(self.video["cid"],"66")
        self.assertEqual(self.video["n"],"Film - movie.mp4")
