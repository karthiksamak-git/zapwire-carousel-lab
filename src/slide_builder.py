"""Viral-reach dynamic carousel builder (2-5 slides) powered by Gemini 3.5 Flash Lite."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_PATH = ROOT / "templates" / "slide.html"
PUBLISH_LOG_PATH = ROOT / "data" / "publish_log.jsonl"
OUTPUT_ROOT = ROOT / "data" / "renders"

_STYLE_VARIANTS = (
    "breaking_photo",
    "editorial_split",
    "stacked_box",
    "quote_card",
    "stat_bomb",
    "versus_split",
)

_TRAILING_STOP_WORDS = {
    "a", "an", "and", "after", "as", "at", "by", "create", "for", "from",
    "in", "into", "is", "of", "on", "or", "over", "the", "to", "with", "that", "their", "passes",
}


def _launch_browser(p):
    for kwargs in ({}, {"channel": "chrome"}, {"channel": "msedge"}):
        try:
            return p.chromium.launch(**kwargs)
        except Exception:
            continue
    raise RuntimeError("No Playwright Chromium, Chrome, or Edge browser available.")


def _truncate_words(text: str, limit: int) -> str:
    return " ".join((text or "").split()[:limit])


def _clean_headline(text: str, max_words: int = 9) -> str:
    raw = re.sub(r"\s+", " ", (text or "").strip())
    if not raw:
        return "Major Breaking Story Just Dropped"
    clauses = re.split(r"[:;\u2014\u2013|]|,\s+", raw)
    if clauses and 3 <= len(clauses[0].split()) <= max_words:
        return clauses[0].strip(" ,;:-")
    words = raw.split()[:max_words]
    while len(words) > 3 and re.sub(r"[^a-z]", "", words[-1].lower()) in _TRAILING_STOP_WORDS:
        words.pop()
    return " ".join(words).rstrip(" ,;:-") or _truncate_words(raw, max_words)


def _last_used_variant() -> str | None:
    if not PUBLISH_LOG_PATH.exists():
        return None
    try:
        lines = [ln for ln in PUBLISH_LOG_PATH.read_text(encoding="utf-8").splitlines() if ln.strip()]
        for ln in reversed(lines):
            rec = json.loads(ln)
            if rec.get("style_variant"):
                return rec["style_variant"]
    except Exception:
        pass
    return None


def _pick_style_variant(story: dict, llm_choice: str | None = None) -> str:
    """Rotate across all 6 viral formats — never repeat the exact previous post's style."""
    last = _last_used_variant()
    if llm_choice in _STYLE_VARIANTS and llm_choice != last:
        if llm_choice == "stat_bomb" and not story.get("key_metric"):
            pass
        else:
            return llm_choice

    pool = [v for v in _STYLE_VARIANTS if v != last and (v != "stat_bomb" or story.get("key_metric"))]
    if not pool:
        pool = list(_STYLE_VARIANTS)
    idx = int(story["story_id"][:4], 16) % len(pool)
    return pool[idx]


def _build_llm_prompt(story: dict, avoid_variant: str | None) -> str:
    coverage = ", ".join(story.get("coverage") or [story.get("source_name", "")])
    return (
        "You are a viral Instagram news editor for @zapwire.news (audience: India & Global news, finance, tech, business). "
        "Follow these strict rules:\n"
        "- NO dates on slides.\n"
        "- NEVER use words like 'AI illustration', 'in plain English', or 'simple words'.\n"
        "- Never invent facts or numbers not present in the source context.\n"
        "- Pick the BEST visual format from: breaking_photo, editorial_split, stacked_box, quote_card, stat_bomb (ONLY if a real shocking number exists), versus_split. "
        f"Do NOT pick '{avoid_variant}'.\n"
        "- Generate 6 FRESH, story-specific hashtags (always start with #Zapwire, then specific companies/people/countries/topics from THIS story — never generic repeated tags).\n"
        "- Write an engaging Instagram caption: Line 1 = scroll-stopping hook + single ⚡ emoji; Line 2 = 2 crisp factual sentences; Line 3 = short debate/opinion question to spark comments.\n\n"
        "Return ONLY valid JSON (no markdown fences) with keys:\n"
        "{\n"
        '  "style_variant": "breaking_photo | editorial_split | stacked_box | quote_card | stat_bomb | versus_split",\n'
        '  "kicker": "1-2 word uppercase punch badge (e.g. BREAKING, BIG MOVE, ALERT, MARKETS, INDIA)",\n'
        '  "headline": "Shocking, factual, scroll-stopping cover headline (max 7 words)",\n'
        '  "headline_highlight": "1-3 punchy shock words/number highlighted at end of headline (or null)",\n'
        '  "subhook": "Short 4-8 word curiosity teaser on cover",\n'
        '  "key_metric": "Single verified standout number from source or null",\n'
        '  "breakdown": "Sharp 2-sentence core story explanation for Slide 2",\n'
        '  "why_points": ["Takeaway 1 (<=12 words)", "Takeaway 2 (<=12 words)", "Takeaway 3 (<=12 words)"] (or [] if short story),\n'
        '  "winners": ["Tag 1", "Tag 2"] (or [] if not applicable),\n'
        '  "risks": ["Tag 1", "Tag 2"] (or [] if not applicable),\n'
        '  "caption_body": "Multi-line engaging Instagram caption WITHOUT hashtags or source line",\n'
        '  "hashtags": ["#Zapwire", "#Entity1", "#Topic1", "#Topic2", "#NewsTag1", "#NewsTag2"],\n'
        '  "mentions": ["Public organization or person names mentioned in story"]\n'
        "}\n\n"
        f"Headline: {story.get('_raw_title') or story.get('headline')}\n"
        f"Outlets covering: {coverage}\n"
        f"Summary: {story.get('summary')}\n"
        f"Key metric: {story.get('key_metric')}\n"
        f"Context: {(story.get('_context') or '')[:1600]}"
    )


def _extract_json_block(text: str) -> dict | None:
    text = (text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE | re.DOTALL).strip()
    try:
        return json.loads(text)
    except Exception:
        return None


def _summarize_with_llm_hook(story: dict) -> dict | None:
    """Call Gemini 3.5 Flash Lite (verified live) or Claude Messages API; fall back safely."""
    avoid_variant = _last_used_variant()
    prompt = _build_llm_prompt(story, avoid_variant)

    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if gemini_key:
        models = [
            os.getenv("GEMINI_MODEL", "").strip() or "gemini-3.5-flash-lite",
            "gemini-3.5-flash",
            "gemini-flash-lite-latest",
        ]
        for model in dict.fromkeys(models):
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            try:
                resp = requests.post(
                    url,
                    params={"key": gemini_key},
                    json={
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.45},
                    },
                    timeout=25,
                )
                if resp.status_code == 200:
                    parts = resp.json()["candidates"][0]["content"]["parts"]
                    text = "".join(p.get("text", "") for p in parts if "text" in p)
                    parsed = _extract_json_block(text)
                    if parsed and parsed.get("headline"):
                        print(f"[GEMINI]     Enriched copy via {model} (variant={parsed.get('style_variant')})")
                        return parsed
                else:
                    print(f"[WARN] Gemini {model} HTTP {resp.status_code}: {resp.text[:140]}")
            except Exception as exc:
                print(f"[WARN] Gemini {model} failed: {exc}")

    claude_key = os.getenv("CLAUDE_API_KEY", "").strip()
    if claude_key:
        model = os.getenv("CLAUDE_MODEL", "claude-sonnet-4-20250514")
        try:
            resp = requests.post(
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": claude_key,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json",
                },
                json={"model": model, "max_tokens": 700, "messages": [{"role": "user", "content": prompt}]},
                timeout=25,
            )
            if resp.status_code == 200:
                parsed = _extract_json_block(resp.json()["content"][0]["text"])
                if parsed and parsed.get("headline"):
                    return parsed
        except Exception as exc:
            print(f"[WARN] Claude failed: {exc}")

    return None


def _build_fallback_hashtags(story: dict) -> list[str]:
    tags = ["#Zapwire"]
    cat_map = {
        "MARKETS": ["#StockMarket", "#BusinessNews", "#Markets"],
        "TECH": ["#TechNews", "#Innovation", "#Technology"],
        "DEALS": ["#Startups", "#BusinessDeals", "#Investing"],
        "POLICY": ["#Policy", "#IndiaNews", "#Economy"],
        "NEWS": ["#BreakingNews", "#WorldNews", "#TrendingNow"],
    }
    for ent in (story.get("entities") or [])[:3]:
        clean = re.sub(r"[^A-Za-z0-9]", "", ent)
        if 2 <= len(clean) <= 22:
            tag = f"#{clean}"
            if tag.lower() not in {t.lower() for t in tags}:
                tags.append(tag)
    for t in cat_map.get(story.get("category", "NEWS"), ["#BreakingNews", "#WorldNews"]):
        if t.lower() not in {x.lower() for x in tags}:
            tags.append(t)
    return tags[:6]


def build_six_slide_payload(story: dict, media: dict) -> dict:
    """Build a dynamic 3–5 slide viral payload + custom high-reach caption & unique hashtags."""
    enriched = _summarize_with_llm_hook(story)
    outlet = story.get("source_name", "Source")
    url = story.get("source_url", "")
    credit = media.get("credit_text", f"Source: {outlet}")
    summary = (story.get("summary") or "").strip()

    if enriched:
        style_variant = _pick_style_variant(story, enriched.get("style_variant"))
        kicker = str(enriched.get("kicker") or "BREAKING").upper()[:16]
        headline = _clean_headline(str(enriched.get("headline", "")), 8)
        headline_highlight = enriched.get("headline_highlight")
        subhook = _truncate_words(str(enriched.get("subhook", "")), 10)
        key_metric = enriched.get("key_metric") or story.get("key_metric") or ""
        breakdown = str(enriched.get("breakdown") or summary).strip()
        why_raw = enriched.get("why_points") or []
        winners = [str(x).strip() for x in (enriched.get("winners") or [])[:3] if str(x).strip()]
        risks = [str(x).strip() for x in (enriched.get("risks") or [])[:3] if str(x).strip()]
        raw_tags = [str(t).strip() for t in (enriched.get("hashtags") or []) if str(t).strip().startswith("#")]
        if not any(t.lower() == "#zapwire" for t in raw_tags):
            raw_tags.insert(0, "#Zapwire")
        hashtags = raw_tags[:7] if len(raw_tags) >= 3 else _build_fallback_hashtags(story)
        caption_body = str(enriched.get("caption_body") or f"{headline} ⚡\n\n{breakdown}").strip()
    else:
        style_variant = _pick_style_variant(story)
        kicker = "BREAKING" if style_variant == "breaking_photo" else (story.get("category") or "NEWS")
        raw_title = story.get("_raw_title") or story.get("headline", "")
        headline = _clean_headline(raw_title, 9)
        headline_highlight = None
        first_sent = re.split(r"(?<=[.!?])\s+", summary)[0].strip() if summary else ""
        subhook = first_sent if (first_sent and first_sent.lower() != raw_title.lower() and len(first_sent.split()) <= 12) else "SWIPE FOR FULL STORY"
        key_metric = story.get("key_metric") or ""
        breakdown = summary
        why_raw = []
        winners = []
        risks = []
        hashtags = _build_fallback_hashtags(story)
        caption_body = f"{headline} ⚡\n\n{breakdown}\n\nWhat do you think about this? Drop your take below 👇"

    slides: list[dict] = [
        {
            "index": 1,
            "type": "cover_hook",
            "kicker": kicker,
            "headline": headline,
            "headline_highlight": headline_highlight,
            "stat_callout": key_metric or None,
            "subhook": subhook,
            "image_url": media.get("image_url"),
            "fallback_used": bool(media.get("fallback_used", True)),
            "credit_text": credit,
        }
    ]

    if key_metric or len(breakdown) >= 40:
        slides.append({
            "index": len(slides) + 1,
            "type": "core_fact",
            "title": "WHAT HAPPENED",
            "key_metric": key_metric,
            "summary": breakdown,
        })

    if why_raw:
        pts = [
            {"num": f"{i:02d}", "text": _truncate_words(str(p.get("text", p) if isinstance(p, dict) else p), 14)}
            for i, p in enumerate(why_raw[:3], start=1)
        ]
        slides.append({
            "index": len(slides) + 1,
            "type": "why_it_matters",
            "title": "KEY TAKEAWAYS",
            "points": pts,
        })

    if winners and risks:
        slides.append({
            "index": len(slides) + 1,
            "type": "winners_and_risks",
            "title": "UPSIDE & RISKS",
            "winners": winners,
            "risks": risks,
        })

    slides.append({"index": len(slides) + 1, "type": "source_cta"})

    full_caption = f"{caption_body}\n\n{credit}\n\n{' '.join(hashtags)}"[:2200]

    return {
        "story_id": story["story_id"],
        "theme": {
            "brand": "zapwire",
            "style_variant": style_variant,
            "canvas": {"width": 1080, "height": 1350},
            "category": story.get("category", "NEWS"),
        },
        "attribution": {
            "source_name": outlet,
            "source_url": url,
            "credit_text": credit,
        },
        "viral_copy": {
            "caption": full_caption,
            "hashtags": hashtags,
            "headline": headline,
            "style_variant": style_variant,
        },
        "slides": slides,
    }


def render_carousel(payload: dict, out_dir: Path | None = None) -> list[str]:
    """Render all slides in payload (dynamic count, 1080x1350 PNG)."""
    target_dir = out_dir or (OUTPUT_ROOT / payload["story_id"])
    target_dir.mkdir(parents=True, exist_ok=True)
    for old in target_dir.glob("slide_*.png"):
        old.unlink()

    total = len(payload["slides"])
    rendered: list[str] = []

    with sync_playwright() as p:
        browser = _launch_browser(p)
        page = browser.new_page(viewport={"width": 1080, "height": 1350}, device_scale_factor=1)
        page.goto(TEMPLATE_PATH.as_uri(), wait_until="networkidle")
        for i in range(1, total + 1):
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
            out_path = target_dir / f"slide_{i:02d}.png"
            page.screenshot(path=str(out_path), full_page=False)
            rendered.append(str(out_path))
        browser.close()
    return rendered
