"""Single CLI entry point for Zapwire Carousel Lab pipeline."""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

# Allow running directly via `python src/main.py`
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.dispatch import count_recent_live_publishes, dispatch_story
from src.host import upload_slides
from src.radar import poll_top_stories, record_seen
from src.real_frame import resolve_real_frame
from src.slide_builder import build_six_slide_payload, render_carousel

def _load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


try:
    from dotenv import load_dotenv  # type: ignore
    load_dotenv(ROOT / ".env")
except ImportError:
    _load_env_file(ROOT / ".env")


def run_once(dry_run: bool) -> int:
    max_per_day = int(os.getenv("MAX_POSTS_PER_24H", "40"))
    if not dry_run:
        recent = count_recent_live_publishes(hours=24)
        if recent >= max_per_day:
            print(f"[RATE-GUARD] Already published {recent}/{max_per_day} posts in last 24h — skipping this tick.")
            return 0

    candidates = poll_top_stories(limit=6)
    if not candidates:
        print("[NEWS-RADAR] No new fresh stories found.")
        return 0

    # Prefer the highest-ranked story that has a verified real photo
    story = candidates[0]
    media = resolve_real_frame(story)
    if media.get("status") != "ready":
        for alt in candidates[1:]:
            alt_media = resolve_real_frame(alt)
            if alt_media.get("status") == "ready":
                story, media = alt, alt_media
                break

    record_seen(story)
    coverage_count = len(story.get("coverage") or [story["source_name"]])
    print(f"[NEWS-RADAR] {story['story_id']} | {story['category']} | {story['source_name']} ({coverage_count} outlet(s))")
    print(f"             Headline: {story['headline']}")
    print(f"             URL:      {story['source_url']}")
    print(
        f"[REAL-FRAME] tier={media['image_source_tier']} status={media['status']} "
        f"fallback={media['fallback_used']} credit={media['credit_text']!r} "
        f"size={media['width']}x{media['height']}"
    )

    payload = build_six_slide_payload(story, media)
    viral_copy = payload.get("viral_copy") or {}
    print(f"[VIRAL]      style={viral_copy.get('style_variant')} slides={len(payload['slides'])} tags={viral_copy.get('hashtags')}")

    cleanup_local = os.getenv("CLEANUP_LOCAL_RENDERS", "true").lower() in {"1", "true", "yes"}
    temp_dir = Path(tempfile.mkdtemp(prefix=f"zapwire_{story['story_id']}_")) if cleanup_local else None

    try:
        rendered = render_carousel(payload, out_dir=temp_dir)
        for path in rendered:
            print(f"[RENDER]     {path}")

        hosted_urls = upload_slides(rendered, story["story_id"], dry_run=dry_run)
        print(f"[HOST]       first_url={hosted_urls[0]}")

        log_entry = dispatch_story(story, media, hosted_urls, dry_run=dry_run, viral_copy=viral_copy)
        print(f"[DISPATCH]   status={log_entry['status']} dry_run={log_entry['dry_run']}")
    finally:
        if temp_dir and temp_dir.exists():
            shutil.rmtree(temp_dir, ignore_errors=True)
            print("[CLEANUP]    Deleted temporary local PNGs (zero local storage kept).")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Zapwire real-time Finance & Tech carousel pipeline")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--once", action="store_true", help="Run a single poll-render-dispatch cycle")
    group.add_argument("--loop", action="store_true", help="Run continuously on an interval")
    parser.add_argument("--interval", type=int, default=90, help="Seconds between polls in --loop mode")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=os.getenv("DRY_RUN", "true").lower() in {"1", "true", "yes"},
        help="Mock Instagram/X publishing and log dry_run=true (default)",
    )
    args = parser.parse_args()

    if args.once:
        raise SystemExit(run_once(dry_run=args.dry_run))

    print(f"[LOOP] Starting Zapwire pipeline every {args.interval}s (dry_run={args.dry_run})")
    while True:
        try:
            run_once(dry_run=args.dry_run)
        except Exception as exc:
            print(f"[ERROR] Cycle failed: {exc}")
        time.sleep(max(30, args.interval))


if __name__ == "__main__":
    main()
