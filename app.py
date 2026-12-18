"""Local-only web UI for Obscura, using only Python's standard library."""
from __future__ import annotations

import argparse
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import sys
import threading
import webbrowser

from backend import Adapter, AppError, MAX_OUTPUT, run_process, save_result

BASE = Path(__file__).resolve().parent
STATIC = {"/": ("index.html", "text/html; charset=utf-8"),
          "/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/style.css": ("style.css", "text/css; charset=utf-8")}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
       "connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
MAX_BODY = 65536


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, port, adapter, folder=""):
        super().__init__(("127.0.0.1", port), Handler)
        self.origin = f"http://127.0.0.1:{self.server_port}"
        self.hosts = {f"127.0.0.1:{self.server_port}", f"localhost:{self.server_port}"}
        self.token = secrets.token_urlsafe(32)
        self.adapter = adapter
        self.folder = folder
        self.result = None
        self.action_lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    server_version = "ObscuraLocal"

    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def log_message(self, *args):
        pass  # URLs and scraped content are never logged.

    def respond(self, code, body, content_type="application/json; charset=utf-8"):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", CSP)
        self.end_headers()
        self.wfile.write(body)

    def same_site(self):
        host = self.headers.get("Host", "")
        return (host in self.server.hosts
                and self.headers.get("Sec-Fetch-Site", "none") in ("none", "same-origin")
                and self.headers.get("Origin", "http://" + host) == "http://" + host)

    def do_GET(self):
        if not self.same_site():
            return self.respond(403, {"error": "مبدأ درخواست مجاز نیست."})
        if self.path not in STATIC:
            return self.respond(404, {"error": "مسیر پیدا نشد."})
        filename, mime = STATIC[self.path]
        body = (BASE / filename).read_bytes()
        if self.path == "/":
            body = body.replace(b"CSRF_TOKEN", self.server.token.encode("ascii"))
        self.respond(200, body, mime)

    def do_POST(self):
        # Read the bounded body first: closing a Windows socket with unread bytes
        # can reset the connection and hide the error reply.
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY or self.headers.get("Transfer-Encoding"):
                raise ValueError()
            raw = self.rfile.read(length)
            if len(raw) != length:
                raise ValueError()
        except (ValueError, OSError):
            return self.respond(400, {"error": "درخواست نامعتبر یا بیش از حد بزرگ است."})
        host = self.headers.get("Host", "")
        if (not self.same_site() or self.headers.get("Origin") != "http://" + host
                or not hmac.compare_digest(self.headers.get("X-CSRF-Token", "").encode("utf-8"),
                                           self.server.token.encode("ascii"))):
            return self.respond(403, {"error": "توکن امنیتی معتبر نیست؛ صفحه را دوباره بارگذاری کنید."})
        if self.headers.get("Content-Type") != "application/json":
            return self.respond(415, {"error": "قالب درخواست مجاز نیست."})
        try:
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError()
        except (ValueError, UnicodeError):
            return self.respond(400, {"error": "درخواست نامعتبر است."})

        # Lock-free routes: these must work while a fetch is running.
        if self.path == "/api/status":
            info = self.server.adapter.info
            return self.respond(200, {"demo": self.server.adapter.demo, "version": info["version"],
                                      "path": info["path"], "screenshot": info["screenshot"],
                                      "folder": self.server.folder, "timeout": self.server.adapter.timeout,
                                      "proxy": self.server.adapter.proxy})
        if self.path == "/api/cancel":
            self.server.adapter.cancel.set()
            return self.respond(200, {"ok": True})
        if self.path == "/api/stop":
            self.server.adapter.cancel.set()
            self.respond(200, {"message": "برنامه متوقف شد؛ می‌توانید این زبانه را ببندید."})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return

        if not self.server.action_lock.acquire(blocking=False):
            return self.respond(409, {"error": "یک عملیات در حال اجراست؛ کمی صبر کنید یا آن را لغو کنید."})
        try:
            if self.path == "/api/run":
                self.server.result = None
                self.server.result = self.server.adapter.execute(
                    data.get("url"), data.get("operation"), data.get("options"))
                result = {k: v for k, v in self.server.result.items() if not k.startswith("_")}
            elif self.path == "/api/folder":
                # Tk must own its main thread, so the picker runs in its own process.
                try:
                    code, out, _ = run_process([sys.executable, "-I", str(BASE / "pick_folder.py")],
                                               timeout=300, max_output=32768)
                except AppError:
                    raise AppError("پنجرهٔ انتخاب پوشه باز نشد؛ output_directory را در config.json بنویسید.") from None
                folder = out.decode("utf-8", "replace").strip() if code == 0 else ""
                if folder:
                    p = Path(folder).resolve(strict=True)
                    if not p.is_dir():
                        raise AppError("پوشه معتبر نیست.")
                    self.server.folder = str(p)
                result = {"folder": self.server.folder}
            elif self.path == "/api/open-folder":
                if not self.server.folder or not hasattr(os, "startfile"):
                    raise AppError("ابتدا پوشهٔ خروجی را انتخاب کنید.")
                os.startfile(self.server.folder)  # opens Explorer on a folder we chose, never a file
                result = {"ok": True}
            elif self.path == "/api/save":
                current = self.server.result
                if not current or data.get("id") != current["id"]:
                    raise AppError("نتیجه‌ای برای ذخیره نیست؛ دوباره اجرا کنید.")
                result = {"path": save_result(self.server.folder, current)}
            else:
                return self.respond(404, {"error": "مسیر پیدا نشد."})
            self.respond(200, result)
        except AppError as e:
            self.respond(400, {"error": str(e)})
        except (OSError, ValueError):
            self.respond(400, {"error": "خواندن یا نوشتن ممکن نشد؛ وجود پوشه و مجوز دسترسی را بررسی کنید."})
        finally:
            self.server.action_lock.release()


def load_config():
    config = json.loads((BASE / "config.json").read_text(encoding="utf-8-sig"))
    timeout = config.get("timeout_seconds", 60)
    limit = config.get("max_output_bytes", MAX_OUTPUT)
    if type(timeout) not in (float, int) or not 5 <= timeout <= 300:
        raise AppError("timeout_seconds باید بین ۵ و ۳۰۰ باشد.")
    if type(limit) is not int or not 1024 <= limit <= 64 * 1024 * 1024:
        raise AppError("max_output_bytes باید بین 1024 و 67108864 باشد.")
    folder = config.get("output_directory", "")
    if folder:
        folder_path = Path(folder).expanduser()
        if not folder_path.is_absolute():
            folder_path = BASE / folder_path
        folder_path = folder_path.resolve(strict=True)
        if not folder_path.is_dir():
            raise AppError("output_directory در config.json پوشهٔ معتبری نیست.")
        folder = str(folder_path)
    return config, timeout, limit, folder


def main():
    parser = argparse.ArgumentParser(description="Obscura local web UI (binds to 127.0.0.1 only).")
    parser.add_argument("--port", type=int)
    parser.add_argument("--demo", action="store_true", help="offline fixture instead of obscura.exe")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    try:
        config, timeout, limit, folder = load_config()
        port = args.port if args.port is not None else config.get("port", 8765)
        if type(port) is not int or not 0 <= port <= 65535:
            raise AppError("پورت باید عددی بین ۱ و ۶۵۵۳۵ باشد.")
        adapter = Adapter(args.demo, config.get("obscura_executable", ""), timeout, limit,
                          config.get("proxy", "") or "")
        try:
            server = LocalServer(port, adapter, folder)
        except OSError:
            raise AppError(f"پورت {port} اشغال است؛ برنامهٔ قبلی را ببندید یا port را در config.json عوض کنید.") from None
    except (AppError, OSError, ValueError, TypeError) as e:
        print(f"Startup error / خطای راه‌اندازی: {e}", file=sys.stderr)
        return 1
    mode = "OFFLINE DEMO" if args.demo else (adapter.info["version"] or "obscura.exe NOT FOUND")
    print(f"Obscura Studio: {server.origin}\nEngine: {mode}\nStop: the power button in the UI, or Ctrl+C here.")
    if not args.no_browser:
        threading.Thread(target=lambda: webbrowser.open(server.origin), daemon=True).start()
    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        pass
    finally:
        adapter.cancel.set()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
