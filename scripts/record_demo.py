"""ضبط ویدیوی دمو از Obscura Studio با Playwright (پایتون)."""

from pathlib import Path
import os
import tempfile
from playwright.sync_api import sync_playwright

APP_URL = os.environ.get("APP_URL", "http://127.0.0.1:8790/")
TARGET_URL = "https://en.wikipedia.org/wiki/Headless_browser"


def main() -> None:
    video_dir = os.environ.get("VIDEO_DIR") or tempfile.mkdtemp(prefix="obscura-demo-")
    Path(video_dir).mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            viewport={"width": 1280, "height": 800},
            device_scale_factor=1,
            record_video_dir=video_dir,
            record_video_size={"width": 1280, "height": 800},
        )
        page = context.new_page()
        video = page.video

        try:
            page.goto(APP_URL, wait_until="networkidle")
            # صبر کوتاه روی صفحه خالی برای نمایش اولیه برنامه
            page.wait_for_timeout(1000)

            # انتخاب حالت «لینک‌ها» با کلیک روی برچسب قابل مشاهده
            page.locator('label:has(input[name="op"][value="links"])').click()
            page.wait_for_timeout(200)

            # تایپ نشانی صفحه به صورت کاراکتر به کاراکتر
            page.locator("#url").click()
            page.keyboard.type(TARGET_URL, delay=45)

            page.wait_for_timeout(400)
            page.locator("#run").click()

            # صبر برای نمایش دکمه لغو (شروع درخواست) و سپس پنهان شدن آن (پایان دریافت)
            try:
                page.locator("#cancel").wait_for(state="visible", timeout=10000)
            except Exception:
                pass
            page.locator("#cancel").wait_for(state="hidden", timeout=60000)

            rows = page.locator("#output tbody tr").count()
            if rows == 0:
                raise RuntimeError("جدول لینک‌ها بعد از اتمام درخواست خالی است.")

            # مکث روی نتیجه نهایی برای خوانایی
            page.wait_for_timeout(2500)
            print(f"ROWS={rows}")
        finally:
            context.close()
            browser.close()

        print(f"VIDEO_PATH={video.path()}")


if __name__ == "__main__":
    main()
