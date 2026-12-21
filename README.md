<div align="center">

# 🔆 Obscura Studio

**A beautiful, zero-dependency desktop GUI for the [Obscura](https://github.com/h4ckf0r0day/obscura) headless browser.**

Paste a URL → get clean text, Markdown, links, HTML, assets, a screenshot, or the result of your own JavaScript.
No terminal, no flags to remember.

![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)
![Dependencies](https://img.shields.io/badge/dependencies-zero-brightgreen)
![Platform](https://img.shields.io/badge/platform-Windows-0078D6?logo=windows&logoColor=white)
![License](https://img.shields.io/badge/license-MIT-blue)
![UI](https://img.shields.io/badge/UI-Persian%20%2F%20RTL-f0a43c)

![Obscura Studio demo: paste a URL, click Get, see every link](docs/demo.gif)

</div>

---

## ✨ What it does

Obscura Studio wraps every `obscura fetch` output mode in one window:

| Mode | What you get |
|---|---|
| 📝 **Text** | Readable page text |
| 🧾 **Markdown** | The page converted to Markdown, ready for notes or LLM prompts |
| 🔗 **Links** | Every link in a searchable, filterable table |
| 🧱 **HTML** | The rendered DOM after JavaScript ran |
| 🖼️ **Screenshot** | A PNG of the page, previewed in the app |
| 📦 **Assets** | Scripts, stylesheets, images and icons the page loads |
| ⚡ **JavaScript** | Run your own expression on the page and see the result |

Plus:

- **Advanced options:** wait-until (`load` … `networkidle0`), extra wait, wait for a CSS selector, custom user agent, proxy (http / socks5), stealth mode, obey `robots.txt`, timeout.
- **One-click save** of any result to a folder you choose (JSON for links/assets, PNG for screenshots).
- **The equivalent CLI command** for every run, so you can copy it into your own scripts.
- **History** of your last runs, **cancel** button for slow pages, clear error messages.

## 🚀 Quick start

1. Install [Obscura](https://github.com/h4ckf0r0day/obscura) so `obscura` is on your `PATH` (or set its path in `config.json`).
2. Install Python 3.10+. **No `pip install` needed:** standard library only.
3. Run:

```powershell
git clone https://github.com/hamrezoffic-source/obscura-studio.git
cd obscura-studio
python app.py
```

Your browser opens at `http://127.0.0.1:8765`. On Windows you can also double-click `start.cmd`.

On Linux or macOS, run `./start.sh` from the checkout with Python 3.10+ available as `python3`. Use `./start-demo.sh` to try the offline demo. Both scripts forward options, for example `./start-demo.sh --no-browser --port 9000`.

**No Obscura yet?** Try the UI with built-in sample data:

```powershell
python app.py --demo
```

| Option | Meaning |
|---|---|
| `--port 9000` | Use another port |
| `--demo` | Offline sample data instead of `obscura.exe` |
| `--no-browser` | Don't open the browser automatically |

`config.json` sets the default port, save folder, Obscura path, proxy, timeout and output size limit.

## 🔒 Security

The server only listens on `127.0.0.1`. Every API call needs a per-session CSRF token and a matching `Origin`/`Host`, and the page ships with a strict Content-Security-Policy. Results are rendered as text, never as HTML. Obscura's built-in guard against private and local addresses stays on.

## 🧪 Tests

```powershell
python -m unittest test_app
# Also hit the real network with the real obscura binary:
$env:OBSCURA_REAL=1; python -m unittest test_app
```

## 🗺️ Roadmap & ideas

Good first contributions, open an issue to pick one up:

- [ ] English UI toggle (the UI is Persian/RTL today)
- [ ] Batch mode: a list of URLs → one folder of results
- [ ] `obscura scrape` support
- [ ] macOS / Linux launch scripts
- [ ] Dark/light theme switch
- [ ] Clean up empty lines in Text/Markdown output (`tidy_text` in `backend.py`)

## 🤝 Contributing

Issues, ideas and pull requests are very welcome. If something breaks on a site, please open an issue with the URL, the mode, and the command shown in the app's side panel.

If this tool saves you time, a ⭐ helps others find it.

## 🙏 Credits

Built on top of [**Obscura**](https://github.com/h4ckf0r0day/obscura) by h4ckf0r0day. Obscura Studio is an independent community project and is not affiliated with the Obscura authors.

---

<div dir="rtl">

## 🇮🇷 به فارسی

**Obscura Studio** یک رابط گرافیکی زیبا و بدون وابستگی برای مرورگر بی‌سر **Obscura** است. نشانی سایت را می‌دهید و متن، مارک‌داون، لینک‌ها، کد HTML، فایل‌های صفحه، عکس صفحه یا نتیجه‌ی جاوااسکریپت خودتان را می‌گیرید، بدون اینکه دستوری در ترمینال بنویسید.

**اجرا:** Obscura و پایتون ۳.۱۰ یا بالاتر را نصب کنید، بعد `python app.py` را اجرا کنید یا روی `start.cmd` دوبار کلیک کنید. برای امتحان بدون Obscura هم دستور `python app.py --demo` هست.

پیشنهاد، گزارش مشکل و Pull Request با آغوش باز پذیرفته می‌شود. اگر به کارتان آمد، یک ⭐ بدهید.

</div>
