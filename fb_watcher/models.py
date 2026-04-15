"""
fb_watcher/models.py
---------------------
Data classes dùng xuyên suốt dự án.
"""

from dataclasses import dataclass, field


@dataclass
class Post:
    author:          str = ""
    content:         str = ""
    time_text:       str = ""
    url:             str = ""
    screenshot_path: str = ""   # đường dẫn tương đối so với output/


@dataclass
class GroupData:
    group_name: str  = ""
    group_url:  str  = ""
    posts:      list = field(default_factory=list)


@dataclass
class ScraperResult:
    scraped_at: str  = ""
    news_feed:  list = field(default_factory=list)
    groups:     list = field(default_factory=list)


@dataclass
class RentalResult:
    """Kết quả sau khi lọc — chỉ chứa bài cho thuê nhà tại Pháp."""
    scraped_at:    str  = ""
    rental_posts:  list = field(default_factory=list)  # list[RentalPost] dạng dict
    stats: dict         = field(default_factory=dict)  # thống kê tổng hợp
