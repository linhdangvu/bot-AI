"""
fb_watcher/browser.py
----------------------
Khởi tạo Chrome với profile có sẵn và xác nhận đăng nhập.
"""

from playwright.async_api import (
    async_playwright,
    BrowserContext,
    Page,
    TimeoutError as PWTimeoutError,
)

from . import config as cfg
from .utils import safe_delay


async def create_context(playwright) -> BrowserContext:
    """
    Mở Chrome persistent context từ profile local.
    Giữ nguyên phiên đăng nhập — không cần nhập lại mật khẩu.
    """
    full_profile = str(cfg.USER_DATA_DIR / cfg.PROFILE_DIRECTORY)

    context = await playwright.chromium.launch_persistent_context(
        user_data_dir=full_profile,
        executable_path=str(cfg.CHROME_EXECUTABLE),
        headless=cfg.HEADLESS,
        args=[
            "--disable-blink-features=AutomationControlled",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-notifications",
            "--disable-popup-blocking",
        ],
        viewport={"width": 1280, "height": 900},
        locale="vi-VN",
        timezone_id="Asia/Ho_Chi_Minh",
    )

    # Ẩn dấu hiệu automation cơ bản
    await context.add_init_script(
        "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
    )
    return context


async def verify_login(page: Page) -> bool:
    """
    Trả về True nếu đã đăng nhập Facebook, False nếu chưa.
    Kiểm tra bằng URL và sự có mặt của div[role="feed"].
    """
    try:
        await page.goto("https://www.facebook.com/", timeout=cfg.PAGE_TIMEOUT_MS)
        await page.wait_for_load_state("domcontentloaded")
        await safe_delay(2)

        if "login" in page.url or "checkpoint" in page.url:
            return False

        try:
            await page.wait_for_selector('div[role="feed"]', timeout=8_000)
            return True
        except PWTimeoutError:
            pass

        return "facebook.com" in page.url and "login" not in page.url

    except Exception:
        return False
