"""Good Smile Company (goodsmile.com) — official MODEROID (Patlabor, Mazinger,
Gurren Lagann...) and other GSC kit photos.

Search:  the search page fills itself from /en/search/list?filter=<json> (Japanese: /ja/...),
         an HTML fragment of product cards; fetched directly, no browser needed.
Product: /en/product/<id>: the raw HTML carries every gallery image (JSON-escaped paths)
         /gsc-webrevo-sdk-storage-prd/product/image/<id>/<hash>.jpg
Playwright is only a fallback if those plain requests come back empty.
"""
from __future__ import annotations

import json
import re
from urllib.parse import quote, urljoin

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from .. import browser, net
from ..config import SETTINGS
from . import match
from .base import Adapter, ImageHit

BASE = "https://www.goodsmile.com"
PRODUCT_RE = re.compile(r"/(?:en|ja)/product/(\d+)")
PRICE = re.compile(r"[￥¥]\s?[\d,]+.*$")


def parse_search(html: str) -> list[tuple[str, str]]:
    out = []
    for a in HTMLParser(html).css('a[href*="/product/"]'):
        href = a.attributes.get("href") or ""
        if not PRODUCT_RE.search(href):
            continue
        h2 = a.css_first("h2, .b-product-item__title")
        text = h2.text(separator=" ", strip=True) if h2 else a.text(separator=" ", strip=True)
        title = PRICE.sub("", re.sub(r"\s+", " ", text)).strip()
        title = re.sub(r"^(Rerelease|Online-Exclusive Product|Rerelease w/ Bonus|Pre-owned)\s+", "", title)
        if title:
            out.append((title, urljoin(BASE, href)))
    return out


FILTER = {"search_keyword": "", "search_over18": False, "search_category": [], "search_maker": [], "search_title": [],
          "search_status": "0", "release_date_from": "", "release_date_to": "", "search_bonus": False,
          "search_exclusive": False, "search_sale": False, "search_sales_origin": False, "tag": []}


def parse_item(html: str, pid: str) -> list[str]:
    html = html.replace("\\/", "/")
    pat = re.compile(rf"(?:https://www\.goodsmile\.com)?/gsc-webrevo-sdk-storage-prd/product/image/{pid}/[A-Za-z0-9_\-]+\.(?:jpe?g|png|webp)")
    out = []
    for m in pat.findall(html):
        u = m if m.startswith("http") else BASE + m
        if u not in out:
            out.append(u)
    return out


class GoodSmile(Adapter):
    name = "goodsmile"
    label = "Good Smile"
    tag = "GSC"
    kind = "images"
    phase = 2

    async def search(self, query: str, lang: str, **opts) -> list[ImageHit]:
        loc = "ja" if lang == "jp" else "en"

        async def fetch(q: str):
            flt = json.dumps({**FILTER, "search_keyword": q}, ensure_ascii=False, separators=(",", ":"))
            try:
                frag = await net.get_text(f"{BASE}/{loc}/search/list", params={"filter": flt, "orderBy": "1", "limit": "60",
                                                                       "offset": "0", "couponId": "null", "searchIndex": "-1"}, headers={
                    "Referer": f"{BASE}/{loc}/search?search_keyword={quote(q)}", "X-Requested-With": "XMLHttpRequest",
                    "Accept": "text/html, */*; q=0.01"})
                found = parse_search(frag)
                if found or "p-product-list" in frag or len(frag) < 2000:
                    return found          # a real (possibly empty) result list
            except net.FetchError:
                pass
            html = await browser.render(f"{BASE}/{loc}/search?search_keyword={quote(q)}",
                                        wait_selector='a.p-product-list__link, .p-product-list')
            return parse_search(html)

        products = await match.gather(query, fetch, int(SETTINGS.get("max_products_per_source", 4)))
        hits: list[ImageHit] = []
        for title, url, _s in products:
            pid = PRODUCT_RE.search(url).group(1)
            urls: list[str] = []
            try:
                urls = parse_item(await net.get_text(url, cache_s=14 * 86400), pid)
            except net.FetchError:
                pass
            if len(urls) < 2:
                try:
                    urls = parse_item(await browser.render(url, wait_selector=f'img[src*="/product/image/{pid}/"]'), pid) or urls
                except Exception:
                    pass
            hits += [ImageHit(url=u, source=self.name, page_url=url, title=title) for u in urls]
        return hits
