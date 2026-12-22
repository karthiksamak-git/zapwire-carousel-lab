# Skill: viral-reach (High-Engagement News Format & Hashtag Engine)

## Objective
Maximize organic reach, saves, shares, and comments on **@zapwire.news** by rotating proven viral news visual patterns (modeled after `@timesofindia`, `@timesnow`, `@bbcnews`, `@hindustantimes`, and `@rvcjinsta`), writing curiosity-gap factual hooks, and generating fresh story-specific hashtags on every post.

## Core Principles (Learned From High-Reach News Pages)
1. **Lead with a real, relevant photo (70–85% of frame):** Never look like a dark SaaS dashboard. Bright, human, or dramatic real photos stop thumbs mid-scroll.
2. **Never repeat the same look twice in a row:** Read the last `style_variant` from `data/publish_log.jsonl` and rotate across 6 distinct editorial formats so the Instagram grid looks alive and magazine-grade.
3. **Hook inside the image, not just the caption:** Highlight **1–3 shock words or numbers** in high-contrast yellow (`#FACC15`) or electric blue (`#3B82F6`) so the story is readable even as a tiny 3-column grid thumbnail.
4. **Match slide count to story depth (2–5 slides):** Short breaking updates stay tight (3 slides). Major multi-source stories with numbers/winners/risks expand to 4–5 slides. Always end with the common `Zapwire — Follow for more.` slide.
5. **Zero fluff:** Never print dates on slides, never mention "AI", "in plain English", or "simple words".

## 6 Rotating Visual Formats (`style_variant`)
Choose the format that fits the story best (and never equal to the previous post's variant):

1. **`breaking_photo` (TOI / Times Now):** Full-bleed photo + heavy bottom scrim + skewed yellow alert pill + bold white headline with yellow shock words. *Best for: urgent breaking news, policy shocks, market crashes.*
2. **`editorial_split` (HT / RVCJ):** Crisp white top header + giant condensed ALL-CAPS black headline with electric-blue accent + full-bleed photo on bottom 60% + black swipe strip. *Best for: viral Indian/global stories, big corporate moves.*
3. **`stacked_box` (BBC News):** Full-bleed photo + stacked crisp white highlight boxes with sharp electric-blue left accent bar + blue sub-bar. *Best for: international news, major tech/policy explainers.*
4. **`quote_card` (Broadcast Quote):** Full-bleed dramatic photo + oversized yellow quotation mark + punchy statement/claim + bold attribution line. *Best for: CEO statements, government announcements, bold warnings.*
5. **`stat_bomb` (Viral Number Cover):** Full-bleed darkened photo + massive condensed shock number (`$63B`, `80%`, `₹1.2L Cr`) in electric yellow/blue + sharp 1-line explanation below. *Best for: earnings, funding, market milestones, records.*
6. **`versus_split` (Clash / Rivalry):** Bold crimson/blue split header badge + high-contrast conflict headline over full-bleed photo. *Best for: US vs China, court battles, corporate rivalries, regulatory showdowns.*

## High-Reach Caption & Dynamic Hashtag Rules
- **Line 1 (Scroll-stopping hook):** Punchy contrast or surprising fact + single `⚡` emoji.
- **Line 2 (Core context):** 2 crisp, factual sentences summarizing the real stakes.
- **Line 3 (Comment trigger):** Short, natural question that invites replies/shares (e.g., *"Would you trust this shift, or is it too risky?"*).
- **Line 4 (Attribution):** `Source: [Outlet]` (clean, no raw ugly tracking URLs).
- **Line 5 (Dynamic hashtags — 5 to 7 tags, NEVER static):**
  - Always include `#Zapwire`
  - 2–3 exact entity/company/person tags from the story (e.g., `#Nvidia`, `#HDFCBank`, `#ISRO`)
  - 2–3 discovery tags tailored to the story's domain & region (e.g., `#IndiaNews`, `#StockMarketIndia`, `#TechNews`, `#GlobalMarkets`, `#BreakingNews`, `#StartupsIndia`)
  - Never repeat the exact same hashtag block across consecutive posts.

## Self-Optimization Loop
- Log `style_variant`, `category`, `hashtags`, and `instagram_post_id` in `data/publish_log.jsonl`.
- Periodically fetch `like_count` and `comments_count` from Instagram Graph API (`GET /{post_id}?fields=like_count,comments_count`) to identify top-performing formats and weight them higher while preserving visual variety.
