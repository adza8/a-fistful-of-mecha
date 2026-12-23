"""Franchise profiles: which wikis, sources and naming rules fit a search.

Detection is keyword based on the English name, Japanese name and series
together ("lancelot" -> Code Geass, "vf-1s" -> Macross, "starscream" ->
Transformers). The profile decides which wikis the Drawings & sketches / Fandom sources
use. Unknown franchises fall back to the "franchise_wikis" setting, and a wiki
for the series is looked for automatically on Fandom (verified via its API,
remembered in .archiver/wikis.json).
"""
from __future__ import annotations

import json
import re
import time

from . import net
from .config import DATA_DIR, SETTINGS

PROFILES: dict[str, dict] = {
    "gundam": {"keys": ["gundam", "gunpla", "zaku", "gouf", "dom", "gelgoog", "sazabi", "zeta", "unicorn", "barbatos",
                        "aerial", "jegan", "rick dias", "kampfer", "ガンダム", "ザク", "グフ", "ms-", "rx-", "msn-", "gp0",
                        "xxxg", "zgmf", "char's", "hguc", "mobile suit"],
               "wikis": ["gundam.fandom.com"]},
    "evangelion": {"keys": ["evangelion", "eva unit", "eva-0", "eva 0", "unit-01", "unit-02", "unit-00", "エヴァ",
                            "初号機", "号機"], "wikis": ["evangelion.fandom.com"]},
    "patlabor": {"keys": ["patlabor", "ingram", "av-98", "av-0", "griffon", "brocken", "peacemaker", "type-7",
                          "パトレイバー", "イングラム"], "wikis": ["patlabor.fandom.com"]},
    "macross": {"keys": ["macross", "valkyrie", "vf-", "yf-", "messiah", "siegfried", "kairos", "destroid",
                         "マクロス", "バルキリー"], "wikis": ["macross.fandom.com"]},
    "code geass": {"keys": ["geass", "knightmare", "lancelot", "guren", "gawain", "shinkiro", "vincent", "sutherland",
                            "gloucester", "tristan", "mordred", "ランスロット", "紅蓮"], "wikis": ["codegeass.fandom.com"]},
    "86": {"keys": ["86", "eighty-six", "eighty six", "juggernaut", "reginleif", "undertaker", "legion", "エイティシックス"],
           "wikis": ["86-eighty-six.fandom.com", "eighty-six.fandom.com"]},
    "transformers": {"keys": ["transformers", "optimus", "megatron", "starscream", "bumblebee", "soundwave", "autobot",
                              "decepticon", "masterpiece", "mp-", "yolopark", "studio series", "threezero", "flame toys",
                              "robosen", "grimlock", "jetfire", "skywarp", "thundercracker", "shockwave", "ultra magnus",
                              "rodimus", "hot rod", "galvatron", "ironhide", "sideswipe", "sunstreaker", "devastator",
                              "omega supreme", "arcee", "unicron", "bonecrusher", "barricade", "blackout", "predaking",
                              "metroplex", "fortress maximus", "optimus primal", "rhinox", "cheetor", "dinobot",
                              "rattrap", "tarantulas", "blackarachnia", "wheeljack", "mirage", "hound", "trailbreaker",
                              "magic square", "dr wu", "dr. wu", "newage", "new age toys", "xtransbots", "x-transbots",
                              "fanstoys", "mastermind creations", "zeta toys", "dx9", "iron factory", "planet x",
                              "maketoys", "toyworld", "cang toys", "ss86", "ss-86", "legacy evolution", "earthrise",
                              "beast wars", "tfsafari", "classic class", "threezero", "dlx",
                              "amk pro", "orion pax", "elita", "b-127", "d-16", "sentinel prime",
                              "トランスフォーマー", "コンボイ"],
                     "wikis": ["tfwiki.net"]},
    "votoms": {"keys": ["votoms", "scopedog", "berserga", "dog carrier", "ボトムズ", "スコープドッグ"], "wikis": ["votoms.fandom.com"]},
    "full metal panic": {"keys": ["full metal panic", "arbalest", "laevatein", "savage", "gernsback", "codarl",
                                  "フルメタル"], "wikis": ["fullmetalpanic.fandom.com"]},
    "zoids": {"keys": ["zoids", "liger", "geno saurer", "gojulas", "hmm ", "ゾイド"], "wikis": ["zoids.fandom.com"]},
    "gurren lagann": {"keys": ["gurren", "lagann", "グレンラガン"], "wikis": ["gurrenlagann.fandom.com"]},
    "mazinger": {"keys": ["mazinger", "mazinkaiser", "grendizer", "マジンガー"], "wikis": ["mazinger.fandom.com", "superrobotwars.fandom.com"]},
    "getter": {"keys": ["getter"], "wikis": ["superrobotwars.fandom.com"]},
    "eureka seven": {"keys": ["eureka seven", "nirvash", "the end lfo"], "wikis": ["eurekaseven.fandom.com"]},
    "armored core": {"keys": ["armored core", "armoured core", "ac6", "steel haze", "アーマード・コア"], "wikis": ["armoredcore.fandom.com"]},
    "gridman": {"keys": ["gridman", "dynazenon", "グリッドマン"], "wikis": ["gridman.fandom.com"]},
    "kyoukai senki": {"keys": ["kyoukai senki", "amaim", "kenbu", "境界戦機"], "wikis": ["kyoukaisenki.fandom.com"]},
}
WIKI_FILE = DATA_DIR / "wikis.json"


def detect(*texts: str | None) -> str | None:
    blob = " " + " ".join(t for t in texts if t).lower() + " "
    best, best_n = None, 0
    for name, p in PROFILES.items():
        # specific keys ("magic square", "starscream") outweigh fragments ("ms-", "rx-")
        n = sum((2 if (" " in k or len(k) >= 7) else 1) for k in p["keys"]
                if (f" {k} " in blob if k.isalnum() and len(k) <= 3 else k in blob))
        if n > best_n:
            best, best_n = name, n
    return best


def api_url(host: str) -> str:
    return "https://tfwiki.net/mediawiki/api.php" if "tfwiki" in host else f"https://{host}/api.php"


def page_url(host: str, title: str) -> str:
    from urllib.parse import quote
    base = "https://tfwiki.net/wiki/" if "tfwiki" in host else f"https://{host}/wiki/"
    return base + quote(title.replace(" ", "_"))


# ------------------------------------------------- wiki discovery / verification

def _known() -> dict:
    try:
        return json.loads(WIKI_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _remember(host: str, ok: bool) -> None:
    k = _known()
    k[host] = {"ok": ok, "checked": time.time()}
    try:
        WIKI_FILE.write_text(json.dumps(k, indent=1), encoding="utf-8")
    except OSError:
        pass


async def wiki_exists(host: str) -> bool:
    k = _known().get(host)
    if k and (k["ok"] or time.time() - k["checked"] < 14 * 86400):
        return k["ok"]
    try:
        j = await net.get_json(api_url(host), params={"action": "query", "meta": "siteinfo", "format": "json"}, retries=0)
        ok = bool((j.get("query") or {}).get("general"))
    except Exception:
        ok = False
    _remember(host, ok)
    return ok


def _slugs(series: str) -> list[str]:
    s = re.sub(r"[^a-z0-9 ]", " ", series.lower())
    words = [w for w in s.split() if w not in ("the", "movie", "season", "kidou", "senshi", "mobile", "suit")]
    out = []
    if words:
        out += ["".join(words), "-".join(words)]
        if len(words) > 1:
            out += [words[0], "".join(words[:2])]
    return [f"{x}.fandom.com" for x in dict.fromkeys(out) if len(x) >= 3]


async def wikis_for(english: str, japanese: str | None = None, series: str | None = None) -> list[str]:
    """Wikis to search for this item: the franchise's own, else discovered from the series, else defaults."""
    prof = detect(english, japanese, series)
    hosts: list[str] = list(PROFILES[prof]["wikis"]) if prof else []
    if not hosts and series:
        for h in _slugs(series)[:4]:
            if await wiki_exists(h):
                hosts.append(h)
                break
    if not hosts:
        hosts = list(SETTINGS.get("franchise_wikis") or [])
    checked = []
    for h in hosts:
        if "tfwiki" in h or await wiki_exists(h):
            checked.append(h)
    return checked or [h for h in SETTINGS.get("franchise_wikis") or []][:4]
