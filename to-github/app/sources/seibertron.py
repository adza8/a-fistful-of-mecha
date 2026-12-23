"""Seibertron toy galleries (seibertron.com): ~4,500 Transformers galleries, often 100-300
photos each (official stock + in-hand, every angle).

robots.txt disallows /search/ and /search.php (and asks for a 1 s crawl delay, which the
default per-host pace already keeps). The gallery list itself takes a name filter and is allowed:
  /toys/index.php?f_name=<character>&f_start=<0,60,...>  -> /transformers/toys/gallery/<line>/<slug>/<id>/
  gallery pages /<id>/, /<id>/2/ ...; thumbnails /images/toys/files/<series>/r_<file>.jpg,
  the full photo is the same path without "r_".
"""
from __future__ import annotations

import asyncio
import html as htmllib
import re

from .. import franchise, net
from ..config import SETTINGS
from . import match, tfwiki
from .base import Adapter, ImageHit

BASE = "https://www.seibertron.com"
GALLERY = re.compile(r'<a[^>]+href="(/transformers/toys/gallery/([a-z0-9\-]+)/([a-z0-9\-]+)/(\d+)/)"[^>]*>(.*?)</a>',
                     re.I | re.S)
THUMB = re.compile(r"/images/toys/files/(\d+)/r_([^\"'\s<>?]+\.(?:jpe?g|png|webp))", re.I)
COUNTS = re.compile(r"\s*[\d,]+\s+images?\s+[\d,]+\s+views?\s*$", re.I)
MAX_LIST_PAGES = 4
GALLERY_PAGES = 2


def parse_list(page: str) -> list[tuple[str, str]]:
    out: dict[str, str] = {}
    for href, _line, _slug, _gid, inner in GALLERY.findall(page):
        text = htmllib.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", inner))).strip()
        text = COUNTS.sub("", text)
        if len(text) > len(out.get(href, "")):
            out[href] = text
    return [(t, BASE + h) for h, t in out.items() if t]


def gallery_images(page: str) -> list[str]:
    out: list[str] = []
    for series, name in THUMB.findall(page):
        u = f"{BASE}/images/toys/files/{series}/{name}"
        if u not in out:
            out.append(u)
    return out


class Seibertron(Adapter):
    name = "seibertron"
    group = "transformers"
    label = "Seibertron"
    kind = "images"
    phase = 2
    supports_jp = False

    async def search(self, query: str, lang: str, **opts) -> list[ImageHit]:
        if franchise.detect(query, opts.get("japanese"), opts.get("series")) != "transformers":
            return []
        tq = tfwiki.parse_query(query)
        name = " ".join(tq.name)          # the character only: the list filter is a substring match on names
        if not name:
            return []
        listing: list[tuple[str, str]] = []
        # The full name first ("optimus prime"); if no gallery is named that, the longest word ("starscream").
        names = [name] + sorted({w for w in tq.name if len(w) >= 4 and w != name}, key=len, reverse=True)[:1]
        for nm in names:
            for n in range(MAX_LIST_PAGES):
                params = {"f_name": nm}
                if n:
                    params["f_start"] = str(60 * n)
                page = await net.get_text(f"{BASE}/toys/index.php", params=params, cache_s=3 * 86400)
                found = parse_list(page)
                new = [x for x in found if x not in listing]
                listing += new
                if len(found) < 60 or not new:
                    break
            if listing:
                break
        # A line you name (Masterpiece, Studio Series, Legacy...) has to be the gallery's line, and
        # extra name words (ENERGON Starscream, CORONATION Starscream) only when you typed them.
        if tq.lines:
            listing = [(t, u) for t, u in listing if any(all(w in t.lower() for w in l.split()) for l in tq.lines)]
        wanted = set(tq.name)
        def exact_name(title: str) -> int:
            first = re.split(r"\s\(|\s(?:transformers|masterpiece|studio|generations|legacy|g1|energon)\b", title.lower())[0]
            extra = [w for w in re.findall(r"[a-z0-9]+", first) if w not in wanted]
            return len(extra)
        ranked = match.rank(query, listing, limit=12)
        ranked.sort(key=lambda r: (exact_name(r[0]), -r[2]))
        ranked = ranked[: min(3, int(SETTINGS.get("max_products_per_source", 4)))]
        hits: list[ImageHit] = []
        for title, url, _s in ranked:
            for p in range(1, GALLERY_PAGES + 1):
                try:
                    page = await net.get_text(url if p == 1 else f"{url}{p}/", cache_s=14 * 86400)
                except net.FetchError:
                    break
                imgs = gallery_images(page)
                hits += [ImageHit(url=u, source=self.name, page_url=url, title=f"Seibertron: {title}") for u in imgs]
                if f"/{p + 1}/" not in page:
                    break
        return hits
