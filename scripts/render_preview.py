"""رندر تصویر پیش‌نمایش شبکه‌های اجتماعی (1280×640) با Playwright (پایتون)."""

from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
HTML_PATH = ROOT / "docs" / "social-preview.html"
OUT_PATH = ROOT / "docs" / "social-preview.png"


def main() -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            viewport={"width": 1280, "height": 640},
            device_scale_factor=1,
        )
        page = context.new_page()
        try:
            page.goto(HTML_PATH.as_uri(), wait_until="load")
            page.wait_for_timeout(200)
            page.screenshot(path=str(OUT_PATH), full_page=False)
        finally:
            context.close()
            browser.close()

    print(f"PREVIEW_PATH={OUT_PATH}")
    print(f"PREVIEW_BYTES={OUT_PATH.stat().st_size}")


if __name__ == "__main__":
    main()
