"""HobbyLink Japan (hlj.com): server-rendered search + product pages.

Search:  https://www.hlj.com/search/?q=<words>   -> div.search-widget-block cards
Product: https://www.hlj.com/<slug>              -> full-size images under /productimages/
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

BASE = "https://www.hlj.com"
SEARCH_CACHE = 12 * 3600        # HLJ is slow; reuse search pages for half a day
PRODUCT_CACHE = 14 * 86400      # and product pages (photos don't change) for two weeks
IMG_RE = re.compile(r"(?:https?:)?//(?:www\.)?hlj\.com/productimages/[^\"'\s()<>]+?\.(?:jpe?g|png|webp)", re.I)
IMG_REL_RE = re.compile(r"[\"'](/productimages/[^\"'\s()<>]+?\.(?:jpe?g|png|webp))", re.I)


def parse_search(html: str) -> list[tuple[str, str]]:
    tree = HTMLParser(html)
    out = []
    for block in tree.css("div.search-widget-block"):
        a = block.css_first("p.product-item-name a") or block.css_first("a.item-img-wrapper")
        if not a:
            continue
        href = a.attributes.get("href") or ""
        title = a.text(strip=True)
        if not title:
            img = block.css_first("img")
            title = (img.attributes.get("alt") if img else "") or ""
        if href:
            out.append((title, urljoin(BASE, href)))
    return out


def product_code(url: str) -> str | None:
    """HLJ slugs end in the item code: /1-144-scale-hguc-hi-nu-gundam-banh595706-up -> banh595706-up"""
    m = re.search(r"-([a-z]{3,5}\d[a-z0-9]*(?:-[a-z0-9]+)?)/?$", url.lower())
    return m.group(1) if m else None


def parse_product_images(html: str, code: str | None = None) -> list[str]:
    """Only this product's own photos: product pages also show related items
    (other grades, other kits), whose images share the same /productimages/ path."""
    if not code:
        m = re.search(r'"productID"\s*:\s*"([^"]+)"', html)
        code = m.group(1).lower() if m else None
    found: list[str] = []
    for m in IMG_RE.findall(html):
        found.append("https:" + m if m.startswith("//") else m)
    for m in IMG_REL_RE.findall(html):
        found.append(BASE + m)
    out, seen = [], set()
    for u in found:
        u = u.replace("://hlj.com/", "://www.hlj.com/")
        if re.search(r"(thumb|_s\.|small|noImage)", u, re.I):
            continue
        name = u.rsplit("/", 1)[-1].lower()
        if code and not re.match(rf"{re.escape(code)}_\d+\.", name):
            continue
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


class HLJ(Adapter):
    name = "hlj"
    label = "HLJ"
    kind = "images"
    supports_jp = False     # English-language shop

    async def search(self, query: str, lang: str, **opts) -> list[ImageHit]:
        limit = int(SETTINGS.get("max_products_per_source", 4))

        async def fetch(q: str):
            return parse_search(await net.get_text(f"{BASE}/search/", params={"q": q}, cache_s=SEARCH_CACHE))

        # HLJ's engine is poor with abbreviations ("EG" hits "Aegis"), so try
        # "entry grade ..." etc. too; every candidate is scored against the original query.
        products = await match.gather(query, fetch, limit)
        if not products:
            return []

        async def one(title, url, _score):
            html = await net.get_text(url, cache_s=PRODUCT_CACHE)
            return [ImageHit(url=u, source=self.name, page_url=url, title=title)
                    for u in parse_product_images(html, product_code(url))]

        results = await asyncio.gather(*(one(*p) for p in products), return_exceptions=True)
        hits: list[ImageHit] = []
        errors = []
        for r in results:
            if isinstance(r, Exception):
                errors.append(str(r))
            else:
                hits.extend(r)
        if not hits and errors:
            raise net.FetchError("; ".join(errors))
        return hits
