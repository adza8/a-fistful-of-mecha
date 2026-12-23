"""Fandom wikis through the standard MediaWiki API (no HTML scraping).

1. list=search finds pages; titles are ranked against the query like shop listings.
2. generator=images + prop=imageinfo lists each page's files with original URL and size.

Two sources share this code:
  GunplaWiki  - gunpla.fandom.com: one page per kit, so every photo on the page is the kit.
  FandomWikis - the franchise wikis (Gundam, Patlabor, Macross, Mazinger...): one page per
                mecha with anime stills, line art and design sheets. Those pages also carry
                pilots, ships and logos, so only files whose name mentions the mecha are kept.
                Which wikis: app/franchise.py (by franchise, series wiki discovery, then
                the "franchise_wikis" setting). TFWiki for Transformers.
"""
from __future__ import annotations

import asyncio
import re
from typing import ClassVar
from urllib.parse import quote

from .. import franchise, net
from ..config import SETTINGS
from . import match
from .base import Adapter, ImageHit

SKIP_WORDS = ("logo", "icon", "favicon", "placeholder", "flag", "symbol", "emblem", "button", "wiki-wordmark", "site-")


EXPAND = {"eva": "evangelion", "gl": "gurren lagann", "tttgl": "gurren lagann"}


def search_terms(query: str) -> list[str]:
    """Franchise wikis title pages by the mecha's name/model number, without grades."""
    q = match.Query(query)
    core_greek = " ".join({"nu": "ν", "xi": "ξ"}.get(w, w) for w in q.core_words)
    core_latin = " ".join(q.core_words)
    gundam = " gundam" if "gundam" in q.generic else ""
    models = [m.upper() for m in match.model_codes(query)]
    terms = []
    if models and q.core_words and "gundam" not in q.generic:
        # "Eva Unit-01" -> "Evangelion Unit-01": wikis title by full name + unit
        long = " ".join(EXPAND.get(w, w) for w in q.core_words)
        terms.append(f"{long} {models[0]}")
    terms += models
    terms += [f"{core_greek}{gundam}".strip(), f"{core_latin}{gundam}".strip()]
    terms += match.cjk_phrases(query)
    return [t for t in dict.fromkeys(terms) if t][:4]


def title_is_item(q: match.Query, page_title: str) -> bool:
    """The page itself is this mecha's page (so its gallery files are about it even when a
    file is named "TAG-Lineart-Front.png")."""
    return match.score(q, page_title) > 0


def file_mentions_item(q: match.Query, file_title: str) -> bool:
    name = match.norm(file_title.split(":", 1)[-1].rsplit(".", 1)[0])
    words, compact = name.split(), name.replace(" ", "")
    if any(m and m in compact for m in q.models):
        return True
    if not q.core:
        return False
    # Run-together names: "Nugundam-dynasty2.jpg", "NuGundamOpening.png", "HGUC-NuGundam-GFT.jpg"
    joined = "".join(q.core_words)
    if ("gundam" in q.generic and joined + "gundam" in compact) or (len(joined) >= 5 and joined in compact):
        return True
    return all(any(a in words or (len(a) >= 4 and a in compact) for a in alts) for alts in q.core)


# Design references first: line art, design sheets, turnarounds.
_PRIORITY = ("lineart", "line art", "line_art", "design", "settei", "front", "back", "rear", "profile", "turnaround")


def _priority(h: ImageHit) -> int:
    name = (h.title or "").lower()
    return 0 if any(w in name for w in _PRIORITY) else 1


# Blueprints are design references: game renders, card art and merchandise photos are left out.
EXCLUDE_SECTION = re.compile(r"game|card|gunpla|action figure|gashapon|merchandise|model kit|toys?\b|figures?\b|"
                             r"plastic model|products?|ゲーム|ガンプラ", re.I)
SECTION_RANK = [(re.compile(r"line ?art|design|settei|technical|blueprint", re.I), 0),
                (re.compile(r"anime|screenshot|episode|film|movie|ova", re.I), 1),
                (re.compile(r"manga|illustration|artwork|novel|book", re.I), 2)]
NON_MECHA_INFOBOX = re.compile(r"\{\{\s*Infobox[ /_]?(?:\w+/)*(series|episode|character|person|pilot|staff|anime|manga|"
                               r"novel|film|movie|video ?game|game|organi[sz]ation|faction|location|song|album|model|product|toy|book)", re.I)
NON_MECHA_TITLE = re.compile(r"model series|\((?:manga|novel|anime|game|video game|film|movie|ova|episode)\)$|"
                             r"^list of|/gallery$|episode|soundtrack", re.I)
_SEC_RE = re.compile(r"^(=+)\s*(.*?)\s*\1\s*$")
_WFILE_RE = re.compile(r"(?<!:)\[\[\s*(?:File|Image):([^|\]]+)", re.I)


def _fkey(name: str) -> str:
    n = name.strip().replace("_", " ")
    return (n[:1].upper() + n[1:]) if n else n


def section_files(wikitext: str) -> dict[str, str]:
    """File name -> the heading path it sits under ("Gallery > Games > Dynasty Warriors")."""
    out: dict[str, str] = {}
    stack: list[tuple[int, str]] = []
    in_gallery = False
    for line in wikitext.split("\n"):
        m = _SEC_RE.match(line.strip())
        if m:
            lvl = len(m.group(1))
            stack = [x for x in stack if x[0] < lvl] + [(lvl, re.sub(r"<[^>]+>|'{2,}|\[\[|\]\]", "", m.group(2)))]
            continue
        low = line.lower()
        if "<gallery" in low:
            in_gallery = True
            line = line[low.index(">", low.index("<gallery")) + 1:] if ">" in line else ""
        path = " > ".join(t for _l, t in stack)
        names = _WFILE_RE.findall(line)
        if in_gallery and "</gallery" not in line.lower():
            g = re.match(r"^\s*(?:(?:File|Image):)?([^|\[\]{}<>]+\.(?:jpe?g|png|gif|webp))", line, re.I)
            if g:
                names.append(g.group(1))
        if "</gallery" in line.lower():
            in_gallery = False
        for n in names:
            out.setdefault(_fkey(n), path)
    return out


def _section_rank(path: str) -> int:
    for rx, r in SECTION_RANK:
        if rx.search(path or ""):
            return r
    return 3


class _FandomBase(Adapter):
    kind = "images"
    phase = 2
    supports_jp = False
    filter_files: ClassVar[bool] = False

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._ranks: dict[int, int] = {}

    async def hosts(self, query: str, opts: dict) -> list[str]:
        raise NotImplementedError

    def terms(self, query: str) -> list[str] | None:
        return None   # None -> the shared phrasings (grade spelled out etc.)

    def keep_title(self, title: str) -> bool:
        return True

    def rank_query(self, query: str) -> str:
        return query     # what page titles and file names are matched against

    async def search(self, query: str, lang: str, **opts) -> list[ImageHit]:
        hosts = await self.hosts(query, opts)
        if not hosts:
            return []
        results = await asyncio.gather(*(self._one_wiki(h, query) for h in hosts), return_exceptions=True)
        hits = [h for r in results if not isinstance(r, Exception) for h in r]
        errs = [f"{w}: {r}" for w, r in zip(hosts, results) if isinstance(r, Exception)]
        if not hits and errs and len(errs) == len(hosts):
            raise net.FetchError("; ".join(errs))
        return sorted(hits, key=_priority) if self.filter_files else hits

    async def _one_wiki(self, host: str, query: str) -> list[ImageHit]:
        api = franchise.api_url(host)

        async def fetch(q: str):
            j = await net.get_json(api, params={"action": "query", "list": "search", "srsearch": q,
                                                "srlimit": "20", "format": "json", "formatversion": "2"})
            return [(p["title"], p["title"]) for p in j.get("query", {}).get("search", []) if self.keep_title(p["title"])]

        limit = int(SETTINGS.get("max_products_per_source", 4))
        rq = self.rank_query(query)
        ranked = await match.gather(rq, fetch, limit, variants=self.terms(query))
        q = match.Query(rq)
        hits: list[ImageHit] = []
        pages = [t for t, _x, _s in ranked]
        sections: dict[str, dict[str, str]] = {}
        if self.filter_files and pages:
            texts = await asyncio.gather(*(self._wikitext(api, t) for t in pages[:4]), return_exceptions=True)
            infobox = {}
            for t, wt in zip(pages, texts):
                if isinstance(wt, str):
                    sections[t] = section_files(wt)
                    infobox[t] = bool(NON_MECHA_INFOBOX.search(wt[:3000])) or bool(NON_MECHA_TITLE.search(t))
            mecha = [t for t in pages[:4] if t in infobox and not infobox[t]]
            if mecha:          # "∀ Gundam" the series vs "System-∀99 ∀ Gundam" the mobile suit
                pages = mecha + [t for t in pages if t not in infobox]
        for title in pages[: (2 if self.filter_files else limit)]:
            secs = sections.get(title, {})
            j = await net.get_json(api, params={
                "action": "query", "titles": title, "generator": "images", "gimlimit": "max",
                "prop": "imageinfo", "iiprop": "url|size|mime", "format": "json", "formatversion": "2"})
            page_url = franchise.page_url(host, title)
            pages = j.get("query", {}).get("pages", [])
            for p in (pages.values() if isinstance(pages, dict) else pages):
                info = (p.get("imageinfo") or [{}])[0]
                url, mime = info.get("url"), info.get("mime", "")
                ftitle = p.get("title", "")
                if not url or not mime.startswith("image/") or mime == "image/svg+xml":
                    continue
                if any(w in ftitle.lower() for w in SKIP_WORDS) or (info.get("width") or 0) < 300:
                    continue
                sec = secs.get(_fkey(ftitle.split(":", 1)[-1]), "")
                if self.filter_files and sec and EXCLUDE_SECTION.search(sec):
                    continue
                if self.filter_files and not file_mentions_item(q, ftitle) and not (
                        secs and sec and title_is_item(q, title)):
                    continue
                hits.append(ImageHit(url=url, source=self.name, page_url=page_url,
                                     title=f"{host.split('.')[0]}: {title} — {sec + ' — ' if sec else ''}{ftitle}",
                                     width=info.get("width"), height=info.get("height")))
                self._ranks[id(hits[-1])] = _section_rank(sec)
        return self.order(match.Query(query), hits)

    def order(self, q: match.Query, hits: list[ImageHit]) -> list[ImageHit]:
        return sorted(hits, key=lambda h: self._ranks.pop(id(h), 3))

    async def _wikitext(self, api: str, title: str) -> str:
        j = await net.get_json(api, params={"action": "parse", "page": title, "prop": "wikitext",
                                            "format": "json", "redirects": "1"})
        wt = (j.get("parse") or {}).get("wikitext", "")
        return wt.get("*", "") if isinstance(wt, dict) else (wt or "")


class GunplaWiki(_FandomBase):
    name = "gunpla_wiki"
    group = "gundam"
    label = "Gunpla Wiki"

    async def hosts(self, query, opts):
        prof = franchise.detect(query, opts.get("japanese"), opts.get("series"))
        # Bandai kits (any franchise Bandai makes kits of); skip for toys-only lines.
        return [] if prof == "transformers" else ["gunpla.fandom.com"]


class FandomWikis(_FandomBase):
    """The franchise's own wiki (picked by franchise detection / discovered from the series);
    for Transformers that's TFWiki's character pages (animation and comic art)."""
    name = "fandom"
    label = "Fandom / TFWiki"
    toggle = "design"          # anime stills / line art / design pages -> Blueprints
    filter_files = True

    async def hosts(self, query, opts):
        return await franchise.wikis_for(query, opts.get("japanese"), opts.get("series"))

    def terms(self, query: str):
        return search_terms(query)

    def keep_title(self, title: str) -> bool:
        return "/toys" not in title          # toy galleries belong to the TFWiki toys source


