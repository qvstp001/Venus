"""MDC-NG Web sessions and a durable queue for single-STRM jobs."""
from pathlib import PurePosixPath
from time import monotonic, time

import httpx

from .pipeline import Problem, linked


class Scraper:
    def __init__(self, http):
        self.http = http
        self.url = self.username = self.password = self.inbox = ""

    def configure(self, opts):
        self.http.cookies.clear()
        self.url = opts["mdc"]
        self.username = opts["mdc_user"]
        self.password = opts["mdc_password"]
        self.inbox = opts["mdc_inbox"]

    def request(self, path, data=None, token=None):
        response = self.http.request("GET" if data is None else "POST", self.url + "/api/" + path,
                                     json=data, headers={"X-CSRF-Token": token} if token else {})
        if response.status_code in (401, 403):
            raise Problem("MDC-NG 登录或授权失败，请检查用户名、密码和反向代理。")
        response.raise_for_status()
        if path == "auth/login":
            return
        body = response.json()
        if not isinstance(body, dict):
            raise Problem("MDC-NG 响应格式不匹配，请检查版本。")
        return body

    def session(self):
        state = self.request("auth/session")
        if not state.get("noAuth") and not state.get("authenticated"):
            if not self.username:
                raise Problem("请填写 MDC-NG 登录信息。")
            self.request("auth/login", dict(username=self.username, password=self.password),
                         state.get("csrfToken"))
            state = self.request("auth/session")
            if not state.get("authenticated"):
                raise Problem("MDC-NG 登录失败。")
        return state["csrfToken"]

    def check(self):
        self.session()
        return self.request("config/common")

    def process(self, db, root, poll=False):
        if not self.url:
            return
        # Pin pending jobs to the exact server and mount used when they were created.
        params = (self.url, self.inbox)
        queued = db.execute("""SELECT rowid, * FROM jobs WHERE status='queued'
            AND mdc_server=? AND mdc_root=? ORDER BY rowid LIMIT 16""", params).fetchall()
        running = db.execute("""SELECT rowid, * FROM jobs WHERE status='scraping'
            AND mdc_server=? AND mdc_root=? ORDER BY checked_at,rowid LIMIT 16""", params).fetchall() if poll else []
        if not (queued or running):
            return
        deadline = monotonic() + 8
        try:
            token = self.session()
            for row in queued:
                if monotonic() > deadline:
                    break
                number = row["rowid"]
                file = root / row["name"]
                # Never submit a replacement, a symlink or a path supplied by an API caller.
                if (not file.is_file() or linked(file) or file.resolve() != file or
                        not file.is_relative_to(root) or file.stat().st_size > 8192 or
                        file.read_text(encoding="utf-8-sig", errors="replace").strip() != row["link"]):
                    db.execute("UPDATE jobs SET status='missing' WHERE rowid=?", (number,))
                    continue
                path = str(PurePosixPath(self.inbox) / row["name"])
                # A timeout/crash after POST leaves an ambiguous result. Require manual retry.
                db.execute("UPDATE jobs SET status='uncertain' WHERE rowid=?", (number,))
                result = self.request("tasks/scrape-file", {"path": path}, token)
                task = result["task_id"]
                if type(task) is not int or task < 1 or result.get("source_path", path) != path:
                    raise ValueError
                db.execute("UPDATE jobs SET status='scraping', mdc_task=? WHERE rowid=?", (task, number))
            for row in running:
                if monotonic() > deadline:
                    break
                db.execute("UPDATE jobs SET checked_at=? WHERE rowid=?", (time(), row["rowid"]))
                try:
                    result = self.request(f"tasks/{row['mdc_task']}")
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code != 404:
                        raise
                    result = {}
                path = str(PurePosixPath(self.inbox) / row["name"])
                if result.get("source_path") != path or result.get("id") != row["mdc_task"]:
                    status = "uncertain"
                elif result.get("status") == -1 or (result.get("end_at") and result.get("error_message")):
                    status = "scrape_failed"
                elif result.get("end_at"):
                    status = "output"
                else:
                    continue
                db.execute("UPDATE jobs SET status=? WHERE rowid=?", (status, row["rowid"]))
        except (httpx.HTTPError, ValueError, TypeError, KeyError, OSError) as exc:
            raise Problem("MDC-NG 提交或查询失败，请检查服务、挂载和任务列表后再重试。") from exc
