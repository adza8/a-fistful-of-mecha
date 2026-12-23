"""Tamashii Web (tamashiiweb.com) — Robot Damashii and other Tamashii Nations
official photos.

Search:  https://tamashiiweb.com/item/?wo=<text>  (rendered by JavaScript -> Playwright)
         The search matches the literal text in product names: "MS-07B-3" or
         "グフ・カスタム" work, "グフ カスタム" (with a space) finds nothing. Names are
         Japanese, so it is searched with model numbers and the Japanese name pieces.
         Results are li.productList__item (a news sidebar uses similar markup).
Product: https://tamashiiweb.com/item/<id>/  (plain HTML; full-size images are
         /storage/images/products/imported/item_<10-digit id>_*.jpg)
"""
from __future__ import annotations

import asyncio
import re
from urllib.parse import quote, urljoin

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from .. import browser, net
from ..config import SETTINGS
from . import match
from .base import Adapter, ImageHit

BASE = "https://tamashiiweb.com"
ITEM_RE = re.compile(r"/item/(\d+)/?$")
# Ready when results are listed, or the hit counter says 0件.
READY_JS = ("() => document.querySelector('.productList__item') || "
            "/(^|\\D)0件/.test(document.body ? document.body.innerText : '')")


def parse_search(html: str) -> list[tuple[str, str]]:
    tree = HTMLParser(html)
    out = []
    for li in tree.css("li.productList__item"):
        a = li.css_first("a[href]")
        href = a.attributes.get("href") if a else ""
        if not href or not ITEM_RE.search(href):
            continue
        brand = li.css_first(".productList__brand")
        name = li.css_first(".productList__name")
        title = " ".join(x.text(strip=True) for x in (brand, name) if x)
        out.append((title, urljoin(BASE, href)))
    return out


def parse_item(html: str, item_id: str) -> list[str]:
    pat = re.compile(rf"(?:https?://tamashiiweb\.com)?/storage/images/products/imported/item_0*{item_id}_[^\"'\s()<>]+?\.(?:jpe?g|png|webp)", re.I)
    out = []
    for m in pat.findall(html):
        u = m if m.startswith("http") else BASE + m
        if u not in out:
            out.append(u)
    num = lambda u: int((re.findall(r"_(\d+)\.\w+$", u) or ["0"])[0])
    return sorted(out, key=num)


def search_terms(query: str) -> list[str]:
    """What to type into Tamashii's search box, best first."""
    terms = [m.upper() for m in match.model_codes(query)] + match.cjk_phrases(query)
    kw = match.priority_keyword(query)
    if kw and match._has_cjk(kw):
        terms.append(kw)
    return list(dict.fromkeys(terms))[:4]


class Tamashii(Adapter):
    name = "tamashii"
    label = "Tamashii Web"
    kind = "images"
    # Bandai Spirits' finished-figure lines: off unless the name looks like one of theirs.
    auto_pattern = (r"robot\s*魂|robot\s*(?:spirits|damashii|tamashii)|[<＜〈《(（]\s*side\s*[a-z]+|\bside\s+(?:ms|ab|lfo|kmf|"
                    r"af|mb|hm|ex|ka|eva|mechanical|mbs)\b|ver\.?\s*a\.?n\.?i\.?m\.?e|metal\s*build|metal\s*robot|"
                    r"超合金|chogokin|figuarts|fix\s*figuration|\bg\.?f\.?f\b|hi-?metal\s*r|tamashii|魂web|魂ウェブ|"
                    r"メタルビルド|メタルロボット魂|フィギュアーツ|ver\.?\s*ka\s*signature")

    async def search(self, query: str, lang: str, **opts) -> list[ImageHit]:
        terms = search_terms(query)
        if not terms:
            # An English-only name with no model number can't be found on this
            # Japanese-only site; add the Japanese name or a model number (MS-07B-3).
            return []

        async def fetch(term: str):
            return parse_search(await browser.render(f"{BASE}/item/?wo={quote(term)}", wait_js=READY_JS))

        products = await match.gather(query, fetch, int(SETTINGS.get("max_products_per_source", 4)), variants=terms)
        if not products:
            return []

        async def one(title, url, _s):
            item_id = ITEM_RE.search(url).group(1)
            page = await net.get_text(url)
            return [ImageHit(url=u, source=self.name, page_url=url, title=title) for u in parse_item(page, item_id)]

        results = await asyncio.gather(*(one(*p) for p in products), return_exceptions=True)
        hits = [h for r in results if not isinstance(r, Exception) for h in r]
        errs = [str(r) for r in results if isinstance(r, Exception)]
        if not hits and errs:
            raise net.FetchError("; ".join(errs))
        return hits
