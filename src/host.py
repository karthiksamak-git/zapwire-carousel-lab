"""Public HTTPS image hosting adapter for Instagram Graph API carousel uploads."""

from __future__ import annotations

import base64
import os
from pathlib import Path

import requests


def _upload_cloudinary(png_path: Path, cloud_name: str, upload_preset: str, story_id: str) -> str:
    url = f"https://api.cloudinary.com/v1_1/{cloud_name}/image/upload"
    with png_path.open("rb") as fh:
        resp = requests.post(
            url,
            data={"upload_preset": upload_preset, "folder": f"zapwire/{story_id}"},
            files={"file": (png_path.name, fh, "image/png")},
            timeout=30,
        )
    resp.raise_for_status()
    return resp.json()["secure_url"]


def _upload_imgbb(png_path: Path, api_key: str) -> str:
    encoded = base64.b64encode(png_path.read_bytes()).decode("ascii")
    resp = requests.post(
        "https://api.imgbb.com/1/upload",
        data={"key": api_key, "image": encoded, "name": png_path.stem},
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()["data"]["url"]


def upload_slides(png_paths: list[str], story_id: str, dry_run: bool | None = None) -> list[str]:
    """Upload 6 local PNG slides and return 6 public HTTPS URLs.

    In DRY_RUN mode, returns deterministic mock HTTPS URLs without making network calls.
    """
    if not (2 <= len(png_paths) <= 10):
        raise ValueError(f"Instagram carousel requires 2–10 slides, got {len(png_paths)}.")

    is_dry_run = (
        dry_run
        if dry_run is not None
        else os.getenv("DRY_RUN", "true").lower() in {"1", "true", "yes"}
    )
    if is_dry_run:
        mock_urls = [
            f"https://mock-cdn.zapwire.local/{story_id}/{Path(p).name}"
            for p in png_paths
        ]
        print(f"[HOST]       DRY_RUN=true — returning {len(mock_urls)} mock HTTPS URLs (no upload).")
        return mock_urls

    cloud_name = os.getenv("CLOUDINARY_CLOUD_NAME", "").strip()
    upload_preset = os.getenv("CLOUDINARY_UPLOAD_PRESET", "").strip()
    if cloud_name and upload_preset:
        print(f"[HOST]       Uploading {len(png_paths)} slides to Cloudinary ({cloud_name})...")
        return [_upload_cloudinary(Path(p), cloud_name, upload_preset, story_id) for p in png_paths]

    imgbb_key = os.getenv("IMGBB_API_KEY", "").strip()
    if imgbb_key:
        print(f"[HOST]       Uploading {len(png_paths)} slides to ImgBB...")
        return [_upload_imgbb(Path(p), imgbb_key) for p in png_paths]

    raise RuntimeError(
        "No live image host configured. Set CLOUDINARY_CLOUD_NAME + CLOUDINARY_UPLOAD_PRESET "
        "or IMGBB_API_KEY in .env (or run with DRY_RUN=true)."
    )
