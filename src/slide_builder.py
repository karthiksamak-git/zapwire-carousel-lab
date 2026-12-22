"""Dynamic carousel builder (2-6 slides) and Playwright renderer."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_PATH = ROOT / "templates" / "slide.html"
OUTPUT_ROOT = ROOT / "data" / "renders"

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
        return "The Story Everyone Just Missed"
    clauses = re.split(r"[:;\u2014\u2013|]|,\s+", raw)
    if clauses and 3 <= len(clauses[0].split()) <= max_words:
        return clauses[0].strip(" ,;:-")
    words = raw.split()[:max_words]
    while len(words) > 3 and re.sub(r"[^a-z]", "", words[-1].lower()) in _TRAILING_STOP_WORDS:
        words.pop()
    return " ".join(words).rstrip(" ,;:-") or _truncate_words(raw, max_words)


def _dedupe_entities(entities: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for ent in entities:
        clean = (ent or "").strip()
        if not clean or clean.lower() in seen:
            continue
        seen.add(clean.lower())
        out.append(clean)
    return out


def _build_llm_prompt(story: dict) -> str:
    return (
        "You are a sharp, factual news editor for Instagram (@zapwire.news). "
        "Do NOT include any dates on slides. Do NOT use the words 'AI illustration', 'in plain English', or 'simple words'. "
        "Return ONLY valid JSON (no markdown fences) with keys: "
        "headline (shocking, scroll-stopping, factual hook <=8 words), "
        "headline_highlight (optional 1-2 word standout phrase/number from the end, or null), "
        "subhook (one crisp punchy line under 16 words), "
        "why_points (array of 3 concise impact points <=12 words each, or empty array if short story), "
        "winners (2-3 short tags, or empty array if not applicable), "
        "risks (2-3 short tags, or empty array if not applicable), "
        "tags (3-5 relevant hashtags including #Zapwire), "
        "mentions (list of relevant public organizations/people names mentioned in the story). "
        "Never invent facts or numbers.\n\n"
        f"Title: {story.get('_raw_title') or story.get('headline')}\n"
        f"Summary: {story.get('summary')}\n"
        f"Key metric: {story.get('key_metric')}\n"
        f"Entities: {story.get('entities')}\n"
        f"Source: {story.get('source_name')}"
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
    prompt = _build_llm_prompt(story)

    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if gemini_key:
        model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        try:
            resp = requests.post(
                url,
                params={"key": gemini_key},
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"responseMimeType": "application/json", "temperature": 0.35},
                },
                timeout=20,
            )
            if resp.status_code == 200:
                parsed = _extract_json_block(resp.json()["candidates"][0]["content"]["parts"][0]["text"])
                if parsed and parsed.get("headline"):
                    return parsed
        except Exception as exc:
            print(f"[WARN] Gemini summarization failed, falling back: {exc}")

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
                json={"model": model, "max_tokens": 512, "messages": [{"role": "user", "content": prompt}]},
                timeout=20,
            )
            if resp.status_code == 200:
                parsed = _extract_json_block(resp.json()["content"][0]["text"])
                if parsed and parsed.get("headline"):
                    return parsed
        except Exception as exc:
            print(f"[WARN] Claude summarization failed, falling back: {exc}")

    return None


_STYLE_VARIANTS = ("breaking_photo", "editorial_split", "stacked_box")


def _pick_style_variant(story: dict) -> str:
    """Rotate between TOI/Times Now, HT/RVCJ, and BBC News visual styles per story."""
    explicit = story.get("style_variant")
    if explicit in _STYLE_VARIANTS:
        return explicit
    idx = int(story["story_id"][:4], 16) % len(_STYLE_VARIANTS)
    return _STYLE_VARIANTS[idx]


def build_six_slide_payload(story: dict, media: dict) -> dict:
    """Build a dynamic 3–6 slide payload with varied viral news layouts and common CTA."""
    enriched = _summarize_with_llm_hook(story)
    outlet = story.get("source_name", "Source")
    url = story.get("source_url", "")
    credit = media.get("credit_text", f"Source: {outlet}")
    summary = (story.get("summary") or "").strip()
    deduped = _dedupe_entities(story.get("entities") or [])
    style_variant = _pick_style_variant(story)

    if enriched:
        headline = _clean_headline(str(enriched.get("headline", "")), 9)
        headline_highlight = enriched.get("headline_highlight")
        subhook = _truncate_words(str(enriched.get("subhook", "")), 14)
        why_raw = enriched.get("why_points") or []
        winners = [str(x).strip() for x in (enriched.get("winners") or [])[:3] if str(x).strip()]
        risks = [str(x).strip() for x in (enriched.get("risks") or [])[:3] if str(x).strip()]
    else:
        raw_title = story.get("_raw_title") or story.get("headline", "")
        headline = _clean_headline(raw_title, 9)
        headline_highlight = None
        first_sent = re.split(r"(?<=[.!?])\s+", summary)[0].strip() if summary else ""
        subhook = first_sent if (first_sent and first_sent.lower() != raw_title.lower() and len(first_sent.split()) <= 14) else ""
        why_raw = []
        winners = []
        risks = []

    kicker = "BREAKING" if style_variant == "breaking_photo" else (story.get("category") or "NEWS")

    slides: list[dict] = [
        {
            "index": 1,
            "type": "cover_hook",
            "kicker": kicker,
            "headline": headline,
            "headline_highlight": headline_highlight,
            "subhook": subhook,
            "image_url": media.get("image_url"),
            "fallback_used": bool(media.get("fallback_used", True)),
            "credit_text": credit,
        }
    ]

    # Add Core Fact slide whenever we have a metric or meaningful summary
    if story.get("key_metric") or len(summary) >= 40:
        slides.append({
            "index": len(slides) + 1,
            "type": "core_fact",
            "title": "WHAT HAPPENED",
            "key_metric": story.get("key_metric") or "",
            "summary": summary,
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

    slides.append({
        "index": len(slides) + 1,
        "type": "source_cta",
    })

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
