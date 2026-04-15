"""
fb_watcher/extractor.py
------------------------
Logic trích xuất thông tin từ một phần tử bài viết (dùng chung cho Feed và Group).

SELECTOR NOTE: Facebook thay đổi class CSS thường xuyên.
Các selector ở đây ưu tiên thuộc tính ngữ nghĩa (role, aria-label, data-*)
để bền hơn với cập nhật giao diện. Nếu trả về rỗng → kiểm tra tại đây trước.
"""

from typing import Optional

from .models import Post
from .utils import clean_text


async def extract_post(article) -> Optional[Post]:
    """
    Trích xuất author / content / time / url từ một article element.
    Trả về None nếu không đủ thông tin tối thiểu.
    """
    post = Post()

    try:
        # ── Tác giả ──────────────────────────────────────────────────────────
        # SELECTOR NOTE: thường nằm trong h2/h3 hoặc strong bên trong article
        for sel in ["h2 a", "h3 a", "strong a", '[data-testid="story-subtitle"] a']:
            try:
                el = article.locator(sel).first
                if await el.count() > 0:
                    post.author = clean_text(await el.inner_text())
                    break
            except Exception:
                continue

        # ── Nội dung bài viết ────────────────────────────────────────────────
        # SELECTOR NOTE: Facebook dùng data-ad-comet-preview hoặc data-testid
        for sel in [
            '[data-ad-comet-preview="message"]',
            '[data-testid="post_message"]',
            'div[dir="auto"]',
        ]:
            try:
                el = article.locator(sel).first
                if await el.count() > 0:
                    text = await el.inner_text()
                    if text and len(text.strip()) > 3:
                        post.content = clean_text(text)
                        break
            except Exception:
                continue

        # ── Thời gian đăng ───────────────────────────────────────────────────
        # SELECTOR NOTE: Facebook encode timestamp trong abbr[data-utime]
        for sel in [
            "abbr[data-utime]",
            "abbr",
            'a[aria-label*="giờ"]',
            'a[aria-label*="ngày"]',
            'a[aria-label*="phút"]',
        ]:
            try:
                el = article.locator(sel).first
                if await el.count() > 0:
                    label = await el.get_attribute("aria-label")
                    post.time_text = clean_text(label or await el.inner_text())
                    if post.time_text:
                        break
            except Exception:
                continue

        # ── URL bài viết ─────────────────────────────────────────────────────
        for sel in [
            'a[href*="/posts/"]',
            'a[href*="story_fbid"]',
            'a[href*="/permalink/"]',
        ]:
            try:
                el = article.locator(sel).first
                if await el.count() > 0:
                    href = await el.get_attribute("href")
                    if href:
                        clean_href = href.split("?")[0]
                        if clean_href.startswith("/"):
                            clean_href = "https://www.facebook.com" + clean_href
                        post.url = clean_href
                        break
            except Exception:
                continue

        # Bài hợp lệ phải có ít nhất tác giả hoặc nội dung
        if not post.author and not post.content:
            return None
        return post

    except Exception:
        return None
