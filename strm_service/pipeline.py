"""Read-only source discovery and the local STRM -> MDC-NG -> Emby pipeline."""
import os
import re
import secrets
import sqlite3
import time
from collections import Counter, deque
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from time import monotonic as clock
from urllib.parse import quote, urlsplit
from xml.etree import ElementTree as ET

import httpx

VIDEO = {".avi", ".mkv", ".mov", ".mp4", ".m4v", ".wmv", ".ts", ".m2ts", ".flv", ".webm"}
MAX_FILES = 20000
PLAN_TTL = 15 * 60
MAX_PLANS = 12


class Problem(Exception):
    """Only messages safe to display to the operator."""


def http_url(url):
    u = urlsplit(url)
    return (u.scheme in ("http", "https") and u.hostname and not u.username
            and not u.password and not any(c.isspace() for c in url))


def component(value):
    # Same validation on Linux and Windows so the share remains portable.
    return (value and len(value.encode("utf-8")) <= 240 and not value.endswith((" ", "."))
            and not re.search(r'[\x00-\x1f<>:"/\\|?*]', value)
            and not re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)", value.split(".")[0]))


def linked(path):
    return path.is_symlink() or path.is_junction()


@dataclass(frozen=True)
class Config:
    inbox: Path
    library: Path
    state: Path
    mount: Path | None
    cid: str
    base: str
    emby: str
    library_id: str
    exclude: frozenset
    recursive: bool
    extensions: frozenset = frozenset()
    min_mb: int = 0
    max_mb: int = 0

    def accepts(self, path, size):
        if self.extensions and path.suffix.lower() not in self.extensions:
            return False
        if size is None:
            return not (self.min_mb or self.max_mb)
        return size >= self.min_mb * 1048576 and (not self.max_mb or size <= self.max_mb * 1048576)

    @classmethod
    def load(cls):
        env = os.environ

        def folder(name):
            value = env.get(name, "")
            if not value or not Path(value).is_absolute():
                raise Problem(f"{name} 必须指向绝对路径。")
            return Path(value).resolve()

        return cls(folder("VENUS_INBOX"), folder("VENUS_LIBRARY"), folder("VENUS_STATE"),
                   folder("VENUS_MOUNT") if env.get("VENUS_MOUNT") else None,
                   env.get("VENUS_CID", ""), env.get("VENUS_PLAY_BASE", "").rstrip("/"),
                   env.get("EMBY_URL", "").rstrip("/"), env.get("EMBY_LIBRARY_ID", ""),
                   frozenset(x.strip().casefold() for x in env.get("VENUS_EXCLUDE", "爱葵").split("|")),
                   env.get("VENUS_RECURSIVE", "0") == "1")

    def validate(self):
        if self.extensions - VIDEO:
            raise Problem("文件后缀应为支持的视频格式，例如 mkv、mp4。")
        if self.max_mb and self.max_mb < self.min_mb:
            raise Problem("最大文件大小不能小于最小值。")
        if self.cid and self.mount:
            raise Problem("只能选择一种扫描来源。")
        if self.cid and (not re.fullmatch(r"[1-9][0-9]*", self.cid) or not http_url(self.base)):
            raise Problem("115 模式需指定非根目录 ID 和 Emby 可访问的 Venus URL。")
        if (not self.base and (self.cid or self.mount)) or any(c in self.base for c in "\r\n?#"):
            raise Problem("播放根地址不合法。")
        if self.base and not http_url(self.base) and not (self.mount and (
                PurePosixPath(self.base).is_absolute() or PureWindowsPath(self.base).is_absolute())):
            raise Problem("挂载模式的播放根需为绝对路径或 HTTP(S) 地址。")
        if self.emby and (not http_url(self.emby) or not re.fullmatch(r"[a-zA-Z0-9_-]+", self.library_id)):
            raise Problem("请检查 Emby API 根地址和目标媒体库 ID。")
        roots = [self.inbox, self.library, self.state]
        if self.mount:
            roots.append(self.mount)
        for a in roots:
            if not a.is_absolute() or a == Path(a.anchor) or any(a in b.parents for b in roots):
                raise Problem("来源、待刮削、成品和状态目录必须独立，不能相互嵌套或使用磁盘根目录。")
        if len(set(roots)) != len(roots):
            raise Problem("不能共用目录。")


class Open115:
    """Only list, identify the account and resolve playback at request time."""

    def __init__(self, http):
        self.http = http

    def get(self, route, params=None, agent="Venus"):
        token = os.getenv("VENUS_115_TOKEN")
        if not token:
            raise Problem("缺少 115 开放平台访问令牌。")
        response = self.http.get("https://proapi.115.com/open/" + route, params=params,
                                 headers={"Authorization": "Bearer " + token, "User-Agent": agent})
        response.raise_for_status()
        body = response.json()
        if not body.get("state") or "data" not in body:
            raise Problem("115 请求未成功，请检查授权、账号权限及限流状态。")
        return body

    def walk(self, cfg):
        uid = str(self.get("user/info")["data"]["user_id"])
        queue = deque([(cfg.cid, PurePosixPath())])
        seen = set()
        while queue:
            cid, parent = queue.popleft()
            if cid in seen:
                continue
            seen.add(cid)
            offset = 0
            while True:
                params = dict(cid=cid, limit=200, offset=offset, show_dir=1, record_open_time=0)
                body = self.get("ufile/files", params)
                rows = body["data"]
                if not rows:
                    break
                for row in rows:
                    name, fid = row["fn"], str(row["fid"])
                    if not component(name):
                        raise Problem("源目录有不安全或过长的路径，请先核对名称。")
                    if str(row["fc"]) == "0":
                        if cfg.recursive and name.casefold() not in cfg.exclude:
                            queue.append((fid, parent / name))
                    elif PurePosixPath(name).suffix.lower() in VIDEO:
                        if not row.get("pc"):
                            raise Problem("115 未返回视频的 pickcode，请检查目录权限。")
                        size = row.get("fs", row.get("s", row.get("file_size")))
                        yield f"115:{uid}:{fid}", parent / name, row["pc"], int(size) if size is not None else None
                offset += len(rows)
                if offset >= int(body["count"]):
                    break
                time.sleep(0.25)
            time.sleep(0.25)

    def resolve(self, key, pickcode, agent, size=None):
        info = self.get("video/play", {"pick_code": pickcode, "local": 1}, agent)["data"]
        target = info.get("download_url", "")
        if str(info.get("file_id")) != key.split(":")[-1] or not http_url(target):
            raise Problem("115 未返回该文件的有效原画地址。")
        return target


def mounted(cfg):
    if not cfg.mount.is_dir():
        raise Problem("未找到只读挂载源，请检查挂载状态。")

    def fail(err):
        raise err

    for root, dirs, files in cfg.mount.walk(on_error=fail):
        dirs[:] = sorted(d for d in dirs if cfg.recursive and d.casefold() not in cfg.exclude
                         and not linked(root / d))
        for name in sorted(files):
            path = root / name
            if path.suffix.lower() not in VIDEO or linked(path) or not path.is_file():
                continue
            rel = PurePosixPath(*path.relative_to(cfg.mount).parts)
            if not all(component(x) for x in rel.parts):
                raise Problem("挂载目录含不安全或过长的名称。")
            yield f"mount:{cfg.mount}:{rel}", rel, "", path.stat().st_size


def playback(cfg, rel, secret):
    if not cfg.mount:
        return f"{cfg.base}/play/{secret}/video{rel.suffix.lower()}"
    if http_url(cfg.base):
        return cfg.base + "/" + quote(str(rel), safe="/")
    kind = PureWindowsPath if PureWindowsPath(cfg.base).is_absolute() else PurePosixPath
    return str(kind(cfg.base).joinpath(*rel.parts))


def ready(path):
    choices = [path.with_suffix(".nfo")]
    # Only share a directory NFO across parts of the same title.
    def title(file):
        return re.sub(r"(?i)[._ -]cd\d+$", "", file.stem).casefold()

    if all(title(file) == title(path) for file in path.parent.glob("*.strm")):
        choices.append(path.with_name("movie.nfo"))
    for nfo in choices:
        if linked(nfo) or not nfo.is_file() or not 0 < nfo.stat().st_size <= 4_000_000:
            continue
        try:
            xml = nfo.read_bytes()
            if b"<!DOCTYPE" in xml.upper():
                continue
            if ET.fromstring(xml).tag in ("movie", "episodedetails", "musicvideo"):
                return (path.stat().st_mtime_ns, nfo.stat().st_mtime_ns, len(xml))
        except (ET.ParseError, ValueError, LookupError):
            continue
    return None


class Pipeline:
    def __init__(self, cfg, http):
        cfg.validate()
        self.cfg, self.http, self.drive = cfg, http, Open115(http)
        self.emby_key = os.getenv("EMBY_API_KEY", "")
        self.emby_path = ""
        self.emby_offset = 0
        self.scraper = None
        self.scraper_error = ""
        cfg.state.mkdir(parents=True, exist_ok=True)
        self.plans = {}
        self.samples = {}
        with closing(self.db()) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                source TEXT PRIMARY KEY, name TEXT, slot TEXT UNIQUE, link TEXT UNIQUE,
                secret TEXT UNIQUE, pc TEXT, status TEXT, result TEXT DEFAULT '')""")
            columns = {r["name"] for r in db.execute("PRAGMA table_info(jobs)")}
            for name, spec in dict(size="INTEGER", mdc_server="TEXT", mdc_root="TEXT", mdc_task="INTEGER",
                                   checked_at="REAL DEFAULT 0", emby_item="TEXT", emby_target="TEXT").items():
                if name not in columns:
                    db.execute(f"ALTER TABLE jobs ADD COLUMN {name} {spec}")

    def db(self):
        db = sqlite3.connect(self.cfg.state / "venus.sqlite", isolation_level=None)
        db.row_factory = sqlite3.Row
        return db

    def preview(self, cfg=None, sources=None):
        cfg = cfg or self.cfg
        if sources is None and not cfg.mount and not cfg.cid:
            raise Problem("请先登录 115，在网盘中打开子目录并设为扫描目录。")
        if sources is None:
            sources = mounted(cfg) if cfg.mount else self.drive.walk(cfg)
        rows = []
        filtered = 0
        for key, rel, pc, size in sources:
            if not cfg.accepts(rel, size):
                filtered += 1
                continue
            if len(rows) >= MAX_FILES:
                raise Problem("单次视频数量超过 20000，请缩小扫描范围。")
            out = str(rel.with_suffix(".strm"))
            rows.append((key, out, pc, rel, size))
        counts = Counter(row[1].casefold() for row in rows)
        plan, view = [], []
        with closing(self.db()) as db:
            known = {r["source"]: r for r in db.execute("SELECT * FROM jobs")}
            occupied = {r["slot"] for r in known.values()}
        for key, name, pc, rel, size in rows:
            slot = name.casefold()
            previous = known.get(key)
            if previous is not None:
                action = "tracked"
            elif counts[slot] > 1 or slot in occupied or (cfg.inbox / name).exists():
                action = "conflict"
            else:
                action = "create"
                token = secrets.token_urlsafe(32)
                plan.append((key, name, slot, playback(cfg, rel, token), token, pc, size))
            view.append(dict(name=str(rel), target=previous["name"] if previous else name, action=action))
        now = clock()
        self.plans = {k: v for k, v in self.plans.items() if v[0] > now}
        if len(self.plans) >= MAX_PLANS:
            self.plans.pop(next(iter(self.plans)))
        plan_id = secrets.token_urlsafe(18)
        self.plans[plan_id] = (now + PLAN_TTL, plan)
        return {"id": plan_id, "rows": view, "selection": True, "filtered": filtered,
                "counts": Counter(r["action"] for r in view)}

    def write(self, name, link):
        root = self.cfg.inbox
        if not root.is_dir() or linked(root) or root.resolve() != root:
            raise Problem("待刮削目录未挂载。")
        path = root / name
        if not path.resolve().is_relative_to(root) or any(
                linked(p) for p in [path, *path.parents] if p.is_relative_to(root)):
            raise Problem("输出路径含链接或越界。")
        path.parent.mkdir(parents=True, exist_ok=True)
        # Exclusive creation prevents replacing a file created after the preview.
        with path.open("x", encoding="utf-8", newline="\n") as f:
            f.write(link + "\n")

    def publish(self, plan_id, targets=None):
        expires, plan = self.plans.get(plan_id, (0, None))
        if plan is None or expires <= clock():
            self.plans.pop(plan_id, None)
            raise Problem("预览已失效，请重新扫描。")
        if targets is not None:
            selected = set(targets)
            if not selected or not selected.issubset(entry[1] for entry in plan):
                raise Problem("请选择本次预览中的可生成文件。")
            plan = [entry for entry in plan if entry[1] in selected]
        del self.plans[plan_id]
        done = failed = skipped = 0
        with closing(self.db()) as db:
            for entry in plan:
                try:
                    db.execute("INSERT INTO jobs(source,name,slot,link,secret,pc,size,status) "
                               "VALUES (?,?,?,?,?,?,?,'error')", entry)
                except sqlite3.IntegrityError:
                    # Another client may have registered the same file since preview.
                    skipped += 1
                    continue
                try:
                    self.write(entry[1], entry[3])
                except (OSError, Problem):
                    failed += 1
                    continue
                self.enqueue(db, entry[0])
                done += 1
            if done:
                self.dispatch(db)
        return dict(written=done, failed=failed, skipped=skipped)

    def enqueue(self, db, source):
        if self.scraper and self.scraper.url:
            db.execute("""UPDATE jobs SET status='queued', mdc_server=?,mdc_root=?,mdc_task=NULL,
                          checked_at=0 WHERE source=?""", (self.scraper.url, self.scraper.inbox, source))
        else:
            db.execute("UPDATE jobs SET status='waiting' WHERE source=?", (source,))

    def dispatch(self, db, poll=False):
        if self.scraper:
            try:
                self.scraper.process(db, self.cfg.inbox, poll)
                if poll:
                    self.scraper_error = ""
            except Problem as exc:
                self.scraper_error = str(exc)

    def resubmit(self, number):
        if not self.scraper or not self.scraper.url:
            raise Problem("请先设置 MDC-NG 服务地址。")
        with closing(self.db()) as db:
            row = db.execute("SELECT * FROM jobs WHERE rowid=?", (number,)).fetchone()
            if not row or row["status"] not in ("waiting", "uncertain", "missing", "scrape_failed"):
                raise Problem("任务状态已变化，请刷新。")
            self.enqueue(db, row["source"])
            self.dispatch(db)

    def notify(self):
        key = self.emby_key
        if not key:
            raise Problem("缺少 EMBY_API_KEY，已保留待通知任务。")
        response = self.http.post(f"{self.cfg.emby}/Items/{self.cfg.library_id}/Refresh",
                                  headers={"X-Emby-Token": key}, json={},
                                  params=dict(Recursive="true", MetadataRefreshMode="Default",
                                              ImageRefreshMode="Default", ReplaceAllImages="false",
                                              ReplaceAllMetadata="false"))
        response.raise_for_status()

    def emby_target(self):
        return self.cfg.emby + "/Items/" + self.cfg.library_id

    def verify_emby(self, db):
        if not self.emby_path or not self.cfg.emby:
            return
        target = self.emby_target()
        pending = {self.emby_path + "/" + row["result"]: row["rowid"] for row in db.execute(
            "SELECT rowid,result FROM jobs WHERE status='sent' AND emby_target=?", (target,))}
        if not pending:
            self.emby_offset = 0
            return
        # Walk a bounded page per check, even when thousands of files were submitted together.
        r = self.http.get(self.cfg.emby + "/Items", headers={"X-Emby-Token": self.emby_key},
                          params=dict(ParentId=self.cfg.library_id, Recursive="true", Fields="Path",
                                      StartIndex=self.emby_offset, Limit=500, SortBy="SortName,Id"))
        r.raise_for_status()
        body = r.json()
        items = body["Items"]
        for item in items:
            path = (item.get("Path") or "").replace(chr(92), "/")
            if path in pending and item.get("Id"):
                db.execute("UPDATE jobs SET status='indexed',emby_item=? WHERE rowid=?",
                           (str(item["Id"]), pending[path]))
        self.emby_offset += len(items)
        if not items or self.emby_offset >= int(body["TotalRecordCount"]):
            self.emby_offset = 0

    def reconcile(self):
        with closing(self.db()) as db:
            pending = {r["link"]: r for r in db.execute("SELECT * FROM jobs WHERE status NOT IN ('sent','indexed')")}
            if not pending:
                self.samples.clear()
                self.verify_emby(db)
                return 0
            root = self.cfg.library
            if not root.is_dir():
                raise Problem("成品目录未挂载。")
            found = {}
            for path in root.rglob("*.strm"):
                if linked(path) or not path.is_file() or not path.resolve().is_relative_to(root):
                    continue
                if path.stat().st_size > 8192:
                    continue
                link = path.read_text(encoding="utf-8-sig", errors="replace").strip()
                if link in pending:
                    found[link] = path if link not in found else None

            batch, samples = [], {}
            now = clock()
            for link, row in pending.items():
                status, result = row["status"], ""
                if link in found:
                    path = found[link]
                    if path is None:
                        status = "duplicate"
                    else:
                        result = str(path.relative_to(root))
                        stamp = ready(path)
                        status = "nfo"
                        if stamp:
                            old = self.samples.get(link)
                            marker = (result, stamp)
                            since = old[1] if old and old[0] == marker else now
                            samples[link] = marker, since
                            status = "settling"
                            if now - since >= 3:
                                status = "ready"
                                batch.append((self.emby_target(), link))
                elif status in ("duplicate", "nfo", "settling", "ready"):
                    status = "waiting"
                if (status, result) != (row["status"], row["result"]):
                    db.execute("UPDATE jobs SET status=?,result=? WHERE link=?", (status, result, link))
            self.samples = samples
            self.dispatch(db, poll=True)
            if batch and self.cfg.emby:
                self.notify()
                db.executemany("UPDATE jobs SET status='sent',emby_target=? WHERE link=?", batch)
                return len(batch)
            self.verify_emby(db)
            return 0

    def retry(self, number):
        with closing(self.db()) as db:
            row = db.execute("SELECT * FROM jobs WHERE rowid=? AND status='error'", (number,)).fetchone()
            if not row:
                raise Problem("该任务不处于写入失败状态。")
            self.write(row["name"], row["link"])
            self.enqueue(db, row["source"])
            self.dispatch(db)
