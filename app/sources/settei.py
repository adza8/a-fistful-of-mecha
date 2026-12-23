"""Settei Dreams (setteidreams.net) — scanned anime production design sheets.

Galleries are per *series* and the sheets aren't named (001.png, 002.png...), so
this source is searched with the optional "Series" field, not the item name. It
returns the series' whole gallery as thumbnails; the full sheets (often 3500px
PNGs) are only downloaded for the ones you select and save.

Series list: /settei (one table row per series; Patreon-only rows have no link)
Gallery:     /settei/<series>/  links index.php?pic=NNN.png, thumbs index.php?thumb=NNN.png,
             full file /settei/<series>/NNN.png
"""
from __future__ import annotations

import json
import re
import time
from urllib.parse import urljoin

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from .. import net
from ..config import CACHE_DIR
from . import match
from .base import Adapter, ImageHit

BASE = "https://setteidreams.net"
LIST_FILE = CACHE_DIR / "settei_series.json"


def parse_series_list(html: str) -> list[tuple[str, str]]:
    out = []
    for a in HTMLParser(html).css('a[href*="/settei/"]'):
        href = a.attributes.get("href") or ""
        title = a.text(strip=True)
        if title and re.search(r"/settei/[^/]+/?$", href):
            out.append((title, urljoin(BASE + "/", href).rstrip("/") + "/"))
    return list(dict.fromkeys(out))


def parse_gallery(html: str, series_url: str) -> list[tuple[str, str]]:
    """-> [(full_url, thumb_url)]"""
    out = []
    for a in HTMLParser(html).css('a[href*="pic="]'):
        m = re.search(r"pic=([^&\"']+\.(?:png|jpe?g|webp))", a.attributes.get("href") or "", re.I)
        if m:
            name = m.group(1)
            out.append((series_url + name, series_url + "index.php?thumb=" + name))
    return list(dict.fromkeys(out))


async def series_list() -> list[tuple[str, str]]:
    if LIST_FILE.exists() and time.time() - LIST_FILE.stat().st_mtime < 3 * 86400:
        try:
            return [tuple(x) for x in json.loads(LIST_FILE.read_text(encoding="utf-8"))]
        except (ValueError, OSError):
            pass
    items = parse_series_list(await net.get_text(BASE + "/settei/"))
    if items:
        LIST_FILE.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    return items


class SetteiDreams(Adapter):
    name = "settei"
    label = "Settei Dreams"
    kind = "images"
    toggle = "design"
    phase = 2
    supports_jp = False
    query_field = "series"
    max_results = 400

    async def search(self, query: str, lang: str, **opts) -> list[ImageHit]:
        catalogue = await series_list()
        names = [query]
        # English names ("The 08th MS Team") -> romaji ("Kidou Senshi Gundam: Dai 08 MS Shotai") via AniList.
        if max((match.series_score(query, t) for t, _u in catalogue), default=0) < 0.99:
            try:
                from ..jpname import anilist
                for a in (await anilist(query))[:3]:
                    names += [n for n in [a.get("romaji"), a.get("english"), *a.get("synonyms", [])] if n]
            except Exception:
                pass
        # Best match first; on a tie the plainest (shortest) title, i.e. the main series.
        scored = sorted(((max(match.series_score(n, t) for n in names), t, u) for t, u in catalogue),
                        key=lambda x: (-x[0], len(x[1])))
        best = [x for x in scored if x[0] >= 0.99][:3] or [x for x in scored if x[0] >= 0.66][:2]
        hits: list[ImageHit] = []
        for _s, title, url in best:
            for full, thumb in parse_gallery(await net.get_text(url), url):
                hits.append(ImageHit(url=full, source=self.name, page_url=url, title=f"{title} — {full.rsplit('/', 1)[-1]}",
                                     thumb=thumb, lazy=True))
        return hits
