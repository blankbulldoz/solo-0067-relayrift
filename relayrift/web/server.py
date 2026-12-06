from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import logging
import re
import sqlite3
from urllib.parse import urlsplit

from ..encoding import packed, read_json
from ..errors import Conflict, Expired, Fenced, InputError, Missing, Stale
from .reads import read
from .static import asset
from .writes import write

MAX_BODY = 2 * 1024 * 1024


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(10)
        super().setup()

    def send_bytes(self, status, payload, content_type):
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(payload)

    def send_json(self, status, value):
        self.send_bytes(status, packed(value).encode(), "application/json")

    def request_body(self):
        if self.headers.get_content_type() != "application/json":
            raise InputError("请求需要 JSON 内容")
        length = self.headers.get("Content-Length", "")
        if not re.fullmatch(r"[0-9]{1,8}", length) or not 0 < int(length) <= MAX_BODY:
            raise InputError("请求长度超出接口限制或为空")
        raw = self.rfile.read(int(length))
        return read_json(raw)

    def route_request(self):
        host = self.headers.get("Host", "").lower()
        if host not in self.server.allowed_hosts:
            raise InputError("请求主机不在本地监听范围")
        origin = self.headers.get("Origin")
        if origin and origin != f"http://{host}":
            raise InputError("仅接收同源请求")
        url = urlsplit(self.path)
        if url.scheme or url.netloc:
            raise InputError("请求路径格式无效")
        if url.path.startswith("/api/"):
            parts = url.path.removeprefix("/api/").split("/")
            marker = "/".join(parts)
            faults = self.server.database.faults
            if self.command == "POST":
                data = self.request_body()
                planned = self.fault_pre_write(faults, marker)
                if "lose-request" in planned:
                    raise BrokenPipeError("injected request loss")
                result = write(self.server.database, parts, data)
                self.fault_after_write(faults, marker, planned)
            else:
                result = read(self.server.database, parts, url.query)
            self.send_json(200, result)
        elif self.command == "GET":
            payload, content_type = asset(url.path)
            self.send_bytes(200, payload, content_type)
        else:
            raise Missing("页面只支持读取")

    def fault_pre_write(self, faults, marker):
        if faults is None or not faults.armed():
            return []
        planned = faults.take(marker)
        if "wal-tear" in planned:
            faults.prepare_tear(self.server.database, marker)
        if "lose-request" in planned:
            faults.record({"fault": "lose-request", "route": marker, "stage": "before-write"})
        return planned

    def fault_after_write(self, faults, marker, planned):
        if "wal-tear" in planned:
            faults.finish_tear(self.server.database)
        if "lose-response" in planned:
            faults.record({"fault": "lose-response", "route": marker, "stage": "after-commit"})
            raise BrokenPipeError("injected response loss")

    def handle_request(self):
        try:
            self.route_request()
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            return
        except Fenced as exc:
            self.send_json(423, {"error": str(exc), "boundary": "sealed"})
        except Expired as exc:
            self.send_json(410, {"error": str(exc), "rollback": "refused"})
        except Missing as exc:
            self.send_json(404, {"error": str(exc)})
        except Stale as exc:
            self.send_json(409, {"error": str(exc)})
        except Conflict as exc:
            self.send_json(400, {"error": str(exc), "conflict": True, "detail": exc.detail})
        except (InputError, ValueError) as exc:
            self.send_json(400, {"error": str(exc) if isinstance(exc, InputError) else "请求字段或路径格式无效"})
        except sqlite3.OperationalError:
            logging.exception("存储暂不可用")
            self.send_json(503, {"error": "存储暂不可用，请重试"})

    do_GET = handle_request
    do_POST = handle_request

    def log_message(self, format, *args):
        logging.info("%s %s", self.client_address[0], format % args)


def listen(database, port):
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.database = database
    bound = server.server_port
    server.allowed_hosts = {f"localhost:{bound}", f"127.0.0.1:{bound}"}
    if bound == 80:
        server.allowed_hosts.update({"localhost", "127.0.0.1"})
    return server
