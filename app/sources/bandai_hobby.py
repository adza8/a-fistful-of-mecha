"""Bandai Hobby Site — official kit photos.

Japanese name -> https://bandai-hobby.net/search/?title=...&product=on
English name  -> https://global.bandai-hobby.net/en-others/search/?title=...&product=on

The search result list is filled in by JavaScript, so it is rendered with
Playwright. Product pages are plain HTML whose gallery links
(a[data-fancybox="images"]) point at the full-size, time-limited CloudFront
images, which the app downloads straight away.
"""
from __future__ import annotations

import asyncio
from urllib.parse import quote, urljoin

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from .. import browser, net
from ..config import SETTINGS
from . import match
from .base import Adapter, ImageHit

PAGE_LINK = 'a[data-page="{n}"][data-target="product"]'

SITES = {
    "jp": "https://bandai-hobby.net",
    "en": "https://global.bandai-hobby.net/en-others",
}


def parse_search(html: str, base: str) -> list[tuple[str, str]]:
    tree = HTMLParser(html)
    out = []
    for a in tree.css("a.p-card"):
        href = urljoin(base + "/", a.attributes.get("href") or "")
        if "/item/" not in href or "p-bandai" in href:   # P-Bandai items are a separate source
            continue
        t = a.css_first(".p-card__tit")
        out.append(((t.text(strip=True) if t else ""), href))
    return out


def parse_item(html: str) -> list[str]:
    tree = HTMLParser(html)
    urls = []
    for a in tree.css('a[data-fancybox="images"]'):
        href = a.attributes.get("href")
        if href and href not in urls:
            urls.append(href)
    if not urls:  # layout change fallback: the main slider images
        for img in tree.css(".pg-products__sliderMain img"):
            src = img.attributes.get("src")
            if src and src not in urls:
                urls.append(src)
    return urls


class BandaiHobby(Adapter):
    name = "bandai_hobby"
    group = "general"
    label = "Bandai Hobby"
    kind = "images"

    async def search(self, query: str, lang: str, **opts) -> list[ImageHit]:
        base = SITES["jp" if lang == "jp" else "en"]
        limit = int(SETTINGS.get("max_products_per_source", 4))
        max_pages = int(SETTINGS.get("bandai_max_pages", 8))

        def url_for(q: str) -> str:
            return f"{base}/search/?title={quote(q)}&product=on"

        # The site ORs the words and sorts newest first, so "EG NU GUNDAM" buries the kit
        # pages deep. Search the one most distinctive word (ν, zwei, reginleif), read every
        # results page, and rank them all against the full name.
        products = []
        kw = match.priority_keyword(query)
        if kw:
            pages = await browser.render_pages(url_for(kw), "a.p-card", PAGE_LINK, max_pages=max_pages)
            pool = [c for html in pages for c in parse_search(html, base)]
            products = match.rank(query, pool, limit=limit)
            if products and products[0][2] >= 0.6:   # a real match exists: drop other-grade versions
                products = [p for p in products if p[2] >= 0.6]

        if not products:   # fall back to the full-name phrasings, first results page only
            async def fetch(q: str):
                return parse_search(await browser.render(url_for(q), wait_selector="a.p-card"), base)
            products = await match.gather(query, fetch, limit)
        if not products:
            return []

        async def one(title, purl, _s):
            page = await net.get_text(purl)
            return [ImageHit(url=u, source=self.name, page_url=purl, title=title) for u in parse_item(page)]

        results = await asyncio.gather(*(one(*p) for p in products), return_exceptions=True)
        hits = [h for r in results if not isinstance(r, Exception) for h in r]
        errs = [str(r) for r in results if isinstance(r, Exception)]
        if not hits and errs:
            raise net.FetchError("; ".join(errs))
        return hits
