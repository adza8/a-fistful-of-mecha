"""Paths and user-editable settings.

The archive root defaults to C:\\Archive and can be overridden with the
ARCHIVE_ROOT environment variable (run.bat sets it). Everything the tool
keeps for itself lives in <root>/.archiver, which is excluded from Syncthing.
"""
from __future__ import annotations

import json
import os
import sys
from copy import deepcopy
from pathlib import Path

ARCHIVE_ROOT = Path(os.environ.get("ARCHIVE_ROOT", r"C:\Archive" if sys.platform == "win32" else "~/Archive")).expanduser()
DATA_DIR = ARCHIVE_ROOT / ".archiver"
DB_PATH = DATA_DIR / "archiver.sqlite3"
CACHE_DIR = DATA_DIR / "cache"        # full-res images fetched during a search
TMP_DIR = DATA_DIR / "tmp"            # partial video downloads (never synced)
LOG_DIR = DATA_DIR / "logs"
CONFIG_PATH = DATA_DIR / "config.json"

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36"
)

DEFAULTS: dict = {
    "user_agent": BROWSER_UA,
    "request_timeout_s": 20,
    "min_interval_per_host_s": 1.0,    # politeness: at most ~1 request/second per site
    "max_concurrency_per_host": 2,
    "max_images_per_source": 40,
    "max_products_per_source": 4,      # product pages opened per shop search
    "bandai_max_pages": 8,             # Bandai results pages read per search (8 items each)
    "video_max_height": 1080,
    "dedupe_hamming_threshold": 6,     # phash distance at or below this = same picture
    "pbandai_region": "us",            # p-bandai.com/<region>; p-bandai.jp blocks non-Japan visitors
    # Franchise wikis searched by the "Fandom wikis" source (anime stills, line art, design pages).
    "franchise_wikis": ["gundam.fandom.com", "patlabor.fandom.com", "macross.fandom.com",
                        "mazinger.fandom.com", "gurrenlagann.fandom.com", "evangelion.fandom.com",
                        "zoids.fandom.com", "superrobotwars.fandom.com"],
    "youtube": {
        "results_per_query": 15,
        # {q} is replaced with the English or Japanese name.
        "review_queries_en": ["{q} review", "{q}"],
        "review_queries_jp": ["{q} レビュー", "{q}"],
        "anime_queries_en": ["{q} fight scene", "{q} anime scenes compilation"],
        "anime_queries_jp": ["{q} 戦闘シーン", "{q} MAD"],
    },
    "sponsorblock_categories": ["sponsor", "selfpromo", "intro", "outro", "interaction"],
    "disabled_sources": [],
}


def _merge(base: dict, override: dict) -> dict:
    out = deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def ensure_dirs() -> None:
    for d in (ARCHIVE_ROOT, DATA_DIR, CACHE_DIR, TMP_DIR, LOG_DIR):
        d.mkdir(parents=True, exist_ok=True)
    ensure_stignore()


def ensure_stignore() -> None:
    """Make Syncthing skip the tool's private folder."""
    path = ARCHIVE_ROOT / ".stignore"
    line = "/.archiver"
    existing = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    if line not in (s.strip() for s in existing):
        with path.open("a", encoding="utf-8") as f:
            if existing and existing[-1].strip():
                f.write("\n")
            f.write("// A Fistful of Mecha: private database, cache and temp files\n")
            f.write(line + "\n")


def load_settings() -> dict:
    ensure_dirs()
    user: dict = {}
    if CONFIG_PATH.exists():
        try:
            user = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            user = {}
    merged = _merge(DEFAULTS, user)
    if not CONFIG_PATH.exists():
        CONFIG_PATH.write_text(json.dumps(DEFAULTS, indent=2, ensure_ascii=False), encoding="utf-8")
    return merged


def save_settings(new: dict) -> dict:
    ensure_dirs()
    CONFIG_PATH.write_text(json.dumps(new, indent=2, ensure_ascii=False), encoding="utf-8")
    global SETTINGS
    SETTINGS = _merge(DEFAULTS, new)
    return SETTINGS


SETTINGS: dict = load_settings()
