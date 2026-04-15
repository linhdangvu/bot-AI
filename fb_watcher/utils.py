"""
fb_watcher/utils.py
--------------------
Các hàm tiện ích dùng chung: delay, text, filename, thư mục.
"""

import asyncio
import random
import re
from pathlib import Path

from . import config as cfg


async def safe_delay(seconds: float | None = None) -> None:
    """Chờ ngẫu nhiên ±1s quanh giá trị base để tránh pattern bot."""
    base = seconds if seconds is not None else cfg.MIN_DELAY_SECONDS
    wait = base + random.uniform(0.5, 1.5)
    await asyncio.sleep(wait)


async def scroll_down(page, times: int = 3) -> None:
    """Cuộn xuống cuối trang nhiều lần để trigger infinite scroll."""
    for _ in range(times):
        await page.keyboard.press("End")
        await safe_delay(1.5)


def clean_text(text: str, max_len: int = 2000) -> str:
    """Chuẩn hóa khoảng trắng và giới hạn độ dài."""
    if not text:
        return ""
    return re.sub(r"\s+", " ", text.strip())[:max_len]


def safe_filename(name: str, max_len: int = 50) -> str:
    """
    Tạo tên file/folder hợp lệ trên macOS và Linux.
    Bỏ ký tự đặc biệt, thay khoảng trắng bằng gạch dưới.
    """
    name = re.sub(r'[/:*?"<>|\\]', "", name)
    name = re.sub(r"\s+", "_", name.strip())
    return name[:max_len] if name else "post"


def make_dir(path: Path) -> Path:
    """Tạo thư mục (kể cả thư mục cha) nếu chưa tồn tại."""
    path.mkdir(parents=True, exist_ok=True)
    return path


def make_image_dir(subpath: str) -> Path:
    """Tạo thư mục con bên trong IMAGES_DIR."""
    return make_dir(cfg.IMAGES_DIR / subpath)
