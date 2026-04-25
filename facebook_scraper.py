# -*- coding: utf-8 -*-
"""
Facebook Group Rental Scraper - JSON Only + Saved Session + Multiple Groups

Chức năng:
- Dùng Chrome/Chromium thật.
- Lưu session riêng trong LOG/fb_session.
- Lần đầu chạy: đăng nhập Facebook thủ công trong cửa sổ Chrome.
- Các lần sau: tự dùng lại session đã lưu.
- Quét nhiều group trong CONFIG["target_groups"].
- Chỉ lấy bài liên quan đến thuê / cho thuê nhà / phòng / logement.
- Không chụp screenshot.
- Xuất JSON giàu thông tin cho người tìm nhà thuê:
  author, content, post_url, image_links, map_links, price, address,
  housing_type, diện tích, phòng, transport, ngày vào ở, đặt cọc, furnished...

Chạy bằng PowerShell Windows.
"""

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import sys
import unicodedata
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Optional
from urllib.parse import quote, unquote, urlparse, parse_qs

from playwright.async_api import (
    async_playwright,
    BrowserContext,
    Page,
    TimeoutError as PWTimeoutError,
)

# =============================================================================
# FIX UTF-8 CHO POWERSHELL WINDOWS
# =============================================================================

if sys.platform.startswith("win"):
    try:
        os.system("chcp 65001 > nul")
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# =============================================================================
# CONFIG
# =============================================================================

CONFIG = {
    # Để "" hoặc "auto" để tự dò Chrome.
    # Hoặc điền trực tiếp:
    # r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    "chrome_executable": "",

    # Session riêng của script.
    # Lần đầu bạn đăng nhập thủ công, session sẽ được lưu ở đây.
    # Các lần sau script dùng lại thư mục này.
    "session_dir": str(Path.cwd() / "LOG" / "fb_session"),

    # Thời gian chờ bạn đăng nhập thủ công lần đầu, tính bằng giây.
    "manual_login_timeout_seconds": 180,

    # Danh sách group cần quét.
    #
    # Cách 1: dạng đầy đủ:
    # {
    #     "group_name": "UEVF Paris",
    #     "group_url": "https://www.facebook.com/groups/xxxxxxxx",
    # }
    #
    # Cách 2: dạng ngắn:
    # "https://www.facebook.com/groups/yyyyyyyy"
    #
    # Nếu để list rỗng [], script sẽ tự tìm group theo target_group_keywords.
    "target_groups": [
        {
            "group_name": "UEVL",
            "group_url": "https://www.facebook.com/groups/575003362632305/",
        },
        {
            "group_name": "UEVF",
            "group_url": "https://www.facebook.com/groups/860068077845067",
        },
    ],

    # Nếu target_groups = [] thì script tự tìm group theo keyword này.
    "target_group_keywords": [
        "uevf",
        "logement",
        "location",
        "thuê nhà",
        "cho thuê",
    ],

    # Có thể search nhiều query trong mỗi group để tăng khả năng lấy đúng bài.
    "group_search_queries": [
        "cho thuê nhà",
        "thuê phòng",
        "tìm nhà",
        "logement",
        "appartement",
        "studio",
        "chambre",
        "colocation",
    ],

    # Số bài hợp lệ tối đa cần lấy mỗi group.
    "max_posts_per_group": 10,

    # Số lần cuộn trang cho mỗi URL search trong group.
    "max_scroll_attempts": 12,

    # Thư mục lưu JSON và log.
    "output_dir": str(Path.cwd() / "LOG"),

    # Timeout load trang.
    "page_timeout": 30_000,

    # Delay giữa các thao tác.
    "min_delay_seconds": 2.0,

    # Retry khi lỗi.
    "max_retries": 3,

    # False = hiện Chrome.
    # Với Facebook nên để False, nhất là lần đầu cần login thủ công.
    "headless": False,

    # Lấy link ảnh trong bài viết.
    "extract_images": True,

    # Số ảnh tối đa lưu trong mỗi bài.
    "max_images_per_post": 10,

    # Từ khóa bài viết liên quan thuê / cho thuê nhà.
    "rental_keywords": [
        "cho thue",
        "can cho thue",
        "cho thuê",
        "cần cho thuê",

        "thue nha",
        "thuê nhà",
        "tim nha",
        "tìm nhà",
        "can tim nha",
        "cần tìm nhà",

        "thue phong",
        "thuê phòng",
        "tim phong",
        "tìm phòng",
        "can tim phong",
        "cần tìm phòng",
        "phong trong",
        "phòng trống",

        "o ghep",
        "ở ghép",
        "tim nguoi o ghep",
        "tìm người ở ghép",

        "colocation",
        "coloc",

        "logement",
        "appartement",
        "appart",
        "studio",
        "chambre",
        "loyer",
        "bail",
        "location",
        "sous-location",
        "sous location",

        "charges comprises",
        "cc",
        "metro",
        "métro",
        "rer",
        "tram",
        "paris",
        "ile de france",
        "île de france",
    ],

    # Từ khóa loại trừ để tránh bài không liên quan.
    "rental_exclude_keywords": [
        "tuyen dung",
        "tuyển dụng",
        "viec lam",
        "việc làm",
        "ban hang",
        "bán hàng",
        "ve may bay",
        "vé máy bay",
        "tour",
        "du lich",
        "du lịch",
        "sim",
        "visa",
    ],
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

    image_links: list = field(default_factory=list)
    map_links: list = field(default_factory=list)

    matched_keywords: list = field(default_factory=list)

    price_candidates: list = field(default_factory=list)
    address_candidates: list = field(default_factory=list)
    housing_type: list = field(default_factory=list)
    area_m2: list = field(default_factory=list)
    rooms: list = field(default_factory=list)
    transport: list = field(default_factory=list)
    availability: list = field(default_factory=list)
    deposit: list = field(default_factory=list)
    furnished: Optional[str] = None

    extracted_at: str = ""


@dataclass
class GroupData:
    group_name: str = ""
    group_url: str = ""
    posts: list = field(default_factory=list)


@dataclass
class ScraperResult:
    scraped_at: str = ""
    groups: list = field(default_factory=list)

# =============================================================================
# LOGGING
# =============================================================================

def setup_logging() -> logging.Logger:
    log_dir = Path(CONFIG["output_dir"])
    log_dir.mkdir(parents=True, exist_ok=True)

    log_file = log_dir / f"scraper_rental_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"

    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )

    logger = logging.getLogger("fb_scraper_rental")
    logger.setLevel(logging.DEBUG)
    logger.propagate = False

    if logger.handlers:
        logger.handlers.clear()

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
# BASIC HELPERS
# =============================================================================

async def safe_delay(seconds: Optional[float] = None) -> None:
    import random

    base = seconds if seconds is not None else CONFIG["min_delay_seconds"]
    wait = base + random.uniform(0.5, 1.5)
    await asyncio.sleep(wait)


async def scroll_down(page: Page, times: int = 3) -> None:
    for _ in range(times):
        await page.keyboard.press("End")
        await safe_delay(1.5)


def clean_text(text: str, max_len: int = 8000) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", text.strip())[:max_len]


def safe_filename(name: str, max_len: int = 50) -> str:
    name = re.sub(r'[\\/*?:"<>|]', "", name)
    name = re.sub(r"\s+", "_", name.strip())
    return name[:max_len] if name else "file"


def is_auto_config_value(value: Optional[str]) -> bool:
    if value is None:
        return True
    return str(value).strip().lower() in {"", "auto"}


def resolve_local_path(path_str: str) -> Path:
    return Path(str(path_str).strip()).expanduser()


def unique_keep_order(items: list) -> list:
    seen = set()
    output = []

    for item in items:
        key = json.dumps(item, ensure_ascii=False, sort_keys=True) if isinstance(item, dict) else str(item)

        if key not in seen:
            seen.add(key)
            output.append(item)

    return output


def short_hash(text: str) -> str:
    return hashlib.sha1((text or "").encode("utf-8", errors="ignore")).hexdigest()[:12]


def context_window(text: str, start: int, end: int, radius: int = 90) -> str:
    left = max(0, start - radius)
    right = min(len(text), end + radius)
    return clean_text(text[left:right], max_len=300)

# =============================================================================
# CHROME HELPERS
# =============================================================================

def default_browser_candidates() -> list[str]:
    if sys.platform.startswith("win"):
        local_app_data = os.environ.get("LOCALAPPDATA", "")

        candidates = [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files\Chromium\Application\chrome.exe",
            r"C:\Program Files (x86)\Chromium\Application\chrome.exe",
        ]

        if local_app_data:
            candidates.extend(
                [
                    os.path.join(
                        local_app_data,
                        "Google",
                        "Chrome",
                        "Application",
                        "chrome.exe",
                    ),
                    os.path.join(
                        local_app_data,
                        "Chromium",
                        "Application",
                        "chrome.exe",
                    ),
                ]
            )

        return candidates

    return [
        "google-chrome",
        "google-chrome-stable",
        "chromium",
        "chromium-browser",
    ]


def resolve_command_or_path(value: str) -> Optional[Path]:
    raw_value = str(value).strip()

    if not raw_value:
        return None

    command_path = shutil.which(raw_value)
    if command_path:
        return Path(command_path)

    local_path = resolve_local_path(raw_value)
    if local_path.exists():
        return local_path

    return None


def resolve_chrome_executable() -> Path:
    configured_value = CONFIG.get("chrome_executable", "")

    if not is_auto_config_value(configured_value):
        chrome_executable = resolve_command_or_path(str(configured_value))

        if chrome_executable:
            return chrome_executable

        raise RuntimeError(
            "Không tìm thấy Chrome executable từ CONFIG['chrome_executable']: "
            f"{configured_value}"
        )

    for candidate in default_browser_candidates():
        chrome_executable = resolve_command_or_path(candidate)

        if chrome_executable:
            return chrome_executable

    raise RuntimeError(
        "Không tìm thấy Google Chrome/Chromium. "
        "Hãy cài Chrome hoặc điền đúng CONFIG['chrome_executable']."
    )

# =============================================================================
# NORMALIZATION / URL
# =============================================================================

def normalize_facebook_url(href: str) -> str:
    if not href:
        return ""

    href = href.strip()

    if href.startswith("/"):
        href = "https://www.facebook.com" + href

    if "story.php" in href:
        return href

    return href.split("?")[0]


def unwrap_facebook_redirect_url(href: str) -> str:
    """
    Facebook thường bọc link ngoài bằng l.facebook.com/l.php?u=...
    Hàm này cố gắng lấy URL thật.
    """
    if not href:
        return ""

    href = href.strip()

    try:
        parsed = urlparse(href)
        host = parsed.netloc.lower()

        if "facebook.com" in host and parsed.path.endswith("/l.php"):
            qs = parse_qs(parsed.query)
            if "u" in qs and qs["u"]:
                return unquote(qs["u"][0])

    except Exception:
        pass

    return href


def remove_vietnamese_accents(text: str) -> str:
    if not text:
        return ""

    text = unicodedata.normalize("NFD", text)
    text = "".join(
        char for char in text
        if unicodedata.category(char) != "Mn"
    )
    text = text.replace("đ", "d").replace("Đ", "D")
    return text


def normalize_filter_text(text: str) -> str:
    text = text or ""
    text = text.lower()
    text = remove_vietnamese_accents(text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()

# =============================================================================
# GROUP CONFIG
# =============================================================================

def get_configured_target_groups() -> list[dict]:
    """
    Lấy danh sách group từ CONFIG["target_groups"].
    Hỗ trợ 2 kiểu:
    - string URL
    - dict {"group_name": "...", "group_url": "..."}
    """
    configured_groups = CONFIG.get("target_groups", [])

    groups = []

    for index, group in enumerate(configured_groups, 1):
        if isinstance(group, str):
            group_url = group.strip()

            if group_url:
                groups.append(
                    {
                        "group_name": f"Group {index}",
                        "group_url": group_url,
                    }
                )

        elif isinstance(group, dict):
            group_url = str(group.get("group_url", "")).strip()
            group_name = str(group.get("group_name", "")).strip() or f"Group {index}"

            if group_url:
                groups.append(
                    {
                        "group_name": group_name,
                        "group_url": group_url,
                    }
                )

    return groups


def is_target_group_by_keyword(group: dict) -> bool:
    """
    Dùng khi CONFIG["target_groups"] rỗng.
    Tự tìm group theo keyword.
    """
    text = f"{group.get('group_name', '')} {group.get('group_url', '')}"
    text_norm = normalize_filter_text(text)

    for keyword in CONFIG.get("target_group_keywords", []):
        if normalize_filter_text(keyword) in text_norm:
            return True

    return False


def build_group_search_url(group_url: str, query: str) -> str:
    group_url = group_url.rstrip("/")

    if "/search" in group_url:
        return group_url

    return f"{group_url}/search/?q={quote(query)}"

# =============================================================================
# RENTAL FILTER AND DETAIL EXTRACTION
# =============================================================================

def get_matched_rental_keywords(post: Post) -> list[str]:
    text = " ".join(
        [
            post.author or "",
            post.content or "",
            post.time_text or "",
            post.url or "",
        ]
    )

    text_norm = normalize_filter_text(text)

    for keyword in CONFIG.get("rental_exclude_keywords", []):
        if normalize_filter_text(keyword) in text_norm:
            return []

    matched = []

    for keyword in CONFIG.get("rental_keywords", []):
        keyword_norm = normalize_filter_text(keyword)

        if keyword_norm and keyword_norm in text_norm:
            matched.append(keyword)

    return unique_keep_order(matched)


def is_rental_post(post: Post) -> bool:
    matched = get_matched_rental_keywords(post)
    post.matched_keywords = matched
    return len(matched) > 0


def extract_price_candidates(text: str) -> list[dict]:
    """
    Tìm giá thuê. Heuristic, không đảm bảo 100%.
    Trả về nhiều candidate để người dùng tự kiểm tra.
    """
    if not text:
        return []

    candidates = []

    patterns = [
        # 650€, 650 €, 650 eur, 650 euros, 650€/mois, 650 cc
        r"(?P<amount>\d{2,4}(?:[ .]\d{3})?)\s*(?P<currency>€|eur|euros)\s*(?P<suffix>/mois|par mois|mensuel|cc|charges comprises|hc|hors charges)?",

        # €650
        r"(?P<currency>€)\s*(?P<amount>\d{2,4}(?:[ .]\d{3})?)\s*(?P<suffix>/mois|par mois|mensuel|cc|charges comprises|hc|hors charges)?",

        # loyer: 650, prix 650, rent 650, budget 650
        r"(?:loyer|prix|rent|budget|gia|giá)\s*[:\-]?\s*(?P<amount>\d{2,4}(?:[ .]\d{3})?)\s*(?P<currency>€|eur|euros)?\s*(?P<suffix>/mois|par mois|mensuel|cc|charges comprises|hc|hors charges)?",
    ]

    for pattern in patterns:
        for match in re.finditer(pattern, text, flags=re.IGNORECASE):
            raw_amount = match.groupdict().get("amount", "")
            raw_amount_clean = raw_amount.replace(" ", "").replace(".", "")

            try:
                amount_int = int(raw_amount_clean)
            except ValueError:
                continue

            # Tránh nhầm mã bưu điện, năm, số điện thoại...
            if amount_int < 100 or amount_int > 5000:
                continue

            start, end = match.span()

            candidates.append(
                {
                    "raw": clean_text(match.group(0), max_len=80),
                    "amount": amount_int,
                    "currency": match.groupdict().get("currency") or "€",
                    "suffix": clean_text(match.groupdict().get("suffix") or "", max_len=40),
                    "context": context_window(text, start, end),
                }
            )

    return unique_keep_order(candidates)


def extract_address_candidates(text: str) -> list[str]:
    """
    Tìm địa chỉ/khu vực từ nội dung.
    Heuristic: lấy đoạn quanh các nhãn như adresse, địa chỉ, quartier, metro,
    và quanh mã bưu điện Pháp.
    """
    if not text:
        return []

    candidates = []

    label_patterns = [
        r"(?:địa chỉ|dia chi|adresse|address)\s*[:\-]\s*([^.;\n\r]{5,180})",
        r"(?:quartier|secteur|khu vực|khu vuc)\s*[:\-]\s*([^.;\n\r]{3,150})",
        r"(?:proche de|près de|pres de|gần|gan|à côté de|a cote de)\s*([^.;\n\r]{3,150})",
        r"(?:métro|metro|rer|tram|station)\s*[:\-]?\s*([^.;\n\r]{1,120})",
    ]

    for pattern in label_patterns:
        for match in re.finditer(pattern, text, flags=re.IGNORECASE):
            candidates.append(clean_text(match.group(0), max_len=220))

    # Mã bưu điện Pháp thường gặp: 750xx, 92xxx, 93xxx, 94xxx, 95xxx, 77xxx, 78xxx, 91xxx...
    postal_pattern = r"\b(75\d{3}|77\d{3}|78\d{3}|91\d{3}|92\d{3}|93\d{3}|94\d{3}|95\d{3}|69\d{3}|31\d{3}|13\d{3}|59\d{3}|33\d{3}|44\d{3}|67\d{3}|34\d{3})\b"

    for match in re.finditer(postal_pattern, text):
        candidates.append(context_window(text, match.start(), match.end(), radius=80))

    return unique_keep_order([c for c in candidates if c])


def extract_housing_type(text: str) -> list[str]:
    text_norm = normalize_filter_text(text)

    mapping = {
        "studio": ["studio"],
        "chambre": ["chambre", "phong", "phòng"],
        "appartement": ["appartement", "appart", "can ho", "căn hộ"],
        "maison": ["maison", "nha nguyen can", "nhà nguyên căn"],
        "colocation": ["colocation", "coloc", "o ghep", "ở ghép"],
        "sous-location": ["sous-location", "sous location", "sublet", "cho thue lai", "cho thuê lại"],
        "T1": ["t1", "f1"],
        "T2": ["t2", "f2"],
        "T3": ["t3", "f3"],
        "T4+": ["t4", "f4", "t5", "f5"],
    }

    found = []

    for label, keywords in mapping.items():
        for keyword in keywords:
            if normalize_filter_text(keyword) in text_norm:
                found.append(label)
                break

    return unique_keep_order(found)


def extract_area_m2(text: str) -> list[dict]:
    candidates = []

    patterns = [
        r"(?P<area>\d{1,3}(?:[,.]\d{1,2})?)\s*(?:m2|m²|mètre carré|metre carre|mètres carrés|metres carres)",
        r"(?:surface|diện tích|dien tich)\s*[:\-]?\s*(?P<area>\d{1,3}(?:[,.]\d{1,2})?)",
    ]

    for pattern in patterns:
        for match in re.finditer(pattern, text, flags=re.IGNORECASE):
            area_raw = match.groupdict().get("area", "").replace(",", ".")

            try:
                area_float = float(area_raw)
            except ValueError:
                continue

            if area_float < 5 or area_float > 300:
                continue

            candidates.append(
                {
                    "raw": clean_text(match.group(0), max_len=60),
                    "area_m2": area_float,
                    "context": context_window(text, match.start(), match.end(), radius=70),
                }
            )

    return unique_keep_order(candidates)


def extract_rooms(text: str) -> list[str]:
    candidates = []

    patterns = [
        r"\b[TF]\s?[1-6]\b",
        r"\b\d\s*pi[eè]ces?\b",
        r"\b\d\s*chambres?\b",
        r"\b\d\s*ph[oò]ng\b",
    ]

    for pattern in patterns:
        for match in re.finditer(pattern, text, flags=re.IGNORECASE):
            candidates.append(clean_text(match.group(0), max_len=40))

    return unique_keep_order(candidates)


def extract_transport(text: str) -> list[str]:
    candidates = []

    patterns = [
        r"\bm[ée]tro\s*(?:ligne\s*)?[0-9A-Za-z]+\b",
        r"\bmetro\s*(?:ligne\s*)?[0-9A-Za-z]+\b",
        r"\bligne\s*[0-9A-Za-z]+\b",
        r"\bRER\s*[A-E]\b",
        r"\btram\s*T?\d+\b",
        r"\bbus\s*\d+\b",
        r"\bstation\s+[^.;,\n\r]{2,60}",
        r"\b(?:gare|station)\s+[^.;,\n\r]{2,60}",
    ]

    for pattern in patterns:
        for match in re.finditer(pattern, text, flags=re.IGNORECASE):
            candidates.append(clean_text(match.group(0), max_len=80))

    return unique_keep_order(candidates)


def extract_availability(text: str) -> list[str]:
    candidates = []

    patterns = [
        r"(?:disponible|dispo|libre|available|vào ở|vao o)\s*(?:le|du|from|từ|tu|:|-)?\s*([^.;,\n\r]{2,80})",
        r"(?:à partir du|a partir du|à partir de|a partir de|from)\s*([^.;,\n\r]{2,80})",
        r"\b(?:maintenant|immediately|asap|tout de suite|ngay lập tức|ngay lap tuc)\b",
        r"\b(?:[0-3]?\d[/-][01]?\d(?:[/-]\d{2,4})?)\b",
    ]

    for pattern in patterns:
        for match in re.finditer(pattern, text, flags=re.IGNORECASE):
            candidates.append(clean_text(match.group(0), max_len=120))

    return unique_keep_order(candidates[:10])


def extract_deposit(text: str) -> list[dict]:
    candidates = []

    patterns = [
        r"(?:caution|deposit|đặt cọc|dat coc)\s*[:\-]?\s*(?P<amount>\d{2,4})\s*(?:€|eur|euros)?",
        r"(?P<amount>\d{2,4})\s*(?:€|eur|euros)\s*(?:de\s*)?(?:caution|deposit)",
    ]

    for pattern in patterns:
        for match in re.finditer(pattern, text, flags=re.IGNORECASE):
            amount_raw = match.groupdict().get("amount", "")

            try:
                amount = int(amount_raw)
            except ValueError:
                continue

            if amount < 100 or amount > 10000:
                continue

            candidates.append(
                {
                    "raw": clean_text(match.group(0), max_len=80),
                    "amount": amount,
                    "currency": "€",
                    "context": context_window(text, match.start(), match.end(), radius=80),
                }
            )

    return unique_keep_order(candidates)


def extract_furnished(text: str) -> Optional[str]:
    text_norm = normalize_filter_text(text)

    negative = [
        "non meuble",
        "non meublee",
        "not furnished",
        "unfurnished",
        "khong noi that",
        "không nội thất",
    ]

    positive = [
        "meuble",
        "meublee",
        "furnished",
        "full furnished",
        "co noi that",
        "có nội thất",
        "day du noi that",
        "đầy đủ nội thất",
    ]

    for keyword in negative:
        if keyword in text_norm:
            return "non_furnished"

    for keyword in positive:
        if keyword in text_norm:
            return "furnished"

    return None


def enrich_post_details(post: Post) -> Post:
    text = post.content or ""

    post.price_candidates = extract_price_candidates(text)
    post.address_candidates = extract_address_candidates(text)
    post.housing_type = extract_housing_type(text)
    post.area_m2 = extract_area_m2(text)
    post.rooms = extract_rooms(text)
    post.transport = extract_transport(text)
    post.availability = extract_availability(text)
    post.deposit = extract_deposit(text)
    post.furnished = extract_furnished(text)
    post.extracted_at = datetime.now().isoformat()

    return post

# =============================================================================
# IMAGE / LINK EXTRACTION
# =============================================================================

def is_map_url(url: str) -> bool:
    if not url:
        return False

    url_l = url.lower()

    map_domains = [
        "google.com/maps",
        "maps.google.",
        "goo.gl/maps",
        "maps.app.goo.gl",
        "openstreetmap.org",
        "waze.com",
        "maps.apple.com",
    ]

    return any(domain in url_l for domain in map_domains)


async def extract_map_links_from_article(article) -> list[str]:
    links = []

    try:
        anchors = await article.locator("a[href]").all()

        for anchor in anchors:
            try:
                href = await anchor.get_attribute("href")

                if not href:
                    continue

                href = normalize_facebook_url(href)
                href = unwrap_facebook_redirect_url(href)

                if is_map_url(href):
                    links.append(href)

            except Exception:
                continue

    except Exception:
        pass

    return unique_keep_order(links)


async def extract_image_links_from_article(article) -> list[dict]:
    """
    Lấy link ảnh trong bài viết.
    Facebook CDN URL có thể hết hạn theo thời gian.
    """
    if not CONFIG.get("extract_images", True):
        return []

    max_images = int(CONFIG.get("max_images_per_post", 10))
    images = []

    try:
        img_elements = await article.locator("img").all()

        for img in img_elements:
            if len(images) >= max_images:
                break

            try:
                data = await img.evaluate(
                    """(el) => ({
                        src: el.currentSrc || el.src || "",
                        alt: el.alt || "",
                        width: el.naturalWidth || el.width || 0,
                        height: el.naturalHeight || el.height || 0
                    })"""
                )

                src = str(data.get("src", "")).strip()
                alt = clean_text(str(data.get("alt", "")), max_len=200)
                width = int(data.get("width") or 0)
                height = int(data.get("height") or 0)

                if not src:
                    continue

                # Lọc avatar/icon nhỏ.
                if width < 120 or height < 80:
                    continue

                # Ưu tiên ảnh CDN Facebook hoặc ảnh lớn trong bài.
                src_l = src.lower()
                if not any(x in src_l for x in ["fbcdn", "scontent", "facebook"]):
                    continue

                images.append(
                    {
                        "src": src,
                        "alt": alt,
                        "width": width,
                        "height": height,
                    }
                )

            except Exception:
                continue

    except Exception:
        pass

    return unique_keep_order(images)

# =============================================================================
# BROWSER SESSION
# =============================================================================

async def create_browser_context(playwright) -> BrowserContext:
    """
    Mở Chrome bằng session riêng của script.
    Session được lưu trong CONFIG["session_dir"].
    """
    chrome_executable = resolve_chrome_executable()

    session_dir = Path(CONFIG["session_dir"])
    session_dir.mkdir(parents=True, exist_ok=True)

    log.info(f"Mở Chrome: {chrome_executable}")
    log.info(f"Session dir: {session_dir}")

    try:
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(session_dir),
            executable_path=str(chrome_executable),
            headless=CONFIG["headless"],
            args=[
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-notifications",
                "--disable-popup-blocking",
            ],
            viewport={"width": 1280, "height": 900},
            locale="vi-VN",
            timezone_id="Asia/Ho_Chi_Minh",
        )

        return context

    except Exception as exc:
        raise RuntimeError(
            "Không mở được Chrome persistent session.\n"
            f"- executable: {chrome_executable}\n"
            f"- session_dir: {session_dir}\n"
            f"- error: {exc}"
        ) from exc


async def is_logged_in(page: Page) -> bool:
    current_url = page.url.lower()

    if "login" in current_url:
        return False

    if "checkpoint" in current_url:
        return False

    try:
        if await page.locator('div[role="feed"]').count() > 0:
            return True
    except Exception:
        pass

    try:
        if await page.locator('[aria-label="Facebook"]').count() > 0:
            return True
    except Exception:
        pass

    try:
        if "facebook.com" in current_url and "login" not in current_url:
            body_text = await page.locator("body").inner_text(timeout=5000)
            body_text_norm = normalize_filter_text(body_text)

            login_indicators = [
                "dang nhap",
                "log in",
                "login",
                "email or phone",
                "mat khau",
                "password",
            ]

            for indicator in login_indicators:
                if indicator in body_text_norm:
                    return False

            return True

    except Exception:
        pass

    return False


async def verify_login(page: Page) -> bool:
    """
    Nếu chưa login, chờ người dùng đăng nhập thủ công trong cửa sổ Chrome.
    Session sẽ được lưu lại ở CONFIG["session_dir"].
    """
    try:
        await page.goto("https://www.facebook.com/", timeout=CONFIG["page_timeout"])
        await page.wait_for_load_state("domcontentloaded")
        await safe_delay(2)

        if await is_logged_in(page):
            log.info("Đã đăng nhập Facebook bằng session đã lưu.")
            return True

        log.warning("Chưa đăng nhập Facebook.")
        log.warning(
            "Hãy đăng nhập thủ công trong cửa sổ Chrome vừa mở. "
            "Sau khi đăng nhập xong, script sẽ tự tiếp tục."
        )

        timeout_seconds = int(CONFIG.get("manual_login_timeout_seconds", 180))
        start_time = datetime.now()

        while (datetime.now() - start_time).total_seconds() < timeout_seconds:
            await safe_delay(3)

            try:
                current_url = page.url.lower()

                if "checkpoint" in current_url:
                    log.warning("Facebook yêu cầu checkpoint. Hãy xử lý checkpoint trong Chrome.")

                if await is_logged_in(page):
                    log.info("Đăng nhập thành công. Session đã được lưu.")
                    return True

            except Exception:
                pass

        log.error("Hết thời gian chờ đăng nhập thủ công.")
        return False

    except Exception as e:
        log.error(f"Lỗi kiểm tra đăng nhập: {e}")
        return False

# =============================================================================
# POST EXTRACTOR
# =============================================================================

async def extract_post_from_article(article) -> Optional[Post]:
    post = Post()

    try:
        # Tác giả
        author_selectors = [
            'h2 a',
            'h3 a',
            'strong a',
            '[data-testid="story-subtitle"] a',
            'span a[role="link"]',
        ]

        for sel in author_selectors:
            try:
                el = article.locator(sel).first

                if await el.count() > 0:
                    text = clean_text(await el.inner_text(), max_len=300)

                    if text:
                        post.author = text
                        break

            except Exception:
                continue

        # Nội dung
        content_selectors = [
            '[data-ad-comet-preview="message"]',
            '[data-testid="post_message"]',
            'div[dir="auto"]',
        ]

        content_parts = []

        for sel in content_selectors:
            try:
                elements = await article.locator(sel).all()

                for el in elements:
                    try:
                        text = clean_text(await el.inner_text(), max_len=5000)

                        if text and len(text) > 3:
                            content_parts.append(text)

                    except Exception:
                        continue

            except Exception:
                continue

        content_parts = unique_keep_order(content_parts)

        if content_parts:
            post.content = clean_text(" ".join(content_parts), max_len=8000)

        # Fallback: lấy toàn bộ text item.
        if not post.content:
            try:
                full_text = clean_text(await article.inner_text(), max_len=8000)
                if full_text:
                    post.content = full_text
            except Exception:
                pass

        # Thời gian đăng
        time_selectors = [
            'abbr[data-utime]',
            'abbr',
            'a[aria-label*="giờ"]',
            'a[aria-label*="ngày"]',
            'a[aria-label*="phút"]',
            'a[aria-label*="hour"]',
            'a[aria-label*="day"]',
            'a[aria-label*="minute"]',
        ]

        for sel in time_selectors:
            try:
                el = article.locator(sel).first

                if await el.count() > 0:
                    label = await el.get_attribute("aria-label")
                    text = label or await el.inner_text()
                    post.time_text = clean_text(text, max_len=120)

                    if post.time_text:
                        break

            except Exception:
                continue

        # URL bài viết
        url_selectors = [
            'a[href*="/posts/"]',
            'a[href*="story_fbid"]',
            'a[href*="/permalink/"]',
            'a[href*="/groups/"][href*="/posts/"]',
        ]

        for sel in url_selectors:
            try:
                el = article.locator(sel).first

                if await el.count() > 0:
                    href = await el.get_attribute("href")

                    if href:
                        post.url = normalize_facebook_url(href)
                        break

            except Exception:
                continue

        # Ảnh và map
        post.image_links = await extract_image_links_from_article(article)
        post.map_links = await extract_map_links_from_article(article)

        if not post.author and not post.content:
            return None

        enrich_post_details(post)
        return post

    except Exception as e:
        log.debug(f"Lỗi extract post: {e}")
        return None

# =============================================================================
# AUTO GROUP LIST
# =============================================================================

async def get_joined_groups(page: Page) -> list[dict]:
    """
    Chỉ dùng khi CONFIG["target_groups"] rỗng.
    Tự đọc danh sách group để lọc theo target_group_keywords.
    """
    log.info("Lấy danh sách group để tìm theo keyword...")

    groups: list[dict] = []
    seen_urls: set[str] = set()

    group_pages = [
        "https://www.facebook.com/groups/feed/",
        "https://www.facebook.com/groups/",
    ]

    selectors = [
        'a[href*="/groups/"][aria-label]',
        'a[href*="facebook.com/groups/"]',
        'div[aria-label*="nhóm"] a[href*="/groups/"]',
        'div[aria-label*="Groups"] a[href*="/groups/"]',
        'nav a[href*="/groups/"]',
    ]

    for url in group_pages:
        try:
            await page.goto(url, timeout=CONFIG["page_timeout"])
            await page.wait_for_load_state("domcontentloaded")
            await safe_delay(3)
            await scroll_down(page, times=3)

            for selector in selectors:
                links = await page.locator(selector).all()

                if not links:
                    continue

                for link in links:
                    try:
                        href = await link.get_attribute("href")

                        if not href:
                            continue

                        if "/groups/feed" in href:
                            continue

                        href = normalize_facebook_url(href)

                        if not re.search(r"/groups/[\w.\-]+/?$", href):
                            continue

                        if href in seen_urls:
                            continue

                        seen_urls.add(href)

                        name = await link.get_attribute("aria-label") or ""

                        if not name:
                            name = clean_text(await link.inner_text(), max_len=300)

                        if not name:
                            name = href.rstrip("/").split("/")[-1]

                        groups.append(
                            {
                                "group_name": name,
                                "group_url": href,
                            }
                        )

                        log.debug(f"Group: {name} | {href}")

                    except Exception:
                        continue

                if groups:
                    break

            if groups:
                break

        except Exception as e:
            log.warning(f"Lỗi lấy group từ {url}: {e}")
            continue

    log.info(f"Tìm thấy {len(groups)} group.")
    return groups

# =============================================================================
# SCRAPER
# =============================================================================

async def get_feed_items(page: Page) -> list:
    items = await page.locator('div[role="feed"] > div').all()

    if not items:
        items = await page.locator('div[role="article"]').all()

    return items


def make_dedup_key(post: Post, group_url: str) -> str:
    if post.url:
        return post.url

    base = f"{group_url}|{post.author}|{post.content[:300]}"
    return short_hash(base)


async def scrape_group_posts(page: Page, group: dict, max_posts: int) -> GroupData:
    group_name = group["group_name"]
    group_url = group["group_url"]

    log.info("-" * 70)
    log.info(f"Group: {group_name}")
    log.info(f"URL: {group_url}")

    result = GroupData(
        group_name=group_name,
        group_url=group_url,
    )

    posts: list[Post] = []
    seen_keys: set[str] = set()

    search_queries = CONFIG.get("group_search_queries") or [CONFIG.get("group_search_query", "cho thuê nhà")]

    urls_to_try = []
    for query in search_queries:
        urls_to_try.append(build_group_search_url(group_url, str(query)))

    # Fallback: đọc trang chính group.
    urls_to_try.append(group_url)
    urls_to_try = unique_keep_order(urls_to_try)

    for attempt_url in urls_to_try:
        if len(posts) >= max_posts:
            break

        log.info(f"Đọc URL: {attempt_url}")

        for attempt in range(CONFIG["max_retries"]):
            try:
                await page.goto(attempt_url, timeout=CONFIG["page_timeout"])
                await page.wait_for_load_state("domcontentloaded")
                await safe_delay(3)

                if "login" in page.url.lower():
                    log.warning(f"Bị redirect login. Bỏ qua group: {group_name}")
                    return result

                blocked_indicators = [
                    'text="This content isn\'t available"',
                    'text="Nội dung này không khả dụng"',
                    'text="You must be a member"',
                    'text="Bạn phải là thành viên"',
                ]

                for indicator in blocked_indicators:
                    try:
                        if await page.locator(indicator).count() > 0:
                            log.warning(f"Không truy cập được group: {group_name}")
                            return result
                    except Exception:
                        pass

                scroll_attempts = 0

                while (
                    len(posts) < max_posts
                    and scroll_attempts < CONFIG["max_scroll_attempts"]
                ):
                    items = await get_feed_items(page)

                    log.debug(
                        f"Items: {len(items)} | scroll #{scroll_attempts + 1}"
                    )

                    for item in items:
                        if len(posts) >= max_posts:
                            break

                        post = await extract_post_from_article(item)

                        if not post:
                            continue

                        if not is_rental_post(post):
                            continue

                        dedup_key = make_dedup_key(post, group_url)

                        if dedup_key in seen_keys:
                            continue

                        seen_keys.add(dedup_key)
                        posts.append(post)

                        price_short = ""
                        if post.price_candidates:
                            price_short = f" | price={post.price_candidates[0].get('amount')}€"

                        address_short = ""
                        if post.address_candidates:
                            address_short = f" | addr={post.address_candidates[0][:40]}"

                        log.info(
                            f"  [{len(posts)}] "
                            f"{post.author[:30]} - {post.content[:80]}..."
                            f"{price_short}{address_short}"
                        )

                    if len(posts) < max_posts:
                        await scroll_down(page, times=2)

                    scroll_attempts += 1

                break

            except PWTimeoutError:
                log.warning(f"Timeout lần {attempt + 1}: {group_name}")
                await safe_delay(5)

            except Exception as e:
                log.warning(f"Lỗi lần {attempt + 1}: {e}")
                await safe_delay(5)

    result.posts = [asdict(p) for p in posts]
    log.info(f"Tổng bài lấy được trong group này: {len(posts)}")

    return result

# =============================================================================
# SAVE JSON
# =============================================================================

def save_results(result: ScraperResult) -> Path:
    output_dir = Path(CONFIG["output_dir"])
    output_dir.mkdir(parents=True, exist_ok=True)

    filename = f"rental_posts_full_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    output_path = output_dir / filename

    total_posts = sum(
        len(g.get("posts", []))
        for g in result.groups
    )

    total_images = sum(
        len(p.get("image_links", []))
        for g in result.groups
        for p in g.get("posts", [])
    )

    total_map_links = sum(
        len(p.get("map_links", []))
        for g in result.groups
        for p in g.get("posts", [])
    )

    data = {
        "scraped_at": result.scraped_at,
        "filter": {
            "target_groups": get_configured_target_groups(),
            "target_group_keywords": CONFIG.get("target_group_keywords"),
            "group_search_queries": CONFIG.get("group_search_queries"),
            "rental_keywords": CONFIG.get("rental_keywords"),
            "rental_exclude_keywords": CONFIG.get("rental_exclude_keywords"),
        },
        "summary": {
            "groups_count": len(result.groups),
            "total_rental_posts": total_posts,
            "total_image_links": total_images,
            "total_map_links": total_map_links,
        },
        "groups": result.groups,
    }

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    log.info("=" * 70)
    log.info(f"JSON đã lưu: {output_path}")
    log.info(f"Tổng group: {len(result.groups)}")
    log.info(f"Tổng bài thuê nhà: {total_posts}")
    log.info(f"Tổng link ảnh: {total_images}")
    log.info(f"Tổng link map: {total_map_links}")

    return output_path

# =============================================================================
# MAIN
# =============================================================================

async def main():
    log.info("=" * 70)
    log.info("Facebook Rental Scraper - Full JSON + Session + Multiple Groups")
    log.info("=" * 70)

    try:
        chrome_executable = resolve_chrome_executable()
    except RuntimeError as e:
        log.error(str(e))
        sys.exit(1)

    configured_groups = get_configured_target_groups()

    log.info(f"Browser executable: {chrome_executable}")
    log.info(f"Session dir: {CONFIG['session_dir']}")
    log.info(
        f"Target groups: {len(configured_groups)} group từ CONFIG"
        if configured_groups
        else "Target groups: auto tìm theo keyword"
    )
    log.info(f"Search queries: {CONFIG.get('group_search_queries')}")
    log.info(f"Số bài tối đa mỗi group: {CONFIG.get('max_posts_per_group')}")
    log.info(f"Extract images: {CONFIG.get('extract_images')}")

    result = ScraperResult(
        scraped_at=datetime.now().isoformat()
    )

    async with async_playwright() as pw:
        context = None

        try:
            context = await create_browser_context(pw)

            if context.pages:
                page = context.pages[0]
            else:
                page = await context.new_page()

            page.set_default_timeout(CONFIG["page_timeout"])

            if not await verify_login(page):
                log.error("Dừng: chưa đăng nhập Facebook.")
                return

            if configured_groups:
                groups_info = configured_groups
                log.info(f"Dùng danh sách group từ CONFIG: {len(groups_info)} group")

            else:
                all_groups = await get_joined_groups(page)

                groups_info = [
                    group for group in all_groups
                    if is_target_group_by_keyword(group)
                ]

                log.info(f"Tự tìm thấy {len(groups_info)} group khớp keyword")

            await safe_delay()

            if not groups_info:
                log.warning("Không tìm thấy group nào để quét.")
                log.warning("Cách ổn định nhất: điền group vào CONFIG['target_groups'].")
                return

            for i, group in enumerate(groups_info, 1):
                log.info(f"[{i}/{len(groups_info)}] Xử lý: {group['group_name']}")

                group_data = await scrape_group_posts(
                    page=page,
                    group=group,
                    max_posts=CONFIG["max_posts_per_group"],
                )

                result.groups.append(
                    {
                        "group_name": group_data.group_name,
                        "group_url": group_data.group_url,
                        "posts": group_data.posts,
                    }
                )

                await safe_delay()

        except KeyboardInterrupt:
            log.info("Người dùng dừng chương trình bằng Ctrl+C.")

        except RuntimeError as e:
            log.error(str(e))

        except Exception as e:
            log.exception(f"Lỗi không mong đợi: {e}")

        finally:
            if context:
                await context.close()

    if result.groups:
        save_results(result)
    else:
        log.warning("Không có dữ liệu nào được thu thập.")

    log.info("=" * 70)
    log.info("Hoàn thành.")
    log.info("=" * 70)


if __name__ == "__main__":
    asyncio.run(main())