"""Dalong.net — big build-review galleries (Gunpla, Kotobukiya, Tomy...).

The site has no usable search, but every line has a static English catalogue
page (/reviews/<line>/<line>_cata_e.htm) listing every review as
div.thumb-item > a.thumb-link + span.thumb-name. Those pages are downloaded once
and kept as a local index for a week; queries are matched against it. Kit names
there carry no grade, so the catalogue's grade (HG / MG / RG ...) is prefixed.

Review page: /reviews/<line>/<code>/<code>_p_e.htm, whose links p/<code>_NN.jpg
are the full-size photos.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from urllib.parse import urljoin

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from .. import net
from ..config import CACHE_DIR, SETTINGS
from . import match
from .base import Adapter, ImageHit

BASE = "https://www.dalong.net"
INDEX = f"{BASE}/reviews/index_e.htm"
INDEX_FILE = CACHE_DIR / "dalong_index.json"
MAX_AGE = 6 * 86400
GRADE_BY_DIR = {"mg": "MG", "rg": "RG", "hg": "HG", "pg": "PG", "sd": "SD", "sd2": "SD"}
_lock = asyncio.Lock()


def parse_catalogue(html: str, page_url: str) -> list[tuple[str, str]]:
    m = re.search(r"/reviews/([^/]+)/", page_url)
    grade = GRADE_BY_DIR.get(m.group(1) if m else "", "")
    out = []
    for item in HTMLParser(html).css("div.thumb-item"):
        a = item.css_first("a.thumb-link")
        name = item.css_first(".thumb-name")
        if not a or not a.attributes.get("href"):
            continue
        title = name.text(strip=True) if name else (a.css_first("img").attributes.get("alt", "") if a.css_first("img") else "")
        if grade and not re.match(rf"^{grade}\b", title, re.I):
            title = f"{grade} {title}"
        out.append((title, urljoin(page_url, a.attributes["href"])))
    return out


def parse_review(html: str, page_url: str) -> list[str]:
    urls = []
    for a in HTMLParser(html).css("a[href]"):
        href = a.attributes.get("href") or ""
        if re.search(r"(^|/)p/[^/]+\.(?:jpe?g|png)$", href, re.I):
            u = urljoin(page_url, href)
            if u not in urls:
                urls.append(u)
    num = lambda u: int((re.findall(r"_(\d+)\.\w+$", u) or ["0"])[0])
    return sorted(urls, key=num)


async def load_index() -> list[tuple[str, str]]:
    async with _lock:
        if INDEX_FILE.exists() and time.time() - INDEX_FILE.stat().st_mtime < MAX_AGE:
            try:
                return [tuple(x) for x in json.loads(INDEX_FILE.read_text(encoding="utf-8"))]
            except (ValueError, OSError):
                pass
        home = await net.get_text(INDEX)
        cats = sorted({urljoin(INDEX, a.attributes.get("href", "")) for a in HTMLParser(home).css("a[href]")
                       if a.attributes.get("href", "").endswith("_cata_e.htm")})
        pages = await asyncio.gather(*(net.get_text(u) for u in cats), return_exceptions=True)
        entries: list[tuple[str, str]] = []
        for u, html in zip(cats, pages):
            if not isinstance(html, Exception):
                entries.extend(parse_catalogue(html, u))
        if entries:
            INDEX_FILE.write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")
        return entries


class Dalong(Adapter):
    name = "dalong"
    group = "gundam"
    label = "Dalong"
    kind = "images"
    phase = 2
    supports_jp = False

    async def search(self, query: str, lang: str, **opts) -> list[ImageHit]:
        index = await load_index()
        ranked = match.rank(query, index, limit=int(SETTINGS.get("max_products_per_source", 4)))
        if ranked and ranked[0][2] >= 0.6:
            ranked = [r for r in ranked if r[2] >= 0.6]      # exact grade found: drop other grades
        hits: list[ImageHit] = []
        for title, url, _s in ranked:
            try:
                hits += [ImageHit(url=u, source=self.name, page_url=url, title=title)
                         for u in parse_review(await net.get_text(url), url)]
            except Exception:
                continue
        return hits
