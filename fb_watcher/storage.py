"""
fb_watcher/storage.py
----------------------
Lưu kết quả scraping ra file JSON:
  - facebook_data_*.json  : toàn bộ bài thô
  - rentals_*.json        : chỉ bài cho thuê nhà (rental mode)
"""

import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from . import config as cfg
from .models import ScraperResult, RentalResult
from .utils import make_dir


def _count_shots(posts: list[dict]) -> int:
    return sum(1 for p in posts if p.get("screenshot_path"))


def save_json(result: ScraperResult) -> Path:
    """Lưu toàn bộ kết quả thô ra JSON."""
    make_dir(cfg.OUTPUT_DIR)
    filename = f"facebook_data_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    out_path = cfg.OUTPUT_DIR / filename

    total_shots = _count_shots(result.news_feed)
    total_shots += sum(_count_shots(g.get("posts", [])) for g in result.groups)

    payload = {
        "scraped_at": result.scraped_at,
        "summary": {
            "news_feed_count":   len(result.news_feed),
            "groups_count":      len(result.groups),
            "total_group_posts": sum(len(g.get("posts", [])) for g in result.groups),
            "total_screenshots": total_shots,
            "output_dir":        str(cfg.OUTPUT_DIR),
        },
        "news_feed": result.news_feed,
        "groups":    result.groups,
    }

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    return out_path


def save_rentals(rental_result: RentalResult) -> Path:
    """
    Lưu kết quả đã lọc (chỉ bài cho thuê) ra file rentals_*.json.
    Cấu trúc tối ưu cho việc đọc / import vào bảng tính.
    """
    make_dir(cfg.OUTPUT_DIR)
    filename = f"rentals_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    out_path = cfg.OUTPUT_DIR / filename

    payload = {
        "scraped_at":   rental_result.scraped_at,
        "filter_config": {
            "min_confidence":  cfg.RENTAL_MIN_CONFIDENCE,
            "cities_filter":   cfg.RENTAL_CITIES,
            "min_price":       cfg.RENTAL_MIN_PRICE,
            "max_price":       cfg.RENTAL_MAX_PRICE,
            "rental_mode":     cfg.RENTAL_MODE,
        },
        "stats":        rental_result.stats,
        "rental_posts": rental_result.rental_posts,
    }

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    return out_path
