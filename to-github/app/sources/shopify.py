"""Shopify stores through Shopify's standard public storefront endpoints (no scraping of
rendered pages, no keys):

  search:  /search/suggest.json?q=<words>&resources[type]=product&resources[limit]=10
           (fallback: /search?q=<words>&type=product, product links read from the HTML)
  product: /products/<handle>.js  -> {"title": ..., "images": ["//host/cdn/shop/files/x.jpg?v=..", ...]}
           Image URLs there are the uploaded originals.

TFSafari (tfsafari.com) sells mostly third-party Transformers (Magic Square, Dr. Wu, NewAge,
Yolopark...), with 10-30 large photos per listing: the toys TFWiki doesn't cover.
"""
from __future__ import annotations

import asyncio
import re
from typing import ClassVar
from urllib.parse import urljoin

from .. import franchise, net
from ..config import SETTINGS
from . import match
from .base import Adapter, ImageHit

PRODUCT_LINK = re.compile(r'href="(/(?:[a-z-]+/)?products/[a-z0-9\-]+)', re.I)
SHOP_PREFIX = re.compile(r"^\s*(?:\[[^\]]*\]|【[^】]*】|pre-?order|in stock|sale|instock|on sale)[\s:：\-]*", re.I)


def clean_title(t: str) -> str:
    prev = None
    while prev != t:
        prev, t = t, SHOP_PREFIX.sub("", t or "")
    return re.sub(r"\s+", " ", t).strip()


def _abs(u: str) -> str:
    u = u.split("?")[0] if "?v=" not in u else u
    return "https:" + u if u.startswith("//") else u


class ShopifyStore(Adapter):
    kind = "images"
    phase = 2
    supports_jp = False
    base: ClassVar[str] = ""
    franchise_only: ClassVar[str | None] = None     # legacy single franchise
    franchises: ClassVar[set[str]] = set()          # run only for these franchises...
    brand_words: ClassVar[tuple[str, ...]] = ()     # ...or when the name mentions the brand / its lines

    def wanted(self, query: str, opts: dict) -> bool:
        allowed = set(self.franchises) | ({self.franchise_only} if self.franchise_only else set())
        if not allowed:
            return True
        text = f"{query} {opts.get('variant') or ''} {opts.get('series') or ''}".lower()
        if any(b in text for b in self.brand_words):
            return True
        return franchise.detect(query, opts.get("japanese"), opts.get("series")) in allowed

    async def search(self, query: str, lang: str, **opts) -> list[ImageHit]:
        if not self.wanted(query, opts):
            return []

        featured: dict[str, str] = {}

        async def fetch(q: str):
            try:
                j = await net.get_json(f"{self.base}/search/suggest.json", params={
                    "q": q, "resources[type]": "product", "resources[limit]": "10",
                    "resources[options][unavailable_products]": "show"})
                prods = (((j or {}).get("resources") or {}).get("results") or {}).get("products") or []
                found = []
                for p in prods:
                    if not (p.get("handle") or p.get("url")):
                        continue
                    u = urljoin(self.base, (p.get("url") or f"/products/{p.get('handle')}").split("?")[0])
                    img = p.get("image") or ((p.get("featured_image") or {}).get("url"))
                    if img:
                        featured[u.rstrip("/")] = _abs(img)
                    found.append((clean_title(p.get("title", "")), u))
                if found or prods == []:
                    return found
            except Exception:
                pass
            html = await net.get_text(f"{self.base}/search", params={"q": q, "type": "product"}, cache_s=6 * 3600)
            return self._links_from_html(html)

        products = await match.gather(query, fetch, min(3, int(SETTINGS.get("max_products_per_source", 4))))
        results = await asyncio.gather(*(self._images(t, u, featured.get(u.rstrip("/"))) for t, u, _s in products),
                                       return_exceptions=True)
        hits = [h for r in results if not isinstance(r, Exception) for h in r]
        errs = [str(r) for r in results if isinstance(r, Exception)]
        if not hits and errs:
            raise net.FetchError("; ".join(errs))
        return hits

    def _links_from_html(self, html: str) -> list[tuple[str, str]]:
        out, seen = [], set()
        for m in re.finditer(r'<a[^>]+href="(/(?:[a-z-]+/)?products/[a-z0-9\-]+)[^"]*"[^>]*>(.*?)</a>', html, re.I | re.S):
            href, inner = m.group(1), re.sub(r"<[^>]+>", " ", m.group(2))
            title = clean_title(re.sub(r"\s+", " ", inner))
            if href not in seen and len(title) > 3:
                seen.add(href)
                out.append((title, urljoin(self.base, href)))
        return out

    async def _images(self, title: str, url: str, featured: str | None = None) -> list[ImageHit]:
        handle_url = url.split("?")[0].rstrip("/")
        urls: list[str] = []
        name = title
        try:                                   # 1. the product's own JSON: every gallery image, originals
            j = await net.get_json(handle_url + ".js", retries=0)
            name = clean_title(j.get("title") or title)
            for im in j.get("images") or []:
                u = im if isinstance(im, str) else (im or {}).get("src", "")
                if u and _abs(u) not in urls:
                    urls.append(_abs(u))
        except Exception:
            pass
        if not urls:                           # 2. the product page (cached): gallery images in its HTML
            try:
                page = await net.get_text(handle_url, cache_s=14 * 86400, retries=0)
                for m in re.findall(r'(?:https?:)?//[^"\'\s]+?/(?:cdn/shop/(?:files|products)|s/files/[^"\'\s]+?/(?:files|products))/[^"\'\s?]+\.(?:jpe?g|png|webp)',
                                    page, re.I):
                    u = re.sub(r"_(?:\d+x\d*|\d*x\d+|small|medium|large|grande|compact|master)(?=\.)", "", _abs(m))
                    if u not in urls and not re.search(r"logo|icon|badge|payment|flag|banner", u, re.I):
                        urls.append(u)
                urls = urls[:30]
            except Exception:
                pass
        if not urls and featured:              # 3. at least the main photo from the search results
            urls = [featured]
        return [ImageHit(url=u, source=self.name, page_url=handle_url, title=name) for u in urls]


class TFSafari(ShopifyStore):
    name = "tfsafari"
    group = "transformers"
    label = "TFSafari"
    base = "https://www.tfsafari.com"
    franchises = {"transformers"}
    brand_words = ("tfsafari",)


class Yolopark(ShopifyStore):
    """Yolopark's own store: AMK / AMK PRO / IES / IIES Transformers kits and figures (+ Voltes V)."""
    name = "yolopark"
    group = "transformers"
    label = "Yolopark"
    base = "https://shop.yolopark.com"
    franchises = {"transformers"}
    brand_words = ("yolopark", "amk", "iies", " ies ", "pmk", "voltes")

