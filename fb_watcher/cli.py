"""
fb_watcher/cli.py
------------------
Giao diện dòng lệnh đẹp dùng Rich + Typer.

Cách chạy:
  python -m fb_watcher                     # chế độ mặc định (rental mode)
  python -m fb_watcher --no-rental         # tắt lọc, lấy tất cả bài
  python -m fb_watcher --city Paris Lyon   # lọc theo thành phố
  python -m fb_watcher --max-price 1200    # lọc theo giá tối đa
  python -m fb_watcher --help
"""

import asyncio
import logging
from collections import Counter
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Optional

import typer
from playwright.async_api import async_playwright
from rich import box
from rich.align import Align
from rich.columns import Columns
from rich.console import Console
from rich.logging import RichHandler
from rich.panel import Panel
from rich.progress import (
    BarColumn, MofNCompleteColumn, Progress,
    SpinnerColumn, TextColumn, TimeElapsedColumn,
)
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

from . import config as cfg
from .browser import create_context, verify_login
from .models import ScraperResult, RentalResult
from .rental_filter import filter_posts, is_rental_group
from .scraper import get_groups, scrape_group, scrape_newsfeed
from .storage import save_json, save_rentals
from .utils import make_dir

# ─────────────────────────────────────────────────────────────────────────────
# SETUP
# ─────────────────────────────────────────────────────────────────────────────

console = Console()
app     = typer.Typer(add_completion=False, pretty_exceptions_show_locals=False)


def setup_logging() -> logging.Logger:
    make_dir(cfg.LOGS_DIR)
    log_file = cfg.LOGS_DIR / f"run_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    logging.basicConfig(
        level=logging.DEBUG,
        format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
        datefmt="%H:%M:%S",
        handlers=[
            RichHandler(console=console, show_path=False, rich_tracebacks=True, level=logging.INFO),
            logging.FileHandler(log_file, encoding="utf-8"),
        ],
    )
    return logging.getLogger("fb_watcher")


# ─────────────────────────────────────────────────────────────────────────────
# BANNER
# ─────────────────────────────────────────────────────────────────────────────

def print_banner() -> None:
    mode_label = (
        "[bold yellow]🏠 MODE: Cho thuê nhà Pháp[/bold yellow]"
        if cfg.RENTAL_MODE
        else "[dim]Mode: Tất cả bài viết[/dim]"
    )
    console.print()
    console.print(
        Panel.fit(
            Align.center(
                Text.from_markup(
                    "[bold blue]🤖 Facebook Watcher[/bold blue]  [dim]v3.0[/dim]\n"
                    f"{mode_label}"
                )
            ),
            border_style="blue",
            padding=(1, 4),
        )
    )
    console.print()


def print_config_table() -> None:
    t = Table(title="⚙️  Cấu hình", box=box.ROUNDED, border_style="dim",
              show_header=True, header_style="bold cyan")
    t.add_column("Tham số", style="cyan", no_wrap=True)
    t.add_column("Giá trị", style="white")

    chrome_ok = Path(cfg.CHROME_EXECUTABLE).exists()
    chrome_str = (
        f"[green]✓[/green] {cfg.CHROME_EXECUTABLE}" if chrome_ok
        else f"[red]✗ KHÔNG TÌM THẤY[/red] {cfg.CHROME_EXECUTABLE}"
    )

    rows: list[tuple] = [
        ("Chrome",          chrome_str),
        ("Profile",         str(cfg.USER_DATA_DIR / cfg.PROFILE_DIRECTORY)),
        ("News Feed",       f"{cfg.NEWSFEED_POST_COUNT} bài"),
        ("Bài/Group",       f"{cfg.MAX_POSTS_PER_GROUP} bài"),
        ("Số Group tối đa", str(cfg.MAX_GROUPS) if cfg.MAX_GROUPS else "Tất cả"),
        ("Screenshot",      f"[green]BẬT[/green] ({cfg.SCREENSHOT_MODE})" if cfg.ENABLE_SCREENSHOTS else "[dim]TẮT[/dim]"),
        ("Output",          str(cfg.OUTPUT_DIR)),
    ]

    if cfg.RENTAL_MODE:
        rows += [
            ("─── Lọc cho thuê ───", ""),
            ("Chỉ group thuê nhà",   "[green]BẬT[/green]" if cfg.RENTAL_GROUPS_ONLY else "[dim]TẮT[/dim]"),
            ("Confidence tối thiểu", str(cfg.RENTAL_MIN_CONFIDENCE)),
            ("Lọc thành phố",        ", ".join(cfg.RENTAL_CITIES) or "[dim]Tất cả nước Pháp[/dim]"),
            ("Giá tối thiểu",        f"{cfg.RENTAL_MIN_PRICE}€" if cfg.RENTAL_MIN_PRICE else "—"),
            ("Giá tối đa",           f"{cfg.RENTAL_MAX_PRICE}€" if cfg.RENTAL_MAX_PRICE else "—"),
        ]

    for k, v in rows:
        t.add_row(k, v)

    console.print(Columns([t], align="left"))
    console.print()


# ─────────────────────────────────────────────────────────────────────────────
# RENTAL PROCESSING
# ─────────────────────────────────────────────────────────────────────────────

def process_rentals(raw_result: ScraperResult) -> RentalResult:
    """
    Chạy bộ lọc rental trên toàn bộ bài thô đã scrape.
    Áp dụng thêm lọc thành phố và giá nếu có cấu hình.
    """
    all_rentals = []

    # Lọc từ News Feed
    feed_rentals = filter_posts(raw_result.news_feed, source="News Feed")
    all_rentals.extend(feed_rentals)

    # Lọc từ từng Group
    for g in raw_result.groups:
        group_rentals = filter_posts(
            g.get("posts", []),
            source=g.get("group_name", ""),
        )
        all_rentals.extend(group_rentals)

    # Lọc thêm theo thành phố
    if cfg.RENTAL_CITIES:
        cities_lower = [c.lower() for c in cfg.RENTAL_CITIES]
        all_rentals = [
            r for r in all_rentals
            if not r.city or r.city.lower() in cities_lower
        ]

    # Lọc theo giá
    if cfg.RENTAL_MIN_PRICE:
        all_rentals = [
            r for r in all_rentals
            if r.price_eur is None or r.price_eur >= cfg.RENTAL_MIN_PRICE
        ]
    if cfg.RENTAL_MAX_PRICE:
        all_rentals = [
            r for r in all_rentals
            if r.price_eur is None or r.price_eur <= cfg.RENTAL_MAX_PRICE
        ]

    # Lọc confidence tối thiểu
    all_rentals = [r for r in all_rentals if r.confidence >= cfg.RENTAL_MIN_CONFIDENCE]

    # Bỏ trùng theo URL hoặc content
    seen: set[str] = set()
    unique = []
    for r in all_rentals:
        key = r.url or (r.author + r.content[:60])
        if key not in seen:
            seen.add(key)
            unique.append(r)

    # Sắp xếp: có giá và diện tích lên trước, sau đó theo confidence
    unique.sort(key=lambda r: (
        -(r.price_eur is not None),
        -(r.surface_m2 is not None),
        -r.confidence,
    ))

    # Thống kê
    cities    = [r.city for r in unique if r.city]
    types     = [r.property_type for r in unique if r.property_type]
    prices    = [r.price_eur for r in unique if r.price_eur]
    sources   = [r.source for r in unique]

    stats = {
        "total_rental_posts": len(unique),
        "with_price":         sum(1 for r in unique if r.price_eur),
        "with_surface":       sum(1 for r in unique if r.surface_m2),
        "with_city":          sum(1 for r in unique if r.city),
        "avg_price_eur":      round(sum(prices) / len(prices), 0) if prices else None,
        "min_price_eur":      min(prices) if prices else None,
        "max_price_eur":      max(prices) if prices else None,
        "top_cities":         dict(Counter(cities).most_common(5)),
        "top_property_types": dict(Counter(types).most_common(5)),
        "by_source":          dict(Counter(sources).most_common(10)),
    }

    return RentalResult(
        scraped_at   = raw_result.scraped_at,
        rental_posts = [asdict(r) for r in unique],
        stats        = stats,
    )


# ─────────────────────────────────────────────────────────────────────────────
# RENTAL SUMMARY DISPLAY
# ─────────────────────────────────────────────────────────────────────────────

def print_rental_summary(rental: RentalResult, json_path: Path, raw_path: Path, elapsed: float) -> None:
    """Hiển thị kết quả lọc bài cho thuê nhà."""
    console.print()
    console.print(Rule("[bold green]✅ Hoàn thành[/bold green]", style="green"))
    console.print()

    stats = rental.stats
    n     = stats.get("total_rental_posts", 0)

    # ── Stats panel ──────────────────────────────────────────────────────────
    stat_table = Table(box=box.SIMPLE, show_header=False, padding=(0, 2))
    stat_table.add_column(style="dim")
    stat_table.add_column(style="bold white", justify="right")

    avg_p = stats.get("avg_price_eur")
    min_p = stats.get("min_price_eur")
    max_p = stats.get("max_price_eur")

    stat_table.add_row("🏠  Bài cho thuê tìm được",    f"[bold yellow]{n}[/bold yellow]")
    stat_table.add_row("💰  Có giá tiền",              str(stats.get("with_price", 0)))
    stat_table.add_row("📐  Có diện tích",             str(stats.get("with_surface", 0)))
    stat_table.add_row("📍  Có thành phố",             str(stats.get("with_city", 0)))
    if avg_p:
        stat_table.add_row("💶  Giá trung bình",       f"{avg_p:.0f}€/tháng")
    if min_p and max_p:
        stat_table.add_row("💶  Giá (min → max)",      f"{min_p}€ → {max_p}€")
    stat_table.add_row("⏱   Thời gian",               f"{elapsed:.1f}s")

    console.print(Panel(stat_table, title="📊 Thống kê", border_style="yellow", padding=(0, 2)))

    # ── Top thành phố ────────────────────────────────────────────────────────
    top_cities = stats.get("top_cities", {})
    if top_cities:
        console.print()
        console.print("[bold]📍 Top thành phố:[/bold]", end=" ")
        parts = [f"[cyan]{city}[/cyan] ({n})" for city, n in top_cities.items()]
        console.print("  ".join(parts))

    # ── Top loại nhà ─────────────────────────────────────────────────────────
    top_types = stats.get("top_property_types", {})
    if top_types:
        console.print("[bold]🏗  Loại nhà:[/bold]     ", end=" ")
        parts = [f"[magenta]{t}[/magenta] ({n})" for t, n in top_types.items()]
        console.print("  ".join(parts))

    # ── File output ───────────────────────────────────────────────────────────
    console.print()
    console.print(f"  [dim]Kết quả lọc :[/dim] [bold cyan]{json_path}[/bold cyan]")
    console.print(f"  [dim]Dữ liệu thô  :[/dim] [dim]{raw_path}[/dim]")
    if cfg.ENABLE_SCREENSHOTS:
        console.print(f"  [dim]Ảnh chụp     :[/dim] [dim]{cfg.IMAGES_DIR}[/dim]")

    # ── Bảng bài viết ────────────────────────────────────────────────────────
    if not rental.rental_posts:
        console.print("\n[yellow]⚠  Không tìm thấy bài đăng nào phù hợp.[/yellow]")
        console.print("[dim]Gợi ý: giảm RENTAL_MIN_CONFIDENCE trong config.py,[/dim]")
        console.print("[dim]hoặc bật RENTAL_GROUPS_ONLY=False để quét thêm group.[/dim]")
        return

    console.print()
    console.print(Rule("[bold yellow]🏠 Bài đăng cho thuê nhà[/bold yellow]", style="yellow"))

    tbl = Table(
        box=box.SIMPLE_HEAD,
        show_lines=True,
        header_style="bold yellow",
        border_style="dim",
    )
    tbl.add_column("#",        width=4,  justify="right", style="dim")
    tbl.add_column("Tác giả",  width=18, no_wrap=True)
    tbl.add_column("Loại",     width=12, no_wrap=True)
    tbl.add_column("Giá/tháng",width=11, justify="right")
    tbl.add_column("Diện tích",width=10, justify="right")
    tbl.add_column("Thành phố",width=14, no_wrap=True)
    tbl.add_column("Nội dung", no_wrap=True)
    tbl.add_column("Nguồn",    width=16, style="dim", no_wrap=True)
    tbl.add_column("%",        width=5,  justify="right")

    for i, p in enumerate(rental.rental_posts[:20], 1):
        price_str   = f"[green]{p['price_eur']}€[/green]" if p.get("price_eur") else "[dim]—[/dim]"
        surface_str = f"{p['surface_m2']}m²" if p.get("surface_m2") else "[dim]—[/dim]"
        city_str    = p.get("city") or "[dim]—[/dim]"
        ptype       = p.get("property_type") or "[dim]—[/dim]"
        content     = (p.get("content") or "")[:60]
        if len(p.get("content", "")) > 60:
            content += "…"
        source = (p.get("source") or "")[:14]
        conf   = p.get("confidence", 0)
        conf_color = "green" if conf >= 70 else "yellow" if conf >= 50 else "dim"

        tbl.add_row(
            str(i),
            (p.get("author") or "—")[:16],
            ptype,
            price_str,
            surface_str,
            city_str,
            content,
            source,
            f"[{conf_color}]{conf}[/{conf_color}]",
        )

    console.print(tbl)

    if len(rental.rental_posts) > 20:
        console.print(f"\n  [dim]... và {len(rental.rental_posts) - 20} bài khác trong file JSON[/dim]")

    console.print()


# ─────────────────────────────────────────────────────────────────────────────
# CORE RUNNER
# ─────────────────────────────────────────────────────────────────────────────

async def _run(log: logging.Logger) -> ScraperResult:
    """Orchestrator chính: chạy toàn bộ pipeline scraping."""
    result = ScraperResult(scraped_at=datetime.now().isoformat())

    async with async_playwright() as pw:
        context = None
        try:
            context = await create_context(pw)
            page    = await context.new_page()
            page.set_default_timeout(cfg.PAGE_TIMEOUT_MS)

            # ── Kiểm tra đăng nhập ──────────────────────────────────────────
            with console.status("[bold blue]Kiểm tra đăng nhập Facebook…[/bold blue]"):
                logged_in = await verify_login(page)

            if not logged_in:
                console.print(Panel(
                    "[red bold]Chưa đăng nhập Facebook![/red bold]\n\n"
                    "Hãy mở Chrome → đăng nhập Facebook → đóng Chrome → chạy lại.",
                    border_style="red",
                ))
                return result

            console.print("[green]✓[/green] Đã đăng nhập Facebook\n")

            # ── News Feed ────────────────────────────────────────────────────
            console.print(Rule("[bold blue]📰 News Feed[/bold blue]", style="blue"))
            with Progress(
                SpinnerColumn(),
                TextColumn("[progress.description]{task.description}"),
                BarColumn(), MofNCompleteColumn(), TimeElapsedColumn(),
                console=console,
            ) as progress:
                task = progress.add_task("Lấy News Feed…", total=cfg.NEWSFEED_POST_COUNT)
                news_posts = await scrape_newsfeed(page, cfg.NEWSFEED_POST_COUNT)
                progress.update(task, completed=len(news_posts))

            result.news_feed = [asdict(p) for p in news_posts]
            console.print(f"  → {len(news_posts)} bài thô\n")

            # ── Danh sách Group ──────────────────────────────────────────────
            label = "group thuê nhà" if (cfg.RENTAL_MODE and cfg.RENTAL_GROUPS_ONLY) else "group"
            console.print(Rule(f"[bold magenta]📂 Tìm {label}[/bold magenta]", style="magenta"))

            with console.status(f"[bold]Đang tìm danh sách {label}…[/bold]"):
                groups_info = await get_groups(page)

            if not groups_info:
                console.print(
                    f"[yellow]⚠[/yellow]  Không tìm thấy {label} nào.\n"
                    "[dim]  → Thử tắt RENTAL_GROUPS_ONLY=False trong config.py[/dim]\n"
                )
            else:
                console.print(f"  → Tìm thấy [bold]{len(groups_info)}[/bold] {label}\n")
                # Hiển thị danh sách group sẽ quét
                g_preview = Table(box=box.SIMPLE, show_header=False, padding=(0, 1))
                g_preview.add_column(style="dim", width=4, justify="right")
                g_preview.add_column(style="cyan")
                g_preview.add_column(style="dim")
                for i, g in enumerate(groups_info[:8], 1):
                    reason = g.get("rental_group_reason", "")
                    g_preview.add_row(str(i), g["group_name"][:40], f"({reason})" if reason else "")
                if len(groups_info) > 8:
                    g_preview.add_row("…", f"và {len(groups_info)-8} group khác", "")
                console.print(g_preview)
                console.print()

            # ── Scrape từng Group ────────────────────────────────────────────
            if groups_info:
                console.print(Rule("[bold magenta]🔍 Quét bài viết[/bold magenta]", style="magenta"))
                with Progress(
                    SpinnerColumn(),
                    TextColumn("[progress.description]{task.description}"),
                    BarColumn(), MofNCompleteColumn(), TimeElapsedColumn(),
                    console=console,
                ) as prog:
                    gtask = prog.add_task("Đang quét…", total=len(groups_info))

                    for i, group in enumerate(groups_info, 1):
                        prog.update(
                            gtask,
                            description=f"[magenta]{group['group_name'][:35]}[/magenta]",
                            completed=i - 1,
                        )
                        group_data = await scrape_group(page, group, cfg.MAX_POSTS_PER_GROUP)
                        result.groups.append({
                            "group_name": group_data.group_name,
                            "group_url":  group_data.group_url,
                            "posts":      group_data.posts,
                        })
                        prog.update(gtask, completed=i)

        except KeyboardInterrupt:
            console.print("\n[yellow]Dừng bởi người dùng (Ctrl+C)[/yellow]")
        except Exception as e:
            log.exception(f"Lỗi không mong đợi: {e}")
        finally:
            if context:
                await context.close()

    return result


# ─────────────────────────────────────────────────────────────────────────────
# CLI ENTRY POINT
# ─────────────────────────────────────────────────────────────────────────────

@app.command()
def run(
    newsfeed: int = typer.Option(
        cfg.NEWSFEED_POST_COUNT, "--newsfeed", "-n",
        help="Số bài lấy từ News Feed",
    ),
    groups_max: int = typer.Option(
        cfg.MAX_GROUPS or 0, "--groups", "-g",
        help="Số group tối đa (0 = không giới hạn)",
    ),
    posts_per_group: int = typer.Option(
        cfg.MAX_POSTS_PER_GROUP, "--posts", "-p",
        help="Số bài tối đa mỗi group",
    ),
    no_screenshot: bool = typer.Option(False, "--no-screenshot", help="Tắt chụp ảnh"),
    headless:      bool = typer.Option(False, "--headless",       help="Ẩn cửa sổ Chrome"),
    no_rental:     bool = typer.Option(False, "--no-rental",      help="Tắt lọc cho thuê, lấy tất cả bài"),
    all_groups:    bool = typer.Option(False, "--all-groups",     help="Quét tất cả group (không chỉ group thuê nhà)"),
    city: Optional[list[str]] = typer.Option(
        None, "--city", "-c",
        help="Lọc theo thành phố (ví dụ: --city Paris --city Lyon)",
    ),
    min_price: Optional[int] = typer.Option(None, "--min-price", help="Giá thuê tối thiểu (€/tháng)"),
    max_price: Optional[int] = typer.Option(None, "--max-price", help="Giá thuê tối đa (€/tháng)"),
    confidence: int = typer.Option(
        cfg.RENTAL_MIN_CONFIDENCE, "--confidence",
        help="Điểm tin cậy tối thiểu 0–100 (mặc định 30)",
    ),
) -> None:
    """
    🏠 Facebook Watcher — Tìm bài đăng cho thuê nhà tại Pháp.

    Mặc định chạy ở chế độ RENTAL MODE: chỉ lấy bài đăng cho thuê nhà,
    tự động trích xuất giá, diện tích, thành phố.
    """
    # Override config từ CLI args
    cfg.NEWSFEED_POST_COUNT  = newsfeed
    cfg.MAX_GROUPS           = groups_max if groups_max > 0 else None
    cfg.MAX_POSTS_PER_GROUP  = posts_per_group
    cfg.ENABLE_SCREENSHOTS   = not no_screenshot
    cfg.HEADLESS             = headless
    cfg.RENTAL_MODE          = not no_rental
    cfg.RENTAL_GROUPS_ONLY   = not all_groups and cfg.RENTAL_MODE
    cfg.RENTAL_CITIES        = list(city) if city else []
    cfg.RENTAL_MIN_PRICE     = min_price
    cfg.RENTAL_MAX_PRICE     = max_price
    cfg.RENTAL_MIN_CONFIDENCE = confidence

    log = setup_logging()
    print_banner()
    print_config_table()

    if not Path(cfg.CHROME_EXECUTABLE).exists():
        console.print(Panel(
            f"[red]Không tìm thấy Chrome:[/red]\n{cfg.CHROME_EXECUTABLE}\n\n"
            "Hãy chỉnh [bold]CHROME_EXECUTABLE[/bold] trong [bold]config.py[/bold].",
            border_style="red",
        ))
        raise typer.Exit(1)

    console.print("[dim]Nhấn Enter để bắt đầu, Ctrl+C để hủy…[/dim]")
    try:
        input()
    except KeyboardInterrupt:
        raise typer.Exit(0)

    t_start = datetime.now()
    raw_result = asyncio.run(_run(log))
    elapsed    = (datetime.now() - t_start).total_seconds()

    if not (raw_result.news_feed or raw_result.groups):
        console.print("[yellow]Không có dữ liệu nào được thu thập.[/yellow]")
        return

    # Lưu dữ liệu thô
    raw_path = save_json(raw_result)

    if cfg.RENTAL_MODE:
        # Chạy bộ lọc rental
        console.print()
        with console.status("[bold yellow]🔍 Đang lọc bài cho thuê nhà…[/bold yellow]"):
            rental_result = process_rentals(raw_result)

        rental_path = save_rentals(rental_result)
        print_rental_summary(rental_result, rental_path, raw_path, elapsed)
    else:
        # Không có rental mode → hiển thị summary thông thường
        total_posts = sum(len(g.get("posts", [])) for g in raw_result.groups)
        console.print()
        console.print(Rule("[bold green]Hoàn thành[/bold green]", style="green"))
        console.print(f"\n  News Feed: [bold]{len(raw_result.news_feed)}[/bold] bài")
        console.print(f"  Groups:    [bold]{len(raw_result.groups)}[/bold] nhóm, {total_posts} bài")
        console.print(f"  JSON:      [cyan]{raw_path}[/cyan]\n")
