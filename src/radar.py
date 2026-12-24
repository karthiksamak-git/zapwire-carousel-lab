"""Skill: news-radar — pulls ALL sources in parallel, clusters the same story across
outlets, and ranks by importance (multi-source coverage + freshness + impact keywords)."""

from __future__ import annotations

import hashlib
import json
import math
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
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
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ZapwireNewsRadar/2.0"}

FRESH_HOURS = 2          # strictly prefer breaking stories published in the last 2 hours
SEEN_RETENTION_HOURS = 168  # remember posted topics for 7 days so recycled stories are never reposted

# (outlet, feed_url, default_category, authority_weight 1.0–1.5)
TIER1_FEEDS: list[tuple[str, str, str, float]] = [
    # Indian general
    ("Times of India", "https://timesofindia.indiatimes.com/rssfeedstopstories.cms", "NEWS", 1.3),
    ("Times of India Business", "https://timesofindia.indiatimes.com/rssfeeds/1898055.cms", "MARKETS", 1.2),
    ("NDTV", "https://feeds.feedburner.com/ndtvnews-top-stories", "NEWS", 1.3),
    ("NDTV Profit", "https://feeds.feedburner.com/ndtvprofit-latest", "MARKETS", 1.2),
    ("India Today", "https://www.indiatoday.in/rss/home", "NEWS", 1.3),
    ("Hindustan Times", "https://www.hindustantimes.com/feeds/rss/india-news/rssfeed.xml", "NEWS", 1.3),
    ("Hindustan Times Business", "https://www.hindustantimes.com/feeds/rss/business/rssfeed.xml", "MARKETS", 1.2),
    ("The Hindu", "https://www.thehindu.com/news/national/feeder/default.rss", "NEWS", 1.3),
    ("The Hindu Business", "https://www.thehindu.com/business/feeder/default.rss", "MARKETS", 1.2),
    ("Indian Express", "https://indianexpress.com/section/india/feed/", "NEWS", 1.3),
    ("Indian Express Business", "https://indianexpress.com/section/business/feed/", "MARKETS", 1.2),
    ("News18", "https://www.news18.com/rss/india.xml", "NEWS", 1.1),
    ("News18 Business", "https://www.news18.com/rss/business.xml", "MARKETS", 1.1),
    ("Firstpost", "https://www.firstpost.com/commonfeeds/v1/mfp/rss/india.xml", "NEWS", 1.1),
    ("Republic World", "https://www.republicworld.com/rss/india.xml", "NEWS", 1.0),
    ("Times Now", "https://www.timesnownews.com/feeds/gns-en-latest.xml", "NEWS", 1.1),
    # Indian business & markets
    ("Economic Times", "https://economictimes.indiatimes.com/rssfeedstopstories.cms", "MARKETS", 1.4),
    ("Economic Times Markets", "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms", "MARKETS", 1.3),
    ("Economic Times Tech", "https://economictimes.indiatimes.com/tech/rssfeeds/13357270.cms", "TECH", 1.3),
    ("Moneycontrol", "https://www.moneycontrol.com/rss/latestnews.xml", "MARKETS", 1.3),
    ("Moneycontrol Business", "https://www.moneycontrol.com/rss/business.xml", "MARKETS", 1.2),
    ("Mint", "https://www.livemint.com/rss/news", "MARKETS", 1.3),
    ("Mint Markets", "https://www.livemint.com/rss/markets", "MARKETS", 1.2),
    ("Mint Tech", "https://www.livemint.com/rss/technology", "TECH", 1.2),
    ("Business Standard", "https://www.business-standard.com/rss/home_page_top_stories.rss", "MARKETS", 1.3),
    ("Business Standard Markets", "https://www.business-standard.com/rss/markets-106.rss", "MARKETS", 1.2),
    ("CNBC TV18", "https://www.cnbctv18.com/commonfeeds/v1/cne/rss/latest.xml", "MARKETS", 1.2),
    ("Business Today", "https://www.businesstoday.in/rssfeeds/?id=225346", "MARKETS", 1.1),
    ("Financial Express", "https://www.financialexpress.com/feed/", "MARKETS", 1.2),
    ("Zee Business", "https://www.zeebiz.com/latest.xml/feed", "MARKETS", 1.0),
    ("PIB India", "https://pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=3", "POLICY", 1.2),
    # Indian startups & tech
    ("YourStory", "https://yourstory.com/feed", "DEALS", 1.0),
    ("Inc42", "https://inc42.com/feed/", "DEALS", 1.1),
    ("Entrackr", "https://entrackr.com/feed/", "DEALS", 1.0),
    ("Gadgets 360", "https://www.gadgets360.com/rss/news", "TECH", 1.0),
    ("Beebom", "https://beebom.com/feed/", "TECH", 0.9),
    ("Analytics India Magazine", "https://analyticsindiamag.com/feed/", "TECH", 1.0),
    # Global wires & news
    ("Reuters", "https://www.reutersagency.com/feed/?best-topics=business-finance&post_type=best", "MARKETS", 1.5),
    ("BBC News", "https://feeds.bbci.co.uk/news/world/rss.xml", "NEWS", 1.5),
    ("BBC Business", "https://feeds.bbci.co.uk/news/business/rss.xml", "MARKETS", 1.4),
    ("BBC Technology", "https://feeds.bbci.co.uk/news/technology/rss.xml", "TECH", 1.4),
    ("CNN", "http://rss.cnn.com/rss/edition.rss", "NEWS", 1.4),
    ("Associated Press", "https://feedx.net/rss/ap.xml", "NEWS", 1.5),
    ("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml", "NEWS", 1.3),
    ("The Guardian", "https://www.theguardian.com/world/rss", "NEWS", 1.4),
    ("The Guardian Business", "https://www.theguardian.com/uk/business/rss", "MARKETS", 1.3),
    ("Sky News", "https://feeds.skynews.com/feeds/rss/world.xml", "NEWS", 1.3),
    # Global markets & finance
    ("Bloomberg", "https://feeds.bloomberg.com/markets/news.rss", "MARKETS", 1.5),
    ("CNBC", "https://www.cnbc.com/id/100003114/device/rss/rss.html", "MARKETS", 1.4),
    ("CNBC Tech", "https://www.cnbc.com/id/19854910/device/rss/rss.html", "TECH", 1.3),
    ("Financial Times", "https://www.ft.com/rss/home", "MARKETS", 1.5),
    ("Wall Street Journal", "https://feeds.a.dj.com/rss/RSSWorldNews.xml", "MARKETS", 1.5),
    ("WSJ Markets", "https://feeds.a.dj.com/rss/RSSMarketsMain.xml", "MARKETS", 1.4),
    ("Forbes", "https://www.forbes.com/business/feed/", "MARKETS", 1.1),
    ("Business Insider", "https://feeds.businessinsider.com/custom/all", "MARKETS", 1.0),
    ("Yahoo Finance", "https://finance.yahoo.com/news/rssindex", "MARKETS", 1.1),
    ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_topstories", "MARKETS", 1.2),
    ("The Economist", "https://www.economist.com/finance-and-economics/rss.xml", "MARKETS", 1.3),
    ("Fortune", "https://fortune.com/feed/", "MARKETS", 1.1),
    ("CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/", "MARKETS", 1.0),
    # Global tech
    ("TechCrunch", "https://techcrunch.com/feed/", "TECH", 1.3),
    ("The Verge", "https://www.theverge.com/rss/index.xml", "TECH", 1.2),
    ("WIRED", "https://www.wired.com/feed/rss", "TECH", 1.2),
    ("MIT Technology Review", "https://www.technologyreview.com/feed/", "TECH", 1.2),
    ("Ars Technica", "https://feeds.arstechnica.com/arstechnica/index", "TECH", 1.1),
    ("TechRadar", "https://www.techradar.com/rss", "TECH", 0.9),
    ("VentureBeat", "https://venturebeat.com/feed/", "TECH", 1.0),
]

# Low-value formats we never post
_EXCLUDE_PATTERNS = re.compile(
    r"(opinion|editorial|op-ed|podcast|sponsored|horoscope|astrology|zodiac|quiz|crossword|wordle|"
    r"gift guide|% off|deals? of the|deals week|best deals|discount code|coupon|black friday|cyber monday|"
    r"\bsale\b|price drop|buying guide|best .* to buy|how to watch|live updates?|live blog|in pics|photos:|"
    r"watch:|video:|recipe|box office|bigg boss|movie review|web series|trailer|celebrity|gossip|"
    r"lottery result|weather today|today's|morning briefing|newsletter|explained in \d+)",
    re.IGNORECASE,
)

# Impact keywords → importance boost
_IMPACT = {
    3.0: ("breaking", "killed", "dead", "crash", "explosion", "earthquake", "war ", "attack", "resigns",
          "arrested", "collapse", "record high", "record low", "historic", "emergency", "ban ", "banned"),
    2.0: ("rbi", "repo rate", "sensex", "nifty", "fed ", "federal reserve", "inflation", "gdp", "budget",
          "ipo", "acquire", "acquisition", "merger", "layoff", "billion", "crore", "lakh crore", "tariff",
          "sanction", "election", "supreme court", "sebi", "launch", "unveil", "earnings", "profit", "revenue",
          "openai", "nvidia", "apple", "google", "microsoft", "tesla", "reliance", "adani", "tata", "infosys",
          "isro", "modi", "trump", "china", "ai "),
    1.0: ("stock", "shares", "market", "startup", "funding", "raises", "deal", "policy", "minister",
          "government", "crypto", "bitcoin", "rupee", "dollar", "oil", "gold", "chip", "semiconductor"),
}

_METRIC_RE = re.compile(
    r"((?:₹|Rs\.?\s?|\$|€|£)?\d[\d,]*(?:\.\d+)?\s?(?:billion|million|trillion|lakh crore|crore|lakh|bn|mn|"
    r"cr|%|per cent|percent|B\b|M\b|T\b|bps))",
    re.IGNORECASE,
)

_STOP = {
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "with", "at", "by", "from", "as", "is",
    "are", "was", "were", "be", "its", "it", "after", "over", "into", "amid", "says", "said", "new", "will",
    "how", "why", "what", "this", "that", "than", "more", "up", "down", "out", "about", "has", "have", "who",
}


# ----------------------------------------------------------------------------- helpers
def normalize_url(raw_url: str) -> str:
    parts = urlsplit((raw_url or "").strip())
    clean_q = [
        (k, v) for k, v in parse_qsl(parts.query)
        if not k.lower().startswith("utm_") and k.lower() not in {"fbclid", "gclid", "ref", "ocid", "mod", "cmpid"}
    ]
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), urlencode(clean_q), ""))


def compute_story_id(canonical_url: str) -> str:
    return hashlib.sha256(canonical_url.encode("utf-8")).hexdigest()[:12]


def _sig_words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(w) > 2 and w not in _STOP}


def title_overlap_ratio(a: str, b: str) -> float:
    sa, sb = _sig_words(a), _sig_words(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / min(len(sa), len(sb))


def _clean_html(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text or "")).strip()


def _is_english(text: str) -> bool:
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return False
    return sum(1 for ch in letters if "a" <= ch.lower() <= "z") / len(letters) >= 0.85


def _parse_dt(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = parsedate_to_datetime(raw)
    except Exception:
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except Exception:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _extract_entities(title: str) -> list[str]:
    tickers = re.findall(r"\$([A-Z]{1,5})\b", title)
    caps = re.findall(r"\b([A-Z][A-Za-z0-9&]{1,}(?:\s+[A-Z][a-z]+)?)\b", title)
    stop = {"The", "This", "That", "After", "Over", "With", "From", "Amid", "Into", "Says", "Why", "How",
            "New", "Report", "What", "When", "India", "Here", "Watch"}
    out: list[str] = []
    for tok in tickers + caps:
        if tok not in stop and tok.lower() not in {s.lower() for s in out}:
            out.append(tok)
    return out[:6]


def _infer_category(title: str, default_cat: str) -> str:
    tl = title.lower()
    if any(k in tl for k in ("acquir", "merger", "raises", "funding", "valuation", "ipo", "stake")):
        return "DEALS"
    if any(k in tl for k in ("rbi", "sebi", "fed ", "tariff", "ministry", "regulation", "government", "bill ",
                             "supreme court", "policy", "election", "parliament")):
        return "POLICY"
    if any(k in tl for k in ("ai ", "openai", "chip", "semiconductor", "iphone", "android", "google", "apple",
                             "microsoft", "nvidia", "meta ", "startup", "app ", "smartphone", "isro")):
        return "TECH"
    if any(k in tl for k in ("sensex", "nifty", "stock", "shares", "market", "rupee", "gold", "oil", "bitcoin",
                             "earnings", "profit", "revenue", "bank")):
        return "MARKETS"
    return default_cat


def _impact_score(text: str) -> float:
    tl = f" {text.lower()} "
    score = 0.0
    for weight, words in _IMPACT.items():
        if any(w in tl for w in words):
            score += weight
    return min(score, 6.0)


# ----------------------------------------------------------------------------- seen store
def load_seen(path: Path = SEEN_PATH) -> list[dict]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_seen(entries: list[dict], path: Path = SEEN_PATH) -> None:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=SEEN_RETENTION_HOURS)
    pruned = []
    for item in entries:
        try:
            if datetime.fromisoformat(item.get("logged_at", "").replace("Z", "+00:00")) >= cutoff:
                pruned.append(item)
        except Exception:
            pruned.append(item)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(pruned, indent=2) + "\n", encoding="utf-8")


def is_duplicate(story_id: str, title: str, seen: list[dict]) -> bool:
    for item in seen:
        if item.get("story_id") == story_id or title_overlap_ratio(title, item.get("title", "")) >= 0.45:
            return True
    return False


def record_seen(story: dict, path: Path = SEEN_PATH) -> None:
    seen = load_seen(path)
    seen.append({
        "story_id": story["story_id"],
        "title": story.get("_raw_title") or story.get("headline", ""),
        "source_url": story.get("source_url", ""),
        "logged_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    })
    save_seen(seen, path)


# ----------------------------------------------------------------------------- fetching
def _media_from_entry(entry) -> str | None:
    for key in ("media_content", "media_thumbnail"):
        items = entry.get(key) or []
        if items and isinstance(items, list) and items[0].get("url"):
            return items[0]["url"]
    for link in entry.get("links", []) or []:
        if link.get("rel") == "enclosure" and str(link.get("type", "")).startswith("image"):
            return link.get("href")
    return None


def _fetch_one(feed: tuple[str, str, str, float], max_items: int = 8) -> list[dict]:
    outlet, url, default_cat, weight = feed
    try:
        resp = requests.get(url, headers=HEADERS, timeout=8)
        if resp.status_code != 200 or not resp.content:
            return []
    except Exception:
        return []

    items: list[dict] = []
    if feedparser is not None:
        parsed = feedparser.parse(resp.content)
        for e in (parsed.entries or [])[:max_items]:
            items.append({
                "title": _clean_html(e.get("title", "")),
                "link": e.get("link", ""),
                "summary": _clean_html(e.get("summary", "") or e.get("description", "")),
                "published": _parse_dt(e.get("published") or e.get("updated")),
                "media": _media_from_entry(e),
            })
    else:
        try:
            tree = ET.fromstring(resp.content)
        except Exception:
            return []
        atom = "{http://www.w3.org/2005/Atom}"
        for it in (tree.findall(".//item") or tree.findall(f".//{atom}entry"))[:max_items]:
            link = it.findtext("link") or ""
            if not link and it.find(f"{atom}link") is not None:
                link = it.find(f"{atom}link").attrib.get("href", "")
            media = None
            for child in it:
                tag = child.tag.lower()
                if tag.endswith(("content", "enclosure", "thumbnail")) and child.attrib.get("url"):
                    media = child.attrib["url"]
                    break
            items.append({
                "title": _clean_html(it.findtext("title") or it.findtext(f"{atom}title") or ""),
                "link": link,
                "summary": _clean_html(it.findtext("description") or it.findtext(f"{atom}summary") or ""),
                "published": _parse_dt(it.findtext("pubDate") or it.findtext(f"{atom}updated")),
                "media": media,
            })

    out = []
    for it in items:
        if not it["title"] or not it["link"]:
            continue
        out.append({**it, "outlet": outlet, "default_cat": default_cat, "weight": weight,
                    "url": normalize_url(it["link"])})
    return out


def fetch_all_candidates() -> list[dict]:
    """Fetch every feed in parallel (≈10 s total for 60+ feeds)."""
    results: list[dict] = []
    with ThreadPoolExecutor(max_workers=24) as pool:
        futures = [pool.submit(_fetch_one, f) for f in TIER1_FEEDS]
        for fut in as_completed(futures):
            try:
                results.extend(fut.result())
            except Exception:
                continue
    return results


# ----------------------------------------------------------------------------- ranking
def _cluster(cands: list[dict]) -> list[list[dict]]:
    clusters: list[list[dict]] = []
    for c in cands:
        placed = False
        for cl in clusters:
            if title_overlap_ratio(c["title"], cl[0]["title"]) >= 0.5:
                cl.append(c)
                placed = True
                break
        if not placed:
            clusters.append([c])
    return clusters


def _score_cluster(cl: list[dict], now: datetime) -> float:
    outlets = {c["outlet"].split(" ")[0] for c in cl}  # "BBC News"/"BBC Business" count once
    coverage = len(outlets)
    newest = max((c["published"] for c in cl if c["published"]), default=now - timedelta(hours=FRESH_HOURS))
    age_h = max((now - newest).total_seconds() / 3600, 0)
    # Heavy recency priority: brand-new (<30 min) stories get massive boost over 2-hour-old stories
    freshness = max(0.0, 6.0 - age_h * 2.5)
    authority = max(c["weight"] for c in cl)
    impact = max(_impact_score(f"{c['title']} {c['summary']}") for c in cl)
    has_media = 0.5 if any(c.get("media") for c in cl) else 0.0
    return 3.0 * math.log2(1 + coverage) * 2 + freshness + impact + authority + has_media


def rank_stories(cands: list[dict]) -> list[list[dict]]:
    now = datetime.now(timezone.utc)

    def _filter_window(hours: int) -> list[dict]:
        fresh_cut = now - timedelta(hours=hours)
        out = []
        for c in cands:
            if not _is_english(c["title"]) or _EXCLUDE_PATTERNS.search(c["title"]):
                continue
            # Reject undated items or anything older than the strict freshness window
            if not c["published"] or c["published"] < fresh_cut or c["published"] > now + timedelta(minutes=30):
                continue
            if len(c["title"].split()) < 5:
                continue
            out.append(c)
        return out

    filtered = _filter_window(FRESH_HOURS)
    if not filtered:
        filtered = _filter_window(4)
    clusters = _cluster(filtered)
    clusters.sort(key=lambda cl: _score_cluster(cl, now), reverse=True)
    return clusters


def _build_story(cl: list[dict]) -> dict:
    # representative: prefer item with image + highest authority
    rep = sorted(cl, key=lambda c: (bool(c.get("media")), c["weight"], len(c["summary"])), reverse=True)[0]
    combined = " ".join(c["title"] + ". " + c["summary"] for c in cl[:5])
    metric = _METRIC_RE.search(f"{rep['title']} {rep['summary']}")
    published = rep["published"] or datetime.now(timezone.utc)
    summary_sentences = re.split(r"(?<=[.!?])\s+", rep["summary"] or rep["title"])
    return {
        "story_id": compute_story_id(rep["url"]),
        "category": _infer_category(rep["title"], rep["default_cat"]),
        "headline": " ".join(rep["title"].split()[:12]),
        "summary": " ".join(summary_sentences[:2]).strip()[:360],
        "key_metric": metric.group(1).strip() if metric else None,
        "entities": _extract_entities(rep["title"]),
        "source_name": rep["outlet"],
        "source_url": rep["url"],
        "published_at": published.isoformat().replace("+00:00", "Z"),
        "image_hint": "pib_official" if "pib.gov.in" in rep["url"] else "article_og_image",
        "coverage": sorted({c["outlet"] for c in cl}),
        "_raw_title": rep["title"],
        "_rss_media_url": rep.get("media"),
        "_context": combined[:2500],
    }


def poll_top_stories(limit: int = 5, seen_path: Path = SEEN_PATH) -> list[dict]:
    """Return up to `limit` fresh, non-duplicate stories ranked by importance."""
    seen = load_seen(seen_path)
    ranked = rank_stories(fetch_all_candidates())
    stories: list[dict] = []
    for cl in ranked:
        story = _build_story(cl)
        if is_duplicate(story["story_id"], story["_raw_title"], seen):
            continue
        if any(title_overlap_ratio(story["_raw_title"], s["_raw_title"]) >= 0.5 for s in stories):
            continue
        stories.append(story)
        if len(stories) >= limit:
            break
    return stories


def poll_latest_story(seen_path: Path = SEEN_PATH, record_seen: bool = True) -> dict | None:
    """Backwards-compatible single-story API."""
    top = poll_top_stories(limit=1, seen_path=seen_path)
    if not top:
        return None
    if record_seen:
        globals()["record_seen"](top[0], seen_path)
    return top[0]
