"""Zapwire dry-run pipeline helper (Instagram & X publishing mocked/disabled)."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
import xml.etree.ElementTree as ET

import requests
from PIL import Image
from playwright.sync_api import sync_playwright

# Optional dependencies (used automatically if installed; stdlib fallbacks otherwise)
try:
    import feedparser  # type: ignore
except ImportError:
    feedparser = None

try:
    from bs4 import BeautifulSoup  # type: ignore
except ImportError:
    BeautifulSoup = None

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_PATH = ROOT / "templates" / "slide.html"
PUBLISH_LOG_PATH = ROOT / "data" / "publish_log.jsonl"
OUT_DIR = ROOT / "colab" / "dry_run_output"

HEADERS = {"User-Agent": "Mozilla/5.0 (ZapwireDryRun/1.0)"}

# Dispatch guardrails: keep live social publishing disabled by default
ENABLE_INSTAGRAM_PUBLISH = False
ENABLE_X_PUBLISH = False

RSS_FEEDS = [
    ("CNBC Markets", "https://www.cnbc.com/id/100003114/device/rss/rss.html"),
    ("TechCrunch", "https://techcrunch.com/feed/"),
    ("Economic Times Markets", "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms"),
]


class _MetaImageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.candidates: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "meta":
            return
        ad = {k.lower(): (v or "").strip() for k, v in attrs}
        key = ad.get("property", "").lower() or ad.get("name", "").lower()
        if key in {"og:image", "twitter:image"} and ad.get("content"):
            self.candidates.append(ad["content"])


def normalize_url(raw_url: str) -> str:
    parts = urlsplit(raw_url.strip())
    clean_q = [(k, v) for k, v in parse_qsl(parts.query) if not k.lower().startswith("utm_")]
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), urlencode(clean_q), ""))


def short_hash(url: str) -> str:
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]


def fetch_one_rss_story() -> dict:
    for outlet, feed_url in RSS_FEEDS:
        try:
            if feedparser is not None:
                parsed = feedparser.parse(feed_url)
                if parsed.entries:
                    e = parsed.entries[0]
                    link = normalize_url(e.get("link", ""))
                    if link:
                        return {
                            "outlet": outlet,
                            "title": (e.get("title") or "").strip(),
                            "summary": re.sub(r"<[^>]+>", "", e.get("summary") or "").strip(),
                            "url": link,
                        }
            else:
                resp = requests.get(feed_url, headers=HEADERS, timeout=10)
                if resp.status_code != 200:
                    continue
                tree = ET.fromstring(resp.content)
                item = tree.find(".//item")
                if item is None:
                    continue
                title = (item.findtext("title") or "").strip()
                link = normalize_url(item.findtext("link") or "")
                desc = re.sub(r"<[^>]+>", "", item.findtext("description") or "").strip()
                if link:
                    return {"outlet": outlet, "title": title, "summary": desc, "url": link}
        except Exception as exc:
            print(f"[WARN] RSS poll failed for {outlet}: {exc}")
    raise RuntimeError("Could not retrieve any RSS entry from Tier 1 feeds.")


def validate_real_frame(article_url: str, outlet: str) -> dict:
    fallback = {
        "image_url": None,
        "image_source_tier": "tier_3_fallback",
        "credit_text": f"Source: {outlet}",
        "width": None,
        "height": None,
        "fallback_used": True,
        "status": "fallback",
    }
    try:
        resp = requests.get(article_url, headers=HEADERS, timeout=10)
        if resp.status_code != 200:
            return fallback

        candidates: list[str] = []
        if BeautifulSoup is not None:
            soup = BeautifulSoup(resp.text, "html.parser")
            for attr in ({"property": "og:image"}, {"name": "twitter:image"}):
                tag = soup.find("meta", attrs=attr)
                if tag and tag.get("content"):
                    candidates.append(tag["content"].strip())
        else:
            parser = _MetaImageParser()
            parser.feed(resp.text)
            candidates = parser.candidates

        for img_url in candidates:
            img_resp = requests.get(img_url, headers=HEADERS, timeout=10)
            ctype = img_resp.headers.get("Content-Type", "").lower()
            if img_resp.status_code != 200 or not ctype.startswith("image/"):
                continue
            img = Image.open(BytesIO(img_resp.content))
            w, h = img.size
            if w >= 600:
                return {
                    "image_url": img_url,
                    "image_source_tier": "tier_1_article",
                    "credit_text": f"Source: {outlet}",
                    "width": w,
                    "height": h,
                    "fallback_used": False,
                    "status": "ready",
                }
    except Exception as exc:
        print(f"[WARN] real-frame Tier 1 check failed: {exc}")
    return fallback


def build_payload(story: dict, media: dict, story_id: str, now_utc: datetime) -> dict:
    words = story["title"].split()
    headline = " ".join(words[:8]) if words else "Breaking Finance & Tech Brief"
    summary_raw = (story["summary"] or story["title"]).strip()
    summary = summary_raw[:180].rstrip() + ("..." if len(summary_raw) > 180 else "")
    date_label = now_utc.strftime("%d %b %Y").upper()

    return {
        "story_id": story_id,
        "theme": {"brand": "zapwire", "canvas": {"width": 1080, "height": 1350}, "category": "MARKETS"},
        "attribution": {
            "source_name": story["outlet"],
            "source_url": story["url"],
            "published_at": now_utc.isoformat().replace("+00:00", "Z"),
            "credit_text": media["credit_text"],
        },
        "slides": [
            {
                "index": 1,
                "type": "cover_hook",
                "category_pill": "MARKETS",
                "date_label": date_label,
                "headline": headline,
                "image_url": media["image_url"],
                "fallback_used": media["fallback_used"],
                "credit_text": media["credit_text"],
                "swipe_cue": "Swipe →",
            },
            {
                "index": 2,
                "type": "core_fact",
                "title": "The Core Fact",
                "key_metric": "LIVE",
                "metric_label": "Dry-Run RSS Snapshot",
                "summary": summary,
                "chart_slot": {"mode": "none", "label": "Source Data Snapshot", "data_points": []},
            },
            {
                "index": 3,
                "type": "why_it_matters",
                "title": "Why It Matters",
                "points": [
                    {"num": "01", "text": "Signals near-term focus across markets and tech."},
                    {"num": "02", "text": "Verify full figures from primary source before posting."},
                    {"num": "03", "text": "Real-photo attribution remains intact on every slide."},
                ],
            },
            {
                "index": 4,
                "type": "winners_and_risks",
                "title": "Winners & Risks",
                "winners": ["Primary Source", "Fast Briefs"],
                "risks": ["Unverified Figures", "Latency Delay"],
            },
            {
                "index": 5,
                "type": "what_to_watch",
                "title": "What to Watch Next",
                "catalysts": [
                    {"date_window": "TODAY", "label": "Monitor Tier-1 follow-up reporting"},
                    {"date_window": "TBD", "label": "Replace mock slots with LLM brief"},
                ],
            },
            {
                "index": 6,
                "type": "source_cta",
                "brand_lockup": "Zapwire",
                "source_line": f"Source: {story['outlet']} ({story['url']})",
                "photo_credit": media["credit_text"],
                "cta_headline": "Save this brief. Follow for real-time updates.",
                "cta_subtext": "Finance & Tech, verified fast.",
            },
        ],
    }


def _launch_browser(p):
    for kwargs in ({}, {"channel": "chrome"}, {"channel": "msedge"}):
        try:
            return p.chromium.launch(**kwargs)
        except Exception:
            continue
    raise RuntimeError("No Playwright Chromium, Chrome, or Edge browser available. Run: playwright install chromium")


def render_slides(payload: dict) -> list[str]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    rendered: list[str] = []
    with sync_playwright() as p:
        browser = _launch_browser(p)
        page = browser.new_page(viewport={"width": 1080, "height": 1350}, device_scale_factor=1)
        page.goto(TEMPLATE_PATH.as_uri(), wait_until="networkidle")
        for i in range(1, 7):
            page.evaluate("([pl, idx]) => window.renderSlide(pl, idx)", [payload, i])
            page.evaluate(
                """() => Promise.all(
                    Array.from(document.images).map(img =>
                        img.complete ? Promise.resolve() : new Promise(res => {
                            img.onload = res;
                            img.onerror = res;
                            setTimeout(res, 5000);
                        })
                    )
                )"""
            )
            page.wait_for_timeout(150)
            out_file = OUT_DIR / f"slide_{i:02d}.png"
            page.screenshot(path=str(out_file), full_page=False)
            rendered.append(str(out_file))
            print(f"[RENDER] {out_file}")
        browser.close()
    return rendered


def append_dry_run_log(story_id: str, story: dict, media: dict, rendered_files: list[str], now_utc: datetime) -> None:
    PUBLISH_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "story_id": story_id,
        "dry_run": True,
        "action": "publish",
        "platforms": {
            "instagram": {"enabled": ENABLE_INSTAGRAM_PUBLISH, "status": "mocked_disabled"},
            "x": {"enabled": ENABLE_X_PUBLISH, "status": "mocked_disabled"},
        },
        "source_name": story["outlet"],
        "source_url": story["url"],
        "image_source_tier": media["image_source_tier"],
        "fallback_used": media["fallback_used"],
        "rendered_slides": rendered_files,
        "logged_at": now_utc.isoformat().replace("+00:00", "Z"),
        "status": "dry_run_ok",
    }
    with PUBLISH_LOG_PATH.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")
    print(f"[LOG] Appended dry_run entry for {story_id} to {PUBLISH_LOG_PATH}")


def main() -> None:
    now_utc = datetime.now(timezone.utc)
    story = fetch_one_rss_story()
    story_id = short_hash(story["url"])
    print(f"[NEWS-RADAR] {story['outlet']}: {story['title']}")
    print(f"             {story['url']}")

    media = validate_real_frame(story["url"], story["outlet"])
    print(f"[REAL-FRAME] status={media['status']} tier={media['image_source_tier']} fallback={media['fallback_used']} size={media['width']}x{media['height']}")

    payload = build_payload(story, media, story_id, now_utc)
    rendered = render_slides(payload)
    append_dry_run_log(story_id, story, media, rendered, now_utc)


if __name__ == "__main__":
    main()
