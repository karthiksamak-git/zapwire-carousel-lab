# Skill: always-on-relay (24/7 Cloud Posting With Zero Babysitting)

## Objective
Keep `@zapwire.news` posting fresh, important news **every 30 minutes, 24/7**, even when the user's PC is off and nobody is chatting — without relying on GitHub's free cron (which silently drops most scheduled ticks on new repos).

## Why Cron Alone Failed
- GitHub `schedule:` triggers are best-effort. On this repo, a 15-minute cron produced **0 runs in 8+ hours**.
- Chat agents only act while a conversation is open, so the posting engine must live entirely in the cloud.

## Architecture (Self-Chaining Relay)
```mermaid
flowchart LR
    A["Relay run N starts"] --> B["Post story (radar -> Gemini -> render -> Cloudinary -> Instagram)"]
    B --> C["git push logs"]
    C --> D{"~5h20m elapsed?"}
    D -- No --> E["Sleep 30 min"] --> B
    D -- Yes --> F["gh workflow run (dispatch run N+1)"]
    F --> A
    G["Backup cron :11/:41"] -.revives chain if broken.-> A
```

## Rules
1. **Entry point:** `python src/main.py --relay --persist` (env: `POST_INTERVAL_MINUTES=30`, `RELAY_RUNTIME_MINUTES=320`).
2. **Handoff:** the final workflow step (`if: always()`) dispatches the next run with `GITHUB_TOKEN` (`permissions: actions: write`), so the chain continues even if a cycle errors.
3. **Single runner:** `concurrency: zapwire-relay` guarantees only one relay posts at a time (no duplicate posts).
4. **State:** `data/seen_stories.json` + `data/publish_log.jsonl` are committed after every cycle so a new run never reposts a story.
5. **Safety caps:** `MAX_POSTS_PER_24H=45` (well under Instagram's 100/24h API limit) and a 30-minute spacing to avoid spam flags.
6. **Resilience:** any cycle exception is logged and the loop continues; GitHub emails the owner if a run fails.
7. **Cost:** repo is **public** so GitHub-hosted runner minutes are unlimited/free. Secrets stay encrypted in GitHub Secrets; `.env` is never committed.

## Maintenance
- Only recurring task: Meta `IG_ACCESS_TOKEN` (long-lived user token) expires **2027-02-20** — swap it for a never-expiring Page token (needs `pages_read_engagement` + `pages_manage_posts`) to remove even that.
- To change cadence: Actions -> Zapwire Auto-Post -> Run workflow -> set `interval_minutes`.
