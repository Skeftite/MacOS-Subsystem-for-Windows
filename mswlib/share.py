"""Small WebDAV server that exposes a Mac folder to the Windows guest.

It listens on 127.0.0.1 only (the guest reaches it as 10.0.2.2) and requires
the token from config.json. Top-level dot entries and ~/Library are hidden, so
Windows cannot read ssh keys, shell profiles or app data.
"""
import base64
import email.utils
import hmac
import os
import shutil
import sys
import tempfile
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, unquote, urlsplit
from xml.sax.saxutils import escape

from . import config

HIDDEN = {"library"}


def resolve(root, url_path):
    """Map a URL path to a real path inside root, or None if not allowed."""
    root = os.path.realpath(root)
    parts = [p for p in unquote(url_path).split("/") if p not in ("", ".")]
    if ".." in parts or any("\0" in p for p in parts):
        return None
    real = os.path.realpath(os.path.join(root, *parts))
    if real == root:
        return real
    if not real.startswith(root.rstrip("/") + "/"):
        return None
    # Checked after symlinks are resolved, and ignoring case like APFS does.
    top = os.path.relpath(real, root).split("/")[0]
    if top.startswith(".") or top.lower() in HIDDEN:
        return None
    return real


def prop_xml(href, path):
    st = os.stat(path)
    is_dir = os.path.isdir(path)
    name = os.path.basename(path.rstrip("/"))
    kind = "<D:collection/>" if is_dir else ""
    size = 0 if is_dir else st.st_size
    created = email.utils.formatdate(st.st_ctime, usegmt=True)
    modified = email.utils.formatdate(st.st_mtime, usegmt=True)
    return (
        "<D:response><D:href>{}</D:href><D:propstat><D:prop>"
        "<D:displayname>{}</D:displayname><D:resourcetype>{}</D:resourcetype>"
        "<D:getcontentlength>{}</D:getcontentlength>"
        "<D:getlastmodified>{}</D:getlastmodified>"
        "<D:creationdate>{}</D:creationdate>"
        "</D:prop><D:status>HTTP/1.1 200 OK</D:status></D:propstat></D:response>"
    ).format(escape(href), escape(name), kind, size, modified, created)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    root = None
    token = None

    def parse_request(self):
        if not super().parse_request():
            return False
        if self.command == "OPTIONS" or self.authorized():
            return True
        self.close_connection = True
        self.reply(401, headers={"WWW-Authenticate": 'Basic realm="msw"'})
        return False

    def authorized(self):
        header = self.headers.get("Authorization", "")
        expected = "Basic " + base64.b64encode(
            ("msw:" + self.token).encode()).decode()
        return hmac.compare_digest(header.encode(), expected.encode())

    def reply(self, code, body=b"", headers=None, ctype="text/xml"):
        self.send_response(code)
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        if body:
            self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def target(self, url=None):
        return resolve(self.root, urlsplit(url or self.path).path)

    def body_chunks(self):
        if "chunked" in self.headers.get("Transfer-Encoding", "").lower():
            while True:
                size = int(self.rfile.readline().split(b";")[0], 16)
                if size == 0:
                    self.rfile.readline()
                    return
                yield self.rfile.read(size)
                self.rfile.readline()
        left = int(self.headers.get("Content-Length") or 0)
        while left > 0:
            chunk = self.rfile.read(min(left, 1 << 20))
            if not chunk:
                raise ConnectionError("upload cut short")
            left -= len(chunk)
            yield chunk

    def drain(self):
        for _ in self.body_chunks():
            pass

    def do_OPTIONS(self):
        self.drain()
        self.reply(200, headers={
            "DAV": "1, 2",
            "MS-Author-Via": "DAV",
            "Allow": "OPTIONS, GET, HEAD, PUT, DELETE, MKCOL, COPY, MOVE, "
                     "PROPFIND, PROPPATCH, LOCK, UNLOCK",
        })

    def do_PROPFIND(self):
        self.drain()
        path = self.target()
        if not path or not os.path.exists(path):
            return self.reply(404)
        base = urlsplit(self.path).path.rstrip("/")
        out = [prop_xml(base + ("/" if os.path.isdir(path) else ""), path)]
        if os.path.isdir(path) and self.headers.get("Depth") != "0":
            try:
                names = sorted(os.listdir(path))
            except OSError:
                return self.reply(403)
            for name in names:
                child = resolve(self.root, base + "/" + quote(name))
                if child is None:
                    continue
                try:
                    out.append(prop_xml(base + "/" + quote(name), child))
                except OSError:
                    pass
        xml = ('<?xml version="1.0" encoding="utf-8"?>'
               '<D:multistatus xmlns:D="DAV:">' + "".join(out)
               + "</D:multistatus>")
        self.reply(207, xml.encode("utf-8", "replace"))

    def do_GET(self):
        path = self.target()
        if not path or not os.path.isfile(path):
            return self.reply(404)
        try:
            f = open(path, "rb")
        except OSError:
            return self.reply(403)
        with f:
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length",
                             str(os.fstat(f.fileno()).st_size))
            self.end_headers()
            if self.command != "HEAD":
                shutil.copyfileobj(f, self.wfile)

    do_HEAD = do_GET

    def do_PUT(self):
        path = self.target()
        if not path or os.path.isdir(path) or \
                not os.path.isdir(os.path.dirname(path)):
            self.close_connection = True
            return self.reply(409)
        existed = os.path.exists(path)
        fd, tmp = tempfile.mkstemp(prefix=".msw-", dir=os.path.dirname(path))
        try:
            with os.fdopen(fd, "wb") as f:
                for chunk in self.body_chunks():
                    f.write(chunk)
            mode = os.stat(path).st_mode & 0o777 if existed else 0o644
            os.chmod(tmp, mode)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        self.reply(204 if existed else 201)

    def do_MKCOL(self):
        self.drain()
        path = self.target()
        if not path:
            return self.reply(403)
        try:
            os.mkdir(path)
        except FileExistsError:
            return self.reply(405)
        except OSError:
            return self.reply(409)
        self.reply(201)

    def entry(self, url=None):
        """Like target, but keeps a final symlink so it isn't followed."""
        url_path = urlsplit(url or self.path).path.rstrip("/")
        parent, _, name = url_path.rpartition("/")
        name = unquote(name)
        real_parent = resolve(self.root, parent)
        if not real_parent or self.target(url) is None or name in ("", "."):
            return None
        path = os.path.join(real_parent, name)
        if os.path.realpath(path) == os.path.realpath(self.root):
            return None
        return path

    def do_DELETE(self):
        self.drain()
        path = self.entry()
        if not path:
            return self.reply(403)
        if not os.path.lexists(path):
            return self.reply(404)
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path)
        else:
            os.unlink(path)
        self.reply(204)

    def transfer(self, move):
        self.drain()
        src = self.entry()
        dest = self.entry(self.headers.get("Destination", ""))
        if not src or not dest or src == dest:
            return self.reply(403)
        if not os.path.exists(src):
            return self.reply(404)
        existed = os.path.lexists(dest)
        if existed:
            if self.headers.get("Overwrite", "T") == "F":
                return self.reply(412)
            if os.path.isdir(dest) and not os.path.islink(dest):
                return self.reply(409)  # never wipe a whole folder
            os.unlink(dest)
        if move:
            shutil.move(src, dest)
        elif os.path.isdir(src):
            shutil.copytree(src, dest, symlinks=True)
        else:
            shutil.copy2(src, dest)
        self.reply(204 if existed else 201)

    def do_MOVE(self):
        self.transfer(move=True)

    def do_COPY(self):
        self.transfer(move=False)

    def do_LOCK(self):
        self.drain()
        path = self.target()
        if not path:
            return self.reply(403)
        if not os.path.exists(path):
            try:
                open(path, "xb").close()
            except OSError:
                return self.reply(409)
        token = "opaquelocktoken:" + str(uuid.uuid4())
        xml = ('<?xml version="1.0" encoding="utf-8"?><D:prop xmlns:D="DAV:">'
               "<D:lockdiscovery><D:activelock><D:locktype><D:write/>"
               "</D:locktype><D:lockscope><D:exclusive/></D:lockscope>"
               "<D:depth>0</D:depth><D:timeout>Second-3600</D:timeout>"
               "<D:locktoken><D:href>{}</D:href></D:locktoken>"
               "</D:activelock></D:lockdiscovery></D:prop>").format(token)
        self.reply(200, xml.encode(), {"Lock-Token": "<%s>" % token})

    def do_UNLOCK(self):
        self.drain()
        self.reply(204)

    def do_PROPPATCH(self):
        # Windows sets its own timestamps and attributes; accept and ignore.
        self.drain()
        xml = ('<?xml version="1.0" encoding="utf-8"?>'
               '<D:multistatus xmlns:D="DAV:"><D:response><D:href>{}</D:href>'
               "<D:status>HTTP/1.1 200 OK</D:status></D:response>"
               "</D:multistatus>").format(escape(urlsplit(self.path).path))
        self.reply(207, xml.encode())

    def do_POST(self):
        self.drain()
        if self.path != "/__shutdown":
            return self.reply(404)
        self.reply(204)
        threading.Thread(target=self.server.shutdown, daemon=True).start()

    def log_message(self, fmt, *args):
        sys.stderr.write("%s %s\n" % (self.log_date_time_string(), fmt % args))


def make_server(root, token, port):
    handler = type("Share", (Handler,), {"root": root, "token": token})
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    server.daemon_threads = True
    return server


def main():
    cfg = config.load()
    make_server(cfg["share_root"], cfg["share_token"],
                cfg["share_port"]).serve_forever()


if __name__ == "__main__":
    main()
