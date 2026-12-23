"""Blogs hosted on Blogger, through Blogger's public JSON feed
(/feeds/posts/default?alt=json&q=...). No HTML scraping: the feed returns each
post's title, link and body; the photos are the <img> tags in the body.

Blogger image URLs carry a size segment (/s1600/, /w640-h480/) or suffix
(=w640-h480); replacing it with s0 returns the original upload.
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

SIZE_SEG = re.compile(r"/(?:s\d{1,5}|w\d{1,5}-h\d{1,5}|h\d{1,5}|w\d{1,5})(?:-[a-z0-9-]+)?/(?=[^/]+$)", re.I)
SIZE_SUFFIX = re.compile(r"=(?:s\d+|w\d+(?:-h\d+)?)(?:-[a-z0-9-]+)?$", re.I)
BLOGGER_IMG = ("blogger.googleusercontent.com", "bp.blogspot.com", "googleusercontent.com")


def original(url: str) -> str:
    if not any(h in url for h in BLOGGER_IMG):
        return url
    url = SIZE_SEG.sub("/s0/", url)
    return SIZE_SUFFIX.sub("=s0", url)


def post_images(content_html: str) -> list[str]:
    urls: list[str] = []
    for img in HTMLParser(content_html).css("img"):
        parent = img.parent
        cands = []
        if parent is not None and parent.tag == "a":
            cands.append(parent.attributes.get("href"))
        cands.append(img.attributes.get("src"))
        for c in cands:
            if c and (any(h in c for h in BLOGGER_IMG) or re.search(r"\.(?:jpe?g|png|webp)(?:\?|$)", c, re.I)):
                u = original(c if not c.startswith("//") else "https:" + c)
                if u not in urls:
                    urls.append(u)
                break
    return urls


class BloggerBlog(Adapter):
    kind = "images"
    phase = 2
    supports_jp = False
    base: ClassVar[str]

    async def search(self, query: str, lang: str, **opts) -> list[ImageHit]:
        bodies: dict[str, str] = {}

        async def fetch(q: str):
            j = await net.get_json(f"{self.base}/feeds/posts/default",
                                   params={"alt": "json", "q": q, "max-results": "25"})
            out = []
            for e in (j.get("feed") or {}).get("entry", []) or []:
                link = next((l.get("href") for l in e.get("link", []) if l.get("rel") == "alternate"), None)
                if not link:
                    continue
                title = htmllib.unescape((e.get("title") or {}).get("$t", ""))
                bodies[link] = (e.get("content") or e.get("summary") or {}).get("$t", "")
                out.append((title, link))
            return out

        ranked = await match.gather(query, fetch, int(SETTINGS.get("max_products_per_source", 4)))
        hits: list[ImageHit] = []
        for title, link, _s in ranked:
            hits += [ImageHit(url=u, source=self.name, page_url=link, title=title)
                     for u in post_images(bodies.get(link, ""))]
        return hits


class GundamGuy(BloggerBlog):
    """gundamguy.blogspot.com: custom builds, kit news, fan art collections."""
    name = "gundamguy"
    group = "gundam"
    label = "Gundam Guy"
    base = "https://gundamguy.blogspot.com"


class GundamKitsCollection(BloggerBlog):
    """gundamkitscollection.com: release info with official promo photos, reviews."""
    name = "gkc"
    group = "gundam"
    label = "Gundam Kits Collection"
    base = "https://www.gundamkitscollection.com"
