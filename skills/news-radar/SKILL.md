# Skill: news-radar (Real-Time Finance & Tech Ingest)

## Objective
Detect, verify, deduplicate, and structure breaking **Finance & Technology** news with ultra-low latency for Instagram (6-slide carousel) and X/Twitter.

## Primary Sources (Free, Low-Latency First)
1. **Tier 1 — Direct RSS Feeds (Poll every 60–120s, zero key):**
   - Reuters Business / Tech
   - CNBC Markets / Tech
   - TechCrunch
   - Economic Times Markets / Tech
   - Moneycontrol Latest
   - PIB India (official Indian government, policy, and leader announcements)
2. **Tier 2 — Free-Tier APIs (Verification / cross-check):**
   - NewsAPI.ai (entity matching for CEOs, companies, leaders)
   - Currents API / World News API (backup global coverage)

## Filtering Rules
- **Include ONLY:** markets, earnings, M&A, funding rounds, AI/software launches, semiconductor/hardware news, major policy/regulation affecting finance or tech, and verified leadership/deal announcements.
- **Exclude:** opinion pieces, listicles, sponsored press releases, unverified social rumors, or sports/entertainment unrelated to business/tech.
- **Freshness window:** Prioritize stories published within the last 30 minutes for instant alerts.

## Deduplication Rules
- Normalize canonical URL (strip `utm_*` and other tracking parameters, lowercase scheme/host, trim trailing slash).
- Compute a SHA-256 short hash (`story_id`) from `normalized_url`.
- Run a fuzzy title check and drop any candidate with **>80% word overlap** against a story logged in the last 24 hours.

## Output Schema (Strict JSON)
Return one clean object per approved story:

```json
{
  "story_id": "sha256_short_hash",
  "category": "MARKETS | AI | TECH | POLICY | DEALS",
  "headline": "Max 8 words, punchy and factual",
  "summary": "2-sentence core fact summary",
  "key_metric": "Single standout number (e.g., $12.4B, +8.2%, 45M users) or null",
  "entities": ["Person Name", "Company Name", "Ticker"],
  "source_name": "Outlet Name",
  "source_url": "https://canonical-url",
  "published_at": "ISO-8601 UTC timestamp",
  "image_hint": "article_og_image | pib_official | wikimedia_entity | fallback_type_card"
}
```

## Guardrails
- Never invent numbers, quotes, tickers, or deal terms not present in the source text.
- If two Tier-1 sources disagree on a key figure, hold the story for review instead of auto-publishing.
- Reject stories lacking a valid canonical `source_url` or verifiable publication timestamp.
