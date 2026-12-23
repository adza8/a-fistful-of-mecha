"""Automatic suggestions for the Japanese name and the (romanised) series.

Runs in parallel, every part optional:
  * Fandom franchise wiki (Gundam Wiki etc.): the mecha page's infobox gives the
    Japanese name (|kanji=) and the series it appears in (|series=).
  * 1999.co.jp: the item on the English shop -> the same item number on the
    Japanese shop -> its Japanese product title.
  * AniList (public GraphQL API, no key): English series name -> romaji title
    (what Settei Dreams uses) + Japanese title.
The UI shows these as one-click suggestions; nothing is saved until you pick one.
"""
from __future__ import annotations

import asyncio
import re
from urllib.parse import quote

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from . import net
from .config import SETTINGS
from .sources import match

BASE_1999 = "https://www.1999.co.jp"
TRAILING_KIND = re.compile(r"\s*[（(](?:プラモデル|完成品|パーツ|フィギュア|塗装済み完成品|ガレージキット|キャラクタープラモデル)[)）]\s*$")
ANILIST = "https://graphql.anilist.co"
ANILIST_Q = """query($s:String){ Page(perPage:5){ media(search:$s, type:ANIME){
  title{ romaji english native } synonyms format startDate{ year } } } }"""


# ---------------------------------------------------------------- 1999.co.jp

def _search_results(html: str) -> list[tuple[str, str]]:
    out = []
    for a in HTMLParser(html).css("a.c-card__info-links"):
        href = a.attributes.get("href") or ""
        t = a.css_first(".c-card__title")
        m = re.search(r"/eng/(\d{8})", href)
        if m and t:
            out.append((t.text(strip=True), m.group(1)))
    return out


async def _jp_title_1999(item: str) -> str | None:
    h = HTMLParser(await net.get_text(f"{BASE_1999}/{item}")).css_first(".c-product-detail__info-title")
    return h.text(strip=True) if h else None


async def from_1999(english: str, limit: int = 2) -> list[dict]:
    async def fetch(q: str):
        return _search_results(await net.get_text(f"{BASE_1999}/eng/search", params={"searchkey": q}))

    ranked = await match.gather(english, fetch, limit, max_variants=4)
    titles = await asyncio.gather(*(_jp_title_1999(item) for _t, item, _s in ranked), return_exceptions=True)
    out = []
    for (en_title, item, _s), jp in zip(ranked, titles):
        if isinstance(jp, str) and jp:
            out.append({"value": TRAILING_KIND.sub("", jp), "source": "1999.co.jp", "note": en_title,
                        "url": f"{BASE_1999}/{item}"})
    return out


# ------------------------------------------------------------- Fandom wikis

_LINK = re.compile(r"\[\[(?:[^|\]]*\|)?([^\]]+)\]\]")


def _clean(v: str) -> str:
    v = _LINK.sub(r"\1", v)
    v = re.sub(r"<[^>]+>|\{\{[^}]*\}\}|'''?", "", v)
    return re.sub(r"~\d+(~\d+)?", "", v).strip(" ,;")


def parse_infobox(wikitext: str) -> dict:
    out: dict = {}
    m = re.search(r"^\|\s*(?:kanji|japanese|jpname|japanese_name|name_jp|jname|nihongo)\s*=\s*(.+)$", wikitext, re.M | re.I)
    if m and match._has_cjk(m.group(1)):
        out["japanese"] = _clean(m.group(1))
    else:
        n = re.search(r"\{\{\s*nihongo\s*\|[^|}]*\|([^|}]+)", wikitext, re.I)
        if n and match._has_cjk(n.group(1)):
            out["japanese"] = _clean(n.group(1))
    s = re.search(r"^\|\s*(?:series|appearance|appearances|first_appearance|anime)\s*=\s*(.+)$", wikitext, re.M | re.I)
    if s:
        series = [_clean(x) for x in re.split(r",|<br\s*/?>|\n", s.group(1)) if _clean(x)]
        if series:
            out["series"] = series[:3]
    return out


async def from_wikis(english: str, series: str | None = None) -> list[dict]:
    from .sources.gunpla_wiki import search_terms   # same phrasing the Fandom source uses
    from . import franchise
    hosts = (await franchise.wikis_for(english, series=series))[:6]
    terms = search_terms(english)
    if not terms:
        return []

    async def one(host: str):
        api = franchise.api_url(host)

        async def fetch(q: str):
            j = await net.get_json(api, params={"action": "query", "list": "search", "srsearch": q,
                                                "srlimit": "10", "format": "json", "formatversion": "2"})
            return [(p["title"], p["title"]) for p in j.get("query", {}).get("search", [])]

        ranked = await match.gather(english, fetch, 1, variants=terms)
        if not ranked or ranked[0][2] < 0.6:
            return None
        title = ranked[0][0]
        j = await net.get_json(api, params={"action": "parse", "page": title, "prop": "wikitext", "section": "0",
                                            "format": "json", "formatversion": "2", "redirects": "1"})
        info = parse_infobox((j.get("parse") or {}).get("wikitext", ""))
        if info:
            info.update(page=title, host=host, url=franchise.page_url(host, title),
                        score=ranked[0][2])
        return info or None

    found = [r for r in await asyncio.gather(*(one(h) for h in hosts), return_exceptions=True) if isinstance(r, dict)]
    found.sort(key=lambda r: -r["score"])
    return found


# ------------------------------------------------------------------ AniList

async def anilist(series: str) -> list[dict]:
    async with net._gate(ANILIST):
        r = await net.client().post(ANILIST, json={"query": ANILIST_Q, "variables": {"s": series}},
                                    headers={"Accept": "application/json"})
    if r.status_code != 200:
        raise net.FetchError(f"AniList HTTP {r.status_code}")
    out = []
    for m in ((r.json().get("data") or {}).get("Page") or {}).get("media") or []:
        t = m.get("title") or {}
        out.append({"romaji": t.get("romaji"), "english": t.get("english"), "native": t.get("native"),
                    "synonyms": m.get("synonyms") or [], "format": m.get("format"),
                    "year": (m.get("startDate") or {}).get("year")})
    return out


# ------------------------------------------------------------------ combined

async def suggest(english: str, series_hint: str | None = None) -> dict:
    wikis, shop = await asyncio.gather(from_wikis(english, series_hint), from_1999(english), return_exceptions=True)
    wikis = wikis if isinstance(wikis, list) else []
    shop = shop if isinstance(shop, list) else []

    japanese: list[dict] = []
    for w in wikis[:2]:
        if w.get("japanese"):
            japanese.append({"value": w["japanese"], "source": w["host"].split(".")[0] + " wiki",
                             "note": f"mecha name, from “{w['page']}”", "url": w["url"]})
    japanese += shop
    seen = set()
    japanese = [j for j in japanese if not (j["value"] in seen or seen.add(j["value"]))]

    # Series: the user's own hint first, else the wiki's first listed series; romanise with AniList.
    names = [series_hint] if series_hint else []
    for w in wikis[:1]:
        names += w.get("series", [])[:2]
    series: list[dict] = []
    for name in [n for n in dict.fromkeys(names) if n][:2]:
        try:
            for a in (await anilist(name))[:2]:
                if a.get("romaji"):
                    series.append({**a, "from": name})
        except Exception:
            series.append({"romaji": None, "english": name, "native": None, "from": name})
    seen = set()
    series = [s for s in series if not (s.get("romaji") in seen or seen.add(s.get("romaji")))][:4]
    return {"japanese": japanese, "series": series}
