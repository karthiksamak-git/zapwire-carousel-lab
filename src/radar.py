"""Skill: news-radar — Multi-source Indian & Global Finance/Tech RSS ingestion and deduplication."""

from __future__ import annotations

import hashlib
import json
import random
import re
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
import xml.etree.ElementTree as ET

import requests

try:
    import feedparser  # type: ignore
except ImportError:
    feedparser = None

ROOT = Path(__file__).resolve().parent.parent
SEEN_PATH = ROOT / "data" / "seen_stories.json"
HEADERS = {"User-Agent": "Mozilla/5.0 (ZapwireNewsRadar/1.0)"}

# Expanded multi-source RSS feeds (Indian General, Business, Startups/Tech + Global)
TIER1_FEEDS: list[tuple[str, str, str]] = [
    # Indian General News
    ("Times of India", "https://timesofindia.indiatimes.com/rssfeedstopstories.cms", "NEWS"),
    ("NDTV", "https://feeds.feedburner.com/ndtvnews-top-stories", "NEWS"),
    ("India Today", "https://www.indiatoday.in/rss/home", "NEWS"),
    ("Hindustan Times", "https://www.hindustantimes.com/feeds/rss/business/rssfeed.xml", "MARKETS"),
    ("The Hindu", "https://www.thehindu.com/business/feeder/default.rss", "MARKETS"),
    ("Indian Express", "https://indianexpress.com/section/business/feed/", "MARKETS"),
    ("News18", "https://www.news18.com/rss/business.xml", "MARKETS"),
    ("Firstpost", "https://www.firstpost.com/rss/business.xml", "MARKETS"),
    ("Times Now", "https://www.timesnownews.com/rssfeeds/1977021501.cms", "MARKETS"),
    # Indian Business & Markets
    ("Economic Times", "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms", "MARKETS"),
    ("Economic Times Tech", "https://economictimes.indiatimes.com/tech/rssfeeds/13357270.cms", "TECH"),
    ("Moneycontrol", "https://www.moneycontrol.com/rss/latestnews.xml", "MARKETS"),
    ("Mint", "https://www.livemint.com/rss/markets", "MARKETS"),
    ("Business Standard", "https://www.business-standard.com/rss/markets-106.rss", "MARKETS"),
    ("CNBC TV18", "https://www.cnbctv18.com/commonfeeds/v1/cne/rss/business.xml", "MARKETS"),
    ("Business Today", "https://www.businesstoday.in/rssfeeds/?id=225481", "MARKETS"),
    ("Financial Express", "https://www.financialexpress.com/market/feed/", "MARKETS"),
    ("Zee Business", "https://www.zeebiz.com/india-markets.xml", "MARKETS"),
    ("PIB India", "https://pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=3", "POLICY"),
    # Indian Startups & Tech
    ("YourStory", "https://yourstory.com/feed", "DEALS"),
    ("Inc42", "https://inc42.com/feed/", "DEALS"),
    ("Entrackr", "https://entrackr.com/rss", "DEALS"),
    ("Gadgets 360", "https://www.gadgets360.com/rss/news", "TECH"),
    ("Analytics India Magazine", "https://analyticsindiamag.com/feed/", "TECH"),
    # Global News & Wire
    ("Reuters", "https://feeds.reuters.com/reuters/businessNews", "MARKETS"),
    ("BBC News", "https://feeds.bbci.co.uk/news/business/rss.xml", "MARKETS"),
    ("The Guardian", "https://www.theguardian.com/uk/business/rss", "MARKETS"),
    ("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml", "NEWS"),
    ("Sky News", "https://feeds.skynews.com/feeds/rss/business.xml", "MARKETS"),
    # Global Markets & Finance
    ("CNBC", "https://www.cnbc.com/id/100003114/device/rss/rss.html", "MARKETS"),
    ("Yahoo Finance", "https://finance.yahoo.com/news/rssindex", "MARKETS"),
    ("MarketWatch", "https://feeds.marketwatch.com/marketwatch/topstories/", "MARKETS"),
    ("Forbes", "https://www.forbes.com/business/feed/", "MARKETS"),
    ("Business Insider", "https://feeds.businessinsider.com/custom/all", "MARKETS"),
    ("Fortune", "https://fortune.com/feed/", "MARKETS"),
    ("CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/", "MARKETS"),
    # Global Tech
    ("TechCrunch", "https://techcrunch.com/feed/", "TECH"),
    ("The Verge", "https://www.theverge.com/rss/index.xml", "TECH"),
    ("WIRED", "https://www.wired.com/feed/rss", "TECH"),
    ("MIT Technology Review", "https://www.technologyreview.com/feed/", "TECH"),
    ("Ars Technica", "https://feeds.arstechnica.com/arstechnica/index", "TECH"),
    ("TechRadar", "https://www.techradar.com/rss", "TECH"),
    ("VentureBeat", "https://venturebeat.com/feed/", "TECH"),
]

_EXCLUDE_KEYWORDS = (
    "opinion:",
    "editorial:",
    "podcast",
    "sponsored",
    "horoscope",
    "cricket",
    "ipl",
    "movie review",
    "box office",
)

_METRIC_RE = re.compile(
    r"(\$?\d+(?:\.\d+)?\s?(?:billion|million|trillion|bn|mn|crore|lakh|cr|B|M|T|%)(?![a-zA-Z]))",
)


def normalize_url(raw_url: str) -> str:
    parts = urlsplit((raw_url or "").strip())
    clean_q = [
        (k, v)
        for k, v in parse_qsl(parts.query)
        if not k.lower().startswith("utm_") and k.lower() not in {"fbclid", "gclid", "ref", "ocid"}
    ]
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), urlencode(clean_q), ""))


def compute_story_id(canonical_url: str) -> str:
    return hashlib.sha256(canonical_url.encode("utf-8")).hexdigest()[:12]


def _word_set(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2}


def title_overlap_ratio(a: str, b: str) -> float:
    sa, sb = _word_set(a), _word_set(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / min(len(sa), len(sb))


def load_seen(path: Path = SEEN_PATH) -> list[dict]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_seen(entries: list[dict], path: Path = SEEN_PATH) -> None:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
    pruned: list[dict] = []
    for item in entries:
        ts_raw = item.get("logged_at", "")
        try:
            ts = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
            if ts >= cutoff:
                pruned.append(item)
        except Exception:
            pruned.append(item)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(pruned, indent=2) + "\n", encoding="utf-8")


def is_duplicate(story_id: str, title: str, seen: list[dict]) -> bool:
    for item in seen:
        if item.get("story_id") == story_id:
            return True
        if title_overlap_ratio(title, item.get("title", "")) > 0.80:
            return True
    return False


def _infer_category(title: str, default_cat: str) -> str:
    tl = title.lower()
    if any(k in tl for k in ("acquir", "merger", "m&a", "raises", "funding", "valuation", "deal", "ipo")):
        return "DEALS"
    if any(k in tl for k in ("policy", "rbi", "sebi", "fed ", "tariff", "ministry", "regulation", "government", "sec ", "house passes", "bill")):
        return "POLICY"
    if any(k in tl for k in ("chip", "semiconductor", "launch", "apple", "google", "meta", "microsoft", "openai", "nvidia", "asml")):
        return "TECH"
    return default_cat


def _parse_dt(raw_date: str | None) -> datetime:
    if raw_date:
        try:
            dt = parsedate_to_datetime(raw_date)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except Exception:
            pass
    return datetime.now(timezone.utc)


def _extract_entities(title: str) -> list[str]:
    tickers = re.findall(r"\$([A-Z]{1,5})\b", title)
    caps = re.findall(r"\b([A-Z][A-Za-z0-9]{1,}(?:\s+[A-Z][a-z]+)?)\b", title)
    stop = {"The", "This", "That", "After", "Over", "With", "From", "Amid", "Into", "Says", "Why", "How", "New", "Report"}
    seen: list[str] = []
    for tok in tickers + caps:
        if tok not in stop and tok.lower() not in {s.lower() for s in seen}:
            seen.append(tok)
    return seen[:6]


def _extract_rss_media(entry_el: ET.Element | None) -> str | None:
    if entry_el is None:
        return None
    for child in entry_el:
        tag = child.tag.lower()
        if tag.endswith("content") or tag.endswith("enclosure") or tag.endswith("thumbnail"):
            url = child.attrib.get("url")
            mtype = child.attrib.get("type", "").lower()
            if url and (not mtype or mtype.startswith("image/")):
                return url.strip()
    return None


def _clean_html(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text or "")).strip()


def _truncate_words(text: str, max_words: int) -> str:
    return " ".join(text.split()[:max_words])


def _two_sentence_summary(summary: str, title: str) -> str:
    clean = _clean_html(summary) or title
    sentences = re.split(r"(?<=[.!?])\s+", clean)
    return " ".join(sentences[:2]).strip()[:320]


def fetch_feed_candidates(timeout: int = 5, max_per_feed: int = 2, max_feeds: int = 16) -> list[dict]:
    """Sample feeds broadly so stories rotate across Indian & global outlets."""
    feeds = list(TIER1_FEEDS)
    random.shuffle(feeds)
    candidates: list[dict] = []

    for outlet, feed_url, default_cat in feeds[:max_feeds]:
        try:
            if feedparser is not None:
                parsed = feedparser.parse(feed_url)
                for entry in (parsed.entries or [])[:max_per_feed]:
                    raw_link = entry.get("link", "")
                    title = _clean_html(entry.get("title", ""))
                    if not raw_link or not title:
                        continue
                    media_url = None
                    mc = entry.get("media_content") or []
                    if mc and isinstance(mc, list) and mc[0].get("url"):
                        media_url = mc[0]["url"]
                    dt = _parse_dt(entry.get("published"))
                    candidates.append({
                        "outlet": outlet,
                        "default_cat": default_cat,
                        "title": title,
                        "summary": entry.get("summary", ""),
                        "url": normalize_url(raw_link),
                        "published_dt": dt,
                        "published_at": dt.isoformat().replace("+00:00", "Z"),
                        "rss_media_url": media_url,
                    })
            else:
                resp = requests.get(feed_url, headers=HEADERS, timeout=timeout)
                if resp.status_code != 200:
                    continue
                tree = ET.fromstring(resp.content)
                items = tree.findall(".//item") or tree.findall(".//{http://www.w3.org/2005/Atom}entry")
                for item in items[:max_per_feed]:
                    title = _clean_html(
                        item.findtext("title")
                        or item.findtext("{http://www.w3.org/2005/Atom}title")
                        or ""
                    )
                    raw_link = item.findtext("link") or ""
                    if not raw_link:
                        atom_link = item.find("{http://www.w3.org/2005/Atom}link")
                        if atom_link is not None:
                            raw_link = atom_link.attrib.get("href", "")
                    if not raw_link or not title:
                        continue
                    dt = _parse_dt(item.findtext("pubDate") or item.findtext("{http://www.w3.org/2005/Atom}updated"))
                    candidates.append({
                        "outlet": outlet,
                        "default_cat": default_cat,
                        "title": title,
                        "summary": item.findtext("description") or item.findtext("{http://www.w3.org/2005/Atom}summary") or "",
                        "url": normalize_url(raw_link),
                        "published_dt": dt,
                        "published_at": dt.isoformat().replace("+00:00", "Z"),
                        "rss_media_url": _extract_rss_media(item),
                    })
        except Exception:
            continue

    # Prefer newest stories first across all sampled outlets
    candidates.sort(key=lambda c: c["published_dt"], reverse=True)
    return candidates


def _is_english(text: str) -> bool:
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return False
    ascii_letters = sum(1 for ch in letters if "a" <= ch.lower() <= "z")
    return (ascii_letters / len(letters)) >= 0.85


def poll_latest_story(seen_path: Path = SEEN_PATH, record_seen: bool = True) -> dict | None:
    seen = load_seen(seen_path)
    candidates = fetch_feed_candidates()

    for cand in candidates:
        if not _is_english(cand["title"]):
            continue
        tl = cand["title"].lower()
        if any(bad in tl for bad in _EXCLUDE_KEYWORDS):
            continue
        story_id = compute_story_id(cand["url"])
        if is_duplicate(story_id, cand["title"], seen):
            continue

        metric_match = _METRIC_RE.search(f"{cand['title']} {cand['summary']}")
        key_metric = metric_match.group(1).strip() if metric_match else None
        image_hint = "pib_official" if "pib.gov.in" in cand["url"] else "article_og_image"

        story = {
            "story_id": story_id,
            "category": _infer_category(cand["title"], cand["default_cat"]),
            "headline": _truncate_words(cand["title"], 9),
            "summary": _two_sentence_summary(cand["summary"], cand["title"]),
            "key_metric": key_metric,
            "entities": _extract_entities(cand["title"]),
            "source_name": cand["outlet"],
            "source_url": cand["url"],
            "published_at": cand["published_at"],
            "image_hint": image_hint,
            "_raw_title": cand["title"],
            "_rss_media_url": cand["rss_media_url"],
        }

        if record_seen:
            seen.append({
                "story_id": story_id,
                "title": cand["title"],
                "source_url": cand["url"],
                "logged_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            })
            save_seen(seen, seen_path)

        return story
    return None
