"""
fb_watcher/rental_filter.py
----------------------------
Module lọc bài đăng cho thuê nhà tại Pháp.

Chiến lược lọc hai lớp:
  1. Lọc theo TỪ KHOÁ trong nội dung bài viết
  2. Lọc theo TÊN GROUP (group chuyên cho thuê nhà)

Kết quả: RentalPost — bao gồm Post gốc + metadata phân tích thêm
(loại nhà, giá, thành phố, diện tích).
"""

import re
from dataclasses import dataclass, field
from typing import Optional

# ─────────────────────────────────────────────────────────────────────────────
# TỪ KHOÁ LỌC BÀI VIẾT (nội dung)
# ─────────────────────────────────────────────────────────────────────────────

# Từ khoá bắt buộc: bài phải chứa ÍT NHẤT MỘT từ trong nhóm này
# Nhóm 1 — Hành động cho thuê
RENTAL_ACTION_KEYWORDS: list[str] = [
    "loue", "louons", "à louer", "a louer",
    "propose à la location", "proposons à la location",
    "en location", "mise en location",
    "disponible à la location", "disponible en location",
    "cherche locataire", "recherche locataire",
    "appartement disponible", "chambre disponible",
    "studio disponible", "maison disponible",
    "logement disponible", "bien disponible",
]

# Nhóm 2 — Loại bất động sản (cần kèm với từ hành động hoặc giá)
PROPERTY_TYPE_KEYWORDS: list[str] = [
    "appartement", "appt", "appart",
    "studio", "t1", "t2", "t3", "t4", "t5",
    "f1", "f2", "f3", "f4", "f5",
    "chambre", "chambre meublée", "chambre chez l'habitant",
    "maison", "villa", "pavillon",
    "duplex", "triplex", "loft",
    "logement", "bien immobilier",
    "résidence", "colocation", "coloc",
]

# Từ khoá loại trừ: bài CÓ những từ này sẽ bị bỏ qua
EXCLUDE_KEYWORDS: list[str] = [
    "vendre", "à vendre", "a vendre",       # bán nhà
    "vendu", "vendue",
    "achat", "acheter",
    "recherche appartement",                 # người đang TÌM thuê (không phải cho thuê)
    "cherche appartement",
    "cherche logement",
    "je cherche",
    "nous cherchons un",
    "offre d'emploi", "offre emploi",        # tuyển dụng
    "job", "recrutement",
    "arnaque", "scam",                       # cảnh báo lừa đảo
]

# ─────────────────────────────────────────────────────────────────────────────
# TỪ KHOÁ LỌC THEO TÊN GROUP
# ─────────────────────────────────────────────────────────────────────────────

# Group tên chứa các từ này → ưu tiên quét (group chuyên cho thuê)
RENTAL_GROUP_KEYWORDS: list[str] = [
    "location", "louer", "loue",
    "appartement", "logement", "immobilier",
    "colocation", "coloc",
    "chambre", "studio",
    "location france", "location paris",
    "location lyon", "location marseille",
    "location bordeaux", "location toulouse",
    "location nice", "location nantes",
    "location strasbourg", "location lille",
    "location rennes", "location montpellier",
    "location grenoble", "location dijon",
    "expat france", "expatriés france",
    "logement france", "hébergement france",
]

# Group tên chứa các từ này → BỎ QUA (không liên quan đến thuê nhà)
EXCLUDE_GROUP_KEYWORDS: list[str] = [
    "vente", "achat", "investissement",
    "recrutement", "emploi", "job",
    "voiture", "auto", "moto",
    "vêtement", "mode", "beauté",
    "cuisine", "recette",
    "sport", "foot", "football",
    "musique", "concert",
    "politique",
]

# ─────────────────────────────────────────────────────────────────────────────
# PATTERN TRÍCH XUẤT METADATA
# ─────────────────────────────────────────────────────────────────────────────

# Giá: 800€, 1 200 €, 850 euros/mois, loyer: 750€
_PRICE_PATTERNS = [
    r"\b(\d[\d\s]{1,6})\s*€(?:/mois|\/mois|euros)?",
    r"\bloyer\s*:?\s*(\d[\d\s]+)\s*€",
    r"\b(\d[\d\s]+)\s*euros?\s*(?:/mois|par mois)?",
    r"(?:prix|loyer)\s*:?\s*(\d[\d\s]+)",
]

# Diện tích: 35m², 45 m2, surface 60m²
_SURFACE_PATTERNS = [
    r"\b(\d{2,3})\s*m[²2]\b",
    r"\bsurface\s*(?:de)?\s*(\d+)\s*m[²2]?\b",
    r"\b(\d{2,3})\s*metres?\s*carr[eé]s?\b",
]

# Thành phố Pháp — danh sách 50 thành phố lớn + vùng phổ biến
_FRENCH_CITIES = [
    "paris", "lyon", "marseille", "toulouse", "nice", "nantes",
    "strasbourg", "montpellier", "bordeaux", "lille", "rennes",
    "reims", "le havre", "saint-étienne", "toulon", "grenoble",
    "dijon", "angers", "nîmes", "villeurbanne", "le mans", "aix-en-provence",
    "clermont-ferrand", "brest", "limoges", "tours", "amiens", "perpignan",
    "metz", "besançon", "orléans", "mulhouse", "rouen", "caen",
    "nancy", "argenteuil", "montreuil", "roubaix", "tourcoing",
    "versailles", "créteil", "poitiers", "avignon", "colombes",
    "fort-de-france", "saint-paul", "courbevoie", "vitry-sur-seine",
    "île-de-france", "idf", "banlieue paris", "region parisienne",
    "rhône-alpes", "auvergne", "normandie", "bretagne", "occitanie",
    "paca", "alsace", "lorraine", "hauts-de-france",
]
_CITY_PATTERN = r"\b(" + "|".join(re.escape(c) for c in _FRENCH_CITIES) + r")\b"

# Loại bất động sản
_TYPE_MAP = {
    "studio":      ["studio"],
    "T1/F1":       [r"\bt1\b", r"\bf1\b"],
    "T2/F2":       [r"\bt2\b", r"\bf2\b"],
    "T3/F3":       [r"\bt3\b", r"\bf3\b"],
    "T4/F4":       [r"\bt4\b", r"\bf4\b"],
    "T5+":         [r"\bt5\b", r"\bf5\b", r"\bt6\b"],
    "chambre":     [r"\bchambre\b", r"\bchambres?\b"],
    "colocation":  [r"\bcoloc\b", r"\bcolocation\b"],
    "maison":      [r"\bmaison\b", r"\bvilla\b", r"\bpavillon\b"],
    "duplex/loft": [r"\bduplex\b", r"\bloft\b", r"\btriplex\b"],
    "appartement": [r"\bappartement\b", r"\bappt\b", r"\bappart\b"],
}

# ─────────────────────────────────────────────────────────────────────────────
# DATA CLASS KẾT QUẢ
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class RentalPost:
    """Bài đăng cho thuê đã qua lọc + phân tích metadata."""
    # Dữ liệu gốc từ Post
    author:          str = ""
    content:         str = ""
    time_text:       str = ""
    url:             str = ""
    screenshot_path: str = ""
    source:          str = ""   # "newsfeed" hoặc tên group

    # Metadata được trích xuất tự động
    price_eur:    Optional[int]  = None   # giá thuê (€/tháng)
    surface_m2:   Optional[int]  = None   # diện tích (m²)
    city:         str            = ""     # thành phố phát hiện được
    property_type: str           = ""     # loại nhà

    # Điểm độ tin cậy (0–100): càng cao càng chắc chắn là bài cho thuê
    confidence:   int            = 0

    # Từ khoá khớp (dùng để debug / giải thích tại sao bài này được chọn)
    matched_keywords: list = field(default_factory=list)


# ─────────────────────────────────────────────────────────────────────────────
# HELPER
# ─────────────────────────────────────────────────────────────────────────────

def _normalize(text: str) -> str:
    """Chuẩn hóa text: lowercase, bỏ dấu tiếng Pháp → dễ so sánh."""
    text = text.lower()
    replacements = {
        "é": "e", "è": "e", "ê": "e", "ë": "e",
        "à": "a", "â": "a", "ä": "a",
        "ô": "o", "ö": "o", "ò": "o",
        "ù": "u", "û": "u", "ü": "u",
        "î": "i", "ï": "i",
        "ç": "c", "ñ": "n",
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    return text


def _extract_price(text: str) -> Optional[int]:
    """Trích xuất giá thuê €/tháng từ nội dung bài."""
    for pattern in _PRICE_PATTERNS:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            raw = re.sub(r"\s", "", m.group(1))
            try:
                val = int(raw)
                # Lọc giá hợp lý: 100€ – 15000€/tháng
                if 100 <= val <= 15_000:
                    return val
            except ValueError:
                continue
    return None


def _extract_surface(text: str) -> Optional[int]:
    """Trích xuất diện tích m² từ nội dung bài."""
    for pattern in _SURFACE_PATTERNS:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            try:
                val = int(m.group(1))
                if 5 <= val <= 1000:   # 5m² – 1000m²
                    return val
            except ValueError:
                continue
    return None


def _extract_city(text: str) -> str:
    """Phát hiện thành phố Pháp được nhắc đến trong bài."""
    normalized = _normalize(text)
    m = re.search(_CITY_PATTERN, normalized)
    if m:
        # Trả về tên thành phố viết hoa chữ đầu
        return m.group(1).title()
    return ""


def _extract_property_type(text: str) -> str:
    """Xác định loại bất động sản từ nội dung."""
    normalized = _normalize(text)
    for ptype, patterns in _TYPE_MAP.items():
        for pat in patterns:
            if re.search(pat, normalized):
                return ptype
    return ""


# ─────────────────────────────────────────────────────────────────────────────
# BỘ LỌC CHÍNH
# ─────────────────────────────────────────────────────────────────────────────

def is_rental_group(group_name: str) -> tuple[bool, str]:
    """
    Kiểm tra tên group có phải group cho thuê nhà không.

    Returns:
        (True, lý_do) nếu là group cho thuê
        (False, lý_do) nếu không phải
    """
    normalized = _normalize(group_name)

    # Loại trừ group không liên quan
    for kw in EXCLUDE_GROUP_KEYWORDS:
        if _normalize(kw) in normalized:
            return False, f"group bị loại (từ khoá: '{kw}')"

    # Ưu tiên group chuyên thuê nhà
    for kw in RENTAL_GROUP_KEYWORDS:
        if _normalize(kw) in normalized:
            return True, f"group phù hợp (từ khoá: '{kw}')"

    # Group không rõ → vẫn quét nhưng áp dụng lọc nội dung chặt hơn
    return False, "group không xác định rõ là thuê nhà"


def analyze_post(
    post_dict: dict,
    source: str = "",
) -> Optional[RentalPost]:
    """
    Phân tích một bài viết và trả về RentalPost nếu bài đó
    là bài đăng cho thuê nhà tại Pháp.

    Trả về None nếu bài không khớp.

    Điểm confidence:
      +30  chứa từ khoá hành động cho thuê
      +20  chứa loại bất động sản
      +20  tìm thấy giá tiền
      +15  tìm thấy diện tích
      +15  tìm thấy thành phố Pháp
      -50  chứa từ khoá loại trừ
    """
    content = post_dict.get("content", "") or ""
    author  = post_dict.get("author", "") or ""

    if not content:
        return None

    normalized = _normalize(content)
    score = 0
    matched: list[str] = []

    # ── Kiểm tra từ khoá loại trừ trước ─────────────────────────────────────
    for kw in EXCLUDE_KEYWORDS:
        if _normalize(kw) in normalized:
            return None   # bài bị loại ngay lập tức

    # ── Từ khoá hành động cho thuê ───────────────────────────────────────────
    action_hit = False
    for kw in RENTAL_ACTION_KEYWORDS:
        if _normalize(kw) in normalized:
            score += 30
            matched.append(kw)
            action_hit = True
            break   # chỉ tính một lần

    # ── Loại bất động sản ────────────────────────────────────────────────────
    prop_type = _extract_property_type(content)
    if prop_type:
        score += 20
        matched.append(prop_type)

    # Nếu không có từ khoá hành động VÀ không có loại bất động sản → bỏ qua
    if not action_hit and not prop_type:
        return None

    # ── Giá tiền ─────────────────────────────────────────────────────────────
    price = _extract_price(content)
    if price:
        score += 20
        matched.append(f"{price}€")

    # ── Diện tích ─────────────────────────────────────────────────────────────
    surface = _extract_surface(content)
    if surface:
        score += 15
        matched.append(f"{surface}m²")

    # ── Thành phố ─────────────────────────────────────────────────────────────
    city = _extract_city(content)
    if city:
        score += 15
        matched.append(city)

    # Ngưỡng tối thiểu: ít nhất 30 điểm
    if score < 30:
        return None

    return RentalPost(
        author           = author,
        content          = content,
        time_text        = post_dict.get("time_text", ""),
        url              = post_dict.get("url", ""),
        screenshot_path  = post_dict.get("screenshot_path", ""),
        source           = source,
        price_eur        = price,
        surface_m2       = surface,
        city             = city,
        property_type    = prop_type,
        confidence       = min(score, 100),
        matched_keywords = matched,
    )


def filter_posts(posts: list[dict], source: str = "") -> list[RentalPost]:
    """
    Lọc danh sách bài viết thô, trả về chỉ các bài cho thuê nhà.
    Sắp xếp theo confidence giảm dần.
    """
    results = []
    for p in posts:
        rental = analyze_post(p, source=source)
        if rental:
            results.append(rental)

    results.sort(key=lambda r: r.confidence, reverse=True)
    return results
