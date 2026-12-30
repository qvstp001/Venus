"""Account-bound cloud download automation. All calls run under the application guard."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import PurePosixPath
import re
import secrets
from time import time
from types import SimpleNamespace
from typing import Literal

from fastapi import Header, HTTPException, Response
from pydantic import BaseModel, Field

from .pipeline import Problem, component

KEY = r"^[A-Za-z0-9_.-]{1,80}$"
ACTIVE = {"waiting", "ready", "review"}


class Rules(BaseModel):
    account: str
    mode: Literal["off", "preview", "auto"]
    archive: str = ""
    template: str = Field(default="{name}", min_length=1, max_length=180)
    minimum: int = Field(default=0, ge=0, le=100000)
    extensions: str = Field(default="", max_length=256)
    hook: bool = False
    custom_dir: bool = False


class TokenAction(BaseModel):
    account: str
    action: Literal["rotate","revoke"]


class Push(BaseModel):
    model_config = {"extra":"forbid"}
    urls: list[str] = Field(min_length=1, max_length=50)
    save_dir_id: str | None = None
    request_id: str = Field(pattern=KEY)


class ReviewAction(BaseModel):
    account: str
    action: Literal["check","apply","skip"]
    id: str = ""


def digest(value):
    return sha256(value.encode()).hexdigest()


def destination_name(row, rules, at):
    old = row["name"]
    ext = "" if row["folder"] else PurePosixPath(old).suffix
    stem = old.removesuffix(ext)
    if not row["folder"]:
        allowed = rules["extensions"].split()
        if allowed and ext[1:].lower() not in allowed:
            return None
        if rules["minimum"] and (row["size"] or 0) < rules["minimum"] * 1048576:
            return None
    match = re.search(r"(?i)(?<![a-z0-9])([a-z]{2,10})[-_ ]?(\d{3,7})(?![a-z0-9])", stem)
    if not match and "{code}" in rules["template"]:
        return None
    fields = {"name":stem, "date":datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%d"),
              "code":match[1].upper()+"-"+match[2] if match else ""}
    name = re.sub(r"\{(name|date|code)\}", lambda m: fields[m[1]], rules["template"]).strip() + ext
    if not component(name):
        raise Problem("生成的文件名无效或过长。")
    return name


class Automation:
    def __init__(self, offline):
        self.offline = offline
        self.cloud = offline.cloud
        self.page = 1

    def read(self, section):
        uid = self.cloud.account.get("id")
        return self.cloud.vault.read(f"dl:{uid}:{section}") if uid else {}

    def save(self, section, obj):
        self.cloud.vault.save("dl:" + self.cloud.account["id"] + ":" + section, obj)

    def settings(self):
        rule = self.read("rules")
        return dict({k:v for k,v in rule.items() if k != "digest"}, has_token=bool(rule.get("digest")))

    def disable(self):
        self.page = 1
        if not self.cloud.account:
            return
        rules = self.read("rules")
        if rules:
            rules.update(hook=False, mode="off", digest="")
            self.save("rules", rules)
        self.stop_pending("已关闭写入或重新连接账号。")

    def stop_pending(self, note):
        history = self.read("history")
        changed = False
        for job in history.get("rows", []):
            if job["state"] in ACTIVE and job["mode"] != "off":
                job.update(state="skipped", note=note)
                changed = True
        if changed:
            self.save("history", history)

    def configure(self, options):
        self.offline.check(options.account, options.hook or options.mode != "off")
        old = self.read("rules")
        if options.hook and not old.get("digest"):
            raise Problem("请先生成独立的 Webhook 令牌。")
        rule = options.model_dump(exclude={"account"})
        rule["template"] = rule["template"].strip()
        sample = re.sub(r"\{(name|date|code)\}", "demo", rule["template"])
        if not component(sample) or re.search(r"[{}]", sample):
            raise Problem("命名模板仅支持 {name}、{code}、{date}，不能含路径。")
        exts = re.split(r"[,，\s|]+", options.extensions.lower().strip())
        rule["extensions"] = " ".join(s.lstrip(".") for s in exts if s)
        if any(not re.fullmatch("[a-z0-9]{1,16}", x) for x in rule["extensions"].split()):
            raise Problem("后缀请用逗号或空格分隔。")
        if options.mode != "off" and not options.archive and rule["template"] == "{name}":
            raise Problem("请选择归档目录或修改命名模板。")
        if options.archive and options.mode != "off":
            rule["archive_name"] = self.offline.destination(options.archive)["name"]
        else:
            rule["archive_name"] = old.get("archive_name", "")
        rule["digest"] = old.get("digest", "")
        if options.mode == "off" and old.get("mode") in ("auto","preview"):
            self.stop_pending("已关闭整理。")
        self.save("rules", rule)
        return self.settings()

    def token(self, change):
        rotate = change.action == "rotate"
        self.offline.check(change.account, rotate)
        token = secrets.token_urlsafe(32) if rotate else ""
        rule = self.read("rules")
        rule.update(digest=digest(token) if token else "", hook=False)
        self.save("rules", rule)
        return dict(token=token, settings=self.settings())

    def authorize(self, header):
        rule = self.read("rules")
        if (not self.cloud.writable() or not rule.get("hook") or not rule.get("digest")
                or not header.startswith("Bearer ")
                or not secrets.compare_digest(rule["digest"], digest(header[7:]))):
            raise HTTPException(401, "Webhook 未启用或令牌无效。")
        return rule

    def push(self, header, payload):
        from .offline import Draft, Confirm
        rule = self.authorize(header)
        uid = self.cloud.account["id"]
        if payload.save_dir_id is not None and not rule.get("custom_dir"):
            raise HTTPException(403, "未允许 Webhook 指定目录。")
        if any(not s.strip() or len(s)>8192 or "\n" in s or "\r" in s for s in payload.urls):
            raise Problem("urls 每项只允许一条链接。")
        receipts = self.read("requests")
        key = payload.request_id
        fingerprint = digest(payload.model_dump_json())
        if key in receipts:
            if receipts[key]["fingerprint"] != fingerprint:
                raise Problem("此 request_id 已用于其他内容。")
            return self.receipt(key)
        cid = payload.save_dir_id
        if cid is None:
            cid = self.cloud.vault.read("offline:"+uid).get("cid", "")
        draft = self.offline.preview(Draft(account=uid, cid=cid, text="\n".join(payload.urls)))
        # Store a reservation before contacting 115. A timeout must not cause a second submission.
        if len(receipts) >= 200:
            receipts.pop(next(iter(receipts)))
        entry = dict(fingerprint=fingerprint, at=int(time()), duplicates=draft["duplicates"],
                     status="unknown", rows=[])
        receipts[key] = entry
        self.save("requests", receipts)
        result = self.offline.confirm(Confirm(account=uid, token=draft["token"]), source=key)
        entry.update(status="submitted", rows=result["rows"])
        self.save("requests", receipts)
        return self.receipt(key)

    def receipt(self, key):
        record = self.read("requests").get(key)
        if not record:
            raise HTTPException(404, "未找到此请求。")
        updates = [dict(line=j["line"], state=j["state"], percent=j.get("percent",0))
                   for j in self.read("history").get("rows", []) if j["source"] == key and j["at"] >= record["at"]]
        return dict(request_id=key, status=record["status"], duplicates=record["duplicates"],
                    rows=record["rows"], progress=updates)

    def query(self, header, request_id):
        self.authorize(header)
        if request_id:
            return self.receipt(request_id)
        page = self.offline.listing(self.cloud.account["id"], 1, "all", True)
        return {"left":page["left"], "limit":page["limit"]}

    def track(self, results, source, cid, at):
        rules = self.settings()
        mode = rules.get("mode","off")
        if not source and mode == "off":
            return
        history = self.read("history")
        rows = history.setdefault("rows", [])
        for result in results:
            if result["status"] != "accepted":
                continue
            key = result.get("hash","")
            job = dict(id=secrets.token_urlsafe(16), line=result["line"], at=at, source=source,
                       cid=cid, hash=key, mode=mode, rules=rules, state="waiting", note="等待 115 下载完成。")
            if not key:
                job.update(state="skipped", note="未返回任务哈希，无法安全匹配。")
            elif any(j["hash"].lower()==key.lower() and j["state"] in ACTIVE for j in rows):
                job.update(state="skipped", note="已有相同任务在跟踪。")
            elif sum(j["state"] in ACTIVE for j in rows)>=500:
                job.update(state="skipped", note="跟踪队列已满。")
            rows.insert(0,job)
        history["rows"] = [j for i,j in enumerate(rows) if i<200 or j["state"] in ACTIVE]
        self.save("history",history)
        self.page = 1

    def cancel(self, key):
        history = self.read("history")
        for row in history.get("rows", []):
            if row["hash"].lower() == key.lower() and row["state"] in ACTIVE:
                row.update(state="skipped", note="已移除下载任务。")
        self.save("history",history)

    def history(self, account):
        self.offline.check(account)
        return self.read("history")

    def review(self, item):
        self.offline.check(item.account, True)
        if item.action == "check":
            self.poll()
        else:
            history = self.read("history")
            job = next((j for j in history.get("rows",[]) if j["id"] == item.id), None)
            if not job or job["state"] not in ACTIVE:
                raise Problem("记录已变化，请刷新。")
            if item.action == "skip":
                job.update(state="skipped",note="已手动跳过。")
            elif job["state"] == "review" and self.settings().get("mode") != "off":
                self.process(job, history, approved=True)
            else:
                raise Problem("此记录不能直接执行。")
            self.save("history",history)
        return self.history(item.account)

    def poll(self):
        from .offline import task_row
        if not self.cloud.writable():
            return
        history = self.read("history")
        rows = history.get("rows",[])
        now = int(time())
        expired = False
        for job in rows:
            if job["state"] in ACTIVE and now-job["at"]>604800:
                job.update(state="skipped",note="跟踪已超过七天，请手动核对。")
                expired = True
        if expired:
            self.save("history", history)
        waiting = {j["hash"].lower():j for j in rows if j["state"]=="waiting"}
        ready = next((j for j in reversed(rows) if j["state"]=="ready"),None)
        if not waiting and not ready:
            return
        try:
            if not ready:
                data = self.offline.request("task_lists", dict(page=self.page, page_size=30, stat=0))
                if isinstance(data.get("data"),dict):
                    data = data["data"]
                tasks = data.get("tasks")
                if not isinstance(tasks,list) or any(not isinstance(t,dict) for t in tasks):
                    raise Problem("无法读取云下载任务。")
                pages = max(1, int(data.get("page_count") or (int(data.get("count",0))+29)//30))
                self.page = self.page+1 if self.page<pages else 1
                for raw in tasks:
                    task = task_row(raw)
                    job = waiting.get(task["hash"].lower())
                    if not job or job["state"]!="waiting":
                        continue
                    job["percent"] = task["percent"]
                    if task["status"]=="failed":
                        job.update(state="failed",note="115 下载失败。")
                    elif task["status"]=="done":
                        job["name"] = task["name"]
                        if job["mode"]=="off":
                            job.update(state="done",note="下载完成，未启用自动整理。")
                            continue
                        fid = str(raw.get("file_id") or "")
                        cid = task["cid"]
                        added = task["at"] or 0
                        if added>1e12:
                            added /= 1000
                        if (not re.fullmatch("[1-9][0-9]{0,29}",fid) or not cid or fid==cid
                                or (job["cid"] and cid!=job["cid"]) or abs(added-job["at"])>600):
                            job.update(state="skipped",note="任务时间、保存目录或结果 ID 无法核对。")
                            continue
                        job.update(state="ready",fid=fid,cid=cid,note="下载完成，等待整理。")
                        ready = ready or job
            if ready:
                self.process(ready, history)
            history.update(checked=now, error="")
        except (Problem, ValueError, TypeError, KeyError, OSError) as e:
            history.update(checked=now, error=str(e) if isinstance(e,Problem) else "上游返回异常，将稍后再检查。")
        self.save("history", history)

    def process(self, job, history, approved=False):
        account = self.cloud.account["id"]
        rules = job["rules"]
        active = self.settings().get("mode","off")
        if active=="off":
            job.update(state="skipped",note="已关闭自动整理。")
            return
        try:
            cid, fid = job["cid"],job["fid"]
            target = rules["archive"] or cid
            row = self.cloud.directory(cid).get(fid)
            if not row or row["name"] != job["name"]:
                raise Problem("下载结果尚未出现、已移动或名称不一致。")
            name = destination_name(row, rules, job["at"])
            if name is None:
                job.update(state="skipped",note="未匹配后缀、大小或编号规则。")
                return
            move, rename = target!=cid, name!=row["name"]
            if not move and not rename:
                job.update(state="skipped",note="名称和目录无需调整。")
                return
            if move and target==fid:
                raise Problem("不能把下载目录移入自身。")
            if move:
                dest = self.offline.destination(target)
                if dest["name"]!=rules["archive_name"]:
                    raise Problem("归档目录已更名，请核对。")
                other = self.cloud.directory(target,[fid])
                if any(item["name"].casefold() in {name.casefold(),row["name"].casefold()} for item in other.values()):
                    raise Problem("归档目录已有同名条目，已停止。")
            job.update(after=name, destination=target, note="等待确认。")
            if not approved and (active=="preview" or job["mode"]=="preview"):
                job["state"]="review"
                return
            # Persist before the first mutation. An interrupted write is never replayed.
            job.update(state="uncertain",note="写入结果待核对，不会自动重试。")
            self.save("history",history)
            item = SimpleNamespace(id=fid,name=row["name"],target=name)
            req = SimpleNamespace(account=account,cid=cid,items=[item],op="move",destination=target)
            if move:
                self.cloud.submit(req,origin="云下载")
                job.update(moved=True,note="已提交移动，请核对目标目录。")
            if rename:
                req.op,req.cid="rename",target
                self.cloud.submit(req,origin="云下载")
            final = self.cloud.directory(target).get(fid)
            if final and final["name"] == name:
                job.update(state="done",note="已核对目标目录、文件 ID 和名称。")
            else:
                job.update(note="115 已受理，尚未核实最终位置或名称。请在网盘确认。")
        except Exception as exc:
            if job["state"]=="uncertain":
                job["note"] += " "+(str(exc) if isinstance(exc,Problem) else "请查看网盘。")
            else:
                job.update(state="failed",note=str(exc) if isinstance(exc,Problem) else "无法核实下载结果，未写入。")


def install_automation(app, auth, run):
    def service():
        return app.state.cloud.offline.automation

    @app.put("/api/offline/rules", dependencies=auth)
    def rules(item: Rules):
        return run(service().configure, item)

    @app.post("/api/offline/token", dependencies=auth)
    def token(item: TokenAction):
        return run(service().token, item)

    @app.get("/api/offline/history", dependencies=auth)
    def history(account: str):
        return run(service().history, account)

    @app.post("/api/offline/history", dependencies=auth)
    def check(item: ReviewAction):
        return run(service().review, item)

    @app.post("/webhook/offline")
    def push(payload: Push, response: Response, authorization: str = Header(default="")):
        response.headers["Cache-Control"]="no-store"
        return run(service().push,authorization,payload)

    @app.get("/webhook/offline")
    def query(response: Response, request_id: str = "", authorization: str = Header(default="")):
        response.headers["Cache-Control"]="no-store"
        return run(service().query,authorization,request_id)
