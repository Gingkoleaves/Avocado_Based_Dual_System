#!/usr/bin/env python3
"""Lightweight dual-OS shared storage server (HTTP Web UI + WebDAV) for Avocado KVM.

Listens on 127.0.0.1:8080 so QEMU SLIRP guests (Windows & Android) reach it at
http://10.0.2.2:8080/ without exposing the port on the host LAN.
"""
import argparse
import datetime
import email.utils
import html
import mimetypes
import os
from pathlib import Path
import shutil
import urllib.parse
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path("/var/lib/osyx/shared")


def safe_resolve(uri_path: str) -> tuple[str, Path]:
    raw = urllib.parse.unquote(urllib.parse.urlsplit(uri_path).path)
    if "\x00" in raw:
        raise ValueError("null byte in path")
    parts = [p for p in raw.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise ValueError("path traversal")
    rel = "/" + "/".join(parts)
    root_real = ROOT.resolve()
    target = (root_real / "/".join(parts)).resolve()
    if target != root_real and root_real not in target.parents:
        raise ValueError("outside root")
    return rel, target


def fmt_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n} B" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} GB"


def render_index(rel: str, target: Path) -> bytes:
    entries = []
    for item in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
        try:
            st = item.stat()
        except OSError:
            continue
        is_dir = item.is_dir()
        href_rel = (rel.rstrip("/") + "/" + item.name)
        href = urllib.parse.quote(href_rel) + ("/" if is_dir else "")
        size_s = "-" if is_dir else fmt_size(st.st_size)
        mtime_s = datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
        name_e = html.escape(item.name) + ("/" if is_dir else "")
        del_js = urllib.parse.quote(href_rel)
        entries.append(
            f"<tr><td><a href='{href}'>{name_e}</a></td>"
            f"<td>{size_s}</td><td>{mtime_s}</td>"
            f"<td><button onclick=\"delItem('{del_js}')\">Delete</button></td></tr>"
        )
    parent_row = ""
    if rel != "/":
        parent = "/" + "/".join(rel.strip("/").split("/")[:-1])
        if not parent.endswith("/"):
            parent += "/"
        parent_row = f"<tr><td colspan='4'><a href='{urllib.parse.quote(parent)}'>.. (Parent)</a></td></tr>"

    rel_e = html.escape(rel)
    body = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Avocado Dual-OS Shared ({rel_e})</title>
<style>
body{{font-family:system-ui,-apple-system,sans-serif;max-width:920px;margin:24px auto;padding:0 16px;color:#111}}
h2{{margin:0 0 8px}} .sub{{color:#555;font-size:13px;margin-bottom:16px}}
.bar{{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:16px;padding:12px;background:#f4f6f8;border-radius:8px}}
table{{width:100%;border-collapse:collapse}} th,td{{text-align:left;padding:8px;border-bottom:1px solid #e5e7eb;font-size:14px}}
button{{cursor:pointer;padding:4px 10px}} a{{color:#0b57d0;text-decoration:none}} a:hover{{text-decoration:underline}}
#msg{{margin-left:8px;font-size:13px;color:#0b57d0}}
</style></head><body>
<h2>Avocado KVM Shared Storage</h2>
<div class="sub">Path: <code>{rel_e}</code> &nbsp;|&nbsp; WebDAV: <code>http://10.0.2.2:8080/</code> &nbsp;|&nbsp; Host: <code>/var/lib/osyx/shared</code></div>
<div class="bar">
  <input id="f" type="file" multiple>
  <button onclick="uploadFiles()">Upload</button>
  <input id="dn" type="text" placeholder="New folder name">
  <button onclick="mkDir()">Create Folder</button>
  <span id="msg"></span>
</div>
<table><thead><tr><th>Name</th><th>Size</th><th>Modified</th><th>Action</th></tr></thead>
<tbody>{parent_row}{''.join(entries) or "<tr><td colspan='4' style='color:#777'>(empty)</td></tr>"}</tbody></table>
<script>
const CUR = {rel!r}.replace(/\\/+$/, '');
function joinUrl(name){{ return (CUR + '/' + name).split('/').map(encodeURIComponent).join('/').replace(/^/, '') || '/'; }}
function msg(t){{ document.getElementById('msg').textContent = t; }}
async function uploadFiles(){{
  const files = document.getElementById('f').files;
  if(!files.length){{ msg('Select file first'); return; }}
  for(const file of files){{
    msg('Uploading ' + file.name + '...');
    const r = await fetch(joinUrl(file.name), {{method:'PUT', body:file}});
    if(!r.ok){{ msg('Failed: ' + r.status); return; }}
  }}
  location.reload();
}}
async function mkDir(){{
  const name = document.getElementById('dn').value.trim();
  if(!name){{ return; }}
  const r = await fetch(joinUrl(name) + '/', {{method:'MKCOL'}});
  if(!r.ok){{ msg('MKCOL failed: ' + r.status); return; }}
  location.reload();
}}
async function delItem(pathEnc){{
  if(!confirm('Delete ' + decodeURIComponent(pathEnc) + '?')) return;
  const r = await fetch(pathEnc, {{method:'DELETE'}});
  if(!r.ok){{ msg('Delete failed: ' + r.status); return; }}
  location.reload();
}}
</script></body></html>"""
    return body.encode("utf-8")


class ShareHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        print(self.command, self.path, args[1] if len(args) > 1 else fmt, flush=True)

    def _send(self, code: int, body: bytes = b"", ctype: str = "text/plain; charset=utf-8", extra: dict | None = None, head_only: bool = False):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("DAV", "1, 2")
        self.send_header("MS-Author-Via", "DAV")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Connection", "close")
        self.close_connection = True
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        self.end_headers()
        if not head_only and body:
            self.wfile.write(body)

    def _resolve_or_403(self, path=None):
        try:
            return safe_resolve(path if path is not None else self.path)
        except ValueError:
            self._send(403, b"Forbidden\n")
            return None

    def do_OPTIONS(self):
        self._send(200, b"", extra={
            "Allow": "OPTIONS, GET, HEAD, PUT, DELETE, MKCOL, MOVE, COPY, PROPFIND, PROPPATCH, LOCK, UNLOCK"
        })

    def do_HEAD(self):
        self._get_or_head(True)

    def do_GET(self):
        self._get_or_head(False)

    def _get_or_head(self, head_only: bool):
        res = self._resolve_or_403()
        if not res:
            return
        rel, target = res
        if not target.exists():
            self._send(404, b"Not Found\n", head_only=head_only)
            return
        if target.is_dir():
            data = render_index(rel, target)
            self._send(200, data, "text/html; charset=utf-8", head_only=head_only)
            return
        st = target.stat()
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        start, end = 0, st.st_size - 1
        status = 200
        rng = self.headers.get("Range")
        extra = {"Last-Modified": email.utils.formatdate(st.st_mtime, usegmt=True)}
        if rng and rng.startswith("bytes=") and st.st_size > 0:
            spec = rng[6:].split(",")[0].strip()
            s_a, s_b = spec.split("-", 1)
            try:
                if s_a:
                    start = int(s_a)
                    end = int(s_b) if s_b else st.st_size - 1
                else:
                    start = max(0, st.st_size - int(s_b))
                if start < 0 or start > end or end >= st.st_size:
                    self._send(416, b"", extra={"Content-Range": f"bytes */{st.st_size}"}, head_only=head_only)
                    return
                status = 206
                extra["Content-Range"] = f"bytes {start}-{end}/{st.st_size}"
            except ValueError:
                pass
        length = 0 if st.st_size == 0 else (end - start + 1)
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        self.send_header("DAV", "1, 2")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Connection", "close")
        self.close_connection = True
        for k, v in extra.items():
            self.send_header(k, v)
        self.end_headers()
        if head_only or length == 0:
            return
        with target.open("rb") as f:
            f.seek(start)
            rem = length
            while rem > 0:
                buf = f.read(min(65536, rem))
                if not buf:
                    break
                self.wfile.write(buf)
                rem -= len(buf)

    def do_PUT(self):
        res = self._resolve_or_403()
        if not res:
            return
        _, target = res
        if target.is_dir():
            self._send(409, b"Is a directory\n")
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        existed = target.exists()
        tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
        cl = int(self.headers.get("Content-Length", "0"))
        try:
            with tmp.open("wb") as f:
                if self.headers.get("Transfer-Encoding", "").lower() == "chunked":
                    while True:
                        line = self.rfile.readline()
                        sz = int(line.split(b";", 1)[0].strip(), 16)
                        if sz == 0:
                            self.rfile.readline()
                            break
                        rem = sz
                        while rem > 0:
                            c = self.rfile.read(min(65536, rem))
                            if not c:
                                raise IOError("truncated chunk")
                            f.write(c)
                            rem -= len(c)
                        self.rfile.readline()
                else:
                    rem = cl
                    while rem > 0:
                        c = self.rfile.read(min(65536, rem))
                        if not c:
                            break
                        f.write(c)
                        rem -= len(c)
            os.replace(tmp, target)
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            self._send(500, b"Write failed\n")
            return
        self._send(204 if existed else 201, b"")

    def do_MKCOL(self):
        res = self._resolve_or_403()
        if not res:
            return
        _, target = res
        if target.exists():
            self._send(405, b"Already exists\n")
            return
        if not target.parent.exists():
            self._send(409, b"Parent missing\n")
            return
        target.mkdir()
        self._send(201, b"")

    def do_DELETE(self):
        res = self._resolve_or_403()
        if not res:
            return
        rel, target = res
        if rel == "/":
            self._send(403, b"Cannot delete root\n")
            return
        if not target.exists():
            self._send(404, b"Not Found\n")
            return
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()
        self._send(204, b"")

    def _move_or_copy(self, is_move: bool):
        res = self._resolve_or_403()
        if not res:
            return
        _, src = res
        dst_hdr = self.headers.get("Destination", "")
        if not dst_hdr:
            self._send(400, b"Missing Destination\n")
            return
        dres = self._resolve_or_403(dst_hdr)
        if not dres:
            return
        _, dst = dres
        if not src.exists():
            self._send(404, b"Not Found\n")
            return
        existed = dst.exists()
        overwrite = self.headers.get("Overwrite", "T").upper() != "F"
        if existed and not overwrite:
            self._send(412, b"Precondition Failed\n")
            return
        dst.parent.mkdir(parents=True, exist_ok=True)
        if existed:
            shutil.rmtree(dst) if dst.is_dir() else dst.unlink()
        if is_move:
            shutil.move(str(src), str(dst))
        else:
            shutil.copytree(src, dst) if src.is_dir() else shutil.copy2(src, dst)
        self._send(204 if existed else 201, b"")

    def do_MOVE(self):
        self._move_or_copy(True)

    def do_COPY(self):
        self._move_or_copy(False)

    def do_PROPFIND(self):
        res = self._resolve_or_403()
        if not res:
            return
        rel, target = res
        # Drain request body
        cl = int(self.headers.get("Content-Length", "0"))
        if cl > 0:
            self.rfile.read(cl)
        if not target.exists():
            self._send(404, b"Not Found\n")
            return
        depth = self.headers.get("Depth", "1").lower()
        items = [(rel, target)]
        if target.is_dir() and depth != "0":
            for child in sorted(target.iterdir(), key=lambda p: p.name.lower()):
                crel = rel.rstrip("/") + "/" + child.name
                items.append((crel, child))
        ms = ET.Element("D:multistatus", {"xmlns:D": "DAV:"})
        for irel, ipath in items:
            try:
                st = ipath.stat()
            except OSError:
                continue
            is_dir = ipath.is_dir()
            href = urllib.parse.quote(irel) + ("/" if is_dir and irel != "/" else "")
            if irel == "/":
                href = "/"
            r = ET.SubElement(ms, "D:response")
            ET.SubElement(r, "D:href").text = href
            ps = ET.SubElement(r, "D:propstat")
            p = ET.SubElement(ps, "D:prop")
            ET.SubElement(p, "D:displayname").text = "/" if irel == "/" else ipath.name
            rt = ET.SubElement(p, "D:resourcetype")
            if is_dir:
                ET.SubElement(rt, "D:collection")
            else:
                ET.SubElement(p, "D:getcontentlength").text = str(st.st_size)
                ET.SubElement(p, "D:getcontenttype").text = mimetypes.guess_type(ipath.name)[0] or "application/octet-stream"
            ET.SubElement(p, "D:getlastmodified").text = email.utils.formatdate(st.st_mtime, usegmt=True)
            ET.SubElement(p, "D:getetag").text = f'"{st.st_mtime_ns:x}-{st.st_size:x}"'
            ET.SubElement(p, "D:creationdate").text = datetime.datetime.fromtimestamp(st.st_ctime, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            ET.SubElement(ps, "D:status").text = "HTTP/1.1 200 OK"
        data = b'<?xml version="1.0" encoding="utf-8"?>' + ET.tostring(ms, encoding="utf-8")
        self._send(207, data, "text/xml; charset=utf-8")

    def do_PROPPATCH(self):
        res = self._resolve_or_403()
        if not res:
            return
        rel, _ = res
        cl = int(self.headers.get("Content-Length", "0"))
        if cl > 0:
            self.rfile.read(cl)
        href = urllib.parse.quote(rel)
        xml = f'<?xml version="1.0" encoding="utf-8"?><D:multistatus xmlns:D="DAV:"><D:response><D:href>{href}</D:href><D:propstat><D:prop/><D:status>HTTP/1.1 200 OK</D:status></D:propstat></D:response></D:multistatus>'
        self._send(207, xml.encode("utf-8"), "text/xml; charset=utf-8")

    def do_LOCK(self):
        cl = int(self.headers.get("Content-Length", "0"))
        if cl > 0:
            self.rfile.read(cl)
        xml = '<?xml version="1.0" encoding="utf-8"?><D:prop xmlns:D="DAV:"><D:lockdiscovery><D:activelock><D:locktype><D:write/></D:locktype><D:lockscope><D:exclusive/></D:lockscope><D:depth>infinity</D:depth><D:timeout>Second-3600</D:timeout><D:locktoken><D:href>opaquelocktoken:avocado-share</D:href></D:locktoken></D:activelock></D:lockdiscovery></D:prop>'
        self._send(200, xml.encode("utf-8"), "text/xml; charset=utf-8", {"Lock-Token": "<opaquelocktoken:avocado-share>"})

    def do_UNLOCK(self):
        self._send(204, b"")


def main():
    global ROOT
    ap = argparse.ArgumentParser()
    ap.add_argument("-b", "--bind", default="127.0.0.1")
    ap.add_argument("-p", "--port", type=int, default=8080)
    ap.add_argument("-d", "--dir", default="/var/lib/osyx/shared")
    args = ap.parse_args()
    ROOT = Path(args.dir)
    ROOT.mkdir(parents=True, exist_ok=True)
    srv = ThreadingHTTPServer((args.bind, args.port), ShareHandler)
    print(f"osyx-share-srv listening on http://{args.bind}:{args.port} -> {ROOT}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
