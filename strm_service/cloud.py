"""115 user-confirmed QR sessions and a small file-management API."""
import base64
from collections import Counter, deque
from contextlib import closing
from dataclasses import replace
from hashlib import scrypt
import json
import os
from pathlib import PurePosixPath
import re
import secrets
import threading
from urllib.parse import parse_qs, urlsplit
from time import monotonic, time

from cryptography.fernet import Fernet, InvalidToken
import httpx
from p115cipher import rsa_decrypt, rsa_encrypt
from qrcode import QRCode
from qrcode.image.svg import SvgPathImage

from .pipeline import MAX_FILES, Open115, Problem, VIDEO, component, http_url
from .offline import Offline

QR = "https://qrcodeapi.115.com"
WEB = "https://webapi.115.com"
DEVICES = {"os_linux": "Linux", "web": "网页"}


def ident(value, root=True):
    value = str(value)
    if not re.fullmatch(r"0|[1-9][0-9]{0,29}", value) or (value == "0" and not root):
        raise Problem("无效的 115 文件或目录 ID。")
    return value


class Vault:
    """Keep secrets outside the browser and encrypt persisted values in the state volume."""
    def __init__(self, service, key):
        self.db = service.db
        with closing(self.db()) as db:
            db.execute("CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value BLOB)")
            db.execute("INSERT OR IGNORE INTO settings VALUES ('salt',?)", (os.urandom(16),))
            salt = db.execute("SELECT value FROM settings WHERE name='salt'").fetchone()[0]
        derived = scrypt(key.encode(), salt=salt, n=2**15, r=8, p=1, dklen=32, maxmem=67108864)
        self.cipher = Fernet(base64.urlsafe_b64encode(derived))
        self.warning = ""

    def read(self, name):
        with closing(self.db()) as db:
            row = db.execute("SELECT value FROM settings WHERE name=?", (name,)).fetchone()
        if row:
            try:
                return json.loads(self.cipher.decrypt(row[0]))
            except InvalidToken:
                self.warning = "管理口令发生变化或配置损坏，请恢复原口令或重新配置并扫码。"
        return {}

    def save(self, name, obj):
        value = self.cipher.encrypt(json.dumps(obj).encode())
        with closing(self.db()) as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (name, value))


class Cloud(Open115):
    def __init__(self, service, key):
        super().__init__(service.http)
        self.service = service
        self.original = service.cfg
        self.vault = Vault(service, key)
        self.account = self.vault.read("account")
        self.session_generation = 0
        self.offline = Offline(self)
        self.options = self.vault.read("options")
        self.pending = {}
        self.changes = {}
        self.lock = threading.Lock()
        self.sync_running = False
        self.apply(self.options, persist=False)

    def update(self, data):
        if data.pop("account") != self.account.get("id", ""):
            raise Problem("账号已变更，请重新打开系统设置。")
        return self.apply(data)

    def apply(self, data, persist=True):
        old = self.original
        opts = dict(data)
        mode = opts.get("mode", "mount" if old.mount else "cloud")
        if mode == "mount" and not old.mount:
            raise Problem("容器未配置只读来源挂载，请先配置 SOURCE_DIR 和 VENUS_MOUNT。")
        cid = opts.get("cid", old.cid).strip()
        if cid:
            ident(cid, root=False)
        url = opts.get("emby", old.emby).strip().rstrip("/")
        if url and any(c in url for c in "?#"):
            raise Problem("Emby 地址不能包含查询参数。")
        key = opts.get("emby_key", "")
        if not key:
            if url == self.options.get("emby", old.emby):
                key = self.options.get("emby_key", os.getenv("EMBY_API_KEY", ""))
        if url and not key and persist:
            raise Problem("设置或更换 Emby 地址时请填写该服务器的 API 密钥。")
        if not url:
            key = ""
        if key and not re.fullmatch(r"[!-~]+", key):
            raise Problem("请检查 Emby API 密钥格式。")
        opts.update(emby=url, emby_key=key, cid=cid, mode=mode)
        emby_path = opts.get("emby_path", "").strip().replace(chr(92), "/").rstrip("/")
        if emby_path and (not re.match(r"^(?:[a-zA-Z]:)?/", emby_path) or ".." in emby_path.split("/")):
            raise Problem("请填写 Emby 看到的成品目录绝对路径。")
        server = opts.get("mdc", "").strip().rstrip("/")
        inbox = opts.get("mdc_inbox", "").strip() or "/media/inbox"
        user = opts.get("mdc_user", "").strip() if server else ""
        password = opts.get("mdc_password", "") if server else ""
        if server and (not http_url(server) or any(c in server for c in "?#")):
            raise Problem("请填写 MDC-NG 的 HTTP(S) 根地址，不能包含账号或查询参数。")
        if not inbox.startswith("/") or ".." in inbox.split("/") or not inbox.strip("/") or chr(92) in inbox:
            raise Problem("请填写 MDC-NG 容器内的待刮削目录绝对路径。")
        if user and not password and (server, user) == (self.options.get("mdc"), self.options.get("mdc_user")):
            password = self.options.get("mdc_password", "")
        if bool(user) != bool(password):
            raise Problem("请同时填写 MDC-NG 用户名和密码。更换地址或账号时需重新输入密码。")
        opts.update(mdc=server, mdc_user=user, mdc_password=password, mdc_inbox=str(PurePosixPath(inbox)),
                    emby_path=emby_path)
        if not self.account:
            opts["writable"] = False
        dav_key = opts.get("dav_key") or self.options.get("dav_key", "")
        if opts.get("dav"):
            if not self.account or not re.fullmatch(r"[!-~]{16,128}", dav_key):
                raise Problem("请扫码连接 115，并为 WebDAV 单独设置 16 至 128 位可打印 ASCII 口令，不含空格。")
            opts["dav_cid"] = ident(opts.get("dav_cid") or "0")
            opts["dav_key"] = dav_key
            opts["dav_write"] = bool(opts.get("dav_write") and opts.get("writable"))
        else:
            opts.update(dav=False, dav_key="", dav_write=False)
        minutes = opts.get("sync_minutes", 0)
        if minutes and mode == "cloud" and (not cid or not (self.account or os.getenv("VENUS_115_TOKEN"))):
            raise Problem("开启定时增量同步前，请先连接 115 并选择非根扫描目录。")
        same_schedule = all(opts.get(k) == self.options.get(k) for k in ("cid","mode","sync_minutes"))
        due = self.options.get("next_run") if same_schedule else None
        opts["next_run"] = (due or int(time()) + minutes * 60) if minutes else 0
        cfg = replace(old, mount=old.mount if mode == "mount" else None,
                      extensions=frozenset("." + s.strip().lower().lstrip(".") for s in opts.get("extensions", []) if s.strip()),
                      min_mb=opts.get("min_mb", 0), max_mb=opts.get("max_mb", 0),
                      cid=cid if mode == "cloud" else "", base=opts.get("base", old.base).strip().rstrip("/"),
                      emby=url, library_id=opts.get("library_id", old.library_id).strip(),
                      recursive=opts.get("recursive", old.recursive),
                      exclude=frozenset(x.strip().casefold() for x in opts.get("exclude", old.exclude) if x.strip()))
        cfg.validate()
        interval = int(opts.get("poll", os.getenv("VENUS_POLL_SECONDS", "60")))
        if interval and not 10 <= interval <= 86400:
            raise Problem("检查间隔应为 10 至 86400 秒，或填 0 关闭自动检查。")
        if server and not interval:
            raise Problem("主动刮削需要设置自动检查间隔，建议 30 秒。")
        if persist:
            self.vault.save("options", opts)
            if (server, opts["mdc_inbox"]) != (self.options.get("mdc"), self.options.get("mdc_inbox")):
                with closing(self.service.db()) as db:
                    db.execute("UPDATE jobs SET status='waiting' WHERE status IN ('queued','scraping')")
        if self.options.get("writable") and not opts.get("writable"):
            self.offline.automation.disable()
        self.options = opts
        self.review = None
        self.service.cfg = cfg
        self.service.emby_key = key
        self.service.emby_path = emby_path
        self.service.emby_offset = 0
        self.service.scraper.configure(opts)
        self.service.scraper_error = ""
        self.service.plans.clear()
        self.service.samples.clear()
        self.changes.clear()
        self.poll = interval
        return self.settings()

    def settings(self):
        cfg = self.service.cfg
        account = self.account
        return dict(mode=self.options["mode"], cid=self.options["cid"], base=cfg.base,
                    dav=self.options["dav"], dav_cid=self.options.get("dav_cid","0"),
                    dav_write=self.options["dav_write"], has_dav_key=bool(self.options["dav_key"]),
                    sync_minutes=self.options.get("sync_minutes", 0),
                    extensions=sorted(cfg.extensions), min_mb=cfg.min_mb, max_mb=cfg.max_mb,
                    recursive=cfg.recursive, exclude=sorted(cfg.exclude), poll=self.poll,
                    inbox=str(cfg.inbox), library=str(cfg.library), mount=str(self.original.mount or ""),
                    emby=cfg.emby, library_id=cfg.library_id, has_key=bool(self.service.emby_key),
                    emby_path=self.service.emby_path, mdc=self.options["mdc"], mdc_user=self.options["mdc_user"],
                    mdc_inbox=self.options["mdc_inbox"], has_mdc_password=bool(self.options["mdc_password"]),
                    writable=self.writable(), warning=self.vault.warning,
                    offline_dir=self.vault.read("offline:" + account["id"]) if account else {},
                    automation=self.offline.automation.settings(),
                    account=account.get("id", ""), device=DEVICES.get(account.get("device"), ""),
                    token_available=bool(os.getenv("VENUS_115_TOKEN")))

    def libraries(self, address, key):
        url = address.strip().rstrip("/")
        if not http_url(url) or any(c in url for c in "?#"):
            raise Problem("请先填写 Emby API 根地址。")
        if not key and url == self.service.cfg.emby:
            key = self.service.emby_key
        if not key or not re.fullmatch(r"[!-~]+", key):
            raise Problem("请填写该 Emby 服务器的 API 密钥。")
        response = self.http.get(url + "/Library/VirtualFolders", headers={"X-Emby-Token": key})
        response.raise_for_status()
        folders = response.json()
        if not isinstance(folders, list):
            raise Problem("未收到 Emby 媒体库列表，请检查 API 地址。")
        return [dict(id=str(item["ItemId"]), name=item.get("Name") or str(item["ItemId"]),
                     locations=item.get("Locations") or []) for item in folders if item.get("ItemId")]

    def check(self):
        cfg = self.service.cfg
        result = {"待刮削目录": cfg.inbox.is_dir() and os.access(cfg.inbox, os.W_OK),
                  "成品目录": cfg.library.is_dir() and os.access(cfg.library, os.R_OK)}
        if cfg.mount:
            result["来源挂载"] = cfg.mount.is_dir() and os.access(cfg.mount, os.R_OK)
        if self.account:
            self.api("/files/index_info")
            result["115 会话"] = True
        elif not cfg.mount:
            result["115 已连接"] = bool(os.getenv("VENUS_115_TOKEN") and self.get("user/info"))
        if self.service.scraper.url:
            common = self.service.scraper.check()
            result["MDC-NG 登录"] = True
            result["MDC-NG 成品目录独立"] = common.get("target_folder") not in (
                None, "", "/app", self.options["mdc_inbox"])
        if cfg.emby:
            folders = self.libraries(cfg.emby, self.service.emby_key)
            result["Emby 目标库"] = any(x["id"] == cfg.library_id for x in folders)
        return result

    def qr_start(self, device):
        if device not in DEVICES:
            raise Problem("请选择登录端。")
        r = self.http.get(QR + "/api/1.0/web/1.0/token/", headers={"Cache-Control": "no-cache"})
        r.raise_for_status()
        data = r.json().get("data")
        if not data or not data.get("uid") or not data.get("qrcode"):
            raise Problem("115 暂时无法提供二维码，请稍后重试。")
        qr = QRCode(border=4, box_size=7)
        qr.add_data(data["qrcode"])
        image = qr.make_image(image_factory=SvgPathImage).to_string()
        token = secrets.token_urlsafe(24)
        with self.lock:
            self.pending = {token: (monotonic() + 180, device, {k: data[k] for k in ("uid","time","sign")})}
        return {"id": token, "image": "data:image/svg+xml;base64," + base64.b64encode(image).decode()}

    def qr_status(self, token, commit):
        with self.lock:
            pending = self.pending.get(token)
        if not pending or pending[0] <= monotonic():
            return {"status": "expired"}
        expires, device, params = pending
        try:
            r = self.http.get(QR + "/get/status/", params=params, timeout=12)
            r.raise_for_status()
            status = int((r.json().get("data") or {}).get("status", -1))
        except httpx.ReadTimeout:
            return {"status": "waiting"}
        if status in (0, 1):
            return {"status": "scanned" if status else "waiting"}
        if status != 2:
            with self.lock:
                self.pending.pop(token, None)
            return {"status": "cancelled" if status == -2 else "expired"}

        def finish():
            with self.lock:
                if self.pending.pop(token, None) != pending or monotonic() > expires:
                    return {"status": "expired"}
                result = self.http.post(f"{QR}/app/1.0/{device}/1.0/login/qrcode/",
                                        data={"account": params["uid"]})
                result.raise_for_status()
                cookies = (result.json().get("data") or {}).get("cookie") or {}
                if not cookies.get("UID") or not cookies.get("SEID"):
                    raise Problem("115 未授权本次登录，请检查手机提示或重新扫码。")
                uid = ident(str(cookies["UID"]).split("_")[0], root=False)
                session = {k: str(cookies[k]) for k in ("UID", "CID", "SEID", "KID") if cookies.get(k)}
                if any(not re.fullmatch(r"[!-~]+", v) or ";" in v for v in session.values()):
                    raise Problem("登录响应异常。")
                self.set_account({"id": uid, "device": device, "cookies": session})
                return {"status": "connected", "account": uid}
        return commit(finish)

    def set_account(self, account):
        self.offline.drafts.clear()
        changed = self.account and self.account.get("id") != account.get("id")
        if self.options.get("writable") or self.options.get("dav") or changed or (
                self.options.get("sync_minutes") and not self.service.cfg.mount):
            same = self.account and self.account.get("id") == account.get("id")
            opts = dict(self.options, writable=False, dav_write=False, cid="" if changed else self.options["cid"])
            if not same:
                opts.update(dav=False, dav_cid="0")
                if not self.service.cfg.mount:
                    opts["sync_minutes"] = 0
            self.apply(opts)
        self.vault.save("account", account)
        self.session_generation += 1
        self.account = account
        self.review = None
        self.service.plans.clear()
        self.changes.clear()
        self.http.cookies.clear()

    def disconnect(self):
        with self.lock:
            self.pending.clear()
            self.set_account({})
        return self.settings()

    def writable(self):
        return bool(self.account and self.options.get("writable"))

    def api(self, path, *, params=None, form=None, agent="Venus", account=None):
        session = account or self.account
        if not session:
            raise Problem("请先用 115 App 扫码登录。")
        headers = {"Cookie": "; ".join(f"{k}={v}" for k,v in session["cookies"].items()),
                   "User-Agent": agent, "Referer": "https://115.com/"}
        r = self.http.request("POST" if form is not None else "GET", WEB + path,
                              params=params, data=form, headers=headers)
        if r.status_code in (405, 429):
            raise Problem("115 限流，请稍后再操作。")
        r.raise_for_status()
        data = r.json()
        if data.get("state") not in (True, "1"):
            code = str(data.get("errno") or data.get("errNo") or data.get("code") or "")
            if code in ("99", "401", "40101004"):
                raise Problem("115 会话已失效，请重新扫码。")
            raise Problem("115 未接受请求，请核对登录状态、权限和文件名。" +
                          (f" 错误码 {code}" if code.isdecimal() else ""))
        return data

    def get(self, route, params=None, agent="Venus"):
        if not self.account:
            return super().get(route, params, agent)
        if route == "user/info":
            return {"data": {"user_id": self.account["id"]}}
        if route == "ufile/files":
            page = self.listing(str(params["cid"]), "", params["offset"], params["limit"])
            return {"count": page["total"], "data": [
                dict(fn=r["name"], fid=r["id"], fc=0 if r["folder"] else 1, pc=r["pc"], fs=r["size"])
                for r in page["rows"]]}
        raise Problem("不支持的网盘操作。")

    def original_url(self, session, fid, pickcode, agent):
        # Use the maintained 115 protocol library. Never send player credentials upstream.
        payload = json.dumps({"pickcode": pickcode, "user_id": int(session["id"])}).encode()
        headers = {"User-Agent": agent, "Cookie": "; ".join(
            f"{k}={v}" for k, v in session["cookies"].items())}
        r = self.http.post("https://proapi.115.com/app/chrome/downurl", headers=headers,
                           data={"data": rsa_encrypt(payload).decode("ascii")})
        if r.status_code in (405, 429):
            raise Problem("115 限流，请稍后再播放。")
        r.raise_for_status()
        body = r.json()
        if not isinstance(body, dict) or body.get("state") not in (True, "1"):
            raise Problem("115 未授权原文件下载，请检查扫码会话和下载权限。")
        try:
            files = json.loads(rsa_decrypt(body["data"].encode("ascii")))
            info = files[fid]
            url = info["url"]["url"]
            if info.get("pick_code", pickcode) != pickcode or not isinstance(url, str) or not http_url(url):
                raise ValueError
        except Exception:
            raise Problem("115 未返回匹配此文件的原画地址。") from None
        if "3" in parse_qs(urlsplit(url).query).get("f", []):
            raise Problem("此直链要求附带 Cookie，无法安全地通过 302 播放。")
        return url

    def resolve(self, key, pickcode, agent, size=None):
        session = self.account
        if not session:
            return super().resolve(key, pickcode, agent)
        if key.split(":")[1] != session["id"]:
            raise Problem("该视频属于另一个 115 账号。")
        # Historical STRM records predate size tracking. Resolve those like large files.
        if not size or size >= 200 * 1024**2:
            return self.original_url(session, key.split(":")[-1], pickcode, agent)
        data = self.api("/files/download", params={"pickcode": pickcode, "local": 1},
                        agent=agent, account=session)
        url = data.get("file_url") or (data.get("data") or {}).get("file_url")
        if not url or not http_url(url) or "3" in parse_qs(urlsplit(url).query).get("f", []):
            return self.original_url(session, key.split(":")[-1], pickcode, agent)
        return url

    def listing(self, cid, q="", offset=0, limit=50, *, sort="name", asc=True, first=True, kind="all"):
        cid = ident(cid)
        term = q.strip()
        args = dict(cid=cid, limit=limit, offset=offset, aid=1, show_dir=1,
                    format="json", record_open_time=0, strict_cid=1)
        if term:
            args["search_value"] = term
        else:
            order = {"name": "file_name", "size": "file_size", "time": "user_utime", "type": "file_type"}
            args.update(o=order[sort], asc=int(asc), fc_mix=int(not first), cur=1)
            if kind == "folder":
                args.update(nf=1)
            elif kind != "all":
                args.update(type={"video": 4, "subtitle": 16, "audio": 3, "image": 2,
                                  "document": 1, "archive": 5}[kind], show_dir=0)
        body = self.api("/files/search" if term else "/files", params=args)
        data = body.get("data")
        if not isinstance(data, list):
            raise Problem("115 目录响应异常，请稍后重试。")
        path = [] if term else body.get("path") or []
        parents = [ident(node["cid"]) for node in path]
        if parents and parents[-1] != cid:
            raise Problem("115 返回了其他目录，请刷新后重试。")
        rows = []
        for item in data:
            folder = not item.get("fid")
            sha = str(item.get("sha") or item.get("sha1") or "").upper()
            duration = str(item.get("play_long") or "")
            level = str(item.get("vdi") or item.get("definition") or "")
            quality = {"1":"标清","2":"高清","3":"超清","4":"1080P","5":"4K","100":"原画"}.get(level, "")
            rows.append(dict(id=ident(item["cid"] if folder else item["fid"], False),
                             folder=folder, name=item["n"], size=int(item["s"]) if item.get("s") not in (None, "") else None,
                             sha1=sha if re.fullmatch("[0-9A-F]{40}", sha) else "",
                             seconds=int(duration) if re.fullmatch("[0-9]{1,9}", duration) else 0,
                             quality=quality,
                             modified=str(item.get("te") or item.get("t") or ""),
                             video=not folder and PurePosixPath(item["n"]).suffix.lower() in VIDEO,
                             parent=str(item.get("pid" if folder else "cid", "" if term else cid)),
                             pc=item.get("pc") or item.get("pickcode") or ""))
        total = int(body.get("count", offset + len(rows)))
        crumbs = [dict(id=key, name=str(node.get("name") or node.get("n") or ""))
                  for key, node in zip(parents, path) if key != "0"]
        return dict(rows=rows, total=total, parents=parents, crumbs=crumbs)

    def browse(self, query):
        page = self.listing(**query.model_dump())
        for row in page["rows"]:
            row.pop("pc")
        return dict(page, account=self.account["id"])

    def play_video(self, request, agent):
        if not self.account or request.account != self.account["id"]:
            raise Problem("账号已变更，请重新打开网盘。")
        if bool(request.review) == bool(request.query):
            raise Problem("请从文件列表或已完成的检查中选择视频。")
        if request.review:
            state = self.current_review(request.review)
            row = None if state["queue"] else state["files"].get(request.id)
        else:
            rows = self.listing(**request.query.model_dump())["rows"]
            row = next((r for r in rows if r["id"] == request.id), None)
        if not row or not row["video"] or not row["pc"]:
            raise Problem("视频不可用，请刷新列表或重新检查目录。")
        source = f'115:{request.account}:{row["id"]}'
        return {"url": self.resolve(source, row["pc"], agent, row["size"])}

    def quick_preview(self, request):
        if not self.account or request.account != self.account["id"]:
            raise Problem("账号已变更，请重新打开网盘。")
        cfg = self.service.cfg
        if cfg.mount or not cfg.base:
            raise Problem("请先在系统设置选择 115 网盘，并保存 Emby 可访问的播放根地址。")
        if not request.ids:
            return self.service.preview(replace(cfg, cid=ident(request.query.cid, False)))
        # Re-read the same page. Never accept client-supplied filenames or pickcodes.
        rows = self.listing(**request.query.model_dump())["rows"]
        ids = set(request.ids)
        videos = [r for r in rows if r["id"] in ids and r["video"]]
        if len(videos) != len(ids) or any(not r["pc"] or not component(r["name"]) for r in videos):
            raise Problem("视频列表已变化、文件名无效或缺少播放标识，请刷新后重新选择。")
        sources = [(f'115:{request.account}:{r["id"]}', PurePosixPath(r["name"]), r["pc"], r["size"])
                   for r in videos]
        return self.service.preview(cfg, sources)

    def begin_review(self, request):
        if not self.account or request.account != self.account["id"]:
            raise Problem("请先确认当前 115 账号。")
        cid = ident(request.cid, False)
        token = secrets.token_urlsafe(24)
        self.review = dict(token=token, expires=monotonic()+900, recursive=request.recursive,
                           queue=deque([(cid, PurePosixPath(), 0, None)]), seen={cid},
                           files={}, directories={cid: dict(id=cid, path=".", folder=True)},
                           occupied=set(), scanned=0, skipped=0)
        return self.review_step(token)

    def current_review(self, token):
        state = self.review
        if not state or state["token"] != token or state["expires"] <= monotonic():
            raise Problem("目录检查已失效，请重新检查。")
        return state

    def review_step(self, token):
        """Consume at most one 115 page per request, releasing the task lock between pages."""
        state = self.current_review(token)
        queue = state["queue"]
        if not queue:
            raise Problem("本次目录检查已结束。")
        cid, path, offset, previous_total = queue[0]
        page = self.listing(cid, offset=offset, limit=500)
        total, rows = page["total"], page["rows"]
        end = offset + len(rows)
        if (not page["parents"] or end > total or (not rows and end < total)
                or previous_total not in (None, total)):
            raise Problem("目录路径或文件数量发生变化，请重新检查。")
        queue.popleft()
        if end < total:
            queue.appendleft((cid, path, end, total))
        else:
            state["scanned"] += 1
        for row in rows:
            fid, name = row["id"], row["name"]
            if fid in state["seen"] or row["parent"] != cid:
                self.review = None
                raise Problem("目录条目重复或位置已变化，请重新检查。")
            state["seen"].add(fid)
            if len(state["seen"]) > MAX_FILES + 1:
                self.review = None
                raise Problem("条目超过 20000，请选择较小的子目录。")
            if not component(name) or len(str(path / name)) > 3072:
                state["skipped"] += 1
                state["occupied"].add(cid)
                continue
            if row["folder"]:
                if state["recursive"] and name.casefold() not in self.service.cfg.exclude:
                    state["directories"][fid] = dict(id=fid, path=str(path / name), parent=cid, folder=True)
                    queue.append((fid, path / name, 0, None))
                else:
                    state["skipped"] += 1
                    state["occupied"].add(cid)
            else:
                state["occupied"].add(cid)
                state["files"][fid] = dict(row, path=str(path / name))
        state["expires"] = monotonic() + 900
        result = dict(token=token, done=not queue, scanned=state["scanned"],
                      count=len(state["files"]), skipped=state["skipped"], pending=len(queue))
        if not queue:
            files = state["files"].values()
            counts = Counter((r["sha1"], r["size"]) for r in files if r["sha1"] and r["size"] is not None)
            result["rows"] = [dict({k:v for k,v in r.items() if k != "pc"},
                                   copies=counts[(r["sha1"], r["size"])]) for r in files]
            # Parents are inserted before children. Never classify a skipped subtree as empty.
            dirs, occupied = state["directories"], state["occupied"]
            for key, node in reversed(dirs.items()):
                if key in occupied and "parent" in node:
                    occupied.add(node["parent"])
            result["empty"] = [dict(node, outer="parent" not in node or node["parent"] in occupied)
                               for key, node in dirs.items() if key not in occupied]
        return result

    def review_preview(self, token, ids):
        state = self.current_review(token)
        cfg = self.service.cfg
        if state["queue"] or cfg.mount or not cfg.base:
            raise Problem("请完成检查，并在系统设置选择 115 网盘、填写播放根地址。")
        sources = []
        for fid in dict.fromkeys(ids):
            row = state["files"].get(fid)
            if not row or not row["video"] or not row["pc"]:
                raise Problem("选中项不属于本次检查、不是视频或缺少播放标识。")
            sources.append((f'115:{self.account["id"]}:{fid}', PurePosixPath(row["path"]),
                            row["pc"], row["size"]))
        return self.service.preview(cfg, sources)

    def shortcuts(self):
        if not self.account:
            return []
        return self.vault.read("pins:" + self.account["id"]).get("folders", [])

    def pin(self, change):
        if not self.account or self.account["id"] != change.account:
            raise Problem("请刷新账号信息。")
        cid = ident(change.id, False)
        folders = [x for x in self.shortcuts() if x["id"] != cid]
        if change.pinned:
            if len(folders) >= 40:
                raise Problem("常用目录最多 40 个，请先移除不再使用的目录。")
            folders.insert(0, {"id": cid, "name": change.name})
        self.vault.save("pins:" + change.account, {"folders": folders})
        return folders

    def directory(self, cid, forbidden=()):
        items = {}
        offset = 0
        while True:
            page = self.listing(cid, limit=500, offset=offset)
            if cid != "0" and not page["parents"]:
                raise Problem("无法确认目录路径，已取消写入。")
            if set(forbidden).intersection(page["parents"]):
                raise Problem("不能将目录移入其子目录。")
            for row in page["rows"]:
                if row["id"] in items or row["parent"] != cid:
                    raise Problem("目录内容有变化，请重新预览。")
                items[row["id"]] = row
            offset += len(page["rows"])
            if offset >= page["total"]:
                return items
            if not page["rows"] or offset >= 20000:
                raise Problem("目录过大或列表不完整，已取消写入。")

    def check_write(self, request):
        if not self.writable() or self.account.get("id") != request.account:
            raise Problem("账号已变更或未开启网盘写入，请刷新后确认。")
        cid = ident(request.cid)
        items = self.directory(cid)
        ids = [ident(item.id, False) for item in request.items]
        if len(set(ids)) != len(ids):
            raise Problem("选中项重复。")
        for item in request.items:
            if item.id not in items or items[item.id]["name"] != item.name:
                raise Problem("源文件已移动或改名，请刷新列表。")
        op = request.op
        if op == "mkdir":
            if ids:
                raise Problem("新建目录不需要选中文件。")
            changes = [("", request.name.strip())]
            path, form = "/files/add", {"pid": cid, "cname": changes[0][1]}
        else:
            if not ids:
                raise Problem("请先选择要操作的文件。")
            if op == "rename":
                path = "/files/batch_rename"
                changes = [(x.id, x.target.strip()) for x in request.items]
                form = {f"files_new_name[{i}]": new for i, new in changes}
            else:
                dest = ident(request.destination)
                if dest == cid or dest in ids:
                    raise Problem("不能移动到当前目录或所选目录自身。")
                items_at_dest = self.directory(dest, ids)
                path = "/files/move"
                changes = [(i, items[i]["name"]) for i in ids]
                form = {f"fid[{idx}]": i for idx, i in enumerate(ids)}
                form.update(pid=dest, conflict_policy=json.dumps({i: {"action": "keep_both"} for i in ids}))
        taken = {x["name"].casefold() for x in (items_at_dest if op == "move" else items).values()}
        views = []
        for i, new in changes:
            old = items[i]["name"] if i else ""
            if not component(new):
                raise Problem("名称为空、过长或含不允许的字符。")
            if new.casefold() in taken:
                raise Problem(f"目标中已有「{new}」或新名称重复。未发送写入请求。")
            taken.add(new.casefold())
            if op == "rename" and not items[i]["folder"] and (
                    PurePosixPath(old).suffix.lower() != PurePosixPath(new).suffix.lower()):
                raise Problem("重命名需保留原文件扩展名。")
            views.append({"before": old, "after": new})
        return path, form, views

    def moves(self):
        if not self.account:
            return []
        return self.vault.read("moves:" + self.account["id"]).get("rows", [])

    def undo_record(self, token):
        record = next((m for m in self.moves() if m["id"] == token), None)
        if not record or record["status"] != "moved":
            raise Problem("移动已撤销、记录已过期或文件已再次移动。")
        return record

    def plan(self, request, undo=""):
        _, _, rows = self.check_write(request)
        token = secrets.token_urlsafe(20)
        self.changes = {k: v for k, v in self.changes.items() if v[0] > monotonic()}
        if len(self.changes) >= 12:
            self.changes.pop(next(iter(self.changes)))
        self.changes[token] = (monotonic()+120, request, undo)
        return {"id": token, "rows": rows, "op": request.op, "destination": request.destination}

    def execute(self, token):
        expires, req, undo = self.changes.pop(token, (0, None, ""))
        if not req or monotonic() >= expires:
            raise Problem("操作已失效，请重新预览。")
        if undo:
            self.undo_record(undo)
        return self.submit(req, undo=undo)

    def submit(self, req, undo="", origin="Web"):
        path, form, rows = self.check_write(req)
        self.service.plans.clear()
        self.review = None
        self.api(path, form=form)
        if req.op == "move":
            history = self.moves()
            moved = {x.id for x in req.items}
            for record in history:
                if record["id"] == undo:
                    record.update(status="undone", undone_at=int(time()))
                elif record["status"] == "moved" and moved.intersection(x["id"] for x in record["items"]):
                    record["status"] = "superseded"
            if not undo:
                history.insert(0, dict(id=secrets.token_urlsafe(18), at=int(time()), origin=origin,
                                       source=req.cid, destination=req.destination, status="moved",
                                       items=[dict(id=i.id, name=i.name) for i in req.items]))
            self.vault.save("moves:"+req.account, {"rows":history[:50]})
        return {"submitted": len(rows)}
