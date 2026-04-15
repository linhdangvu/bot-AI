"""
fb_watcher/scraper.py
----------------------
Logic scraping chính: News Feed và Group posts.
Mỗi hàm trả về danh sách Post/GroupData.
"""

import re
from dataclasses import asdict

from playwright.async_api import Page, TimeoutError as PWTimeoutError

from . import config as cfg
from .extractor import extract_post
from .models import Post, GroupData
from .screenshot import take_screenshot
from .utils import safe_delay, scroll_down, safe_filename, make_image_dir


# ─────────────────────────────────────────────────────────────────────────────
# NEWS FEED
# ─────────────────────────────────────────────────────────────────────────────

async def scrape_newsfeed(page: Page, target: int) -> list[Post]:
    """
    Lấy bài viết từ News Feed (facebook.com).
    Cuộn trang nhiều lần để load thêm bài qua infinite scroll.
    """
    img_dir = make_image_dir("newsfeed")
    posts: list[Post] = []
    seen: set[str] = set()

    try:
        await page.goto("https://www.facebook.com/", timeout=cfg.PAGE_TIMEOUT_MS)
        await page.wait_for_load_state("domcontentloaded")
        await safe_delay(3)

        scroll_n = 0
        while len(posts) < target and scroll_n < 15:
            # SELECTOR NOTE: div[role="feed"] > div = các item trong News Feed
            items = await page.locator('div[role="feed"] > div').all()

            for item in items:
                if len(posts) >= target:
                    break
                post = await extract_post(item)
                if not post:
                    continue
                key = post.url or (post.author + post.content[:50])
                if key in seen:
                    continue
                seen.add(key)

                post.screenshot_path = await take_screenshot(
                    element=item, page=page,
                    save_dir=img_dir, index=len(posts) + 1, prefix="newsfeed",
                )
                posts.append(post)

            await scroll_down(page, times=2)
            scroll_n += 1

    except Exception:
        pass

    return posts


# ─────────────────────────────────────────────────────────────────────────────
# GROUP LIST
# ─────────────────────────────────────────────────────────────────────────────

async def get_groups(page: Page) -> list[dict]:
    """
    Lấy danh sách group đã tham gia từ sidebar trang /groups/feed/.
    Nếu RENTAL_GROUPS_ONLY=True → chỉ giữ group liên quan đến thuê nhà Pháp.

    SELECTOR NOTE: Sidebar group hay thay đổi layout.
    Thử nhiều selector từ ngữ nghĩa cao → thấp.
    """
    groups: list[dict] = []
    seen: set[str] = set()

    for url in [
        "https://www.facebook.com/groups/feed/",
        "https://www.facebook.com/groups/",
    ]:
        try:
            await page.goto(url, timeout=cfg.PAGE_TIMEOUT_MS)
            await page.wait_for_load_state("domcontentloaded")
            await safe_delay(3)
            await scroll_down(page, times=3)

            for selector in [
                'a[href*="/groups/"][aria-label]',
                'a[href*="facebook.com/groups/"]',
                'div[aria-label*="nhóm"] a[href*="/groups/"]',
                'div[aria-label*="Groups"] a[href*="/groups/"]',
                'nav a[href*="/groups/"]',
            ]:
                links = await page.locator(selector).all()
                if not links:
                    continue

                for link in links:
                    try:
                        href = await link.get_attribute("href")
                        if not href or "/groups/feed" in href:
                            continue
                        if href.startswith("/"):
                            href = "https://www.facebook.com" + href
                        href = href.split("?")[0]
                        if not re.search(r"/groups/[\w.]+/?$", href):
                            continue
                        if href in seen:
                            continue
                        seen.add(href)

                        name = await link.get_attribute("aria-label") or ""
                        if not name:
                            from .utils import clean_text
                            name = clean_text(await link.inner_text())
                        if name:
                            groups.append({"group_name": name, "group_url": href})
                    except Exception:
                        continue

                if groups:
                    break

            if groups:
                break

        except Exception:
            continue

    # Nếu RENTAL_GROUPS_ONLY=True → chỉ giữ group có tên liên quan đến thuê nhà
    if cfg.RENTAL_MODE and cfg.RENTAL_GROUPS_ONLY:
        from .rental_filter import is_rental_group
        filtered = []
        for g in groups:
            ok, reason = is_rental_group(g["group_name"])
            if ok:
                g["rental_group_reason"] = reason
                filtered.append(g)
        groups = filtered

    max_g = cfg.MAX_GROUPS
    if max_g and len(groups) > max_g:
        groups = groups[:max_g]

    return groups


# ─────────────────────────────────────────────────────────────────────────────
# GROUP POSTS
# ─────────────────────────────────────────────────────────────────────────────

async def scrape_group(page: Page, group: dict, max_posts: int) -> GroupData:
    """
    Vào một group và lấy tối đa max_posts bài viết mới nhất.
    Bỏ qua nếu group không truy cập được.
    Trong chế độ RENTAL_MODE: cuộn nhiều hơn để tìm đủ bài khớp.
    """
    name = group["group_name"]
    url  = group["group_url"]
    result = GroupData(group_name=name, group_url=url)
    posts: list[Post] = []
    seen: set[str] = set()

    safe_name = safe_filename(name)
    img_dir   = make_image_dir(f"groups/{safe_name}")

    # Trong rental mode: cần scan nhiều hơn vì nhiều bài sẽ bị lọc bỏ
    max_scroll = 12 if cfg.RENTAL_MODE else 8
    # Lấy gấp đôi bài thô để sau lọc còn đủ
    raw_target = max_posts * 3 if cfg.RENTAL_MODE else max_posts

    for attempt in range(cfg.MAX_RETRIES):
        try:
            await page.goto(url, timeout=cfg.PAGE_TIMEOUT_MS)
            await page.wait_for_load_state("domcontentloaded")
            await safe_delay(3)

            if "login" in page.url:
                return result

            blocked = [
                'text="This content isn\'t available"',
                'text="Nội dung này không khả dụng"',
                'text="You must be a member"',
                'text="Bạn phải là thành viên"',
            ]
            for ind in blocked:
                try:
                    if await page.locator(ind).count() > 0:
                        return result
                except Exception:
                    pass

            scroll_n = 0
            while len(posts) < raw_target and scroll_n < max_scroll:
                # SELECTOR NOTE: bài trong group cũng nằm trong div[role="feed"]
                items = await page.locator('div[role="feed"] > div').all()

                for item in items:
                    if len(posts) >= raw_target:
                        break
                    post = await extract_post(item)
                    if not post:
                        continue
                    key = post.url or (post.author + post.content[:50])
                    if key in seen:
                        continue
                    seen.add(key)

                    post.screenshot_path = await take_screenshot(
                        element=item, page=page,
                        save_dir=img_dir, index=len(posts) + 1, prefix=safe_name,
                    )
                    posts.append(post)

                if len(posts) < raw_target:
                    await scroll_down(page, times=2)
                scroll_n += 1

            result.posts = [asdict(p) for p in posts]
            return result

        except PWTimeoutError:
            await safe_delay(5)
        except Exception:
            await safe_delay(5)

    return result
