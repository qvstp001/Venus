"""Venus STRM operator console. Run one process per state directory."""
import asyncio
import os
import secrets
import sqlite3
import threading
from typing import Literal
from contextlib import asynccontextmanager, closing, suppress
from pathlib import Path
from time import time

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Response, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field

from .cloud import Cloud
from .dav import install_dav
from .media import Scraper
from .offline import install_offline
from .automation import install_automation
from .proxy import EmbyProxy, install_proxy
from .pipeline import Config, Pipeline, Problem, MAX_FILES


class Plan(BaseModel):
    id: str
    targets: list[str] | None = None


class Options(BaseModel):
    mode: Literal["cloud", "mount"]
    account: str = ""
    cid: str = ""
    base: str
    recursive: bool
    exclude: list[str]
    extensions: list[str] = Field(default_factory=list, max_length=50)
    min_mb: int = Field(0, ge=0, le=100000000)
    max_mb: int = Field(0, ge=0, le=100000000)
    poll: int
    writable: bool = False
    emby: str = ""
    emby_key: str = ""
    emby_path: str = ""
    mdc: str = ""
    mdc_inbox: str = "/media/inbox"
    mdc_user: str = ""
    mdc_password: str = ""
    library_id: str = ""
    dav: bool = False
    dav_cid: str = "0"
    dav_key: str = ""
    dav_write: bool = False
    sync_minutes: int = Field(0, ge=0, le=10080)


class EmbyConnection(BaseModel):
    address: str
    key: str = ""


class FileView(BaseModel):
    cid: str = "0"
    q: str = Field(default="", max_length=120)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=100)
    sort: Literal["name", "time", "size", "type"] = "name"
    asc: bool = True
    first: bool = True
    kind: Literal["all", "folder", "video", "subtitle", "audio", "image", "document", "archive"] = "all"


class Selection(BaseModel):
    account: str
    query: FileView
    ids: list[str] = Field(max_length=100)


class Playback(BaseModel):
    account: str
    id: str
    query: FileView | None = None
    review: str = ""


class Pin(BaseModel):
    account: str
    id: str
    name: str = Field(min_length=1, max_length=512)
    pinned: bool


class ReviewStart(BaseModel):
    cid: str
    account: str
    recursive: bool = True


class ReviewVideos(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=MAX_FILES)


class FileItem(BaseModel):
    id: str
    name: str
    target: str = ""


class Change(BaseModel):
    op: Literal["mkdir", "rename", "move"]
    account: str
    cid: str
    name: str = ""
    items: list[FileItem] = Field(default_factory=list, max_length=100)
    destination: str = ""


def create_app(config=None, transport=None):
    guard = threading.Lock()
    last_error = ""

    def checked(fn, *args):
        try:
            return fn(*args)
        except Problem as e:
            raise HTTPException(409, str(e)) from None
        except httpx.HTTPStatusError as e:
            raise HTTPException(502, f"上游返回 HTTP {e.response.status_code}，请检查服务及授权。") from None
        except (httpx.HTTPError, KeyError, ValueError, TypeError) as e:
            raise HTTPException(502, f"上游连接或数据格式异常（{type(e).__name__}）。") from None
        except (OSError, sqlite3.Error) as e:
            raise HTTPException(409, f"文件或数据库操作失败（{type(e).__name__}），请检查挂载和权限。") from None

    def run(fn, *args):
        if not guard.acquire(blocking=False):
            raise HTTPException(409, "已有任务运行中，请稍后再试。")
        try:
            return checked(fn, *args)
        finally:
            guard.release()

    def sync():
        nonlocal last_error
        try:
            count = checked(app.state.jobs.reconcile)
            last_error = ""
            return {"notified": count}
        except HTTPException as e:
            last_error = e.detail
            raise

    def schedule_key():
        cloud = app.state.cloud
        return "increment:" + ("mount" if cloud.service.cfg.mount else cloud.account.get("id", "token"))

    def increment(manual=False):
        cloud = app.state.cloud
        due = cloud.options["next_run"]
        if not manual and (not due or due > time()):
            return
        cloud.sync_running = True
        entry = dict(at=int(time()), manual=manual, error="")
        try:
            plan = checked(cloud.service.preview)
            entry.update(filtered=plan["filtered"], tracked=plan["counts"].get("tracked",0),
                         conflicts=plan["counts"].get("conflict",0))
            entry.update(checked(cloud.service.publish, plan["id"]))
        except HTTPException as exc:
            entry["error"] = exc.detail
            raise
        finally:
            cloud.sync_running = False
            minutes = cloud.options.get("sync_minutes",0)
            if minutes:
                cloud.options["next_run"] = int(time()) + minutes * 60
                cloud.vault.save("options", cloud.options)
            key = schedule_key()
            history = cloud.vault.read(key).get("rows", [])
            cloud.vault.save(key, {"rows": [entry] + history[:29]})
        return entry

    async def monitor():
        next_check = 0
        downloads_due = time() + 15
        wake = app.state.wake
        while True:
            cloud = app.state.cloud
            if not next_check and cloud.poll:
                next_check = time() + cloud.poll
            due = cloud.options["next_run"]
            deadlines = [d for d in (due, next_check) if d]
            if cloud.writable():
                deadlines.append(downloads_due)
            timeout = max(0.1, min(deadlines)-time()) if deadlines else None
            try:
                await asyncio.wait_for(wake.wait(), timeout=timeout)
                wake.clear()
                next_check = 0
            except TimeoutError:
                if cloud.writable() and time() >= downloads_due:
                    downloads_due = time()+30
                    with suppress(HTTPException):
                        await asyncio.to_thread(run, cloud.offline.automation.poll)
                if next_check and time() >= next_check:
                    with suppress(HTTPException):
                        await asyncio.to_thread(run, sync)
                    next_check = 0
                if due and time() >= due:
                    with suppress(HTTPException):
                        await asyncio.to_thread(run, increment)
                    if cloud.options["next_run"] == due:
                        await asyncio.sleep(3)

    @asynccontextmanager
    async def lifespan(app):
        key = os.environ.get("VENUS_ADMIN_KEY", "")
        if len(key) < 16 or not key.isascii():
            raise Problem("请设置至少 16 位 ASCII 管理口令 VENUS_ADMIN_KEY。")
        app.state.key = key
        app.state.wake = asyncio.Event()
        app.state.loop = asyncio.get_running_loop()
        with (httpx.Client(timeout=20, transport=transport, trust_env=False) as client,
              httpx.Client(timeout=8, transport=transport, trust_env=False) as mdc_client):
            app.state.jobs = Pipeline(config or Config.load(), client)
            app.state.jobs.scraper = Scraper(mdc_client)
            app.state.cloud = Cloud(app.state.jobs, key)
            app.state.jobs.drive = app.state.cloud
            app.state.proxy = EmbyProxy(app.state.cloud, transport)
            task = asyncio.create_task(monitor())
            try:
                yield
            finally:
                if task:
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        return JSONResponse({"detail": "参数无效，请检查输入和所选文件数量。"}, status_code=422)

    def admin(response: Response, authorization: str = Header(default="")):
        response.headers["Cache-Control"] = "no-store"
        if not secrets.compare_digest(authorization.encode(), ("Bearer " + app.state.key).encode()):
            raise HTTPException(401, "管理口令无效。")

    auth = [Depends(admin)]

    @app.get("/")
    def home():
        return FileResponse(Path(__file__).with_name("index.html"),
                            headers={"X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer"})

    @app.get("/console.js")
    def javascript():
        return FileResponse(Path(__file__).with_name("console.js"), media_type="text/javascript")

    @app.get("/console.css")
    def styles():
        return FileResponse(Path(__file__).with_name("console.css"), media_type="text/css")

    @app.get("/tools.js")
    def tools_script():
        return FileResponse(Path(__file__).with_name("tools.js"), media_type="text/javascript")

    @app.get("/offline.js")
    def offline_script():
        return FileResponse(Path(__file__).with_name("offline.js"), media_type="text/javascript")

    @app.get("/automation.js")
    def automation_script():
        return FileResponse(Path(__file__).with_name("automation.js"), media_type="text/javascript")

    @app.get("/torrent.js")
    def torrent_script():
        return FileResponse(Path(__file__).with_name("torrent.js"), media_type="text/javascript")

    @app.get("/api/settings", dependencies=auth)
    def settings():
        return app.state.cloud.settings()

    @app.put("/api/settings", dependencies=auth)
    def save_settings(options: Options):
        nonlocal last_error
        if options.dav_key == app.state.key:
            raise HTTPException(409, "WebDAV 必须使用独立口令。")
        if options.mdc_password == app.state.key:
            raise HTTPException(409, "MDC-NG 必须使用独立口令。")
        result = run(app.state.cloud.update, options.model_dump())
        last_error = ""
        app.state.loop.call_soon_threadsafe(app.state.wake.set)
        return result

    @app.post("/api/emby/libraries", dependencies=auth)
    def libraries(connection: EmbyConnection):
        if connection.key == app.state.key:
            raise HTTPException(409, "请使用独立的 Emby API 密钥。")
        return run(app.state.cloud.libraries, connection.address, connection.key)

    @app.post("/api/check", dependencies=auth)
    def check():
        return run(app.state.cloud.check)

    @app.post("/api/qr/start/{device}", dependencies=auth)
    def start(device: str):
        return checked(app.state.cloud.qr_start, device)

    @app.post("/api/qr/status/{token}", dependencies=auth)
    def status(token: str):
        return checked(app.state.cloud.qr_status, token, run)

    @app.post("/api/qr/cancel/{token}", dependencies=auth)
    def cancel(token: str):
        cloud = app.state.cloud
        with cloud.lock:
            cloud.pending.pop(token, None)
        return {"status": "cancelled"}

    @app.post("/api/disconnect", dependencies=auth)
    def disconnect():
        return run(app.state.cloud.disconnect)

    @app.get("/api/files", dependencies=auth)
    def files(view: FileView = Query()):
        return run(app.state.cloud.browse, view)

    @app.post("/api/files/strm", dependencies=auth)
    def quick_preview(selection: Selection):
        return run(app.state.cloud.quick_preview, selection)

    @app.post("/api/files/play", dependencies=auth)
    def play_video(selection: Playback, user_agent: str = Header(default="Venus")):
        return run(app.state.cloud.play_video, selection, user_agent)

    @app.get("/api/pins", dependencies=auth)
    def pins():
        return run(app.state.cloud.shortcuts)

    @app.post("/api/review", dependencies=auth)
    def review_start(request: ReviewStart):
        return run(app.state.cloud.begin_review, request)

    @app.post("/api/review/{token}/next", dependencies=auth)
    def review_next(token: str):
        return run(app.state.cloud.review_step, token)

    @app.post("/api/review/{token}/strm", dependencies=auth)
    def review_strm(token: str, request: ReviewVideos):
        return run(app.state.cloud.review_preview, token, request.ids)

    @app.put("/api/pins", dependencies=auth)
    def pin(change: Pin):
        return run(app.state.cloud.pin, change)

    @app.post("/api/files/preview", dependencies=auth)
    def file_preview(change: Change):
        return run(app.state.cloud.plan, change)

    @app.get("/api/moves", dependencies=auth)
    def moves():
        return run(app.state.cloud.moves)

    @app.post("/api/moves/{token}/undo", dependencies=auth)
    def undo_move(token: str):
        def preview_reverse():
            cloud = app.state.cloud
            record = cloud.undo_record(token)
            reverse = Change(op="move", account=cloud.account["id"], cid=record["destination"],
                             destination=record["source"], items=record["items"])
            return cloud.plan(reverse, undo=token)
        return run(preview_reverse)

    @app.post("/api/files/confirm/{token}", dependencies=auth)
    def file_confirm(token: str):
        return run(app.state.cloud.execute, token)

    @app.get("/api/jobs", dependencies=auth)
    def jobs():
        service = app.state.jobs
        with closing(service.db()) as db:
            rows = db.execute("""SELECT rowid AS id, name, status, result, mdc_task, emby_item
                                  FROM jobs ORDER BY rowid DESC""")
            return {"jobs": [dict(r) for r in rows], "error": last_error or service.scraper_error,
                    "mdc": bool(service.scraper.url), "verify": bool(service.emby_path),
                    "source": "只读挂载" if service.cfg.mount else (
                        "115 网盘" if app.state.cloud.account else "115 开放平台"
                        if os.getenv("VENUS_115_TOKEN") else "未连接 115"),
                    "emby": service.cfg.library_id if service.cfg.emby else "",
                    "inbox": str(service.cfg.inbox), "library": str(service.cfg.library)}

    @app.post("/api/preview", dependencies=auth)
    def preview():
        return run(app.state.jobs.preview)

    @app.post("/api/publish", dependencies=auth)
    def publish(plan: Plan):
        if plan.targets is not None and len(plan.targets) > MAX_FILES:
            raise HTTPException(400, "所选文件数量超出上限。")
        return run(app.state.jobs.publish, plan.id, plan.targets)

    @app.post("/api/reconcile", dependencies=auth)
    def reconcile():
        return run(sync)

    @app.get("/api/increment", dependencies=auth)
    def sync_status():
        cloud = app.state.cloud
        return dict(minutes=cloud.options.get("sync_minutes",0), due=cloud.options["next_run"],
                    running=cloud.sync_running, rows=cloud.vault.read(schedule_key()).get("rows", []))

    @app.post("/api/increment", dependencies=auth)
    def run_now():
        return run(increment, True)

    @app.post("/api/scrape/{number}", dependencies=auth)
    def scrape(number: int):
        run(app.state.jobs.resubmit, number)
        return {"queued": True}

    @app.post("/api/retry/{number}", dependencies=auth)
    def retry(number: int):
        run(app.state.jobs.retry, number)
        return {"written": 1}

    @app.api_route("/play/{secret}/{filename}", methods=["GET", "HEAD"])
    def play(secret: str, filename: str, user_agent: str = Header(default="Venus")):
        service = app.state.jobs
        with closing(service.db()) as db:
            row = db.execute("SELECT source, pc, size FROM jobs WHERE secret=? AND pc!=''", (secret,)).fetchone()
        if not row or not (service.cfg.cid or app.state.cloud.account):
            raise HTTPException(404)
        target = checked(service.drive.resolve, row["source"], row["pc"], user_agent, row["size"])
        return RedirectResponse(target, status_code=302, headers={
            "Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer",
        })

    def dav_request(fn, *args):
        # Clients commonly send simultaneous PROPFIND / HEAD requests. Queue these
        # briefly instead of reporting a file conflict when the drive is in use.
        if not guard.acquire(timeout=10):
            raise HTTPException(503, "网盘繁忙，请稍后重试。",headers={"Retry-After":"5"})
        try:
            return checked(fn, *args)
        finally:
            guard.release()

    install_dav(app, dav_request, Change)
    install_offline(app, auth, run)
    install_automation(app, auth, run)
    install_proxy(app, auth)
    return app


app = create_app()
