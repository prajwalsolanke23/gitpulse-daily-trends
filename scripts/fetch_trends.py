#!/usr/bin/env python3
"""Fetch daily GitHub Trending repos + Search API breakout repos and update archive + README."""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
import urllib.request
from pathlib import Path

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
ROOT = Path(__file__).resolve().parent.parent
ARCHIVE_DIR = ROOT / "archive"
README_PATH = ROOT / "README.md"


def http_get(url: str, headers: dict[str, str] | None = None) -> str:
    req_headers = {
        "User-Agent": "gitpulse-daily-trends/1.0",
        "Accept-Language": "en-US,en;q=0.9",
    }
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", errors="replace")


def clean_text(raw: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def parse_trending(page_html: str) -> list[dict[str, str]]:
    articles = re.findall(
        r'<article class="Box-row">(.*?)</article>', page_html, flags=re.DOTALL
    )
    repos: list[dict[str, str]] = []
    for art in articles:
        name_match = re.search(r'<h2[^>]*>.*?<a[^>]*href="/([^"]+)"', art, flags=re.DOTALL)
        if not name_match:
            continue
        repo_name = name_match.group(1).strip().strip("/")
        url = f"https://github.com/{repo_name}"

        desc_match = re.search(r"<p[^>]*>(.*?)</p>", art, flags=re.DOTALL)
        summary = clean_text(desc_match.group(1)) if desc_match else "No description provided."
        summary = summary.replace("|", "\\|")

        lang_match = re.search(
            r'itemprop="programmingLanguage"[^>]*>(.*?)</span>', art, flags=re.DOTALL
        )
        language = clean_text(lang_match.group(1)) if lang_match else "Unknown"

        total_match = re.search(
            r'href="/[^"]+/stargazers"[^>]*>(.*?)</a>', art, flags=re.DOTALL
        )
        total_stars = clean_text(total_match.group(1)) if total_match else "N/A"

        today_match = re.search(r"([\d,]+)\s+stars today", art)
        stars_today = f"+{today_match.group(1)}" if today_match else "N/A"

        repos.append(
            {
                "name": repo_name,
                "url": url,
                "stars_24h": stars_today,
                "total_stars": total_stars,
                "language": language,
                "summary": summary,
            }
        )
    return repos


def fetch_search_breakouts(since_date: str) -> list[dict[str, str]]:
    api_url = (
        f"https://api.github.com/search/repositories"
        f"?q=created:%3E{since_date}&sort=stars&order=desc&per_page=10"
    )
    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"

    data = json.loads(http_get(api_url, headers=headers))
    items: list[dict[str, str]] = []
    for item in data.get("items", []):
        desc = (item.get("description") or "No description provided.").replace("|", "\\|")
        stars = f"{item.get('stargazers_count', 0):,}"
        items.append(
            {
                "name": item["full_name"],
                "url": item["html_url"],
                "stars_24h": f"+{stars}",
                "total_stars": stars,
                "language": item.get("language") or "None",
                "summary": re.sub(r"\s+", " ", desc).strip(),
            }
        )
    return items


def render_table(rows: list[dict[str, str]]) -> str:
    lines = [
        "| # | Repository | Stars (24h / Total) | Language | Summary |",
        "|---|---|---|---|---|",
    ]
    for idx, r in enumerate(rows, 1):
        lines.append(
            f"| {idx} | [`{r['name']}`]({r['url']}) | {r['stars_24h']} / {r['total_stars']} | {r['language']} | {r['summary']} |"
        )
    return "\n".join(lines)


def write_daily_archive(today_str: str, now_str: str, trending: list[dict[str, str]], breakouts: list[dict[str, str]]) -> Path:
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    out_path = ARCHIVE_DIR / f"{today_str}.md"
    content = (
        f"# GitPulse Daily Trends — {today_str}\n\n"
        f"*Updated: {now_str} IST*\n\n"
        f"## GitHub Trending Daily ({len(trending)} repositories)\n\n"
        f"{render_table(trending)}\n\n"
        f"## New Breakout Repositories (Created > {(dt.date.fromisoformat(today_str) - dt.timedelta(days=1)).isoformat()})\n\n"
        f"{render_table(breakouts)}\n"
    )
    out_path.write_text(content, encoding="utf-8")
    return out_path


def update_readme(today_str: str, now_str: str, trending: list[dict[str, str]]) -> None:
    archive_files = sorted(ARCHIVE_DIR.glob("*.md"), reverse=True)
    archive_lines = [
        "| Date | Snapshot |",
        "|---|---|",
    ]
    for path in archive_files:
        date_label = path.stem
        archive_lines.append(f"| {date_label} | [{path.name}](archive/{path.name}) |")

    readme = (
        "# GitPulse Daily Trends\n\n"
        "Automated daily archive of trending GitHub repositories, updated every day at **9:47 AM IST** via GitHub Actions.\n\n"
        f"## Today's Trending Repositories ({today_str})\n\n"
        f"*Last updated: {now_str} IST — [View full {today_str} snapshot](archive/{today_str}.md)*\n\n"
        f"{render_table(trending)}\n\n"
        "## Historical Archive\n\n"
        + "\n".join(archive_lines)
        + "\n"
    )
    README_PATH.write_text(readme, encoding="utf-8")


def main() -> None:
    now = dt.datetime.now(IST)
    today_str = now.strftime("%Y-%m-%d")
    yesterday_str = (now.date() - dt.timedelta(days=1)).isoformat()
    now_str = now.strftime("%Y-%m-%d %H:%M")

    trending_html = http_get("https://github.com/trending?since=daily")
    trending = parse_trending(trending_html)
    if not trending:
        raise RuntimeError("No trending repositories parsed from GitHub Trending.")

    breakouts = fetch_search_breakouts(yesterday_str)
    write_daily_archive(today_str, now_str, trending, breakouts)
    update_readme(today_str, now_str, trending)
    print(f"Updated archive/{today_str}.md ({len(trending)} trending, {len(breakouts)} breakout) and README.md")


if __name__ == "__main__":
    main()
