"""Pre-launch readiness checklist for Zapwire Carousel Lab (never prints secret values)."""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
SEEN_PATH = DATA_DIR / "seen_stories.json"
LOG_PATH = DATA_DIR / "publish_log.jsonl"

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


def _status_line(level: str, label: str, detail: str = "") -> None:
    suffix = f" — {detail}" if detail else ""
    print(f"[{level:<7}] {label}{suffix}")


def check_packages() -> bool:
    print("\n== Python Packages ==")
    required = {
        "requests": "requests",
        "PIL": "pillow",
        "playwright": "playwright",
    }
    optional = {
        "feedparser": "feedparser",
        "bs4": "beautifulsoup4",
        "dotenv": "python-dotenv",
        "requests_oauthlib": "requests-oauthlib",
    }
    ok = True
    for mod, pkg in required.items():
        if importlib.util.find_spec(mod):
            _status_line("PASS", pkg)
        else:
            _status_line("MISSING", pkg, "required")
            ok = False
    for mod, pkg in optional.items():
        if importlib.util.find_spec(mod):
            _status_line("PASS", pkg)
        else:
            _status_line("WARN", pkg, "optional / recommended before live")
    return ok


def check_env_group(title: str, keys: list[str], required_for_live: bool = True) -> None:
    print(f"\n== Env: {title} ==")
    for key in keys:
        present = bool(os.getenv(key, "").strip())
        if present:
            _status_line("PASS", key, "set")
        else:
            _status_line("MISSING" if required_for_live else "WARN", key, "not set")


def check_playwright() -> bool:
    print("\n== Playwright Browser ==")
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            for label, kwargs in (("default", {}), ("chrome", {"channel": "chrome"}), ("msedge", {"channel": "msedge"})):
                try:
                    b = p.chromium.launch(**kwargs)
                    b.close()
                    _status_line("PASS", f"chromium ({label})", "launch succeeded")
                    return True
                except Exception:
                    continue
    except Exception as exc:
        _status_line("MISSING", "playwright", str(exc))
        return False
    _status_line("MISSING", "playwright browser", "run: playwright install chromium")
    return False


def check_data_files() -> bool:
    print("\n== Data Files ==")
    ok = True
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if SEEN_PATH.exists():
        try:
            data = json.loads(SEEN_PATH.read_text(encoding="utf-8"))
            if isinstance(data, list):
                _status_line("PASS", "data/seen_stories.json", f"{len(data)} entries")
            else:
                _status_line("WARN", "data/seen_stories.json", "expected JSON array")
        except Exception as exc:
            _status_line("MISSING", "data/seen_stories.json", f"invalid JSON: {exc}")
            ok = False
    else:
        _status_line("WARN", "data/seen_stories.json", "missing (will be created on first run)")

    if LOG_PATH.exists():
        try:
            lines = [ln for ln in LOG_PATH.read_text(encoding="utf-8").splitlines() if ln.strip()]
            for idx, ln in enumerate(lines, start=1):
                json.loads(ln)
            _status_line("PASS", "data/publish_log.jsonl", f"{len(lines)} valid lines")
        except Exception as exc:
            _status_line("MISSING", "data/publish_log.jsonl", f"invalid JSONL: {exc}")
            ok = False
    else:
        _status_line("WARN", "data/publish_log.jsonl", "missing (will be created on first run)")

    return ok


def main() -> None:
    print("Zapwire Carousel Lab — Preflight Check")
    dry_run = os.getenv("DRY_RUN", "true")
    _status_line("PASS", "DRY_RUN", f"{dry_run} (safe default is true)")

    pkg_ok = check_packages()
    check_env_group("LLM Summarization (optional)", ["GEMINI_API_KEY", "CLAUDE_API_KEY"], required_for_live=False)
    check_env_group("Image Host (Cloudinary or ImgBB)", ["CLOUDINARY_CLOUD_NAME", "CLOUDINARY_UPLOAD_PRESET", "IMGBB_API_KEY"])
    check_env_group("Instagram Graph API", ["IG_USER_ID", "IG_ACCESS_TOKEN"])
    enable_x = os.getenv("ENABLE_X_PUBLISH", "false").lower() in {"1", "true", "yes"}
    if enable_x:
        check_env_group("X / Twitter API v2", ["X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_SECRET"])
    else:
        print("\n== Env: X / Twitter API v2 ==")
        _status_line("PASS", "ENABLE_X_PUBLISH", "false (Instagram-only mode)")
    pw_ok = check_playwright()
    data_ok = check_data_files()

    print("\n== Summary ==")
    if pkg_ok and pw_ok and data_ok:
        _status_line("PASS", "Dry-run pipeline", "READY")
    else:
        _status_line("MISSING", "Dry-run pipeline", "fix MISSING items above")


if __name__ == "__main__":
    main()
