"""
fb_watcher/config.py
---------------------
Toàn bộ cấu hình dự án tập trung tại đây.
Chỉnh file này trước khi chạy lần đầu.
"""

from pathlib import Path

# ---------------------------------------------------------------------------
# ĐƯỜNG DẪN GỐC DỰ ÁN
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).parent.parent
OUTPUT_DIR   = PROJECT_ROOT / "output"
IMAGES_DIR   = OUTPUT_DIR / "images"
LOGS_DIR     = PROJECT_ROOT / "logs"

# ---------------------------------------------------------------------------
# CẤU HÌNH CHROME  ← CHỈNH HAI DÒNG NÀY TRƯỚC KHI CHẠY
# ---------------------------------------------------------------------------

# macOS: Chrome thường nằm ở đây
CHROME_EXECUTABLE = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

# Tìm bằng cách mở Chrome → gõ chrome://version → xem "Profile Path"
# Lấy phần thư mục CHA của profile, ví dụ:
#   Profile Path = /Users/nam/Library/Application Support/Google/Chrome/Default
#   → USER_DATA_DIR = "/Users/nam/Library/Application Support/Google/Chrome"
USER_DATA_DIR = Path.home() / "Library/Application Support/Google/Chrome/Profile 1"

# Tên thư mục profile — phần cuối cùng của Profile Path (thường là "Default")
PROFILE_DIRECTORY = "Default"

# ---------------------------------------------------------------------------
# THAM SỐ SCRAPING
# ---------------------------------------------------------------------------
NEWSFEED_POST_COUNT = 10    # số bài lấy từ News Feed
MAX_POSTS_PER_GROUP = 5     # số bài tối đa mỗi group
MAX_GROUPS          = 10    # số group tối đa (None = không giới hạn)

# ---------------------------------------------------------------------------
# SCREENSHOT
# ---------------------------------------------------------------------------
ENABLE_SCREENSHOTS = True
# "element"  → chụp đúng vùng bài viết (gọn, rõ)
# "fullpage" → chụp toàn trang tại thời điểm đó
SCREENSHOT_MODE = "element"

# ---------------------------------------------------------------------------
# BROWSER
# ---------------------------------------------------------------------------
HEADLESS        = False      # False = hiện cửa sổ Chrome (khuyến nghị)
PAGE_TIMEOUT_MS = 30_000     # ms chờ trang load

# ---------------------------------------------------------------------------
# HÀNH VI
# ---------------------------------------------------------------------------
MIN_DELAY_SECONDS = 2.0   # delay tối thiểu giữa thao tác (tránh bị chặn)
MAX_RETRIES       = 3     # số lần retry khi lỗi

# ---------------------------------------------------------------------------
# CHẾ ĐỘ LỌC BÀI ĐĂNG CHO THUÊ NHÀ TẠI PHÁP
# ---------------------------------------------------------------------------

# Bật chế độ lọc → chỉ giữ lại bài đăng cho thuê nhà
RENTAL_MODE = True

# Chỉ quét group có tên liên quan đến thuê nhà (True = bỏ qua group không liên quan)
# False = quét tất cả group rồi lọc nội dung sau
RENTAL_GROUPS_ONLY = True

# Điểm confidence tối thiểu để giữ bài (0–100)
# Tăng lên nếu muốn lọc chặt hơn, giảm xuống nếu muốn giữ nhiều bài hơn
RENTAL_MIN_CONFIDENCE = 30

# Thành phố muốn lọc riêng (rỗng = tất cả nước Pháp)
# Ví dụ: RENTAL_CITIES = ["Paris", "Lyon", "Marseille"]
RENTAL_CITIES: list[str] = []

# Giá tối đa muốn lọc (None = không giới hạn), đơn vị €/tháng
RENTAL_MAX_PRICE: int | None = None

# Giá tối thiểu (None = không giới hạn)
RENTAL_MIN_PRICE: int | None = None
