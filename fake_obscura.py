"""Offline stand-in for obscura.exe used by --demo and the tests.

Its output formats copy what the real obscura 0.2.7 prints (checked by hand):
links are TAB-separated "url<TAB>text" lines, assets are JSON lines, progress
goes to stderr as 'Fetching ...' / 'Page loaded: URL - "Title"'. No network.
"""
import json
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")
PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                    "1f15c4890000000d49444154789c6360f8cf000000030101005fe5b6f30000000049454e44ae426082")


def main():
    args = sys.argv[1:]
    if args == ["--version"]:
        print("obscura fixture (OFFLINE)")
        return
    if args == ["fetch", "--help"]:
        print("Offline fixture: fetch URL --dump ... --eval ... -s, --screenshot <FILE>")
        return
    if len(args) < 2 or args[0] != "fetch":
        sys.exit("Invalid fixture arguments")
    url = args[1]
    flags = dict(a[2:].split("=", 1) for a in args[2:] if a.startswith("--") and "=" in a)
    print(f"Fetching {url}...", file=sys.stderr)
    if "/__test_timeout" in url:
        time.sleep(60)
    if "/__test_large" in url:
        sys.stdout.write("x" * (4 * 1024 * 1024))
        return
    if "/__test_private" in url:
        print(f"Error: Failed to navigate to {url}: Network error: Access to private/internal IP address 127.0.0.1 is not allowed",
              file=sys.stderr)
        sys.exit(1)
    if "/__test_error" in url:
        print("Error: simulated failure", file=sys.stderr)
        sys.exit(3)
    print(f'Page loaded: {url} - "صفحهٔ نمونه"', file=sys.stderr)
    if "screenshot" in flags:
        with open(flags["screenshot"], "wb") as f:
            f.write(PNG)
        print(f"Screenshot written: {flags['screenshot']} ({len(PNG)} bytes)", file=sys.stderr)
    elif "eval" in flags:
        print("صفحهٔ نمونه")
    else:
        dump = flags.get("dump", "html")
        if dump == "links":
            print(f"{url}\tنمونهٔ ساختگی\nhttps://example.org/about\tدربارهٔ ما")
        elif dump == "assets":
            print(json.dumps({"url": url + "app.js", "type": "script"}))
        elif dump == "html":
            print("<!doctype html><title>صفحهٔ نمونه</title><p>حالت آزمایشی</p>")
        else:
            print("حالت آزمایشی — دادهٔ ساختگی؛ این محتوای سایت نیست.\nنشانی واردشده: " + url)


if __name__ == "__main__":
    main()
