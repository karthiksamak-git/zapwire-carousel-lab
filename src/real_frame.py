"""Skill: real-frame — Strict non-AI real photo sourcing and validation."""

from __future__ import annotations

from html.parser import HTMLParser
from io import BytesIO
from urllib.parse import urljoin

import requests
from PIL import Image

try:
    from bs4 import BeautifulSoup  # type: ignore
except ImportError:
    BeautifulSoup = None

HEADERS = {"User-Agent": "Mozilla/5.0 (ZapwireRealFrame/1.0)"}
MIN_WIDTH = 600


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


def _probe_image(img_url: str, timeout: int = 10) -> tuple[int, int] | None:
    """Validate HTTP 200, image/* MIME type, decodability, and width >= 600px."""
    try:
        resp = requests.get(img_url, headers=HEADERS, timeout=timeout)
        ctype = resp.headers.get("Content-Type", "").lower()
        if resp.status_code != 200 or not ctype.startswith("image/"):
            return None
        img = Image.open(BytesIO(resp.content))
        w, h = img.size
        if w < MIN_WIDTH:
            return None
        # Reject tiny square logos/tracking banners
        if w == h and w < 600:
            return None
        return w, h
    except Exception:
        return None


def _extract_meta_images(article_url: str, timeout: int = 10) -> list[str]:
    resp = requests.get(article_url, headers=HEADERS, timeout=timeout)
    if resp.status_code != 200:
        return []
    raw_urls: list[str] = []
    if BeautifulSoup is not None:
        soup = BeautifulSoup(resp.text, "html.parser")
        for attr in ({"property": "og:image"}, {"name": "twitter:image"}):
            tag = soup.find("meta", attrs=attr)
            if tag and tag.get("content"):
                raw_urls.append(tag["content"].strip())
    else:
        parser = _MetaImageParser()
        parser.feed(resp.text)
        raw_urls = parser.candidates
    return [urljoin(article_url, u) for u in raw_urls if u]


def _lookup_wikimedia_commons(entities: list[str], timeout: int = 10) -> dict | None:
    """Tier 2: Query Wikimedia Commons API for verified entity photos with license metadata."""
    api = "https://commons.wikimedia.org/w/api.php"
    for entity in entities[:3]:
        try:
            params = {
                "action": "query",
                "format": "json",
                "generator": "search",
                "gsrsearch": f"{entity} filemime:image/jpeg",
                "gsrnamespace": 6,
                "gsrlimit": 3,
                "prop": "imageinfo",
                "iiprop": "url|size|mime|extmetadata",
            }
            resp = requests.get(api, params=params, headers=HEADERS, timeout=timeout)
            if resp.status_code != 200:
                continue
            pages = (resp.json().get("query") or {}).get("pages") or {}
            for page in pages.values():
                info = (page.get("imageinfo") or [{}])[0]
                img_url = info.get("url")
                w = int(info.get("width") or 0)
                h = int(info.get("height") or 0)
                if not img_url or w < MIN_WIDTH:
                    continue
                ext = info.get("extmetadata") or {}
                license_name = (ext.get("LicenseShortName") or {}).get("value", "Wikimedia Commons")
                return {
                    "image_url": img_url,
                    "width": w,
                    "height": h,
                    "credit_text": f"Photo: Wikimedia Commons ({license_name})",
                }
        except Exception:
            continue
    return None


def _lookup_pib_photo(article_url: str) -> dict | None:
    """Tier 2 hook for official PIB India press release photos."""
    if "pib.gov.in" not in article_url.lower():
        return None
    try:
        for img_url in _extract_meta_images(article_url):
            dims = _probe_image(img_url)
            if dims:
                return {
                    "image_url": img_url,
                    "width": dims[0],
                    "height": dims[1],
                    "credit_text": "Photo: PIB India (Official)",
                }
    except Exception:
        return None
    return None


def resolve_real_frame(story: dict) -> dict:
    """Return strict real-frame JSON output following Tier 1 -> Tier 2 -> Tier 3 priority."""
    story_id = story["story_id"]
    outlet = story.get("source_name", "Source")
    article_url = story.get("source_url", "")
    rss_media_url = story.get("_rss_media_url")

    # Tier 1: RSS media tag + article og:image / twitter:image
    tier1_candidates: list[str] = []
    if rss_media_url:
        tier1_candidates.append(rss_media_url)
    try:
        tier1_candidates.extend(_extract_meta_images(article_url))
    except Exception:
        pass

    for img_url in tier1_candidates:
        dims = _probe_image(img_url)
        if dims:
            return {
                "story_id": story_id,
                "image_url": img_url,
                "image_source_tier": "tier_1_article",
                "credit_text": f"Source: {outlet}",
                "width": dims[0],
                "height": dims[1],
                "fallback_used": False,
                "status": "ready",
            }

    # Tier 2: Official PIB India photo or Wikimedia Commons entity photo
    pib = _lookup_pib_photo(article_url)
    if pib:
        return {
            "story_id": story_id,
            "image_url": pib["image_url"],
            "image_source_tier": "tier_2_official",
            "credit_text": pib["credit_text"],
            "width": pib["width"],
            "height": pib["height"],
            "fallback_used": False,
            "status": "ready",
        }

    wiki = _lookup_wikimedia_commons(story.get("entities") or [])
    if wiki:
        return {
            "story_id": story_id,
            "image_url": wiki["image_url"],
            "image_source_tier": "tier_2_official",
            "credit_text": wiki["credit_text"],
            "width": wiki["width"],
            "height": wiki["height"],
            "fallback_used": False,
            "status": "ready",
        }

    # Tier 3: Branded typographic / metric fallback card
    return {
        "story_id": story_id,
        "image_url": None,
        "image_source_tier": "tier_3_fallback",
        "credit_text": f"Source: {outlet}",
        "width": None,
        "height": None,
        "fallback_used": True,
        "status": "fallback",
    }
