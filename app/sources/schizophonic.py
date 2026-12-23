"""Schizophonic9 (ガンプラの山を崩せ) — very thorough photo reviews (Gunpla, Robot
Damashii, Moderoid, 30MM...), on a static site with no search or feed.

The site keeps complete review lists: /re5/re2008.html ... /re5/re2018.html,
the yearly update logs (kako_2025.html, kako2022.html, re8/kako2023.html...) and
the front page. Each entry is a link followed by the Japanese kit name up to the
next <br>. Those pages are crawled once and kept as a local index for a week.
Index titles are the Japanese name plus the page's romanised slug
(robot_charszaku -> "robot charszaku"), so English and Japanese queries both match.

Review pages (/reN/<slug>.html) show their photos as <slug>NNN.jpg; older entries
point at the author's FC2 blog, whose photos are on blog-imgs-*.fc2.com.
"""
from __future__ import annotations

import asyncio
import html as htmllib
import json
import re
import time
from urllib.parse import urljoin

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from .. import net
from ..config import CACHE_DIR, SETTINGS
from . import match
from .base import Adapter, ImageHit

BASE = "https://schizophonic9.com/"
INDEX_FILE = CACHE_DIR / "schizophonic9_index.json"
MAX_AGE = 6 * 86400
SEED_PAGES = ["", "kako_2025.html", "kako_2024.html", "re8/kako2023.html", "kako2022.html", "kako2021.html",
              "re7/kako2020.html", "kako2019.html", "re5/re2018.html", "re5/re2016.html", "re5/re2014.html",
              "re5/re2012.html", "re5/re2008.html", "re5/finish.html"]
LIST_PAGE = re.compile(r"(?:kako[_\d]*|re20\d\d|finish)\.html$")
REVIEW = re.compile(r"^https?://(?:schizophonic9\.com/(?:re\d+/)?[^/]+\.html|schizophonic9\.blog\d*\.fc2\.com/blog-entry-\d+\.html)$")
ENTRY = re.compile(r'<a\s[^>]*href="([^"]+)"([^>]*)>(.*?)</a>\s*([^<]*)', re.I | re.S)
_lock = asyncio.Lock()


def _text(s: str) -> str:
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def parse_list(html: str, page_url: str) -> tuple[list[tuple[str, str]], list[str]]:
    """-> (entries [(title, url)], further list pages)"""
    entries, more = [], []
    for href, attrs, inner, after in ENTRY.findall(html):
        url = urljoin(page_url, href.strip())
        if LIST_PAGE.search(url) and "schizophonic9.com" in url:
            more.append(url)
            continue
        if not REVIEW.match(url) or LIST_PAGE.search(url):
            continue
        t = re.search(r'title="([^"]+)"', attrs)
        title = _text(inner) or (htmllib.unescape(t.group(1)) if t else "") or _text(after)
        slug = re.search(r"/([^/]+)\.html$", url).group(1)
        if not slug.startswith("blog-entry"):
            title = f"{title} [{slug.replace('_', ' ')}]".strip()
        if title:
            entries.append((title, url))
    return entries, more


def parse_review(html: str, page_url: str) -> list[str]:
    tree = HTMLParser(html)
    slug = re.search(r"/([^/]+)\.html$", page_url).group(1)
    blog = "fc2.com/blog-entry" in page_url
    urls: list[str] = []
    for img in tree.css("img"):
        parent = img.parent
        cands = []
        if parent is not None and parent.tag == "a" and re.search(r"\.(?:jpe?g|png)$", parent.attributes.get("href") or "", re.I):
            cands.append(parent.attributes.get("href"))
        cands.append(img.attributes.get("src"))
        for c in cands:
            if not c or not re.search(r"\.(?:jpe?g|png)$", c, re.I):
                continue
            u = urljoin(page_url, c)
            name = u.rsplit("/", 1)[-1].lower()
            if blog:
                ok = "/schizophonic9/" in u
            else:
                ok = name.startswith(slug.lower())
            if ok and u not in urls:
                urls.append(u)
            break
    if not urls and not blog:   # unusual page naming: keep the site's own photos, skip banners/ads
        for img in tree.css("img"):
            u = urljoin(page_url, img.attributes.get("src") or "")
            if re.search(r"\.(?:jpe?g|png)$", u, re.I) and ("schizophonic9" in u) and u not in urls:
                urls.append(u)
    return urls


async def load_index() -> list[tuple[str, str]]:
    async with _lock:
        if INDEX_FILE.exists() and time.time() - INDEX_FILE.stat().st_mtime < MAX_AGE:
            try:
                return [tuple(x) for x in json.loads(INDEX_FILE.read_text(encoding="utf-8"))]
            except (ValueError, OSError):
                pass
        todo = [urljoin(BASE, p) for p in SEED_PAGES]
        seen: set[str] = set()
        best: dict[str, str] = {}
        while todo:
            batch = [u for u in dict.fromkeys(todo) if u not in seen][:8]
            todo = [u for u in todo if u not in seen and u not in batch]
            if not batch:
                break
            seen.update(batch)
            pages = await asyncio.gather(*(net.get_text(u) for u in batch), return_exceptions=True)
            for u, html in zip(batch, pages):
                if isinstance(html, Exception):
                    continue
                entries, more = parse_list(html, u)
                for title, url in entries:
                    if len(title) > len(best.get(url, "")):
                        best[url] = title
                todo += [m for m in more if m not in seen]
        entries = [(t, u) for u, t in best.items()]
        if entries:
            INDEX_FILE.write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")
        return entries


class Schizophonic9(Adapter):
    name = "schizophonic9"
    label = "Schizophonic9"

    kind = "images"
    phase = 2

    async def search(self, query: str, lang: str, **opts) -> list[ImageHit]:
        index = await load_index()
        ranked = match.rank(query, index, limit=int(SETTINGS.get("max_products_per_source", 4)))
        if ranked and ranked[0][2] >= 0.6:
            ranked = [r for r in ranked if r[2] >= 0.6]
        hits: list[ImageHit] = []
        for title, url, _s in ranked:
            try:
                hits += [ImageHit(url=u, source=self.name, page_url=url, title=title)
                         for u in parse_review(await net.get_text(url), url)]
            except Exception:
                continue
        return hits
