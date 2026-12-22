# Skill: real-frame (Verified Real-Photo Sourcing)

## Objective
Source, validate, crop, and attribute **authentic, non-AI-generated photos** for breaking **Finance & Technology** posts (Instagram 1080×1350 4:5 carousel and X/Twitter).

## Zero AI-Faces Policy
- **Strictly prohibited:** Never generate AI images of real people (politicians, CEOs, founders, executives, analysts) or synthetic deal, press-conference, or meeting scenes.
- **No substitutions:** If a verified real photo cannot be retrieved and validated, fall back to a branded typographic/metric card (Tier 3). Do not synthesize a stand-in photo.

## Source Priority Order
Attempt tiers strictly in order; stop at the first candidate that passes all quality checks:

1. **Tier 1 — Article / Feed Media (Preferred):**
   - Extract from the story's canonical URL HTML: `og:image` or `twitter:image` meta tags.
   - Or extract from the source RSS item: `<media:content>` or `<enclosure>` (image MIME types only).
2. **Tier 2 — Official & Public-Domain Sources:**
   - **India government / policy / leaders:** `pib.gov.in` official press release photos.
   - **Global CEOs, headquarters, summits, hardware:** Wikimedia Commons API (`https://commons.wikimedia.org/w/api.php`) using verified entity names from `news-radar`. Check license metadata before use.
3. **Tier 3 — Branded Fallback Card:**
   - When Tier 1 and Tier 2 yield no valid image, trigger a clean typographic/metric card (brand logo + headline + `key_metric` or minimal chart) using `image_hint: "fallback_type_card"`.

## Quality & Cropping Checks
- **Minimum resolution:** Reject images narrower than `600px` wide (thumbnails, favicons, avatars).
- **Link & format validity:** Must return HTTP `200`, a valid image content type (`image/jpeg`, `image/png`, `image/webp`), and decode without error.
- **Placeholder rejection:** Reject generic outlet logos, default social share banners, blank/solid-color frames, watermarked stock previews, and known tracking pixels.
- **Aspect & framing (4:5):** Crop/frame cleanly to `1080×1350` (center-weighted or face-aware crop so subjects' heads are never clipped).
- **Readability overlay:** Apply a subtle dark gradient scrim (bottom-to-top, dark enough for high-contrast white headline text) over real photos used behind copy.

## Attribution Rule
- **Mandatory:** Every rendered slide or post must store and display attribution as either `Photo: [Source]` (for photo credits / Wikimedia / PIB) or `Source: [Outlet]` (for article Open Graph / RSS media).
- Never strip or obscure source credit.

## Output Schema (Strict JSON)
Return one clean object per story:

```json
{
  "story_id": "sha256_short_hash",
  "image_url": "https://verified-image-url-or-null",
  "image_source_tier": "tier_1_article | tier_2_official | tier_3_fallback",
  "credit_text": "Photo: [Source] | Source: [Outlet]",
  "width": 1200,
  "height": 800,
  "fallback_used": false,
  "status": "ready | fallback | rejected"
}
```

### Field Notes
- `image_url`: `null` when `fallback_used` is `true` or `status` is `"rejected"`.
- `width` / `height`: Pixel dimensions of the verified source image (`null` if fallback/rejected).
- `fallback_used`: `true` only for Tier 3 typographic/metric cards.
- `status`:
  - `"ready"`: Verified real photo passed all checks and is cleared for 1080×1350 framing.
  - `"fallback"`: No valid real photo found; use Tier 3 branded typographic/metric card.
  - `"rejected"`: Unusable candidate discarded (log reason and advance to the next tier; emit `"rejected"` only if fallback is disabled or fails).

## Guardrails
- Never bypass paywalls, hotlink protections, or broken SSL checks to scrape images.
- Verify license/attribution fields from Wikimedia Commons before marking `"ready"`.
- Do not reuse an unrelated archived photo that misrepresents the current event, deal, or announcement.
