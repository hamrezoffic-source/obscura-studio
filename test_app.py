import http.client
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from app import LocalServer
from backend import (Adapter, AppError, build_args, explain_error, inspect_executable, normalize_options,
                     normalize_url, parse_assets, parse_links, run_process, save_result)

OPTS = normalize_options({}, 30)


class ParsingTests(unittest.TestCase):
    def test_links_are_tab_separated(self):
        # Real obscura 0.2.7 output for https://example.com/
        self.assertEqual(parse_links("https://iana.org/help/example-domains\tLearn more\n\n"),
                         [{"href": "https://iana.org/help/example-domains", "text": "Learn more"}])
        self.assertEqual(parse_links("https://a.com/"), [{"href": "https://a.com/", "text": ""}])

    def test_assets_json_lines(self):
        out = '{"url":"https://example.com/s.js","type":"script"}\nnot json\n{"url":"data:,","type":"icon"}'
        self.assertEqual([i["href"] for i in parse_assets(out)], ["https://example.com/s.js", "data:,"])

    def test_explain_error_hints(self):
        self.assertIn("محلی", explain_error(1, "Error: Access to private/internal IP address 127.0.0.1 is not allowed"))
        self.assertIn("اتصال", explain_error(1, "Error: tls handshake eof"))
        self.assertNotIn("Fetching", explain_error(1, "Fetching https://a.com/...\nError: boom"))


class ArgumentTests(unittest.TestCase):
    def test_url_normalization(self):
        self.assertEqual(normalize_url("example.com"), "https://example.com")
        self.assertEqual(normalize_url(" https://fa.wikipedia.org/ "), "https://fa.wikipedia.org/")
        for bad in (None, "", "ftp://a.com", "file:///C:/Windows", "https://a b.com", "https://a.com:99999/", "javascript:alert(1)"):
            with self.subTest(url=bad), self.assertRaises(AppError):
                normalize_url(bad)

    def test_values_cannot_become_flags(self):
        opts = normalize_options({"selector": "--eval=bad", "user_agent": "-x", "script": "a\"b c"}, 30)
        args = build_args("https://a.com/", "eval", opts)
        self.assertNotIn("--selector=--eval=bad", args)  # obscura drops --eval when --selector is set
        self.assertIn("--selector=--eval=bad", build_args("https://a.com/", "text", opts))
        self.assertIn("--user-agent=-x", args)
        self.assertIn('--eval=a"b c', args)
        self.assertEqual(args[:2], ["fetch", "https://a.com/"])

    def test_operation_flags(self):
        self.assertIn("--dump=links", build_args("https://a.com/", "links", OPTS))
        self.assertIn("--screenshot=C:/t/p.png", build_args("https://a.com/", "screenshot", OPTS, "C:/t/p.png"))
        with self.assertRaises(AppError):
            build_args("https://a.com/", "eval", OPTS)  # empty script
        with self.assertRaises(AppError):
            build_args("https://a.com/", "cookies", OPTS)

    def test_option_validation(self):
        o = normalize_options({"wait_until": "networkidle0", "timeout": 90, "wait": 2.5, "stealth": True,
                               "proxy": "socks5://127.0.0.1:10808"}, 30)
        args = build_args("https://a.com/", "text", o)
        for flag in ("--wait-until=networkidle0", "--timeout=90", "--wait=2.5", "--stealth", "--proxy=socks5://127.0.0.1:10808"):
            self.assertIn(flag, args)
        for bad in ({"wait_until": "soon"}, {"timeout": 1}, {"timeout": "9"}, {"wait": 999}, {"proxy": "ftp://x"},
                    {"selector": "a\x00b"}):
            with self.subTest(opts=bad), self.assertRaises(AppError):
                normalize_options(bad, 30)
        self.assertFalse(normalize_options({"stealth": "yes"}, 30)["stealth"])


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.a = Adapter(demo=True, timeout=30)

    def test_text_and_metadata(self):
        r = self.a.execute("example.com", "text")
        self.assertIn("آزمایشی", r["text"])
        self.assertEqual(r["title"], "صفحهٔ نمونه")
        self.assertEqual(r["url"], "https://example.com")
        self.assertEqual(r["warnings"], [])
        self.assertTrue(r["command"].startswith("obscura fetch https://example.com "))

    def test_links_and_screenshot(self):
        r = self.a.execute("https://example.com/", "links")
        self.assertEqual(r["items"][1], {"href": "https://example.org/about", "text": "دربارهٔ ما"})
        shot = self.a.execute("https://example.com/", "screenshot")
        self.assertTrue(shot["_png"].startswith(b"\x89PNG"))
        self.assertTrue(shot["image"].startswith("data:image/png;base64,"))
        self.assertIn("--screenshot=page.png", shot["command"])

    def test_errors(self):
        with self.assertRaisesRegex(AppError, "محلی"):
            self.a.execute("https://example.com/__test_private", "text")
        with self.assertRaisesRegex(AppError, "کد 3"):
            self.a.execute("https://example.com/__test_error", "text")
        with self.assertRaisesRegex(AppError, "سقف"):
            Adapter(demo=True, max_output=1024).execute("https://example.com/__test_large", "text")

    def test_timeout_and_cancel(self):
        with self.assertRaisesRegex(AppError, "مهلت"):
            run_process([sys.executable, "-c", "import time; time.sleep(30)"], timeout=0.3)
        timer = threading.Timer(0.3, self.a.cancel.set)
        timer.start()
        started = time.monotonic()
        with self.assertRaisesRegex(AppError, "لغو"):
            self.a.execute("https://example.com/__test_timeout", "text")
        self.assertLess(time.monotonic() - started, 5)

    def test_missing_executable(self):
        with patch("backend.shutil.which", return_value=None):
            self.assertEqual(inspect_executable()["path"], "")
            with self.assertRaisesRegex(AppError, "پیدا نشد"):
                Adapter(demo=False).execute("https://example.com/", "text")

    def test_save_formats(self):
        with tempfile.TemporaryDirectory() as folder:
            text = Path(save_result(folder, self.a.execute("https://example.com/", "text")))
            self.assertEqual(text.suffix, ".txt")
            self.assertIn("example.com", text.name)
            links = Path(save_result(folder, self.a.execute("https://example.com/", "links")))
            self.assertEqual(json.loads(links.read_text(encoding="utf-8"))[0]["href"], "https://example.com/")
            shot = Path(save_result(folder, self.a.execute("https://example.com/", "screenshot")))
            self.assertTrue(shot.read_bytes().startswith(b"\x89PNG"))
            self.assertEqual({p.parent for p in (text, links, shot)}, {Path(folder).resolve()})
        with self.assertRaises(AppError):
            save_result("", {"operation": "text", "text": "x"})


@unittest.skipUnless(os.environ.get("OBSCURA_REAL") and shutil.which("obscura"), "set OBSCURA_REAL=1 to hit the network")
class RealObscuraTests(unittest.TestCase):
    def test_example_com(self):
        a = Adapter(timeout=40)
        self.assertEqual(a.execute("https://example.com/", "eval", {"script": "document.title"})["text"].strip(), "Example Domain")
        self.assertTrue(a.execute("https://example.com/", "links")["items"])


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.server = LocalServer(0, Adapter(demo=True), self.tmp.name)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.tmp.cleanup()

    def request(self, method, path, data=None, overrides=None, raw_body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        headers = {"Origin": self.server.origin, "X-CSRF-Token": self.server.token, "Content-Type": "application/json"}
        headers.update(overrides or {})
        body = raw_body if raw_body is not None else (json.dumps(data or {}) if method == "POST" else None)
        conn.request(method, path, body=body, headers=headers)
        response = conn.getresponse()
        output = response.status, response.read(), dict(response.getheaders())
        conn.close()
        return output

    def test_run_save_roundtrip(self):
        code, body, _ = self.request("POST", "/api/run", {"url": "https://example.com/", "operation": "screenshot"})
        self.assertEqual(code, 200)
        result = json.loads(body)
        self.assertNotIn("_png", result)
        code, body, _ = self.request("POST", "/api/save", {"id": result["id"], "filename": "../bad.txt"})
        self.assertEqual(code, 200)
        self.assertEqual(Path(json.loads(body)["path"]).parent, Path(self.tmp.name).resolve())

    def test_localhost_host_allowed(self):
        port = self.server.server_port
        code, _, _ = self.request("POST", "/api/status", overrides={"Host": f"localhost:{port}", "Origin": f"http://localhost:{port}"})
        self.assertEqual(code, 200)

    def test_csrf_origin_host_and_fetch_site(self):
        for headers in ({"Origin": "https://evil.example"}, {"X-CSRF-Token": "bad"}, {"Host": "evil.example"},
                        {"Sec-Fetch-Site": "cross-site"}, {"Origin": "null"}, {"Origin": ""}):
            with self.subTest(headers=headers):
                code, _, _ = self.request("POST", "/api/run", {"url": "https://example.com/", "operation": "text"}, headers)
                self.assertEqual(code, 403)

    def test_page_security(self):
        code, body, headers = self.request("GET", "/")
        self.assertEqual(code, 200)
        self.assertIn(self.server.token.encode(), body)
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        _, js, _ = self.request("GET", "/app.js")
        self.assertNotIn(b"innerHTML", js)
        self.assertEqual(self.request("GET", "/../config.json")[0], 404)

    def test_bad_bodies(self):
        self.assertEqual(self.request("POST", "/api/run", overrides={"Content-Length": "90000"}, raw_body="")[0], 400)
        self.assertEqual(self.request("POST", "/api/run", raw_body="{")[0], 400)
        self.assertEqual(self.request("POST", "/api/run", overrides={"Content-Type": "text/plain"})[0], 415)

    def test_busy_and_cancel_bypass_lock(self):
        self.server.action_lock.acquire()
        try:
            self.assertEqual(self.request("POST", "/api/run", {})[0], 409)
            self.assertEqual(self.request("POST", "/api/cancel")[0], 200)
            self.assertEqual(self.request("POST", "/api/status")[0], 200)
        finally:
            self.server.action_lock.release()

    def test_stop(self):
        self.assertEqual(self.request("POST", "/api/stop")[0], 200)
        self.thread.join(timeout=2)
        self.assertFalse(self.thread.is_alive())


if __name__ == "__main__":
    unittest.main(verbosity=2)
