"""
facebook_scraper.py
====================
Tự động đọc News Feed và bài viết Group Facebook
sử dụng Chrome profile đã đăng nhập sẵn — KHÔNG yêu cầu nhập lại mật khẩu.
Có tính năng chụp ảnh từng bài viết và lưu vào folder images.

Phiên bản: 2.0 (thêm screenshot)
"""

import asyncio
import json
import logging
import re
import sys
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Optional

from playwright.async_api import (
    async_playwright,
    BrowserContext,
    Page,
    TimeoutError as PWTimeoutError,
)

# =============================================================================
# PHẦN CẤU HÌNH — Chỉnh các giá trị này trước khi chạy
# =============================================================================

CONFIG = {
    # --- Chrome executable ---
    "chrome_executable": r"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",

    # --- Chrome User Data Directory ---
    # Xem tại chrome://version → "Profile Path" → lấy thư mục cha
    "user_data_dir": r"/Users/bi/Library/Application Support/Google/Chrome/Profile 1",

    # --- Tên profile (thường là "Default", "Profile 1", ...) ---
    "profile_directory": "Default",

    # --- Số bài News Feed cần lấy ---
    "newsfeed_post_count": 10,

    # --- Số bài tối đa mỗi group ---
    "max_posts_per_group": 5,

    # --- Số group tối đa cần xử lý (None = tất cả) ---
    "max_groups": 10,

    # --- Thư mục gốc lưu kết quả ---
    "output_dir": r"C:\facebook_data",

    # --- Thư mục lưu ảnh screenshot ---
    # Cấu trúc bên trong:
    #   images/newsfeed/newsfeed_001_143022.png
    #   images/groups/Ten_Nhom/Ten_Nhom_001_143055.png
    "images_dir": r"C:\facebook_data\images",

    # --- Bật/tắt tính năng chụp ảnh ---
    "enable_screenshots": True,

    # --- Chế độ chụp ảnh ---
    # "element"  = chụp đúng vùng bài viết (gọn, rõ nội dung từng bài)
    # "fullpage" = chụp toàn bộ trang tại thời điểm đó (có context hơn)
    "screenshot_mode": "element",

    # --- Thời gian chờ trang load (ms) ---
    "page_timeout": 30_000,

    # --- Delay tối thiểu giữa các thao tác (giây) ---
    "min_delay_seconds": 2.0,

    # --- Số lần retry khi gặp lỗi ---
    "max_retries": 3,

    # --- Hiện cửa sổ browser (False = headless ẩn) ---
    "headless": False,
}

# =============================================================================
# DATA CLASSES
# =============================================================================

@dataclass
class Post:
    author: str = ""
    content: str = ""
    time_text: str = ""
    url: str = ""
    screenshot_path: str = ""   # đường dẫn file ảnh tương đối so với output_dir


@dataclass
class GroupData:
    group_name: str = ""
    group_url: str = ""
    posts: list = field(default_factory=list)


@dataclass
class ScraperResult:
    scraped_at: str = ""
    news_feed: list = field(default_factory=list)
    groups: list = field(default_factory=list)

# =============================================================================
# LOGGING SETUP
# =============================================================================

def setup_logging() -> logging.Logger:
    """Thiết lập logger ghi ra console và file."""
    log_dir = Path(CONFIG["output_dir"])
    log_dir.mkdir(parents=True, exist_ok=True)

    log_file = log_dir / f"scraper_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S"
    )

    logger = logging.getLogger("fb_scraper")
    logger.setLevel(logging.DEBUG)

    ch = logging.StreamHandler(sys.stdout)
    ch.setLevel(logging.INFO)
    ch.setFormatter(formatter)
    logger.addHandler(ch)

    fh = logging.FileHandler(log_file, encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(formatter)
    logger.addHandler(fh)

    logger.info(f"Log file: {log_file}")
    return logger


log = setup_logging()

# =============================================================================
# HELPER UTILITIES
# =============================================================================

async def safe_delay(seconds: Optional[float] = None) -> None:
    """Chờ ngẫu nhiên để tránh hành vi bot quá lộ liễu."""
    import random
    base = seconds if seconds is not None else CONFIG["min_delay_seconds"]
    wait = base + random.uniform(0.5, 1.5)
    log.debug(f"Chờ {wait:.1f}s...")
    await asyncio.sleep(wait)


async def scroll_down(page: Page, times: int = 3) -> None:
    """Cuộn trang xuống để load thêm nội dung (infinite scroll)."""
    for _ in range(times):
        await page.keyboard.press("End")
        await safe_delay(1.5)


def clean_text(text: str) -> str:
    """Làm sạch text thừa khoảng trắng, giới hạn độ dài."""
    if not text:
        return ""
    return re.sub(r"\s+", " ", text.strip())[:2000]


def safe_filename(name: str, max_len: int = 50) -> str:
    """
    Chuyển tên group/bài thành tên file hợp lệ trên Windows.
    Bỏ ký tự đặc biệt, thay khoảng trắng bằng gạch dưới.
    """
    name = re.sub(r'[\\/*?:"<>|]', "", name)
    name = re.sub(r"\s+", "_", name.strip())
    return name[:max_len] if name else "post"


def make_image_dir(subpath: str) -> Path:
    """Tạo thư mục con trong images_dir, tạo nếu chưa có."""
    path = Path(CONFIG["images_dir"]) / subpath
    path.mkdir(parents=True, exist_ok=True)
    return path

# =============================================================================
# SCREENSHOT ENGINE
# =============================================================================

async def screenshot_element(element, save_path: Path, page: Page) -> bool:
    """
    Chụp ảnh đúng vùng element (bài viết).
    Nếu thất bại → fallback chụp toàn trang.
    """
    try:
        # Cuộn element vào vùng nhìn thấy trước khi chụp
        await element.scroll_into_view_if_needed()
        await safe_delay(0.5)
        await element.screenshot(path=str(save_path), type="png")
        log.debug(f"    📸 Element screenshot: {save_path.name}")
        return True
    except Exception as e:
        log.debug(f"    Element screenshot thất bại ({e}), thử fullpage...")
        return await screenshot_fullpage(page, save_path)


async def screenshot_fullpage(page: Page, save_path: Path) -> bool:
    """Chụp toàn bộ vùng nhìn thấy của trang hiện tại."""
    try:
        await page.screenshot(path=str(save_path), full_page=False, type="png")
        log.debug(f"    📸 Fullpage screenshot: {save_path.name}")
        return True
    except Exception as e:
        log.debug(f"    Fullpage screenshot thất bại: {e}")
        return False


async def take_post_screenshot(
    element,
    page: Page,
    save_dir: Path,
    index: int,
    prefix: str = "post",
) -> str:
    """
    Chụp ảnh một bài viết, lưu vào save_dir.
    Trả về đường dẫn tương đối so với output_dir (để ghi vào JSON).
    Trả về chuỗi rỗng nếu screenshot bị tắt hoặc thất bại.
    """
    if not CONFIG["enable_screenshots"]:
        return ""

    timestamp = datetime.now().strftime("%H%M%S")
    filename = f"{prefix}_{index:03d}_{timestamp}.png"
    save_path = save_dir / filename

    if CONFIG["screenshot_mode"] == "element" and element is not None:
        success = await screenshot_element(element, save_path, page)
    else:
        success = await screenshot_fullpage(page, save_path)

    if success:
        # Trả về đường dẫn tương đối để dễ di chuyển folder
        try:
            return str(save_path.relative_to(Path(CONFIG["output_dir"])))
        except ValueError:
            return str(save_path)

    return ""

# =============================================================================
# BROWSER SETUP
# =============================================================================

async def create_browser_context(playwright) -> BrowserContext:
    """
    Mở Chrome với profile có sẵn để dùng lại phiên đăng nhập.
    launch_persistent_context() đọc đúng profile local → không cần login lại.
    """
    full_profile_path = str(
        Path(CONFIG["user_data_dir"]) / CONFIG["profile_directory"]
    )
    log.info(f"Mở Chrome với profile: {full_profile_path}")

    context = await playwright.chromium.launch_persistent_context(
        user_data_dir=full_profile_path,
        executable_path=CONFIG["chrome_executable"],
        headless=CONFIG["headless"],
        args=[
            "--disable-blink-features=AutomationControlled",  # ẩn dấu hiệu automation
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-notifications",
            "--disable-popup-blocking",
        ],
        viewport={"width": 1280, "height": 900},
        locale="vi-VN",
        timezone_id="Asia/Ho_Chi_Minh",
    )

    # Ẩn navigator.webdriver để tránh detection cơ bản
    await context.add_init_script(
        "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
    )
    return context


async def verify_login(page: Page) -> bool:
    """Xác nhận tài khoản đã đăng nhập Facebook."""
    try:
        await page.goto("https://www.facebook.com/", timeout=CONFIG["page_timeout"])
        await page.wait_for_load_state("domcontentloaded")
        await safe_delay(2)

        if "login" in page.url or "checkpoint" in page.url:
            log.error("Chưa đăng nhập. Hãy đăng nhập thủ công vào Chrome profile này trước.")
            return False

        try:
            await page.wait_for_selector('div[role="feed"]', timeout=8000)
            log.info("✅ Đã xác nhận đăng nhập Facebook.")
            return True
        except PWTimeoutError:
            pass

        if "facebook.com" in page.url and "login" not in page.url:
            log.info("✅ Đã đăng nhập (kiểm tra qua URL).")
            return True

        return False

    except Exception as e:
        log.error(f"Lỗi kiểm tra đăng nhập: {e}")
        return False

# =============================================================================
# POST EXTRACTOR (dùng chung cho Feed và Group)
# =============================================================================

async def extract_post_from_article(article) -> Optional[Post]:
    """
    Trích xuất thông tin từ một phần tử bài viết.

    SELECTOR NOTE: Facebook thay đổi class CSS thường xuyên.
    Các selector dưới đây ưu tiên thuộc tính ngữ nghĩa (role, aria-label, data-*)
    để bền hơn với cập nhật giao diện. Nếu trả về rỗng → kiểm tra tại đây trước.
    """
    post = Post()
    try:
        # --- Tác giả ---
        for sel in ['h2 a', 'h3 a', 'strong a', '[data-testid="story-subtitle"] a']:
            try:
                el = article.locator(sel).first
                if await el.count() > 0:
                    post.author = clean_text(await el.inner_text())
                    break
            except Exception:
                continue

        # --- Nội dung bài viết ---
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

        # --- Thời gian đăng ---
        for sel in [
            'abbr[data-utime]', 'abbr',
            'a[aria-label*="giờ"]', 'a[aria-label*="ngày"]', 'a[aria-label*="phút"]',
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

        # --- URL bài viết ---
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

    except Exception as e:
        log.debug(f"Lỗi extract post: {e}")
        return None

# =============================================================================
# NEWS FEED SCRAPER
# =============================================================================

async def scrape_news_feed(page: Page, target_count: int) -> list[Post]:
    """Lấy bài từ News Feed và chụp ảnh mỗi bài."""
    log.info(f"📰 Lấy News Feed (mục tiêu: {target_count} bài)...")

    # Tạo thư mục lưu ảnh News Feed: images/newsfeed/
    img_dir = make_image_dir("newsfeed")
    posts: list[Post] = []
    seen_urls: set[str] = set()

    try:
        await page.goto("https://www.facebook.com/", timeout=CONFIG["page_timeout"])
        await page.wait_for_load_state("domcontentloaded")
        await safe_delay(3)

        scroll_attempts = 0

        while len(posts) < target_count and scroll_attempts < 15:
            # SELECTOR NOTE: div[role="feed"] > div = các item trong News Feed
            feed_items = await page.locator('div[role="feed"] > div').all()
            log.debug(f"Feed items: {len(feed_items)} (cuộn #{scroll_attempts + 1})")

            for item in feed_items:
                if len(posts) >= target_count:
                    break

                post = await extract_post_from_article(item)
                if not post:
                    continue

                # Loại trùng bằng URL hoặc author+content
                dedup_key = post.url or (post.author + post.content[:50])
                if dedup_key in seen_urls:
                    continue
                seen_urls.add(dedup_key)

                # Chụp ảnh bài viết
                post.screenshot_path = await take_post_screenshot(
                    element=item,
                    page=page,
                    save_dir=img_dir,
                    index=len(posts) + 1,
                    prefix="newsfeed",
                )

                posts.append(post)
                icon = "📸" if post.screenshot_path else "  "
                log.info(f"  {icon} [{len(posts)}] {post.author[:30]} — {post.content[:60]}...")

            await scroll_down(page, times=2)
            scroll_attempts += 1

        log.info(f"✅ News Feed: {len(posts)} bài | Ảnh → {img_dir}")
        return posts

    except Exception as e:
        log.error(f"Lỗi scrape News Feed: {e}")
        return posts

# =============================================================================
# GROUP LIST
# =============================================================================

async def get_joined_groups(page: Page) -> list[dict]:
    """Lấy danh sách Group đã tham gia từ sidebar."""
    log.info("🔍 Lấy danh sách Group...")
    groups: list[dict] = []
    seen_urls: set[str] = set()

    for url in [
        "https://www.facebook.com/groups/feed/",
        "https://www.facebook.com/groups/",
    ]:
        try:
            await page.goto(url, timeout=CONFIG["page_timeout"])
            await page.wait_for_load_state("domcontentloaded")
            await safe_delay(3)
            await scroll_down(page, times=3)

            # SELECTOR NOTE: Thử nhiều selector để bắt được link group trong sidebar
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
                        if href in seen_urls:
                            continue
                        seen_urls.add(href)

                        name = await link.get_attribute("aria-label") or ""
                        if not name:
                            name = clean_text(await link.inner_text())
                        if name:
                            groups.append({"group_name": name, "group_url": href})
                            log.debug(f"  ✓ Group: {name}")
                    except Exception:
                        continue

                if groups:
                    break

            if groups:
                break

        except Exception as e:
            log.warning(f"Lỗi lấy group từ {url}: {e}")
            continue

    max_g = CONFIG.get("max_groups")
    if max_g and len(groups) > max_g:
        groups = groups[:max_g]

    log.info(f"✅ Tìm thấy {len(groups)} group.")
    return groups

# =============================================================================
# GROUP POST SCRAPER
# =============================================================================

async def scrape_group_posts(page: Page, group: dict, max_posts: int) -> GroupData:
    """Lấy bài từ một group và chụp ảnh từng bài."""
    group_name = group["group_name"]
    group_url = group["group_url"]
    log.info(f"📂 Group: {group_name}")

    result = GroupData(group_name=group_name, group_url=group_url)
    posts: list[Post] = []
    seen_urls: set[str] = set()

    # Thư mục ảnh riêng cho mỗi group: images/groups/Ten_Nhom/
    safe_name = safe_filename(group_name)
    img_dir = make_image_dir(f"groups/{safe_name}")

    for attempt in range(CONFIG["max_retries"]):
        try:
            await page.goto(group_url, timeout=CONFIG["page_timeout"])
            await page.wait_for_load_state("domcontentloaded")
            await safe_delay(3)

            # Kiểm tra bị redirect về login
            if "login" in page.url:
                log.warning(f"  ⚠️ Bị redirect login. Bỏ qua: {group_name}")
                return result

            # Kiểm tra group bị chặn / yêu cầu xin tham gia
            for indicator in [
                'text="This content isn\'t available"',
                'text="Nội dung này không khả dụng"',
                'text="You must be a member"',
                'text="Bạn phải là thành viên"',
            ]:
                try:
                    if await page.locator(indicator).count() > 0:
                        log.warning(f"  ⚠️ Không truy cập được: {group_name}")
                        return result
                except Exception:
                    pass

            scroll_attempts = 0
            while len(posts) < max_posts and scroll_attempts < 8:
                # SELECTOR NOTE: bài trong group cũng nằm trong div[role="feed"]
                items = await page.locator('div[role="feed"] > div').all()

                for item in items:
                    if len(posts) >= max_posts:
                        break

                    post = await extract_post_from_article(item)
                    if not post:
                        continue

                    dedup_key = post.url or (post.author + post.content[:50])
                    if dedup_key in seen_urls:
                        continue
                    seen_urls.add(dedup_key)

                    # Chụp ảnh bài trong group
                    post.screenshot_path = await take_post_screenshot(
                        element=item,
                        page=page,
                        save_dir=img_dir,
                        index=len(posts) + 1,
                        prefix=safe_name,
                    )

                    posts.append(post)
                    icon = "📸" if post.screenshot_path else "  "
                    log.info(f"    {icon} [{len(posts)}] {post.author[:30]} — {post.content[:50]}...")

                if len(posts) < max_posts:
                    await scroll_down(page, times=2)
                scroll_attempts += 1

            result.posts = [asdict(p) for p in posts]
            log.info(f"  ✅ {len(posts)} bài | Ảnh → {img_dir}")
            return result

        except PWTimeoutError:
            log.warning(f"  ⚠️ Timeout lần {attempt + 1}: {group_name}")
            await safe_delay(5)
        except Exception as e:
            log.warning(f"  ⚠️ Lỗi lần {attempt + 1}: {e}")
            await safe_delay(5)

    log.error(f"  ❌ Bỏ qua sau {CONFIG['max_retries']} lần thử: {group_name}")
    return result

# =============================================================================
# SAVE RESULTS
# =============================================================================

def save_results(result: ScraperResult) -> Path:
    """Lưu toàn bộ kết quả ra JSON. Mỗi post có trường screenshot_path."""
    output_dir = Path(CONFIG["output_dir"])
    output_dir.mkdir(parents=True, exist_ok=True)

    filename = f"facebook_data_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    output_path = output_dir / filename

    # Đếm tổng số ảnh đã chụp thành công
    total_shots = sum(1 for p in result.news_feed if p.get("screenshot_path"))
    total_shots += sum(
        1 for g in result.groups
        for p in g.get("posts", []) if p.get("screenshot_path")
    )

    data = {
        "scraped_at": result.scraped_at,
        "summary": {
            "news_feed_count": len(result.news_feed),
            "groups_count": len(result.groups),
            "total_group_posts": sum(len(g.get("posts", [])) for g in result.groups),
            "total_screenshots": total_shots,
            "images_dir": CONFIG["images_dir"],
        },
        "news_feed": result.news_feed,
        "groups": result.groups,
    }

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    log.info(f"💾 JSON  → {output_path}")
    log.info(f"🖼️  Ảnh  → {CONFIG['images_dir']}  ({total_shots} file .png)")
    log.info(f"   News Feed : {len(result.news_feed)} bài")
    log.info(f"   Groups    : {len(result.groups)} nhóm, {data['summary']['total_group_posts']} bài tổng")
    return output_path

# =============================================================================
# MAIN
# =============================================================================

async def main():
    log.info("=" * 60)
    log.info("Facebook Scraper v2.0 — có Screenshot")
    log.info("=" * 60)

    # Kiểm tra cấu hình cơ bản trước khi chạy
    if "YOUR_USERNAME" in CONFIG["user_data_dir"]:
        log.error("❌ Chưa chỉnh user_data_dir trong CONFIG!")
        sys.exit(1)

    if not Path(CONFIG["chrome_executable"]).exists():
        log.error(f"❌ Không tìm thấy Chrome: {CONFIG['chrome_executable']}")
        sys.exit(1)

    if CONFIG["enable_screenshots"]:
        log.info(f"📸 Screenshot BẬT | mode={CONFIG['screenshot_mode']}")
        log.info(f"   Thư mục ảnh: {CONFIG['images_dir']}")
        log.info("   Cấu trúc thư mục ảnh:")
        log.info("     images/newsfeed/newsfeed_001_hhmmss.png")
        log.info("     images/groups/Ten_Nhom/Ten_Nhom_001_hhmmss.png")
    else:
        log.info("📸 Screenshot TẮT (bật bằng enable_screenshots=True)")

    result = ScraperResult(scraped_at=datetime.now().isoformat())

    async with async_playwright() as pw:
        context = None
        try:
            context = await create_browser_context(pw)
            page = await context.new_page()
            page.set_default_timeout(CONFIG["page_timeout"])

            # Bước 1: Xác nhận đã đăng nhập
            if not await verify_login(page):
                log.error("Dừng: chưa đăng nhập Facebook trong profile này.")
                return

            # Bước 2: Lấy News Feed + chụp ảnh
            news_posts = await scrape_news_feed(page, CONFIG["newsfeed_post_count"])
            result.news_feed = [asdict(p) for p in news_posts]
            await safe_delay()

            # Bước 3: Lấy danh sách Group
            groups_info = await get_joined_groups(page)
            await safe_delay()

            if not groups_info:
                log.warning("Không tìm thấy group nào. Có thể cần chỉnh selector.")

            # Bước 4: Lấy bài viết từng Group + chụp ảnh
            for i, group in enumerate(groups_info, 1):
                log.info(f"[{i}/{len(groups_info)}] Xử lý: {group['group_name']}")
                group_data = await scrape_group_posts(
                    page, group, CONFIG["max_posts_per_group"]
                )
                result.groups.append({
                    "group_name": group_data.group_name,
                    "group_url": group_data.group_url,
                    "posts": group_data.posts,
                })
                await safe_delay()

        except KeyboardInterrupt:
            log.info("Người dùng dừng chương trình (Ctrl+C).")
        except Exception as e:
            log.exception(f"Lỗi không mong đợi: {e}")
        finally:
            if context:
                await context.close()

    # Lưu kết quả dù có lỗi hay không (không mất dữ liệu đã thu thập)
    if result.news_feed or result.groups:
        save_results(result)
    else:
        log.warning("Không có dữ liệu nào được thu thập.")

    log.info("=" * 60)
    log.info("Hoàn thành.")
    log.info("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())