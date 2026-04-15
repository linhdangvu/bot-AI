"""
fb_watcher/screenshot.py
-------------------------
Engine chụp ảnh bài viết: element screenshot hoặc fullpage fallback.
"""

from datetime import datetime
from pathlib import Path

from . import config as cfg
from .utils import safe_delay


async def _shoot_element(element, save_path: Path, page) -> bool:
    """Chụp đúng vùng element. Fallback fullpage nếu thất bại."""
    try:
        await element.scroll_into_view_if_needed()
        await safe_delay(0.5)
        await element.screenshot(path=str(save_path), type="png")
        return True
    except Exception:
        return await _shoot_fullpage(page, save_path)


async def _shoot_fullpage(page, save_path: Path) -> bool:
    """Chụp toàn bộ vùng nhìn thấy của trang."""
    try:
        await page.screenshot(path=str(save_path), full_page=False, type="png")
        return True
    except Exception:
        return False


async def take_screenshot(
    element,
    page,
    save_dir: Path,
    index: int,
    prefix: str = "post",
) -> str:
    """
    Chụp ảnh một bài viết và lưu vào save_dir.

    Returns:
        Đường dẫn tương đối so với OUTPUT_DIR (để lưu vào JSON).
        Chuỗi rỗng nếu screenshot tắt hoặc thất bại.
    """
    if not cfg.ENABLE_SCREENSHOTS:
        return ""

    ts = datetime.now().strftime("%H%M%S")
    filename = f"{prefix}_{index:03d}_{ts}.png"
    save_path = save_dir / filename

    if cfg.SCREENSHOT_MODE == "element" and element is not None:
        success = await _shoot_element(element, save_path, page)
    else:
        success = await _shoot_fullpage(page, save_path)

    if success:
        try:
            return str(save_path.relative_to(cfg.OUTPUT_DIR))
        except ValueError:
            return str(save_path)
    return ""
