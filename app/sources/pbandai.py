"""Premium Bandai.

p-bandai.jp redirects visitors from outside Japan (India included) to a
region picker, product pages too, so it can't be scraped from here. This
adapter uses the international store, p-bandai.com/<region>/, whose pages are
rendered by JavaScript (Playwright). Image URLs carry a ?w=&h= resize query;
dropping it returns the original upload.
"""
from __future__ import annotations

import asyncio
import re
from urllib.parse import quote, urljoin

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from .. import browser
from ..config import SETTINGS
from . import match
from .base import Adapter, ImageHit

BASE = "https://p-bandai.com"


def parse_search(html: str, region: str) -> list[tuple[str, str]]:
    tree = HTMLParser(html)
    out = []
    for a in tree.css("a.c-product__link"):
        href = a.attributes.get("href") or ""
        if "/item/" not in href:
            continue
        t = a.css_first(".c-product__title")
        out.append(((t.text(strip=True) if t else ""), urljoin(BASE, href)))
    return out


def parse_item(html: str) -> list[str]:
    urls = []
    for m in re.findall(r"https://p-bandai\.com/files/seller-products/[^\"'\s<>?]+?\.(?:jpe?g|png|webp)", html, re.I):
        if m not in urls:
            urls.append(m)
    return urls


class PBandai(Adapter):
    name = "pbandai"
    group = "general"
    label = "P-Bandai"
    kind = "images"
    phase = 2
    supports_jp = False

    async def search(self, query: str, lang: str, **opts) -> list[ImageHit]:
        region = SETTINGS.get("pbandai_region", "us")

        async def fetch(q: str):
            html = await browser.render(f"{BASE}/{region}/search?text={quote(q)}&sortType=Relevance&limit=40",
                                        wait_selector="a.c-product__link")
            return parse_search(html, region)

        products = await match.gather(query, fetch, int(SETTINGS.get("max_products_per_source", 4)))
        if not products:
            return []

        async def one(title, purl, _s):
            page = await browser.render(purl, wait_selector="img.o-items-kv__slide-img")
            return [ImageHit(url=u, source=self.name, page_url=purl, title=title) for u in parse_item(page)]

        # Pages render one at a time on the Playwright thread anyway.
        hits: list[ImageHit] = []
        errs = []
        for p in products:
            try:
                hits.extend(await one(*p))
            except Exception as e:
                errs.append(str(e))
        if not hits and errs:
            raise RuntimeError("; ".join(errs))
        return hits
