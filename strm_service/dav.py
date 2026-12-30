"""WebDAV view of a single 115 subtree. Never exposes any container paths."""
import base64
from datetime import datetime
from email.utils import formatdate
from mimetypes import guess_type
import re
import secrets
from urllib.parse import quote, unquote, urlsplit
from xml.etree import ElementTree as ET

import httpx
from fastapi import HTTPException, Request, Response
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.responses import StreamingResponse

from .pipeline import component

D = "{DAV:}"
ET.register_namespace("D", "DAV:")
METHODS = ["OPTIONS", "PROPFIND", "HEAD", "GET", "MKCOL", "MOVE"]


def authenticate(cloud, header):
    opts = cloud.options
    if not opts["dav"] or not cloud.account or not opts["dav_key"]:
        raise HTTPException(404)
    expected = base64.b64encode(("venus:" + opts["dav_key"]).encode())
    scheme, _, encoded = header.partition(" ")
    if scheme.lower() != "basic" or not secrets.compare_digest(encoded.encode(), expected):
        raise HTTPException(401, headers={"WWW-Authenticate": 'Basic realm="Venus WebDAV"'})
    return opts["dav_write"] and cloud.writable()


def path_parts(raw):
    if raw in ("/dav", "/dav/"):
        return []
    if not raw.startswith("/dav/") or re.search(r"%(?:2f|5c)", raw, re.I):
        raise HTTPException(403)
    try:
        parts = [unquote(x, errors="strict") for x in raw[5:].removesuffix("/").split("/")]
    except UnicodeError:
        raise HTTPException(400) from None
    if len(parts) > 128 or not all(component(x) and x == x.strip() for x in parts):
        raise HTTPException(400)
    return parts


def child(cloud, parent, name):
    if not parent["folder"]:
        raise HTTPException(409)
    matches = [r for r in cloud.directory(parent["id"]).values() if r["name"] == name]
    if not matches:
        raise HTTPException(404)
    if len(matches) != 1:
        raise HTTPException(409, "115 中存在多个同名项，请先在文件管理中整理。")
    return matches[0]


def locate(cloud, parts):
    row = dict(id=cloud.options["dav_cid"], folder=True, name="115", modified="")
    for name in parts:
        row = child(cloud, row, name)
    return row


def modified(row):
    raw = row.get("modified", "")
    try:
        ts = int(raw) if raw.isdecimal() else datetime.fromisoformat(raw).timestamp()
        return formatdate(ts/1000 if ts > 1e12 else ts, usegmt=True)
    except (ValueError, OverflowError, OSError):
        return None


def media_type(row):
    return "httpd/unix-directory" if row["folder"] else guess_type(row["name"])[0] or "application/octet-stream"


def etag(row):
    return '"%s-%s-%s"' % (row["id"], row.get("size") or 0, re.sub(r"\D", "", row["modified"]))


def properties(body):
    if not body.strip():
        return "allprop", []
    try:
        text = body.decode("utf-8-sig")
        if "<!" in text or "\x00" in text:
            raise ValueError
        doc = ET.fromstring(text)
        if doc.tag != D+"propfind" or len(doc) != 1:
            raise ValueError
        mode = doc[0].tag
        if mode not in (D+"prop", D+"propname", D+"allprop") or len(doc[0]) > 128:
            raise ValueError
        return mode[len(D):], [el.tag for el in doc[0]]
    except (ValueError, ET.ParseError):
        raise HTTPException(400) from None


def describe(tree, parts, row, mode, names):
    response = ET.SubElement(tree, D+"response")
    href = "/dav/" + "/".join(quote(name, safe="") for name in parts)
    ET.SubElement(response, D+"href").text = href + ("/" if parts and row["folder"] else "")
    attrs = {D+"displayname":row["name"], D+"getcontenttype":media_type(row),
             D+"resourcetype":None, D+"getetag":etag(row)}
    if not row["folder"] and row.get("size") is not None:
        attrs[D+"getcontentlength"] = str(row["size"])
    if stamp := modified(row):
        attrs[D+"getlastmodified"] = stamp
    requested = names if mode == "prop" else list(attrs)
    for status, tags in [("200 OK", [n for n in requested if n in attrs]),
                         ("404 Not Found", [n for n in requested if n not in attrs])]:
        if not tags:
            continue
        stat = ET.SubElement(response, D+"propstat")
        prop = ET.SubElement(stat, D+"prop")
        for tag in tags:
            el = ET.SubElement(prop, tag)
            if mode != "propname" and tag in attrs:
                el.text = attrs[tag]
                if tag == D+"resourcetype" and row["folder"]:
                    ET.SubElement(el, D+"collection")
        ET.SubElement(stat, D+"status").text = "HTTP/1.1 " + status


def propfind(cloud, row, parts, depth, body):
    if depth not in ("0", "1"):
        raise HTTPException(403, "仅支持 Depth 0 和 1。")
    mode, names = properties(body)
    tree = ET.Element(D+"multistatus")
    describe(tree, parts, row, mode, names)
    if depth == "1" and row["folder"]:
        for entry in cloud.directory(row["id"]).values():
            if component(entry["name"]) and entry["name"] == entry["name"].strip():
                describe(tree, [*parts, entry["name"]], entry, mode, names)
    return Response(ET.tostring(tree, encoding="utf-8", xml_declaration=True), status_code=207,
                    media_type="application/xml; charset=utf-8", headers={"DAV":"1","Cache-Control":"no-store"})


def read_file(cloud, row, request):
    if row["folder"]:
        if request.method == "HEAD":
            return Response(status_code=200, headers={"Content-Type":media_type(row)})
        raise HTTPException(405)
    headers = {"Content-Type":media_type(row), "ETag":etag(row), "Accept-Ranges":"bytes",
               "Cache-Control":"private, no-store", "X-Content-Type-Options":"nosniff",
               "Content-Disposition":"attachment", "Content-Security-Policy":"sandbox"}
    if stamp := modified(row):
        headers["Last-Modified"] = stamp
    if request.method == "HEAD":
        if row["size"] is not None:
            headers["Content-Length"] = str(row["size"])
        return Response(headers=headers)
    if not row["pc"]:
        raise HTTPException(502)
    upstream = {"User-Agent":"Venus-WebDAV", "Accept-Encoding":"identity"}
    wanted = request.headers.get("range")
    if wanted:
        if not re.fullmatch(r"bytes=(?:[0-9]+-[0-9]*|-[0-9]+)", wanted):
            raise HTTPException(416)
        upstream["Range"] = wanted
    url = cloud.resolve(f'115:{cloud.account["id"]}:{row["id"]}', row["pc"], upstream["User-Agent"], row["size"])
    # Send a fresh request without the client's Basic credentials or the 115 login cookies.
    stream = cloud.http.send(httpx.Request("GET", url, headers=upstream), stream=True, follow_redirects=False)
    if stream.status_code not in (200, 206, 416) or stream.headers.get("content-encoding","identity") != "identity":
        stream.close()
        raise HTTPException(502)
    for k in ("content-length", "content-range"):
        if k in stream.headers:
            headers[k] = stream.headers[k]
    def chunks():
        try:
            yield from stream.iter_bytes()
        finally:
            stream.close()
    return StreamingResponse(chunks(), status_code=stream.status_code, headers=headers,
                             background=BackgroundTask(stream.close))

def install_dav(app, run, change):
    def handle(request, body):
        cloud = app.state.cloud
        headers, method = request.headers, request.method
        writable = authenticate(cloud, headers.get("authorization", ""))
        if method == "OPTIONS":
            allow = METHODS if writable else METHODS[:4]
            return Response(headers={"DAV":"1","Allow":", ".join(allow),"MS-Author-Via":"DAV"})
        parts = path_parts(request.scope["raw_path"].decode("utf8"))
        if method in ("MOVE", "MKCOL"):
            if not writable or not parts:
                raise HTTPException(403)
            if headers.get("if"):
                raise HTTPException(412, "不支持带锁令牌的写入。")
            parent = locate(cloud, parts[:-1])
            if not parent["folder"]:
                raise HTTPException(409)
            base = dict(account=cloud.account["id"], cid=parent["id"])
            if method == "MKCOL":
                if body:
                    raise HTTPException(415)
                op = change(op="mkdir", name=parts[-1], **base)
            else:
                row = child(cloud, parent, parts[-1])
                if headers.get("if-match","*") not in ("*", etag(row)):
                    raise HTTPException(412)
                dst = urlsplit(headers.get("destination", ""))
                if dst.query or dst.fragment or dst.scheme not in ("","http","https"):
                    raise HTTPException(400)
                if dst.netloc and dst.netloc.lower() != headers["host"].lower():
                    raise HTTPException(502)
                target = path_parts(dst.path)
                if not target or target == parts:
                    raise HTTPException(403)
                dest = locate(cloud, target[:-1])
                if not dest["folder"]:
                    raise HTTPException(409)
                if any(x["name"].casefold() == target[-1].casefold()
                       for x in cloud.directory(dest["id"]).values()):
                    raise HTTPException(412, "禁止覆盖已有文件。")
                base["items"] = [dict(id=row["id"], name=row["name"], target=target[-1])]
                if dest["id"] == parent["id"]:
                    op = change(op="rename", **base)
                elif target[-1] == parts[-1]:
                    op = change(op="move", destination=dest["id"], **base)
                else:
                    raise HTTPException(409, "跨目录移动时请保留原名，改名请单独操作。")
            cloud.submit(op, origin="WebDAV")
            return Response(status_code=201)
        row = locate(cloud, parts)
        if method == "PROPFIND":
            return propfind(cloud, row, parts, headers.get("depth", "1"), body)
        return read_file(cloud, row, request)

    @app.api_route("/dav", methods=METHODS)
    @app.api_route("/dav/{path:path}", methods=METHODS)
    async def dav(request: Request):
        authenticate(app.state.cloud, request.headers.get("authorization",""))
        body = bytearray()
        if request.method in ("PROPFIND", "MKCOL"):
            async for chunk in request.stream():
                if len(body)+len(chunk) > 32768:
                    raise HTTPException(413)
                body.extend(chunk)
        return await run_in_threadpool(run, handle, request, body)
