"""Skill: zero-lag-dispatch — Instagram & X publishing, backoff, logging, and retraction."""

from __future__ import annotations

import json
import os
import random
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
PUBLISH_LOG_PATH = ROOT / "data" / "publish_log.jsonl"
GRAPH_API_BASE = "https://graph.facebook.com/v21.0"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _request_with_backoff(method: str, url: str, max_attempts: int = 3, **kwargs) -> requests.Response:
    """Retry on HTTP 429 / 5xx with exponential backoff + jitter."""
    last_resp: requests.Response | None = None
    for attempt in range(max_attempts):
        resp = requests.request(method, url, timeout=20, **kwargs)
        last_resp = resp
        if resp.status_code not in {429, 500, 502, 503, 504}:
            return resp
        retry_after = resp.headers.get("Retry-After")
        delay = float(retry_after) if retry_after and retry_after.isdigit() else (2 ** attempt) + random.uniform(0.1, 0.5)
        time.sleep(delay)
    assert last_resp is not None
    return last_resp


def build_dispatch_payload(
    story: dict,
    media: dict,
    slide_paths: list[str],
    dry_run: bool = True,
    viral_copy: dict | None = None,
) -> dict:
    """Build strict zero-lag-dispatch JSON payload using viral-reach dynamic copy & hashtags."""
    category = story.get("category", "TECH")
    headline = (viral_copy or {}).get("headline") or story.get("headline", "")
    metric = story.get("key_metric")
    url = story.get("source_url", "")
    credit = media.get("credit_text", "")
    tags = (viral_copy or {}).get("hashtags") or ["#Zapwire", f"#{category.title()}", "#BreakingNews"]

    lead_parts = [headline]
    if metric and str(metric) not in headline:
        lead_parts.append(f"({metric})")
    lead_text = " ".join(lead_parts)
    if len(lead_text) + 1 + 23 > 280:
        lead_text = lead_text[:250].rstrip()
    lead_text = f"{lead_text} {url}"

    caption = (viral_copy or {}).get("caption") or (
        f"{headline} ⚡\n\n"
        f"{story.get('summary', '')}\n\n"
        f"{credit}\n\n"
        f"{' '.join(tags)}"
    )
    caption = caption[:2200]

    return {
        "story_id": story["story_id"],
        "action": "publish",
        "retraction_reason": None,
        "priority": "standard",
        "dry_run": dry_run,
        "source_url": url,
        "credit_text": credit,
        "verified_entities": story.get("entities") or [],
        "instagram": {
            "enabled": not dry_run,
            "slide_urls": slide_paths,
            "caption": caption,
            "hashtags": tags[:5],
            "child_container_ids": [],
            "carousel_container_id": None,
            "post_id": None,
            "status": "mocked_dry_run" if dry_run else "pending",
        },
        "x": {
            "enabled": not dry_run,
            "lead_media_url": slide_paths[0] if slide_paths else None,
            "lead_text": lead_text,
            "reply_text": f"{story.get('summary', '')[:200]} {credit}".strip(),
            "alt_text": f"{headline} — {credit}"[:420],
            "post_id": None,
            "reply_post_id": None,
            "status": "mocked_dry_run" if dry_run else "pending",
        },
        "retry": {"attempts": 0, "max_attempts": 3, "next_retry_at": None},
        "timestamps": {"queued_at": _utc_now(), "published_at": None, "retracted_at": None},
    }


def publish_instagram_carousel(slide_urls: list[str], caption: str) -> dict:
    """Instagram Graph API 3-step carousel upload (requires public HTTPS slide URLs)."""
    ig_user_id = os.getenv("IG_USER_ID")
    token = os.getenv("IG_ACCESS_TOKEN")
    if not ig_user_id or not token:
        return {"status": "skipped_missing_credentials", "post_id": None}
    if not (2 <= len(slide_urls) <= 10):
        raise ValueError(f"Instagram carousel requires 2–10 slide URLs, got {len(slide_urls)}.")

    child_ids: list[str] = []
    for img_url in slide_urls:
        r = _request_with_backoff(
            "POST",
            f"{GRAPH_API_BASE}/{ig_user_id}/media",
            data={"image_url": img_url, "is_carousel_item": "true", "access_token": token},
        )
        if r.status_code >= 400:
            raise RuntimeError(f"IG child container failed ({r.status_code}): {r.text}")
        child_ids.append(r.json()["id"])

    parent_resp = _request_with_backoff(
        "POST",
        f"{GRAPH_API_BASE}/{ig_user_id}/media",
        data={
            "media_type": "CAROUSEL",
            "children": ",".join(child_ids),
            "caption": caption[:2200],
            "access_token": token,
        },
    )
    if parent_resp.status_code >= 400:
        raise RuntimeError(f"IG carousel container failed ({parent_resp.status_code}): {parent_resp.text}")
    creation_id = parent_resp.json()["id"]

    # Poll until container finishes processing
    for _ in range(15):
        st = _request_with_backoff(
            "GET",
            f"{GRAPH_API_BASE}/{creation_id}",
            params={"fields": "status_code", "access_token": token},
        )
        status_code = st.json().get("status_code")
        if status_code == "FINISHED":
            break
        if status_code == "ERROR":
            return {"status": "error", "carousel_container_id": creation_id, "child_container_ids": child_ids}
        time.sleep(3)

    pub_resp = _request_with_backoff(
        "POST",
        f"{GRAPH_API_BASE}/{ig_user_id}/media_publish",
        data={"creation_id": creation_id, "access_token": token},
    )
    if pub_resp.status_code >= 400:
        raise RuntimeError(f"IG media_publish failed ({pub_resp.status_code}): {pub_resp.text}")
    return {
        "status": "published",
        "child_container_ids": child_ids,
        "carousel_container_id": creation_id,
        "post_id": pub_resp.json().get("id"),
    }


def _get_x_oauth2_token(force_refresh: bool = False) -> str | None:
    """Return X OAuth 2.0 user access token; only rotate refresh token when force_refresh=True."""
    access_token = os.getenv("X_OAUTH2_ACCESS_TOKEN", "").strip()
    if access_token and not force_refresh:
        return access_token

    refresh_token = os.getenv("X_OAUTH2_REFRESH_TOKEN", "").strip()
    client_id = os.getenv("X_CLIENT_ID", "").strip()
    client_secret = os.getenv("X_CLIENT_SECRET", "").strip()

    if refresh_token and client_id:
        try:
            auth = (client_id, client_secret) if client_secret else None
            resp = requests.post(
                "https://api.x.com/2/oauth2/token",
                auth=auth,
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": refresh_token,
                    "client_id": client_id,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=15,
            )
            if resp.status_code == 200:
                data = resp.json()
                new_tok = data.get("access_token")
                new_ref = data.get("refresh_token")
                if new_tok:
                    os.environ["X_OAUTH2_ACCESS_TOKEN"] = new_tok
                if new_ref:
                    os.environ["X_OAUTH2_REFRESH_TOKEN"] = new_ref
                # Persist rotated tokens to local .env when present
                env_path = ROOT / ".env"
                if env_path.exists() and (new_tok or new_ref):
                    updated = []
                    for line in env_path.read_text(encoding="utf-8").splitlines():
                        if new_tok and line.startswith("X_OAUTH2_ACCESS_TOKEN="):
                            updated.append(f"X_OAUTH2_ACCESS_TOKEN={new_tok}")
                        elif new_ref and line.startswith("X_OAUTH2_REFRESH_TOKEN="):
                            updated.append(f"X_OAUTH2_REFRESH_TOKEN={new_ref}")
                        else:
                            updated.append(line)
                    env_path.write_text("\n".join(updated) + "\n", encoding="utf-8")
                if new_tok:
                    return new_tok
        except Exception as exc:
            print(f"[WARN] X OAuth 2.0 refresh failed: {exc}")

    return access_token or None


def publish_x_post(lead_text: str, reply_text: str | None = None, lead_media_url: str | None = None) -> dict:
    """Publish a breaking tweet (+ optional summary reply) via X API v2 (OAuth 2.0 or OAuth 1.0a)."""
    oauth2_tok = _get_x_oauth2_token(force_refresh=False)
    if oauth2_tok:
        headers = {"Authorization": f"Bearer {oauth2_tok}", "Content-Type": "application/json"}
        resp = _request_with_backoff("POST", "https://api.x.com/2/tweets", headers=headers, json={"text": lead_text[:280]})
        if resp.status_code == 401:
            refreshed = _get_x_oauth2_token(force_refresh=True)
            if refreshed and refreshed != oauth2_tok:
                headers = {"Authorization": f"Bearer {refreshed}", "Content-Type": "application/json"}
                resp = _request_with_backoff("POST", "https://api.x.com/2/tweets", headers=headers, json={"text": lead_text[:280]})
        if resp.status_code >= 400:
            raise RuntimeError(f"X OAuth2 tweet failed ({resp.status_code}): {resp.text}")
        post_id = (resp.json().get("data") or {}).get("id")
        reply_post_id = None
        if post_id and reply_text:
            try:
                r2 = _request_with_backoff(
                    "POST",
                    "https://api.x.com/2/tweets",
                    headers=headers,
                    json={"text": reply_text[:280], "reply": {"in_reply_to_tweet_id": post_id}},
                )
                if r2.status_code < 300:
                    reply_post_id = (r2.json().get("data") or {}).get("id")
            except Exception as exc:
                print(f"[WARN] X reply tweet skipped: {exc}")
        return {"status": "published", "post_id": post_id, "reply_post_id": reply_post_id}

    # Legacy OAuth 1.0a fallback for older apps (created before Dec 1, 2026)
    api_key = os.getenv("X_API_KEY", "").strip()
    api_secret = os.getenv("X_API_SECRET", "").strip()
    access_token = os.getenv("X_ACCESS_TOKEN", "").strip()
    access_secret = os.getenv("X_ACCESS_SECRET", "").strip()
    if not all((api_key, api_secret, access_token, access_secret)):
        return {"status": "skipped_missing_credentials", "post_id": None}

    try:
        from requests_oauthlib import OAuth1  # type: ignore
    except ImportError:
        return {"status": "skipped_missing_requests_oauthlib", "post_id": None}

    auth = OAuth1(api_key, api_secret, access_token, access_secret)
    tweet_body: dict = {"text": lead_text[:280]}

    # Upload Slide 1 PNG from Cloudinary (if present) for higher engagement
    if lead_media_url and lead_media_url.startswith("http"):
        try:
            img_bytes = requests.get(lead_media_url, timeout=15).content
            up = requests.post(
                "https://upload.twitter.com/1.1/media/upload.json",
                auth=auth,
                files={"media": img_bytes},
                timeout=20,
            )
            if up.status_code < 300 and up.json().get("media_id_string"):
                tweet_body["media"] = {"media_ids": [up.json()["media_id_string"]]}
        except Exception as exc:
            print(f"[WARN] X media upload skipped: {exc}")

    resp = _request_with_backoff(
        "POST",
        "https://api.twitter.com/2/tweets",
        auth=auth,
        json=tweet_body,
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"X tweet failed ({resp.status_code}): {resp.text}")

    post_id = (resp.json().get("data") or {}).get("id")
    reply_post_id = None

    if post_id and reply_text:
        try:
            r2 = _request_with_backoff(
                "POST",
                "https://api.twitter.com/2/tweets",
                auth=auth,
                json={"text": reply_text[:280], "reply": {"in_reply_to_tweet_id": post_id}},
            )
            if r2.status_code < 300:
                reply_post_id = (r2.json().get("data") or {}).get("id")
        except Exception as exc:
            print(f"[WARN] X reply tweet skipped: {exc}")

    return {"status": "published", "post_id": post_id, "reply_post_id": reply_post_id}


def publish_facebook_page_post(image_url: str | None, caption: str) -> dict:
    """Publish Slide 1 + caption to the linked Zapwire Facebook Page via Graph API."""
    page_id = os.getenv("FB_PAGE_ID", "1466141816589328").strip()
    user_token = os.getenv("FB_PAGE_ACCESS_TOKEN", "").strip() or os.getenv("IG_ACCESS_TOKEN", "").strip()
    if not page_id or not user_token:
        return {"status": "skipped_missing_credentials", "post_id": None}

    try:
        # Derive page access token if a user token is supplied
        page_token = user_token
        if not os.getenv("FB_PAGE_ACCESS_TOKEN", "").strip():
            pt_resp = _request_with_backoff(
                "GET",
                f"{GRAPH_API_BASE}/{page_id}",
                params={"fields": "access_token", "access_token": user_token},
            )
            if pt_resp.status_code == 200 and pt_resp.json().get("access_token"):
                page_token = pt_resp.json()["access_token"]

        if image_url and image_url.startswith("http"):
            r = _request_with_backoff(
                "POST",
                f"{GRAPH_API_BASE}/{page_id}/photos",
                data={"url": image_url, "caption": caption[:2200], "access_token": page_token},
            )
        else:
            r = _request_with_backoff(
                "POST",
                f"{GRAPH_API_BASE}/{page_id}/feed",
                data={"message": caption[:2200], "access_token": page_token},
            )

        if r.status_code >= 400:
            print(f"[WARN] Facebook Page post skipped ({r.status_code}): {r.text}")
            return {"status": f"error_{r.status_code}", "post_id": None, "detail": r.text}
        return {"status": "published", "post_id": r.json().get("post_id") or r.json().get("id")}
    except Exception as exc:
        print(f"[WARN] Facebook Page post failed: {exc}")
        return {"status": "failed", "post_id": None, "detail": str(exc)}


def count_recent_live_publishes(hours: int = 24, log_path: Path = PUBLISH_LOG_PATH) -> int:
    """Count successful live Instagram publishes in the last `hours` rolling window."""
    if not log_path.exists():
        return 0
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    count = 0
    for ln in log_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        ln = ln.strip()
        if not ln:
            continue
        try:
            rec = json.loads(ln)
            if rec.get("dry_run") or rec.get("instagram_status") != "published":
                continue
            ts = datetime.fromisoformat(str(rec.get("logged_at", "")).replace("Z", "+00:00"))
            if ts >= cutoff:
                count += 1
        except Exception:
            continue
    return count


def append_publish_log(record: dict, log_path: Path = PUBLISH_LOG_PATH) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\n")


def dispatch_story(
    story: dict,
    media: dict,
    slide_paths: list[str],
    dry_run: bool = True,
    viral_copy: dict | None = None,
) -> dict:
    """Dispatch story (mocked when dry_run=True) and append audit record to publish_log.jsonl."""
    enable_x = os.getenv("ENABLE_X_PUBLISH", "false").lower() in {"1", "true", "yes"}
    enable_fb = os.getenv("ENABLE_FB_PUBLISH", "true").lower() in {"1", "true", "yes"}
    payload = build_dispatch_payload(story, media, slide_paths, dry_run=dry_run, viral_copy=viral_copy)

    if not enable_x:
        payload["x"]["enabled"] = False
        payload["x"]["status"] = "disabled"

    fb_res: dict = {"status": "mocked_dry_run" if dry_run else "disabled", "post_id": None}

    if not dry_run:
        ig_res = publish_instagram_carousel(slide_paths, payload["instagram"]["caption"])
        payload["instagram"].update(ig_res)
        if enable_fb:
            lead_img = slide_paths[0] if slide_paths else None
            fb_res = publish_facebook_page_post(lead_img, payload["instagram"]["caption"])
        if enable_x:
            x_res = publish_x_post(
                payload["x"]["lead_text"],
                payload["x"]["reply_text"],
                lead_media_url=payload["x"].get("lead_media_url"),
            )
            payload["x"].update(x_res)
        payload["timestamps"]["published_at"] = _utc_now()

    log_entry = {
        "story_id": story["story_id"],
        "dry_run": dry_run,
        "action": "publish",
        "style_variant": (viral_copy or {}).get("style_variant"),
        "hashtags": payload["instagram"]["hashtags"],
        "source_name": story.get("source_name"),
        "source_url": story.get("source_url"),
        "image_source_tier": media.get("image_source_tier"),
        "credit_text": media.get("credit_text"),
        "fallback_used": media.get("fallback_used"),
        "rendered_slides": slide_paths,
        "instagram_status": payload["instagram"]["status"],
        "instagram_post_id": payload["instagram"].get("post_id"),
        "facebook_status": fb_res.get("status"),
        "facebook_post_id": fb_res.get("post_id"),
        "x_status": payload["x"]["status"],
        "x_post_id": payload["x"].get("post_id"),
        "logged_at": _utc_now(),
        "status": "dry_run_ok" if dry_run else payload["instagram"]["status"],
    }
    append_publish_log(log_entry)
    return log_entry


def retract(story_id: str, reason: str, log_path: Path = PUBLISH_LOG_PATH) -> dict:
    """Append a retraction audit record for a published story_id."""
    record = {
        "story_id": story_id,
        "action": "retract",
        "retraction_reason": reason,
        "logged_at": _utc_now(),
        "status": "retraction_logged_stub",
    }
    append_publish_log(record, log_path=log_path)
    return record
