"""115 cloud downloads. Forward links only to the fixed 115 endpoint."""
import base64
import json
import math
import re
import secrets
from time import monotonic, time
from urllib.parse import parse_qs, urlsplit

from fastapi import Query
import httpx
from p115cipher import rsa_encrypt, rsa_decrypt
from pydantic import BaseModel, Field
from typing import Literal

from .pipeline import Problem
from .automation import Automation

HOST = "https://clouddownload.115.com"
VERSION = "36.2.28"
ACTIONS = {"pause": "pause_task", "resume": "resume_task", "retry": "restart", "remove": "task_del"}
FILTERS = {"all": 0, "running": 12, "done": 10, "failed": 1}
HASH = r"[A-Fa-f0-9]{40}|[A-Za-z2-7]{32}"


class Destination(BaseModel):
    account: str
    cid: str = ""


class Draft(Destination):
    text: str = Field(min_length=1, max_length=200000)
    wanted: list[int] | None = Field(default=None, min_length=1, max_length=10000)
    file_count: int = Field(default=0, ge=0, le=10000)


class Confirm(BaseModel):
    account: str
    token: str


class TaskAction(BaseModel):
    account: str
    action: Literal["pause", "resume", "retry", "remove"]
    hash: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")


def parse_links(text):
    seen, links, invalid, duplicates = set(), [], [], 0
    for line, raw in enumerate(re.split(r"\r\n|\n|\r", text), 1):
        url = raw.strip()
        if not url:
            continue
        try:
            if len(url) > 8192 or re.search(r"[\s\x00-\x1f\x7f]", url):
                raise ValueError
            if re.fullmatch(HASH, url):
                url = "magnet:?xt=urn:btih:" + url
            parsed = urlsplit(url)
            kind = parsed.scheme
            if kind == "magnet":
                xts = parse_qs(parsed.query).get("xt", [])
                code = next((v[9:] for v in xts if v.lower().startswith("urn:btih:")), "")
                if not re.fullmatch(HASH, code):
                    raise ValueError
                key = base64.b32decode(code.upper()).hex() if len(code) == 32 else code.lower()
            elif kind == "ed2k":
                match = re.fullmatch(r"ed2k://\|file\|[^|]+\|[0-9]+\|([a-f0-9]{32})\|(?:[^/]*\|)?/", url, re.I)
                if not match:
                    raise ValueError
                key = match[1].lower()
            elif kind in {"http", "https", "ftp"} and parsed.hostname and parsed.username is None:
                if parsed.port == 0 or "\\" in parsed.netloc:
                    raise ValueError
                key = url
            else:
                raise ValueError
        except ValueError:
            invalid.append(str(line))
            continue
        if key in seen:
            duplicates += 1
        else:
            seen.add(key)
            links.append((line, kind, url))
    if invalid:
        raise Problem("第 " + "、".join(invalid[:10]) + " 行链接无效或含账号密码，请修改后重试。")
    if not 1 <= len(links) <= 50:
        raise Problem("每次请提供 1 至 50 条不同的下载链接。")
    return links, duplicates


def failure(data):
    code = str(data.get("errcode") or data.get("errno") or data.get("errNo") or data.get("code") or "")
    message = str(data.get("error_msg") or data.get("error") or data.get("msg") or "")
    if code in ("99", "401", "40101004"):
        return "115 会话已失效，请重新扫码。"
    if code == "911" or "验证" in message:
        return "请在 115 官方客户端完成验证后再操作。"
    if code == "10008" or "已存在" in message or "重复" in message:
        return "任务已存在，未重复添加。"
    if "配额" in message or "额度" in message:
        return "云下载配额不足，请在 115 查看配额。"
    return "115 未接受请求" + ("（错误码 " + code + "）" if code.isdecimal() else "") + "。"


def ok(data):
    return data.get("state") in (True, "1", "true") or (
        "state" not in data and str(data.get("code")) == "0")


def number(value, default=None):
    try:
        n = float(value)
        return n if math.isfinite(n) and n >= 0 else default
    except (TypeError, ValueError, OverflowError):
        return default


def task_row(row):
    code = str(row.get("status", ""))
    status = {"-1":"failed", "0":"waiting", "1":"running", "2":"done", "3":"paused"}.get(code, "unknown")
    if status != "done" and str(row.get("is_pause")) == "1":
        status = "paused"
    folder = str(row.get("wp_path_id", ""))
    key = str(row.get("info_hash") or "")
    name = str(row.get("name") or "").strip()
    if not name or re.match(r"^(?:https?|ftp|ed2k|magnet):", name, re.I):
        name = "未命名任务"
    return dict(name=name[:512], size=number(row.get("size")), at=number(row.get("add_time")),
                rate=number(row.get("rateDownload"), 0), status=status,
                percent=100 if status == "done" else min(100, number(row.get("percentDone"), 0)),
                hash=key if re.fullmatch(r"[A-Za-z0-9_-]{1,128}", key) else "",
                cid=folder if re.fullmatch(r"0|[1-9]\d{0,29}", folder) else "")


class Offline:
    def __init__(self, cloud):
        self.cloud = cloud
        self.drafts = {}
        self.automation = Automation(self)

    def check(self, account, write=False):
        if not self.cloud.account or self.cloud.account["id"] != account:
            raise Problem("请先扫码登录 115，或刷新页面确认当前账号。")
        if write and not self.cloud.writable():
            raise Problem("当前只读。请先在系统设置中允许手动修改 115 网盘。")

    def request(self, action, fields, *, write=False, submit=False):
        cookies = self.cloud.account["cookies"]
        headers = {"Cookie": "; ".join(f"{k}={v}" for k,v in cookies.items()),
                   "Referer":"https://115.com/", "User-Agent":"Mozilla/5.0"}
        payload = dict(fields, ac=action)
        path = "/web/"
        if submit:
            # The SSP endpoint uses the same 115 protocol library as original playback.
            path = "/lixianssp/"
            headers["User-Agent"] = f"Mozilla/5.0 115disk/{VERSION} 115Browser/{VERSION} 115wangpan_android/{VERSION}"
            payload["app_ver"] = VERSION
            payload = {"data": rsa_encrypt(json.dumps(payload, ensure_ascii=False).encode()).decode("ascii")}
        try:
            response = self.cloud.http.request("POST" if write else "GET", HOST + path, headers=headers,
                                               **({"data":payload} if write else {"params":payload}),
                                               follow_redirects=False)
            if response.status_code in (405, 429):
                raise Problem("115 暂时限制请求，请稍后手动刷新。")
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError
            if submit and isinstance(data.get("data"), str) and data["data"]:
                try:
                    data["data"] = json.loads(rsa_decrypt(data["data"].encode("ascii")))
                except Exception:
                    if ok(data):
                        raise ValueError from None
        except (httpx.HTTPError, ValueError, TypeError):
            if write:
                raise Problem("115 未返回明确结果，请先刷新任务列表核对，避免重复提交。") from None
            raise Problem("无法读取 115 云下载数据，请稍后刷新或重新扫码。") from None
        if not ok(data) and not (submit and isinstance(data.get("result"), list)):
            raise Problem(failure(data))
        if isinstance(data.get("data"), dict) and "state" in data["data"] and not ok(data["data"]):
            raise Problem(failure(data["data"]))
        return data

    def listing(self, account, page, status, quota):
        self.check(account)
        data = self.request("task_lists", dict(page=page, page_size=30, stat=FILTERS[status]))
        if isinstance(data.get("data"), dict):
            data = dict(data, **data["data"])
        tasks = data.get("tasks")
        if tasks is None and str(data.get("count")) == "0":
            tasks = []
        if not isinstance(tasks, list) or any(not isinstance(t, dict) for t in tasks):
            raise Problem("115 返回的任务列表格式异常。")
        total = int(number(data.get("count"), len(tasks)))
        pages = int(number(data.get("page_count"), math.ceil(total / 30)))
        left, limit = number(data.get("quota")), None
        if quota:
            try:
                info = self.request("get_quota_info", {})
                info = info.get("data") if isinstance(info.get("data"), dict) else info
                left = number(info.get("surplus", info.get("remain", info.get("quota"))), left)
                limit = number(info.get("count", info.get("total")))
                if left is None and limit is not None and number(info.get("used")) is not None:
                    left = max(0, limit - number(info["used"]))
            except Problem:
                pass  # Do not discard a usable task list if quota is unavailable.
        return dict(account=account, rows=[task_row(t) for t in tasks], total=total,
                    page=page, pages=max(1, pages), left=left, limit=limit)

    def destination(self, cid):
        if not cid:
            return dict(cid="", name="115 默认离线目录")
        if cid == "0":
            return dict(cid="0", name="根目录")
        page = self.cloud.listing(cid, limit=1)
        if not page["crumbs"]:
            raise Problem("无法确认保存目录，请重新选择。")
        return dict(cid=cid, name=page["crumbs"][-1]["name"] or "目录 " + cid)

    def save(self, choice):
        self.check(choice.account)
        target = self.destination(choice.cid)
        self.cloud.vault.save("offline:" + choice.account, target)
        return target

    def preview(self, draft):
        self.check(draft.account, True)
        links, duplicates = parse_links(draft.text)
        wanted = draft.wanted
        if wanted is not None or draft.file_count:
            if (not wanted or len(links)!=1 or duplicates or links[0][1]!="magnet"
                    or min(wanted)<0 or max(wanted)>=draft.file_count or len(set(wanted))!=len(wanted)):
                raise Problem("请单独提交种子，选择有效的文件序号。")
        target = self.destination(draft.cid)
        now = monotonic()
        self.drafts = {k:v for k,v in self.drafts.items() if v[0] > now}
        if len(self.drafts) >= 8:
            self.drafts.pop(next(iter(self.drafts)))
        token = secrets.token_urlsafe(24)
        self.drafts[token] = (now+120, draft.account, target, links, wanted)
        return dict(token=token, target=target, duplicates=duplicates, wanted=wanted,
                    rows=[dict(line=line, kind=kind) for line,kind,_ in links])

    def confirm(self, request, source=""):
        self.check(request.account, True)
        draft = self.drafts.pop(request.token, None)
        if not draft or draft[0] <= monotonic() or draft[1] != request.account:
            raise Problem("预览已过期或已提交，请先核对任务列表。")
        _, _, target, links, wanted = draft
        if target != self.destination(target["cid"]):
            raise Problem("保存目录已发生变化，请重新预览。")
        fields = {"wp_path_id":target["cid"]} if target["cid"] else {}
        if wanted is not None:
            code = next(v[9:] for v in parse_qs(urlsplit(links[0][2]).query)["xt"]
                        if v.lower().startswith("urn:btih:"))
            fields.update(info_hash=base64.b32decode(code.upper()).hex() if len(code)==32 else code.lower(),
                          wanted=",".join(map(str,sorted(wanted))))
            action = "add_task_bt"
        elif len(links) == 1:
            fields["url"] = links[0][2]
            action = "add_task_url"
        else:
            fields.update({f"url[{i}]":url for i,(_,_,url) in enumerate(links)})
            action = "add_task_urls"
        submitted_at = int(time())
        data = self.request(action, fields, write=True, submit=True)
        body = data.get("data") or data
        if not isinstance(body, (list,dict)):
            raise Problem("提交结果待核对，请先刷新列表。")
        results = body if isinstance(body, list) else body.get("result", body.get("results"))
        if results is None and body is not data:
            results = data.get("result")
        if len(links) == 1 and not isinstance(results, list):
            results = [body if "state" in body or "code" in body else data]
        if not isinstance(results, list):
            results = []
        by_url = {v["url"]:v for v in results if isinstance(v, dict) and isinstance(v.get("url"), str)}
        rows = []
        for i,(line,_,url) in enumerate(links):
            item = by_url.get(url) if by_url else results[i] if i < len(results) else None
            if not isinstance(item, dict) or not any(k in item for k in ("state","code","info_hash","errcode")):
                status, note = "unknown", "结果待核对，请刷新列表。"
            elif ok(item) or ("state" not in item and "code" not in item and not item.get("errcode") and item.get("info_hash")):
                status, note = "accepted", "已受理"
            else:
                status, note = "failed", failure(item)
            key = str(item.get("info_hash") or "") if isinstance(item,dict) else ""
            if not key and len(links)==1:
                key = str(data.get("info_hash") or fields.get("info_hash") or "")
            rows.append(dict(line=line, status=status, note=note,
                             hash=key if re.fullmatch(r"[A-Za-z0-9_-]{1,128}",key) else ""))
        self.automation.track(rows,source,target["cid"],submitted_at)
        return {"rows":rows}

    def change(self, item):
        self.check(item.account, True)
        fields = {"hash[0]":item.hash, "flag":"0"} if item.action == "remove" else {"info_hash":item.hash}
        self.request(ACTIONS[item.action], fields, write=True)
        if item.action == "remove":
            self.automation.cancel(item.hash)
        return {"submitted":True}


def install_offline(app, auth, run):
    @app.get("/api/offline", dependencies=auth)
    def listing(account: str, page: int = Query(1, ge=1, le=1000000), status: Literal["all","running","done","failed"] = "all",
                quota: bool = False):
        return run(app.state.cloud.offline.listing, account, page, status, quota)

    @app.put("/api/offline/default", dependencies=auth)
    def save(choice: Destination):
        return run(app.state.cloud.offline.save, choice)

    @app.post("/api/offline/preview", dependencies=auth)
    def preview(draft: Draft):
        return run(app.state.cloud.offline.preview, draft)

    @app.post("/api/offline/confirm", dependencies=auth)
    def confirm(request: Confirm):
        return run(app.state.cloud.offline.confirm, request)

    @app.post("/api/offline/action", dependencies=auth)
    def change(item: TaskAction):
        return run(app.state.cloud.offline.change, item)
