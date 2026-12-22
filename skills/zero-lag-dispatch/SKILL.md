# Skill: zero-lag-dispatch (Low-Latency Publishing & Retraction)

## Objective
Publish verified **Finance & Technology** briefs from `news-radar`, `real-frame`, and `six-pack-layout` to **Instagram (6-slide carousel)** and **X/Twitter** with low latency, strict rate-limit handling, and instant retraction support.

## Platform Formats & API Flows

### 1. Instagram (Business / Creator Graph API)
- **3-step carousel upload:**
  1. Create 6 child media containers (`is_carousel_item=true`) from public HTTPS PNG URLs (`1080×1350`, Slides 1–6 in order).
  2. Create the parent carousel container (`media_type=CAROUSEL`) referencing the 6 child `creation_id`s and caption.
  3. Poll the container `status_code` until `FINISHED` (abort and log on `ERROR` or timeout), then call `media_publish`.
- **Caption limit:** `≤ 2,200` characters (hook line + 2-line fact summary + source/photo credit + CTA).
- **Hashtag cap:** `3–5` targeted tags only (e.g., `#Markets #AI #TechNews`). Never exceed 5 tags.

### 2. X / Twitter (API v2)
- **Media:** Upload Slide 1 PNG (or verified `real-frame` image with attribution) via media upload endpoint and attach `media_id`.
- **Lead post:** Concise `≤ 280` characters (headline + `key_metric` + canonical `source_url` + 1–2 relevant cashtags/hashtags). Count shortened URL length as 23 characters (`t.co`).
- **Optional thread reply:** Single reply tweet with the 2-sentence summary and `credit_text` when detail exceeds 280 characters.

## Entity & Hashtag Rules
- **Verified tagging only:** Mention `@handles`, `$TICKERS`, people, and companies **only** if they appear in `news-radar.entities`.
- **No spam:** Never hijack unrelated trending hashtags, breaking-news tags, or engagement-bait keywords.
- **Attribution check:** Include `credit_text` (`Photo: [Source]` or `Source: [Outlet]`) in the Instagram caption (and in the X thread reply or image alt text).

## Rate Limits, Queues & Cooldowns
- **Rolling 24-hour caps:** Track publishes per platform in `data/publish_log.jsonl` and enforce platform rolling 24h limits (queue excess items in FIFO priority order, breaking stories first).
- **Idempotency / no burst duplicates:** Skip any `story_id` already marked `published` for the target platform within the last 24 hours.
- **Minimum cooldown:** Wait between consecutive publishes to avoid burst throttling unless flagged `breaking_urgent`.
- **Backoff policy:** On HTTP `429` or `5xx`, retry with exponential backoff + jitter (respecting `Retry-After` header when present), up to 3 attempts before marking `queued_retry`.

## Safety & Retraction Kill-Switch
- **Append-only audit log:** Write one JSON line per action to `data/publish_log.jsonl` containing `story_id`, `platform`, `action` (`publish | retract | failed`), `post_id`, `carousel_container_id` (if IG), `source_url`, `published_at`, `logged_at`, and `status`.
- **Retraction action (`retract`):** When a primary source issues a correction, update, or retraction:
  1. Look up all `post_id` entries matching `story_id` in `data/publish_log.jsonl`.
  2. Delete the post via platform API where permitted (X `DELETE /2/tweets/{id}`; IG delete or flag for manual removal if unsupported by token scope).
  3. Append a `retract` record with `retraction_reason` to `data/publish_log.jsonl` and block re-publishing that `story_id`.

## Output Schema (Strict JSON Dispatch Payload)
Emit one clean payload per story for the Python/API publisher:

```json
{
  "story_id": "sha256_short_hash",
  "action": "publish | retract",
  "retraction_reason": null,
  "priority": "breaking_urgent | standard",
  "source_url": "https://canonical-url",
  "credit_text": "Photo: [Source] | Source: [Outlet]",
  "verified_entities": ["Person Name", "Company Name", "Ticker"],
  "instagram": {
    "enabled": true,
    "slide_urls": [
      "https://cdn/story_id/slide_01.png",
      "https://cdn/story_id/slide_02.png",
      "https://cdn/story_id/slide_03.png",
      "https://cdn/story_id/slide_04.png",
      "https://cdn/story_id/slide_05.png",
      "https://cdn/story_id/slide_06.png"
    ],
    "caption": "Hook + summary + Source/Photo credit (<= 2200 chars)",
    "hashtags": ["#Markets", "#TechNews", "#AI"],
    "child_container_ids": [],
    "carousel_container_id": null,
    "post_id": null,
    "status": "pending | polling | published | queued_retry | retracted | failed"
  },
  "x": {
    "enabled": true,
    "lead_media_url": "https://cdn/story_id/slide_01.png",
    "lead_text": "Breaking headline + key metric + https://canonical-url (<= 280 chars)",
    "reply_text": "Optional concise summary + Photo/Source credit (<= 280 chars) or null",
    "alt_text": "Verified photo description + Photo: [Source]",
    "post_id": null,
    "reply_post_id": null,
    "status": "pending | published | queued_retry | retracted | failed"
  },
  "retry": {
    "attempts": 0,
    "max_attempts": 3,
    "next_retry_at": null
  },
  "timestamps": {
    "queued_at": "ISO-8601 UTC timestamp",
    "published_at": null,
    "retracted_at": null
  }
}
```

## Guardrails
- Never hardcode API tokens or secrets in payloads, logs, or skill files—read exclusively from environment variables.
- Never publish a carousel unless `len(instagram.slide_urls) == 6` and all URLs return HTTP `200`.
- Never bypass `real-frame` attribution checks or publish a story held by `news-radar` for conflicting Tier-1 figures.
