# 🤖 Facebook Watcher

Tự động đọc **News Feed** và bài viết **Group** Facebook, chụp ảnh từng bài, lưu JSON — dùng Chrome profile đã đăng nhập sẵn, không cần nhập lại mật khẩu.

---

## Cấu trúc dự án

```
fb_watcher/
├── fb_watcher/
│   ├── __init__.py       # package
│   ├── __main__.py       # python -m fb_watcher
│   ├── cli.py            # giao diện terminal (Rich + Typer)
│   ├── config.py         # ← CHỈNH FILE NÀY TRƯỚC KHI CHẠY
│   ├── browser.py        # khởi tạo Chrome + kiểm tra đăng nhập
│   ├── extractor.py      # parse HTML → Post
│   ├── scraper.py        # logic scraping Feed & Group
│   ├── screenshot.py     # engine chụp ảnh
│   ├── storage.py        # lưu JSON
│   └── utils.py          # helpers chung
├── output/               # kết quả (tự tạo khi chạy)
│   └── images/
│       ├── newsfeed/
│       └── groups/
├── logs/                 # log file (tự tạo)
├── pyproject.toml
└── README.md
```

---

## Cài đặt (macOS / Mac Mini)

### 1. Yêu cầu

- macOS 12+
- Python 3.11+
- Google Chrome đã đăng nhập Facebook

### 2. Cài thư viện

```bash
cd fb_watcher
pip install -e .
playwright install chromium
```

Hoặc không muốn install package:

```bash
pip install playwright rich typer
playwright install chromium
```

### 3. Cấu hình

Mở `fb_watcher/config.py` và chỉnh 2 dòng quan trọng:

```python
# Đường dẫn Chrome (macOS mặc định đã đúng rồi)
CHROME_EXECUTABLE = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

# Thư mục User Data — thay YOUR_USERNAME bằng tên user macOS của bạn
# Hoặc để nguyên Path.home() / "Library/Application Support/Google/Chrome"
USER_DATA_DIR = Path.home() / "Library/Application Support/Google/Chrome"

# Tên profile — xem tại chrome://version → Profile Path → tên folder cuối
PROFILE_DIRECTORY = "Default"
```

**Tìm PROFILE_DIRECTORY:**

1. Mở Chrome → gõ `chrome://version`
2. Xem dòng **Profile Path**, ví dụ: `.../Chrome/Default`
3. Lấy phần cuối: `Default`

---

## Sử dụng

### Đăng nhập Facebook (một lần duy nhất)

1. Mở Chrome bình thường
2. Đăng nhập Facebook
3. **Đóng Chrome hoàn toàn** (quan trọng!)

### Chạy scraper

```bash
# Chạy với cấu hình mặc định
python -m fb_watcher

# Tùy chỉnh qua CLI
python -m fb_watcher --newsfeed 20 --groups 5 --posts 3

# Tắt screenshot
python -m fb_watcher --no-screenshot

# Chạy ẩn (không hiện cửa sổ Chrome)
python -m fb_watcher --headless

# Xem tất cả tùy chọn
python -m fb_watcher --help
```

### Tùy chọn CLI

| Flag               | Mặc định | Mô tả                        |
| ------------------ | -------- | ---------------------------- |
| `--newsfeed`, `-n` | 10       | Số bài News Feed             |
| `--groups`, `-g`   | 10       | Số group tối đa (0 = tất cả) |
| `--posts`, `-p`    | 5        | Số bài tối đa mỗi group      |
| `--no-screenshot`  | False    | Tắt chụp ảnh                 |
| `--headless`       | False    | Ẩn cửa sổ Chrome             |

---

## Output

```
output/
├── facebook_data_20260411_143000.json   ← dữ liệu JSON
└── images/
    ├── newsfeed/
    │   ├── newsfeed_001_143022.png
    │   └── newsfeed_002_143035.png
    └── groups/
        └── Ten_Nhom_A/
            ├── Ten_Nhom_A_001_143100.png
            └── Ten_Nhom_A_002_143115.png
```

### Cấu trúc JSON

```json
{
  "scraped_at": "2026-04-11T14:30:00",
  "summary": {
    "news_feed_count": 10,
    "groups_count": 3,
    "total_group_posts": 15,
    "total_screenshots": 25
  },
  "news_feed": [
    {
      "author": "Nguyen Van A",
      "content": "Nội dung bài viết...",
      "time_text": "2 giờ",
      "url": "https://facebook.com/...",
      "screenshot_path": "images/newsfeed/newsfeed_001_143022.png"
    }
  ],
  "groups": [
    {
      "group_name": "Tên Group",
      "group_url": "https://facebook.com/groups/...",
      "posts": [...]
    }
  ]
}
```

---

## Lưu ý quan trọng

- **Đóng Chrome trước khi chạy** — Chrome không cho phép hai tiến trình dùng chung profile
- Nếu selector Facebook thay đổi → mở `extractor.py` điều chỉnh selector
- Nếu không tìm thấy group → mở `scraper.py`, hàm `get_groups()`, thêm selector mới
- Chỉ dùng cho mục đích cá nhân, dữ liệu của chính tài khoản mình
