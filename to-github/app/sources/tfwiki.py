"""TFWiki toy galleries: "<Character> (<continuity>)/toys" pages, parsed per toy.

A character page lists every toy ever made of them (Starscream (G1)/toys has ~70),
so the page is split into entries and only the toys the query names are kept:

    ==''Masterpiece''==                         <- line (section)
    {{-}}{{anchor|MP52}}                         <- entry boundary + anchor
    [[File:TF-Masterpiece-MP-52-Starscream.jpg|thumb|...]]
    *'''Starscream Ver. 2.0''' ([[June 26]], [[2021]])        (older entries)
    <ul class="iconlist">{{Bp-d1|'''Coronation Starscream''' (Leader Class, 2022)}}</ul>   (newer)
    **''ID number:'' '''MP-52'''   /   :*''Hasbro ID number'': '''86-12'''

Selection, most specific first: an ID you typed (MP-52, 86-12, WFC-K12, SS-76) ->
that toy; otherwise line words (Masterpiece, Studio Series, Legacy...) -> that
section, narrowed by class (Core/Deluxe/Voyager/Leader...) and any other words
(Coronation, Ghost, 2.0). Continuity words (G1, Movie, Armada, Prime...) pick the page.
"""
from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field

from .. import franchise, net
from ..config import SETTINGS
from . import match
from .base import Adapter, ImageHit

HOST = "tfwiki.net"
API = "https://tfwiki.net/mediawiki/api.php"

TOY_BRANDS = {"takara", "tomy", "takaratomy", "hasbro", "toys", "toy", "figure", "official"}
# Third-party makers: their toys aren't on TFWiki at all (the blogs / YouTube cover them).
THIRD_PARTY = {"yolopark", "threezero", "flame", "robosen", "amk", "fanstoys", "xtransbots", "dx9", "zeta",
               "newage", "mastermind", "mmc", "ocular", "maketoys", "toyworld", "badcube", "trumpeter", "blokees",
               "jada", "deformation", "cang"}
THIRD_PARTY_PHRASES = ("iron factory", "planet x", "magic square", "unique toys", "x-transbots", "dr wu", "mech fans")
LINES = {
    # query words -> words that must appear in the section heading
    "masterpiece": "masterpiece", "mp": "masterpiece", "studio": "studio series", "ss": "studio series",
    "legacy": "legacy", "siege": "siege", "earthrise": "earthrise", "kingdom": "kingdom",
    "generations": "generations", "classics": "classics", "united": "united", "henkei": "henkei",
    "authentics": "authentics", "potp": "power of the primes", "combiner": "combiner wars",
    "titans": "titans return", "cyberverse": "cyberverse", "rotb": "rise of the beasts",
    "missing": "missing link", "premium": "premium finish", "dramatic": "dramatic capture",
    "timelines": "timelines", "reactivate": "reactivate", "encore": "encore", "aotp": "age of the primes",
    "selects": "generations selects", "retro": "retro", "alternity": "alternity",
}
CLASSES = {"core", "deluxe", "voyager", "leader", "commander", "titan", "legends", "legend", "scout",
           "ultra", "supreme", "legion", "commemorative", "multi", "pack"}
CONTINUITIES = {"g1", "movie", "bayverse", "armada", "energon", "cybertron", "animated", "prime", "rid",
                "wfc", "earthspark", "cyberverse", "one", "idw", "aligned", "bw", "beast"}
CONT_ALIAS = {"bayverse": "movie", "beast": "bw"}

FILE_RE = re.compile(r"(?<!:)\[\[\s*(?:File|Image):([^|\]]+)", re.I)
GALLERY_FILE_RE = re.compile(r"^\s*(?:File|Image):([^|\n]+)", re.I)
ID_RE = re.compile(r"ID number[:'\s]*'''([^']+)'''", re.I)
TF_ID_RE = re.compile(r"(?<![a-z0-9.])([a-z]{1,4}(?:-[a-z]{1,2})?[- ]?\d{1,3}[a-z]?|\d{2}-\d{1,3})(?![a-z0-9])", re.I)
NAME_RE = re.compile(r"'''+\s*([^']+?)\s*'''+\s*(\([^)\n]*\))?")
ANCHOR_RE = re.compile(r"\{\{anchor\|([^}|]+)", re.I)
MARKER_RE = re.compile(r"^\*'''|\{\{Bp-")
TOY_PAGE = re.compile(r"/(?:[A-Za-z0-9][A-Za-z0-9 '\-]* )?toys$")      # ".../toys", ".../Generations toys"
TFU_RE = re.compile(r"https?://(?:www\.)?tfu\.info/[^\s\]|]+?\.html?", re.I)


def _c(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


@dataclass
class Entry:
    section: str
    files: list[str] = field(default_factory=list)
    name: str = ""
    detail: str = ""
    ids: list[str] = field(default_factory=list)
    anchors: list[str] = field(default_factory=list)
    tfu: list[str] = field(default_factory=list)      # this toy's TFU.info page(s), linked from the entry
    has_marker: bool = False

    @property
    def text(self) -> str:
        return " ".join([self.section, self.name, self.detail, *self.ids, *self.anchors, *self.files])

    @property
    def label(self) -> str:
        bits = [self.section, self.name or "?"]
        if self.ids:
            bits.append("/".join(self.ids))
        return " — ".join(bits)


def parse_entries(wikitext: str) -> list[Entry]:
    entries: list[Entry] = []
    section = ""
    cur: Entry | None = None
    trailing: list[str] = []     # files seen since the current entry's last non-file line
    in_gallery = False

    def new(sec: str) -> Entry:
        e = Entry(section=sec)
        entries.append(e)
        return e

    for line in wikitext.split("\n"):
        s = line.strip()
        h = re.match(r"^==\s*([^=].*?)\s*==\s*$", s)
        if h:
            section = re.sub(r"'{2,}", "", h.group(1)).strip()
            cur, trailing = new(section), []
            continue
        if cur is None:
            cur = new(section)
        if s.startswith("{{-}}"):
            cur, trailing = new(section), []
        if "<gallery" in s.lower():
            in_gallery = True
        if "</gallery" in s.lower():
            in_gallery = False
        anchors = ANCHOR_RE.findall(s)
        files = FILE_RE.findall(s)
        if in_gallery:
            files += GALLERY_FILE_RE.findall(s)
        if MARKER_RE.search(s):
            if cur.has_marker:
                # a second toy in the same block: the images just above it are its own
                moved = [f for f in trailing if f in cur.files]
                cur.files = [f for f in cur.files if f not in moved]
                cur = new(section)
                cur.files += moved
            m = NAME_RE.search(s)
            if m:
                cur.name = re.sub(r"\[\[|\]\]", "", m.group(1)).strip()
                cur.detail = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", m.group(2) or "").strip("() ")
            cur.has_marker = True
            trailing = []
        cur.anchors += anchors
        cur.ids += [i.strip() for i in ID_RE.findall(s)]
        for u in TFU_RE.findall(s):
            if u not in cur.tfu:
                cur.tfu.append(u)
        for f in files:
            f = f.strip().replace("_", " ")
            if f and f not in cur.files:
                cur.files.append(f)
                trailing.append(f)
        if not files and s and not anchors and not s.startswith("{{-}}") and not MARKER_RE.search(s):
            trailing = []
    return [e for e in entries if e.files or e.tfu]


@dataclass
class ToyQuery:
    name: list[str]            # character words
    ids: list[str]             # compact IDs: mp52, 8612, wfck12
    lines: list[str]           # section heading phrases
    classes: list[str]
    continuity: list[str]
    extra: list[str]           # any other words: coronation, ghost, 20 (ver 2.0), 86
    third_party: bool = False


def parse_query(query: str) -> ToyQuery:
    raw = query.lower().replace("ver.", "ver ")
    third = any(p in raw for p in THIRD_PARTY_PHRASES)
    for p in THIRD_PARTY_PHRASES:
        raw = raw.replace(p, " ")
    ids = []
    for m in TF_ID_RE.findall(raw):
        c = _c(m)
        if c in CONTINUITIES or (re.fullmatch(r"(?:ver|v)\d+|\d+", c) and "-" not in m) or re.search(r"ver\s*" + re.escape(m), raw):
            continue
        ids.append(c)
        raw = re.sub(rf"(?<![a-z0-9]){re.escape(m)}(?![a-z0-9])", " ", raw, count=1)
    words = re.findall(r"[a-z0-9]+", raw)
    lines, classes, cont, name, extra = [], [], [], [], []
    for w in words:
        if w in THIRD_PARTY:
            third = True
            continue
        if w in TOY_BRANDS or w in ("ver", "version", "class", "the", "series", "and"):
            continue
        if w in LINES:
            if LINES[w] not in lines:
                lines.append(LINES[w])
        elif w in CLASSES:
            classes.append("legends" if w == "legend" else w)
        elif w in CONTINUITIES:
            cont.append(CONT_ALIAS.get(w, w))
        elif w.isdigit():
            extra.append(w)
        else:
            name.append(w)
    return ToyQuery(name=name, ids=ids, lines=lines, classes=classes, continuity=cont, extra=extra, third_party=third)


def select(entries: list[Entry], tq: ToyQuery, name_words: list[str]) -> list[Entry]:
    """The toys the query asks for; everything when it only names the character."""
    if tq.ids:
        def id_hit(i: str) -> bool:
            c = _c(i)
            return any(c == q or (len(q) >= 4 and c.endswith(q) and not c[-len(q) - 1].isdigit()) for q in tq.ids)
        by_id = [e for e in entries if any(id_hit(i) for i in e.ids) or any(_c(a) in tq.ids for a in e.anchors)]
        if not by_id:   # IDs not filled in on the wiki: fall back to the file names (MP-52 -> ...MP-52-...)
            pat = re.compile(r"(?<![a-z0-9])(" + "|".join(map(re.escape, tq.ids)) + r")(?![0-9])")
            by_id = [e for e in entries if any(pat.search(_c_keep_sep(f)) for f in e.files)]
        if by_id:
            return by_id
        ss = [i for i in tq.ids if re.fullmatch(r"ss\d{2}", i)]
        if not ss:
            return []
        # "SS86 Starscream": the Studio Series '86 sub-line rather than a TakaraTomy number
        tq = ToyQuery(name=tq.name, ids=[], lines=tq.lines + ["studio series"], classes=tq.classes,
                      continuity=tq.continuity, extra=tq.extra + [i[2:] for i in ss])
    pool = entries
    if tq.lines:
        pool = [e for e in pool if any(all(w in e.section.lower() for w in l.split()) for l in tq.lines)]
    if not tq.lines and not tq.classes and not tq.extra:
        # just a character name (+ words that might be part of a toy's name)
        extra_names = [w for w in tq.name if w not in name_words]
        if not extra_names:
            return entries
    for words, getter in ((tq.classes, lambda e: e.detail + " " + e.name),
                          ([w for w in tq.name if w not in name_words] + tq.extra, lambda e: e.text)):
        if words:
            narrowed = [e for e in pool if all(_word_in(w, getter(e)) for w in words)]
            if narrowed:
                pool = narrowed
            elif not tq.lines:
                return []          # asked for something specific that doesn't exist here
    return pool


def _c_keep_sep(f: str) -> str:
    # "TF-Masterpiece-MP-52-Starscream.jpg" -> "tf masterpiece mp52 starscream jpg"
    s = re.sub(r"([a-z])[-_ ](\d)", r"\1\2", f.lower())
    return re.sub(r"[^a-z0-9]+", " ", s)


def _word_in(w: str, text: str) -> bool:
    t = " " + re.sub(r"[^a-z0-9]+", " ", text.lower()) + " "
    if w.isdigit():
        return f" {w} " in t or bool(re.search(rf"(?<![0-9]){w}(?![0-9])", _c(text)))
    return f" {w} " in t or (len(w) >= 5 and w in _c(text))


class TFWikiToys(Adapter):
    """Official Transformers toys from TFWiki, one toy at a time."""
    name = "tfwiki_toys"
    group = "transformers"
    label = "TFWiki toys"
    kind = "images"
    phase = 2
    supports_jp = False

    async def chosen_entries(self, query: str, opts: dict) -> list[tuple[str, Entry]]:
        """The toy entries the query names, across the character's /toys pages."""
        if franchise.detect(query, opts.get("japanese"), opts.get("series")) != "transformers":
            return []
        tq = parse_query(query)
        if not tq.name or tq.third_party:
            return []
        pages = await self._pages(tq)
        if not pages:
            return []
        texts = await asyncio.gather(*(self._wikitext(p) for p in pages), return_exceptions=True)
        chosen: list[tuple[str, Entry]] = []
        for page, wt in zip(pages, texts):
            if isinstance(wt, str):
                base = _c(page.split(" (")[0])
                name_words = [w for w in tq.name if w in page.lower() or w in base]
                chosen += [(page, e) for e in select(parse_entries(wt), tq, name_words)]
        return chosen

    async def search(self, query: str, lang: str, **opts) -> list[ImageHit]:
        chosen = await self.chosen_entries(query, opts)
        if not chosen:
            return []
        files: dict[str, tuple[str, Entry]] = {}
        for page, e in chosen:
            for f in e.files:
                files.setdefault(f, (page, e))
        info = await self._imageinfo(list(files))
        hits = []
        for f, (page, e) in files.items():
            i = info.get(f)
            if not i or (i.get("width") or 0) < 250:
                continue
            anchor = f"#{e.anchors[0]}" if e.anchors else ""
            hits.append(ImageHit(url=i["url"], source=self.name, page_url=franchise.page_url(HOST, page) + anchor,
                                 title=f"tfwiki: {page} — {e.label} — File:{f}",
                                 width=i.get("width"), height=i.get("height")))
        return hits

    async def _pages(self, tq: ToyQuery) -> list[str]:
        """The character's toy pages: "<Name> (<continuity>)/toys" plus split-off subpages such as
        "Optimus Prime (G1)/Generations toys" (big characters' lists are split across several)."""
        name = " ".join(tq.name)
        found: list[str] = []
        for term in (f"{name} toys", name):
            j = await net.get_json(API, params={"action": "query", "list": "search", "srsearch": term,
                                                "srlimit": "20", "format": "json"})
            for p in j.get("query", {}).get("search", []):
                t = p["title"]
                if TOY_PAGE.search(t) and t not in found:
                    found.append(t)
            if found:
                break
        nq = match.Query(name)
        good = [t for t in found if match.score(nq, t.split(" (")[0].split("/")[0]) > 0]
        if tq.continuity:
            want = [t for t in good if any(c in _c(t[t.find("("):]) for c in tq.continuity)]
            good = want or good
        # every toy subpage of the characters found ("X (G1)/toys" -> "X (G1)/Generations toys", ...)
        bases = list(dict.fromkeys(t.split("/")[0] for t in good))[:4]
        for b in bases:
            try:
                j = await net.get_json(API, params={"action": "query", "list": "allpages", "apprefix": b + "/",
                                                    "aplimit": "50", "format": "json"})
            except net.FetchError:
                continue
            for p in j.get("query", {}).get("allpages", []):
                t = p["title"]
                if TOY_PAGE.search(t) and t not in good:
                    good.append(t)
        ordered = sorted(good, key=lambda t: (bases.index(t.split("/")[0]) if t.split("/")[0] in bases else 99,
                                              0 if t.endswith("/toys") else 1))
        return ordered[:8]

    async def _wikitext(self, page: str) -> str:
        raw = await net.get_text(API, cache_s=86400, params={"action": "parse", "page": page, "prop": "wikitext",
                                                              "format": "json", "redirects": "1"})
        j = json.loads(raw)
        wt = (j.get("parse") or {}).get("wikitext", "")
        return wt.get("*", "") if isinstance(wt, dict) else wt

    async def _imageinfo(self, files: list[str]) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for i in range(0, len(files), 50):
            chunk = files[i:i + 50]
            j = await net.get_json(API, params={"action": "query", "titles": "|".join("File:" + f for f in chunk),
                                                "prop": "imageinfo", "iiprop": "url|size|mime", "format": "json"})
            q = j.get("query", {})
            norm = {n["to"]: n["from"] for n in q.get("normalized", [])}
            pages = q.get("pages", {})
            for p in (pages.values() if isinstance(pages, dict) else pages):
                ii = (p.get("imageinfo") or [None])[0]
                if not ii or not str(ii.get("mime", "image/")).startswith("image/"):
                    continue
                t = norm.get(p.get("title", ""), p.get("title", ""))
                out[t.split(":", 1)[-1].replace("_", " ")] = ii
        return out


class TFUInfo(Adapter):
    """TFU.info (tfu.info): a classic per-toy archive (robot/alt mode photos, transformation and
    detail shots). No search there: the TFWiki toy entries the query picks link to their own TFU
    page, and only those pages are opened (the same toy, nothing guessed)."""
    name = "tfu"
    group = "transformers"
    label = "TFU.info"
    kind = "images"
    phase = 2
    supports_jp = False
    MAX_PAGES = 4

    async def search(self, query: str, lang: str, **opts) -> list[ImageHit]:
        chosen = await TFWikiToys().chosen_entries(query, opts)
        pages: list[tuple[str, str]] = []
        for _page, e in chosen:
            for u in e.tfu:
                if u not in [p for p, _ in pages]:
                    pages.append((u, e.label))
        hits: list[ImageHit] = []
        for url, label in pages[: self.MAX_PAGES]:
            try:
                html = await net.get_text(url, cache_s=30 * 86400)
            except net.FetchError:
                continue
            hits += [ImageHit(url=u, source=self.name, page_url=url, title=f"TFU: {label}") for u in tfu_images(html, url)]
        return hits


_TFU_SKIP = re.compile(r"spacer|banner|title_|logo|icon|thumb|patreon|faction|poweredby|redesign", re.I)


def tfu_images(html: str, page_url: str) -> list[str]:
    """Photos in the toy's own folder: full-size links first (robotmode.jpg...), then inline shots."""
    from urllib.parse import urljoin
    base = page_url.rsplit("/", 1)[0] + "/"
    out: list[str] = []
    for attr in ("href", "src"):
        for m in re.findall(attr + r"""\s*=\s*["']([^"']+\.(?:jpe?g|png|gif))["']""", html, re.I):
            u = urljoin(page_url, m)
            rel = u[len(base):] if u.startswith(base) else None
            if rel is None or "/" in rel or _TFU_SKIP.search(rel):
                continue
            if u not in out:
                out.append(u)
    return out[:80]
