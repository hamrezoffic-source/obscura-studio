"""Obscura adapter: builds a fixed argv for obscura.exe (never a shell) and parses its output."""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit
import uuid


class AppError(Exception):
    pass


MAX_OUTPUT = 16 * 1024 * 1024
MAX_SCREENSHOT = 20 * 1024 * 1024
FAKE = Path(__file__).with_name("fake_obscura.py")

# operation -> (value for --dump, or None) , file extension used when saving
OPERATIONS = {
    "text": ("text", "txt"),
    "markdown": ("markdown", "md"),
    "html": ("html", "html"),
    "links": ("links", "json"),
    "assets": ("assets", "json"),
    "eval": (None, "txt"),
    "screenshot": (None, "png"),
}
WAIT_UNTIL = ("load", "domcontentloaded", "networkidle2", "networkidle0")
PROXY_SCHEMES = ("http", "https", "socks5", "socks5h")
PAGE_LOADED = re.compile(r'^Page loaded: (\S+) - "(.*)"\s*$')
# Progress lines, and console.log output from the page's own scripts, are not warnings for the user.
NOISE = re.compile(r"^(Fetching \S+\.\.\.|Page loaded: .*|Screenshot written: .*|.*obscura::console.*)$")
# Obscura's own messages ("Warning: selector ... not found", "WARN obscura_browser::page: ...").
OWN_WARNING = re.compile(r"^(Warning:|(WARN|ERROR)\s+obscura_\w+)")
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
LOG_PREFIX = re.compile(r"^\d{4}-\d\d-\d\dT\S+\s+")


def clean_log_line(line):
    """Strip colour codes and the tracing timestamp from one stderr line."""
    return LOG_PREFIX.sub("", ANSI.sub("", line)).strip()


# ---------------------------------------------------------------- validation

def _clean_str(value, name, limit, required=False):
    if value is None or value == "":
        if required:
            raise AppError(f"{name} را وارد کنید.")
        return ""
    if not isinstance(value, str) or len(value) > limit:
        raise AppError(f"{name} معتبر نیست (حداکثر {limit} نویسه).")
    if any(ord(c) < 32 and c not in "\t\n\r" for c in value) or "\x7f" in value:
        raise AppError(f"{name} نویسهٔ کنترلی غیرمجاز دارد.")
    return value.strip()


def normalize_url(value):
    """Accept 'example.com' as https://example.com; only http(s) URLs reach Obscura."""
    value = _clean_str(value, "نشانی", 4096, required=True)
    if any(c.isspace() for c in value) or "\\" in value:
        raise AppError("نشانی نباید فاصله یا بک‌اسلش داشته باشد.")
    if "://" not in value:
        value = "https://" + value
    try:
        parts = urlsplit(value)
        if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
            raise ValueError
        parts.port  # raises ValueError for a malformed port
    except ValueError:
        raise AppError("فقط نشانی‌های http و https پذیرفته می‌شوند؛ مثلاً https://example.com") from None
    return value


def normalize_options(raw, default_timeout, default_proxy=""):
    raw = raw if isinstance(raw, dict) else {}
    wait_until = raw.get("wait_until") or "load"
    if wait_until not in WAIT_UNTIL:
        raise AppError("مقدار «صبر تا» معتبر نیست.")

    def number(key, low, high, default):
        value = raw.get(key, default)
        if value in (None, ""):
            return default
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            raise AppError(f"مقدار {key} باید بین {low} و {high} باشد.")
        return value

    proxy = _clean_str(raw.get("proxy", default_proxy), "پراکسی", 300)
    if proxy:
        try:
            p = urlsplit(proxy)
            if p.scheme.lower() not in PROXY_SCHEMES or not p.hostname:
                raise ValueError
            p.port
        except ValueError:
            raise AppError("پراکسی باید شبیه socks5://127.0.0.1:10808 یا http://127.0.0.1:8080 باشد.") from None
    return {
        "wait_until": wait_until,
        "timeout": int(number("timeout", 5, 300, default_timeout)),
        "wait": number("wait", 0, 60, None),
        "selector": _clean_str(raw.get("selector"), "انتخابگر CSS", 500),
        "user_agent": _clean_str(raw.get("user_agent"), "User-Agent", 500),
        "script": _clean_str(raw.get("script"), "کد جاوااسکریپت", 20000),
        "proxy": proxy,
        "stealth": raw.get("stealth") is True,
        "obey_robots": raw.get("obey_robots") is True,
    }


def build_args(url, operation, opts, screenshot_path=None):
    """Arguments after the executable. Values use --flag=value so they can never be read as flags."""
    if operation not in OPERATIONS:
        raise AppError("نوع خروجی پشتیبانی نمی‌شود.")
    dump, _ = OPERATIONS[operation]
    args = ["fetch", url, f"--timeout={opts['timeout']}", f"--wait-until={opts['wait_until']}"]
    if dump:
        args.append(f"--dump={dump}")
    if operation == "eval":
        if not opts["script"]:
            raise AppError("برای «اجرای جاوااسکریپت» یک عبارت بنویسید؛ مثلاً document.title")
        args.append(f"--eval={opts['script']}")
    if operation == "screenshot":
        args.append(f"--screenshot={screenshot_path}")
    if opts["wait"] is not None:
        args.append(f"--wait={opts['wait']:g}")
    # obscura 0.2.7 ignores --eval and prints the HTML whenever --selector is also given,
    # so the selector is dropped for JavaScript runs (execute() tells the user).
    if opts["selector"] and operation != "eval":
        args.append(f"--selector={opts['selector']}")
    if opts["user_agent"]:
        args.append(f"--user-agent={opts['user_agent']}")
    if opts["proxy"]:
        args.append(f"--proxy={opts['proxy']}")
    if opts["stealth"]:
        args.append("--stealth")
    if opts["obey_robots"]:
        args.append("--obey-robots")
    return args


# ---------------------------------------------------------------- processes

def child_env():
    # Keep the normal Windows environment (SystemDrive, APPDATA, proxy variables...)
    # so obscura.exe behaves exactly as it does in a terminal. Only the SSRF guard
    # is pinned on and Python start-up hooks are dropped.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PYTHON")}
    env["OBSCURA_ALLOW_PRIVATE_NETWORK"] = "0"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def run_process(argv, timeout=60, max_output=MAX_OUTPUT, cancel=None, cwd=None):
    """Run argv without a shell, draining both pipes; returns (exit_code, stdout_bytes, stderr_text)."""
    try:
        proc = subprocess.Popen(argv, shell=False, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd,
                                env=child_env(), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError:
        raise AppError("فایل اجرایی Obscura باز نشد؛ مسیر آن و DLLهای کنارش را بررسی کنید.") from None
    chunks = queue.Queue(maxsize=16)
    stop = threading.Event()

    def reader(pipe, label):
        try:
            while not stop.is_set():
                data = pipe.read1(65536)
                if not data:
                    break
                while not stop.is_set():
                    try:
                        chunks.put((label, data), timeout=0.05)
                        break
                    except queue.Full:
                        pass
        finally:
            pipe.close()
            while not stop.is_set():
                try:
                    chunks.put((label, None), timeout=0.05)
                    break
                except queue.Full:
                    pass

    threads = [threading.Thread(target=reader, args=(pipe, label), daemon=True)
               for pipe, label in ((proc.stdout, "out"), (proc.stderr, "err"))]
    for t in threads:
        t.start()
    result = {"out": bytearray(), "err": bytearray()}
    deadline, ended, size = time.monotonic() + timeout, 0, 0
    try:
        while ended < 2:
            if cancel is not None and cancel.is_set():
                raise AppError("عملیات لغو شد.")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AppError(f"مهلت {timeout:g} ثانیه‌ای تمام شد و فرایند متوقف شد. "
                               "مهلت را بیشتر کنید یا «صبر تا» را روی domcontentloaded بگذارید.")
            try:
                label, data = chunks.get(timeout=min(remaining, 0.1))
            except queue.Empty:
                continue
            if data is None:
                ended += 1
                continue
            size += len(data)
            if size > max_output:
                raise AppError("خروجی از سقف مجاز بزرگ‌تر شد؛ max_output_bytes را در config.json بیشتر کنید.")
            result[label].extend(data)
        try:
            code = proc.wait(timeout=max(0.001, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            raise AppError("مهلت اجرا تمام شد و فرایند متوقف شد.") from None
        return code, bytes(result["out"]), result["err"].decode("utf-8", errors="replace")
    finally:
        stop.set()
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        for t in threads:
            t.join(timeout=0.5)


def explain_error(code, stderr):
    """Turn Obscura's English error into a short Persian hint plus the original details."""
    lines = (clean_log_line(line) for line in stderr.splitlines())
    detail = "\n".join(line for line in lines if line and not NOISE.match(line)).strip()
    low = detail.lower()
    if "private/internal ip" in low or "ssrf" in low:
        hint = "دسترسی به آدرس‌های محلی و شبکهٔ خصوصی (مثل 127.0.0.1 یا 192.168.x.x) توسط محافظ Obscura بسته است."
    elif "timeout" in low or "timed out" in low:
        hint = "صفحه در زمان تعیین‌شده بارگذاری نشد؛ مهلت را بیشتر کنید یا از پراکسی استفاده کنید."
    elif "dns" in low or "resolve" in low or "no such host" in low:
        hint = "نام دامنه پیدا نشد؛ نشانی را بررسی کنید."
    elif "tls" in low or "connect" in low or "network error" in low:
        hint = "اتصال به سایت برقرار نشد (شبکه، فیلترینگ یا پراکسی را بررسی کنید)."
    elif "proxy" in low:
        hint = "اتصال به پراکسی برقرار نشد؛ نشانی و پورت پراکسی را بررسی کنید."
    else:
        hint = f"Obscura با کد {code} متوقف شد."
    return hint + ("\n\n" + detail[:3000] if detail else "")


def tidy_text(text):
    """Make text/markdown dumps pleasant to read before showing or saving them."""
    # TODO(human): rendered pages produce many empty and whitespace-only lines.
    return text


def parse_links(out):
    items = []
    for line in out.splitlines():
        if line.strip():
            href, _, label = line.partition("\t")
            items.append({"href": href.strip(), "text": label.strip()})
    return items


def parse_assets(out):
    items = []
    for line in out.splitlines():
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict) and isinstance(value.get("url"), str):
            items.append({"href": value["url"], "text": str(value.get("type", ""))})
    return items


def display_command(args):
    """Human-readable equivalent command for the UI (Windows quoting)."""
    shown = ["obscura"] + [("--screenshot=page.png" if a.startswith("--screenshot=") else a) for a in args]
    return subprocess.list2cmdline(shown)


def inspect_executable(configured=""):
    candidate = configured or shutil.which("obscura")
    if not candidate:
        return {"path": "", "version": "", "screenshot": False}
    path = Path(candidate).expanduser().resolve()
    if not path.is_file():
        raise AppError("مسیر obscura_executable در config.json به یک فایل اشاره نمی‌کند.")
    code, version, _ = run_process([str(path), "--version"], timeout=10, max_output=65536)
    _, help_text, _ = run_process([str(path), "fetch", "--help"], timeout=10, max_output=65536)
    return {"path": str(path), "version": version.decode("utf-8", "replace").strip() if code == 0 else "",
            "screenshot": b"--screenshot" in help_text}


# ---------------------------------------------------------------- adapter

class Adapter:
    def __init__(self, demo=False, executable="", timeout=60, max_output=MAX_OUTPUT, proxy=""):
        self.demo = demo
        self.timeout = timeout
        self.max_output = max_output
        self.proxy = proxy
        self.cancel = threading.Event()
        self.info = ({"path": str(FAKE), "version": "obscura fixture (OFFLINE DEMO)", "screenshot": True}
                     if demo else inspect_executable(executable))

    def base_argv(self):
        if self.demo:
            return [sys.executable, "-I", str(FAKE)]
        if not self.info["path"]:
            raise AppError("Obscura پیدا نشد. مسیر obscura.exe را در config.json (کلید obscura_executable) بنویسید.")
        return [self.info["path"]]

    def execute(self, url, operation, raw_options=None):
        url = normalize_url(url)
        if operation not in OPERATIONS:
            raise AppError("نوع خروجی پشتیبانی نمی‌شود.")
        if operation == "screenshot" and not self.info["screenshot"]:
            raise AppError("این نسخهٔ Obscura قابلیت عکس (render) ندارد.")
        opts = normalize_options(raw_options, self.timeout, self.proxy)
        self.cancel.clear()
        started = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="obscura_ui_") as work:
            shot = Path(work) / "page.png"
            args = build_args(url, operation, opts, shot)
            # Obscura's own --timeout bounds navigation; the process gets extra room
            # for start-up, the adaptive settle (<=5s) and screenshot rendering.
            budget = opts["timeout"] + (opts["wait"] or 5) + 30
            code, out_bytes, err = run_process(self.base_argv() + args, budget, self.max_output,
                                               cancel=self.cancel, cwd=work)
            if code:
                raise AppError(explain_error(code, err))
            png = b""
            if operation == "screenshot":
                if not shot.is_file():
                    raise AppError("Obscura عکسی تولید نکرد." + ("\n\n" + err.strip() if err.strip() else ""))
                if shot.stat().st_size > MAX_SCREENSHOT:
                    raise AppError("فایل عکس بیش از حد بزرگ است.")
                png = shot.read_bytes()

        out = out_bytes.decode("utf-8", errors="replace")
        final_url, title, warnings = url, "", []
        for line in map(clean_log_line, err.splitlines()):
            m = PAGE_LOADED.match(line)
            if m:
                final_url, title = m.group(1), m.group(2)
            elif OWN_WARNING.match(line):
                warnings.append(line[:400])
        if operation == "eval" and opts["selector"]:
            warnings.insert(0, "«منتظر عنصر CSS» با جاوااسکریپت کار نمی‌کند (محدودیت Obscura 0.2.7) و نادیده گرفته شد.")
        if operation in ("text", "markdown"):
            out = tidy_text(out)
        items = parse_links(out) if operation == "links" else parse_assets(out) if operation == "assets" else None
        result = {
            "id": uuid.uuid4().hex, "operation": operation, "url": url, "final_url": final_url,
            "title": title, "text": out, "items": items, "warnings": warnings[:20],
            "elapsed_ms": int((time.monotonic() - started) * 1000), "bytes": len(png) or len(out_bytes),
            "command": display_command(args), "demo": self.demo, "ext": OPERATIONS[operation][1],
            "image": ("data:image/png;base64," + base64.b64encode(png).decode("ascii")) if png else None,
            "_png": png,
        }
        return result


# ---------------------------------------------------------------- saving

def save_result(folder, result):
    if not folder:
        raise AppError("ابتدا پوشهٔ خروجی را انتخاب کنید (یا output_directory را در config.json بنویسید).")
    root = Path(folder).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise AppError("پوشهٔ خروجی معتبر نیست.")
    operation = result.get("operation")
    if operation not in OPERATIONS:
        raise AppError("نوع خروجی برای ذخیره مجاز نیست.")
    ext = OPERATIONS[operation][1]
    host = re.sub(r"[^a-z0-9.-]", "", (urlsplit(result.get("url", "")).hostname or "page").lower())[:60] or "page"
    # The filename is generated here; it is never taken from the HTTP request.
    name = f"obscura_{host}_{operation}_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.{ext}"
    target = root / name
    if target.resolve().parent != root:
        raise AppError("مسیر ذخیره از پوشهٔ انتخاب‌شده خارج است.")
    try:
        if operation == "screenshot":
            with target.open("xb") as f:
                f.write(result["_png"])
        else:
            body = (json.dumps(result["items"], ensure_ascii=False, indent=2)
                    if result.get("items") is not None else result["text"])
            with target.open("x", encoding="utf-8", newline="\n") as f:
                f.write(body)
    except FileExistsError:
        raise AppError("فایلی با همین نام وجود دارد؛ دوباره ذخیره کنید.") from None
    return str(target.resolve())
