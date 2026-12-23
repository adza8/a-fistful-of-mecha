"""Review blogs that run WordPress, through WordPress's standard public REST API
(/wp-json/wp/v2/posts?search=...). No HTML scraping: the API returns each post's
title, link and body; the photos are the <img> tags in the body.

WordPress serves resized copies named like photo-1440x1080.jpg; dropping the
-WxH suffix gives the original upload.
"""
from __future__ import annotations

import html as htmllib
import re
from typing import ClassVar

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from .. import net
from ..config import SETTINGS
from . import match
from .base import Adapter, ImageHit

SIZE_SUFFIX = re.compile(r"-\d{2,5}x\d{2,5}(?=\.(?:jpe?g|png|webp|gif)$)", re.I)
IMG_EXT = re.compile(r"\.(?:jpe?g|png|webp)$", re.I)


def original(url: str) -> str:
    return SIZE_SUFFIX.sub("", url.split("?", 1)[0])


def post_images(content_html: str, site_host: str) -> list[str]:
    urls: list[str] = []
    for img in HTMLParser(content_html).css("img"):
        cands = [img.attributes.get("data-orig-file"), img.attributes.get("data-large-file")]
        parent = img.parent
        if parent is not None and parent.tag == "a":
            cands.append(parent.attributes.get("href"))
        srcset = img.attributes.get("srcset") or ""
        if srcset:
            cands.append(srcset.split(",")[-1].strip().split(" ")[0])
        cands.append(img.attributes.get("data-src") or img.attributes.get("src"))
        for c in cands:
            if c and IMG_EXT.search(c.split("?", 1)[0]) and ("/wp-content/uploads/" in c or site_host not in c):
                if "gravatar" in c or "/emoji/" in c:
                    break
                u = original(c)
                if u not in urls:
                    urls.append(u)
                break
    return urls


class WordPressBlog(Adapter):
    kind = "images"
    phase = 2
    supports_jp = False
    api: ClassVar[str]
    host: ClassVar[str]

    async def search(self, query: str, lang: str, **opts) -> list[ImageHit]:
        bodies: dict[str, str] = {}

        async def fetch(q: str):
            posts = await net.get_json(f"{self.api}/wp/v2/posts", params={
                "search": q, "per_page": "20", "_fields": "title,link,content"})
            out = []
            for p in posts if isinstance(posts, list) else []:
                link = p.get("link")
                title = htmllib.unescape((p.get("title") or {}).get("rendered", ""))
                bodies[link] = (p.get("content") or {}).get("rendered", "")
                out.append((title, link))
            return out

        ranked = await match.gather(query, fetch, int(SETTINGS.get("max_products_per_source", 4)))
        hits: list[ImageHit] = []
        for title, link, _s in ranked:
            hits += [ImageHit(url=u, source=self.name, page_url=link, title=title)
                     for u in post_images(bodies.get(link, ""), self.host)]
        return hits


class MechaAlliance(WordPressBlog):
    """mechaalliance.com: kit/figure reviews (Gunpla, Moderoid, Robot Damashii, SMP...) and mecha profiles."""
    name = "mecha_alliance"
    label = "Mecha Alliance"
    tag = "MECHAALLIANCE"
    api = "https://mechaalliance.com/wp-json"
    host = "mechaalliance.com"


class Gunjap(WordPressBlog):
    """gunjap.net: mostly custom builds and posed/painted kits (what Reddit used to cover)."""
    name = "gunjap"
    group = "gundam"
    label = "Gunjap"
    tag = "GUNJAP"
    api = "https://www.gunjap.net/site/wp-json"
    host = "gunjap.net"


class WordPressAnyType(WordPressBlog):
    """WordPress sites whose products are their own post type (not "posts"): the site-wide
    /wp/v2/search finds every type, and each hit's own REST link returns its content."""

    async def search(self, query: str, lang: str, **opts) -> list[ImageHit]:
        selfs: dict[str, str] = {}

        async def fetch(q: str):
            res = await net.get_json(f"{self.api}/wp/v2/search", params={"search": q, "per_page": "20", "type": "post"})
            out = []
            for r in res if isinstance(res, list) else []:
                link, title = r.get("url"), htmllib.unescape(r.get("title") or "")
                href = (((r.get("_links") or {}).get("self") or [{}])[0]).get("href")
                if link and href:
                    selfs[link] = href
                    out.append((title, link))
            return out

        ranked = await match.gather(query, fetch, int(SETTINGS.get("max_products_per_source", 4)))
        hits: list[ImageHit] = []
        for title, link, _s in ranked:
            try:
                p = await net.get_json(selfs[link], params={"_fields": "content"})
            except Exception:
                continue
            body = (p.get("content") or {}).get("rendered", "") if isinstance(p, dict) else ""
            hits += [ImageHit(url=u, source=self.name, page_url=link, title=title)
                     for u in post_images(body, self.host)]
        return hits

