"""threezero (threezerohk.com): its own Odoo web shop, the standard Odoo eCommerce pages.

Search:  /shop?search=<words>    product links /shop/<slug>-<id> (sometimes with a locale prefix)
Product: /shop/<slug>-<id>       gallery = /web/image/product.image/<id>/image_1024/...;
         image_1920 is the largest copy Odoo keeps. The cover may be an ir.attachment (datas = original).
"""
from __future__ import annotations

import asyncio
import html as htmllib
import re
from urllib.parse import urljoin

from .. import net
from ..config import SETTINGS
from . import match
from .base import Adapter, ImageHit

BASE = "https://www.threezerohk.com"
LINK = re.compile(r'<a[^>]+href="((?:/[a-z]{2}_[A-Z]{2})?/shop/[a-z0-9\-]+-\d+)(?:\?[^"]*)?"[^>]*>(.*?)</a>', re.I | re.S)
GALLERY = re.compile(r"/web/image/product\.image/(\d+)/image_\d+", re.I)
TEMPLATE = re.compile(r"/web/image/product\.template/(\d+)/image_\d+", re.I)
ATTACH = re.compile(r"/web/image/ir\.attachment/(\d+)/datas", re.I)


def parse_search(page: str) -> list[tuple[str, str]]:
    titles: dict[str, str] = {}
    for href, inner in LINK.findall(page):
        href = re.sub(r"^/[a-z]{2}_[A-Z]{2}", "", href)
        text = htmllib.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", inner))).strip()
        if text and len(text) > len(titles.get(href, "")) and not re.fullmatch(r"[\d.,$ USDHK]+", text):
            titles[href] = text
        titles.setdefault(href, "")
    return [(t or href.rsplit("/", 1)[-1].replace("-", " "), urljoin(BASE, href)) for href, t in titles.items()]


def parse_item(page: str, url: str) -> list[str]:
    out: list[str] = []
    for i in ATTACH.findall(page):
        u = f"{BASE}/web/image/ir.attachment/{i}/datas"
        if u not in out:
            out.append(u)
    for i in GALLERY.findall(page):
        u = f"{BASE}/web/image/product.image/{i}/image_1920"
        if u not in out:
            out.append(u)
    if not out:                                  # no gallery: the product's own main image
        pid = url.rsplit("-", 1)[-1]
        for i in TEMPLATE.findall(page):
            if i == pid:
                out.append(f"{BASE}/web/image/product.template/{i}/image_1920")
                break
    return out


class Threezero(Adapter):
    name = "threezero"
    group = "transformers"
    label = "threezero"
    kind = "images"
    phase = 2
    supports_jp = False

    async def search(self, query: str, lang: str, **opts) -> list[ImageHit]:
        async def fetch(q: str):
            return parse_search(await net.get_text(f"{BASE}/shop", params={"search": q}, cache_s=12 * 3600))

        products = await match.gather(query, fetch, int(SETTINGS.get("max_products_per_source", 4)))
        pages = await asyncio.gather(*(net.get_text(u, cache_s=14 * 86400) for _t, u, _s in products),
                                     return_exceptions=True)
        hits: list[ImageHit] = []
        for (title, url, _s), page in zip(products, pages):
            if isinstance(page, str):
                hits += [ImageHit(url=u, source=self.name, page_url=url, title=title) for u in parse_item(page, url)]
        return hits
