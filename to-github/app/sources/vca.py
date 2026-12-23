"""VCA Gundam (vcagundam.com, a Bangkok shop on LnwShop): server-rendered.

Search:  https://www.vcagundam.com/search?q=<words>  -> div.productArea a.gadgetThumbnail
Product: gallery img.productImage + photos inside table.productDescription.
Images live on *.lnwfile.com; ".../_resize/W/H/..." -> ".../_raw/..." is the original.
"""
from __future__ import annotations

import asyncio
import re
from urllib.parse import urljoin

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from .. import net
from ..config import SETTINGS
from . import match
from .base import Adapter, ImageHit

BASE = "https://www.vcagundam.com"


def to_raw(u: str) -> str:
    return re.sub(r"/_resize/\d+/\d+/", "/_raw/", u)


def parse_search(html: str) -> list[tuple[str, str]]:
    tree = HTMLParser(html)
    out = []
    for a in tree.css("div.productArea a.gadgetThumbnail"):
        href = a.attributes.get("href") or ""
        if "/product/" in href:
            title = a.attributes.get("title") or ""
            title = title.replace("♦️", " ").replace("♦", " ")
            out.append((title, urljoin(BASE, href)))
    return out


def parse_item(html: str) -> list[str]:
    tree = HTMLParser(html)
    urls: list[str] = []
    for img in tree.css("img.productImage, table.productDescription img"):
        for attr in ("data-src", "src"):
            u = img.attributes.get(attr)
            if u and "lnwfile.com" in u:
                u = to_raw(u)
                if u not in urls:
                    urls.append(u)
                break
    return urls


class VCA(Adapter):
    name = "vca"
    group = "gundam"
    label = "VCA Gundam"
    kind = "images"
    phase = 2
    supports_jp = False

    async def search(self, query: str, lang: str, **opts) -> list[ImageHit]:

        async def fetch(q: str):
            return parse_search(await net.get_text(f"{BASE}/search", params={"q": q}, cache_s=12 * 3600))

        products = await match.gather(query, fetch, int(SETTINGS.get("max_products_per_source", 4)))
        if not products:
            return []

        async def one(title, url, _s):
            return [ImageHit(url=u, source=self.name, page_url=url, title=title)
                    for u in parse_item(await net.get_text(url, cache_s=14 * 86400))]

        results = await asyncio.gather(*(one(*p) for p in products), return_exceptions=True)
        hits = [h for r in results if not isinstance(r, Exception) for h in r]
        errs = [str(r) for r in results if isinstance(r, Exception)]
        if not hits and errs:
            raise net.FetchError("; ".join(errs))
        return hits
