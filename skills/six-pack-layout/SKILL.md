# Skill: six-pack-layout (6-Slide Branded Carousel Spec)

## Objective
Transform verified outputs from `news-radar` and `real-frame` into a locked, visually consistent **6-slide Instagram carousel (1080×1350, 4:5)** ready for HTML/CSS + Playwright rendering.

## Canvas & Locked Brand Grid
- **Canvas size:** `1080px × 1350px` (`4:5` aspect ratio), exported as crisp PNG (`device_scale_factor: 1` or `2`).
- **Safe margins:** `72px` left/right, `72px` top, `84px` bottom (content box: `936px × 1194px`).
- **Column grid:** 12 columns, `24px` gutter.
- **Persistent chrome (all slides):**
  - **Top bar:** Category pill (top-left) + slide counter `01/06`–`06/06` (top-right).
  - **Logo lockup:** Compact Zapwire wordmark/icon anchored bottom-left inside the safe margin (expanded centered lockup on Slide 6).
  - **Attribution footer:** Bottom-right `Photo: [Source]` or `Source: [Outlet]` (`18px`, muted ink, never truncated or hidden).

## Design Tokens
- **Color tokens:**
  - `--bg-dark`: `#0A0E17` (primary slide surface)
  - `--bg-card`: `#121826` (elevated containers, split columns, chart slot)
  - `--border-subtle`: `rgba(255, 255, 255, 0.10)`
  - `--text-primary`: `#F8FAFC`
  - `--text-secondary`: `#94A3B8`
  - `--accent-brand`: `#3B82F6` (category pill, active markers, primary highlight)
  - `--accent-positive`: `#10B981` (winners / positive deltas)
  - `--accent-risk`: `#F43F5E` (risks / negative deltas)
  - `--scrim`: `linear-gradient(180deg, rgba(10,14,23,0.18) 0%, rgba(10,14,23,0.72) 55%, rgba(10,14,23,0.96) 100%)`
- **Typography tokens:**
  - `--font-display`: `Inter`, `Plus Jakarta Sans`, sans-serif (Bold/ExtraBold, tight tracking `-0.03em`)
  - `--font-body`: `Inter`, sans-serif (Regular/Medium, line-height `1.35`)
  - `--font-mono`: `JetBrains Mono`, monospace (metrics, tickers, slide counters, dates)
- **Type scale:**
  - Cover headline (Slide 1): `76px`–`88px`, weight `800`, line-height `1.04`
  - Slide title (Slides 2–5): `52px`, weight `800`, line-height `1.08`
  - Hero metric (Slide 2): `112px`–`128px`, mono, weight `800`
  - Body / bullet text: `30px`–`34px`, weight `500`
  - Pills / labels / metadata: `20px`–`22px`, uppercase, tracking `0.06em`
  - Attribution: `18px`, weight `500`, opacity `0.78`

## Exact 6-Slide Contract
1. **Slide 1 — Cover Hook**
   - Full-bleed `real-frame` image (`1080×1350`) with `--scrim` overlay (or Tier 3 branded fallback card if `fallback_used: true`).
   - Category pill (`MARKETS | AI | TECH | POLICY | DEALS`) + publish date (`DD MMM YYYY` UTC/IST).
   - Headline: **max 8 words**, punchy and factual.
   - Bottom swipe cue (`Swipe →`) + `credit_text` attribution.
2. **Slide 2 — Core Fact**
   - **1 big metric** (`key_metric`, or concise headline anchor if `null`).
   - **1–2 line summary** stating the verified core fact.
   - **Chart / sparkline slot** (`936px × 420px`, SVG or data-driven visual; leave clean neutral state if no numeric series exists—never fabricate data points).
3. **Slide 3 — Why It Matters**
   - **3 numbered points** (`01`, `02`, `03`).
   - **Max 12 words per point**, focused on business, market, or product impact.
4. **Slide 4 — Winners & Risks**
   - **2-column split** (`Winners` with `--accent-positive` header vs. `Risks` with `--accent-risk` header).
   - **2–3 short tags/items per column** (company, sector, ticker, or concise phrase).
5. **Slide 5 — What to Watch Next**
   - **2–3 upcoming catalysts or dates** (earnings, regulatory rulings, product launches, lockups, summits).
   - Structured as timeline rows with optional `date_window` badge.
6. **Slide 6 — Source & CTA**
   - Centered Zapwire logo lockup.
   - Full source citation (`source_name`, canonical `source_url`, `published_at`, and `credit_text`).
   - Clean save / share / follow prompt.

## Strict JSON Slide-Payload Schema (Playwright Input)
Emit one JSON payload per carousel for the HTML/CSS renderer:

```json
{
  "story_id": "sha256_short_hash",
  "theme": {
    "brand": "zapwire",
    "canvas": { "width": 1080, "height": 1350 },
    "category": "MARKETS | AI | TECH | POLICY | DEALS"
  },
  "attribution": {
    "source_name": "Outlet Name",
    "source_url": "https://canonical-url",
    "published_at": "ISO-8601 UTC timestamp",
    "credit_text": "Photo: [Source] | Source: [Outlet]"
  },
  "slides": [
    {
      "index": 1,
      "type": "cover_hook",
      "category_pill": "MARKETS",
      "date_label": "21 DEC 2026",
      "headline": "Max 8 words punchy headline",
      "image_url": "https://verified-image-url-or-null",
      "fallback_used": false,
      "credit_text": "Photo: [Source] | Source: [Outlet]",
      "swipe_cue": "Swipe →"
    },
    {
      "index": 2,
      "type": "core_fact",
      "title": "The Core Fact",
      "key_metric": "$12.4B",
      "metric_label": "Short metric label",
      "summary": "1-2 sentence verified fact summary.",
      "chart_slot": {
        "mode": "sparkline | bar | none",
        "label": "Chart caption or null",
        "data_points": []
      }
    },
    {
      "index": 3,
      "type": "why_it_matters",
      "title": "Why It Matters",
      "points": [
        { "num": "01", "text": "Concise point under twelve words." },
        { "num": "02", "text": "Concise point under twelve words." },
        { "num": "03", "text": "Concise point under twelve words." }
      ]
    },
    {
      "index": 4,
      "type": "winners_and_risks",
      "title": "Winners & Risks",
      "winners": ["Tag 1", "Tag 2", "Tag 3"],
      "risks": ["Tag 1", "Tag 2", "Tag 3"]
    },
    {
      "index": 5,
      "type": "what_to_watch",
      "title": "What to Watch Next",
      "catalysts": [
        { "date_window": "Q1 2027", "label": "Short catalyst description" },
        { "date_window": "TBD", "label": "Short catalyst description" }
      ]
    },
    {
      "index": 6,
      "type": "source_cta",
      "brand_lockup": "Zapwire",
      "source_line": "Source: Outlet Name (canonical-url)",
      "photo_credit": "Photo: [Source] | Source: [Outlet]",
      "cta_headline": "Save this brief. Follow for real-time updates.",
      "cta_subtext": "Finance & Tech, verified fast."
    }
  ]
}
```

## Guardrails
- Always render **exactly 6 slides** in the order defined above—never merge, skip, or reorder slides.
- Enforce word-count caps strictly (Slide 1 headline ≤ 8 words; Slide 3 points ≤ 12 words each) to prevent text overflow in Playwright renders.
- Never populate `chart_slot.data_points` with fabricated values; set `mode: "none"` when source data has no series.
- Keep `credit_text` visible on Slide 1 and Slide 6 (and retain `attribution.credit_text` in metadata for every slide).
