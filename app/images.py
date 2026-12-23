"""Fetch full-resolution images into the cache, measure and perceptually hash
them, and copy chosen ones into the archive."""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import time
from pathlib import Path

from urllib.parse import quote

import imagehash
from PIL import Image

from . import db, net, naming
from .config import CACHE_DIR, LOG_DIR


def ascii_url(u: str) -> str:
    """HTTP headers must be ASCII: percent-encode page URLs like
    'https://gunpla.fandom.com/wiki/EG (2020) RX-93 ν Gundam' before using them as Referer."""
    return quote(u, safe=":/?&=%#+,;@!$'()*~[]")


def log_fetch_error(url: str, err: str) -> None:
    try:
        with (LOG_DIR / "fetch_errors.log").open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}\t{err}\t{url}\n")
    except OSError:
        pass

Image.MAX_IMAGE_PIXELS = 200_000_000   # big official renders are fine; still guards decompression bombs

_EXT = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp", "GIF": "gif", "BMP": "bmp", "TIFF": "tif", "AVIF": "avif"}


def canonical(url: str) -> str:
    """Signed CDN links (Bandai) expire; the part before '?' is the stable identity."""
    return url.split("?", 1)[0] if "Signature=" in url else url


def key_for(url: str) -> str:
    return hashlib.sha1(url.encode("utf-8")).hexdigest()[:24]


def _meta_path(key: str) -> Path:
    return CACHE_DIR / f"{key}.json"


def cached_meta(key: str) -> dict | None:
    p = _meta_path(key)
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None
    return None


def _analyse(data: bytes):
    """-> (ext, width, height, phash hex, thumbnail PIL image)"""
    with Image.open(io.BytesIO(data)) as im:
        fmt = im.format or "JPEG"
        w, h = im.size
        im.seek(0)
        rgb = im.convert("RGB")
        ph = str(imagehash.phash(rgb))
        thumb = rgb.copy()
        thumb.thumbnail((420, 420))
    return _EXT.get(fmt, "jpg"), w, h, ph, thumb


async def fetch(url: str, referer: str | None = None) -> dict:
    """Download (once) and describe an image. Returns metadata incl. cache key."""
    key = key_for(url)
    meta = cached_meta(key)
    if meta and (CACHE_DIR / meta["file"]).exists():
        return meta
    headers = {"Accept": "image/avif,image/webp,image/*,*/*;q=0.8"}
    if referer:
        headers["Referer"] = ascii_url(referer)
    r = await net.get(ascii_url(url), headers=headers)
    ctype = r.headers.get("content-type", "")
    if "text/html" in ctype:
        raise net.FetchError(f"got a web page instead of an image (HTTP {r.status_code})")
    data = r.content
    ext, w, h, ph, thumb = await asyncio.to_thread(_analyse, data)
    fname = f"{key}.{ext}"
    (CACHE_DIR / fname).write_bytes(data)
    thumb.save(CACHE_DIR / f"{key}.thumb.jpg", "JPEG", quality=82)
    meta = {"key": key, "url": url, "file": fname, "ext": ext, "width": w, "height": h,
            "phash": ph, "bytes": len(data), "fetched": time.time()}
    _meta_path(key).write_text(json.dumps(meta), encoding="utf-8")
    return meta


def save_to_archive(key: str, *, category: str, shortname: str, variant: str | None,
                    source: str, page_url: str | None, item_id: int | None) -> dict:
    meta = cached_meta(key)
    if not meta:
        raise FileNotFoundError("image not in cache any more; run the search again")
    src = CACHE_DIR / meta["file"]
    label = naming.SOURCE_LABELS.get(source, source)
    dest = naming.place_file(src, category, shortname, variant, label, meta["ext"])
    url = canonical(meta["url"])
    db.log_file(path=str(dest), category=category, item_id=item_id, kind="image", source=source,
                source_url=url, page_url=page_url, width=meta["width"], height=meta["height"],
                phash=meta["phash"], bytes=meta["bytes"])
    return {"path": str(dest), "name": dest.name}


def prune_cache(max_age_days: float = 7) -> int:
    cutoff = time.time() - max_age_days * 86400
    n = 0
    old_pages = time.time() - 15 * 86400          # saved shop pages (net.get_text cache_s)
    for p in list(CACHE_DIR.glob("*")) + list(CACHE_DIR.glob("http/*")):
        try:
            if p.is_file() and p.stat().st_mtime < (old_pages if p.parent.name == "http" else cutoff):
                p.unlink()
                n += 1
        except OSError:
            pass
    return n
