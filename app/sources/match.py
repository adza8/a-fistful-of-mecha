"""Title matching and query variants shared by the shop adapters.

A query is split into three kinds of words:
  grade   - EG / HG / HGUC / RG / MG / PG / SD / RE ... (also "entry grade" etc.)
  generic - words almost every listing has: gundam, mobile suit, robot spirits, 1/144...
  core    - everything else: the words that actually identify the item (nu, reginleif)

A title must contain every core word as a whole word; matching only "EG" and
"Gundam" is not enough. The grade then decides ranking: same grade first, other
grades after. Shop search engines are also bad with abbreviations (HLJ matches
"EG" against "Aegis"), so each search is tried with grades spelled out too.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Awaitable, Callable

# grade key -> every way listings write it (normalised, space-separated)
GRADES: dict[str, list[str]] = {
    "eg": ["eg", "entry grade", "エントリーグレード"],
    "hg": ["hg", "hguc", "hgce", "hgbf", "hgbd", "hgac", "hgfc", "hgaw", "hgib", "hgto", "hgtb", "hggt", "high grade",
           "ハイグレード"],
    "rg": ["rg", "real grade", "リアルグレード"],
    "mg": ["mg", "master grade", "マスターグレード"],
    "mgex": ["mgex", "mg ex"],
    "mgsd": ["mgsd"],
    "pg": ["pg", "perfect grade", "パーフェクトグレード"],
    "sd": ["sd", "bb", "sdcs", "sdex"],
    "re": ["re 100", "re100"],
    "fm": ["fm", "full mechanics"],
    "hirm": ["hirm", "hi resolution", "hi-resolution model"],
    "hmm": ["hmm", "highend master model"],          # Kotobukiya Zoids
}
# Abbreviation -> grade key, for words the user types.
GRADE_WORDS = {"eg": "eg", "hg": "hg", "hguc": "hg", "hgce": "hg", "rg": "rg", "mg": "mg", "mgex": "mgex",
               "mgsd": "mgsd", "pg": "pg", "sd": "sd", "re100": "re", "fm": "fm", "hirm": "hirm", "hmm": "hmm"}
GRADE_SPELLED = {"eg": "entry grade", "hg": "high grade", "rg": "real grade", "mg": "master grade",
                 "pg": "perfect grade", "fm": "full mechanics"}
GENERIC = {"gundam", "gunpla", "mobile", "suit", "ms", "robot", "spirits", "damashii", "tamashii", "moderoid",
           "plastic", "model", "kit", "ver", "version", "the", "of", "and", "a", "1", "144", "100", "60", "48",
           "scale", "bandai", "side", "grade", "entry", "high", "real", "master", "perfect", "ガンダム", "robot魂", "魂"}
SYNONYMS_EN = {"robot damashii": "robot spirits", "robot tamashii": "robot spirits",
               "turn a": "turna", "turn-a": "turna", "turn ａ": "turna"}


def jp_prep(s: str) -> str:
    """Japanese unit/type markers -> the forms the matcher understands:
    イングラム3号機 -> イングラム 3 (a unit number, like 'Ingram 3'); 98式AV -> AV-98; 型J9 -> J9."""
    s = unicodedata.normalize("NFKC", s or "")
    s = re.sub(r"(\d+)\s*号機", r" \1 ", s)
    s = re.sub(r"(\d+)式\s*([A-Za-z]{1,4})(?![A-Za-z])", r" \2-\1 ", s)
    s = re.sub(r"(\d+)式", r" \1 ", s)
    s = re.sub(r"型(?=\s*[A-Za-z0-9])", " ", s)
    return s
JUNK_TITLE = re.compile(r"t-?shirt|hoodie|keychain|key chain|sticker|decal|marking|wafer|acrylic stand|towel|mug|"
                        r"clear file|tote|badge|poster|apparel|cap\b|socks|"
                        r"Tシャツ|キーホルダー|ステッカー|デカール|アクリル|タオル|マグ", re.I)


# Model numbers: RX-93, MS-07B-3, XXXG-01W, RX-93ff, AGX-04, Ez-8
MODEL_RE = re.compile(r"(?<![a-z0-9])[a-z]{1,6}-?\d{1,4}(?:[a-z0-9]*)(?:-[a-z0-9]+)*(?![a-z0-9])", re.I)


def _acronyms(s: str) -> str:
    # "A.N.I.M.E." -> "anime", "S.H." -> "sh"
    return re.sub(r"(?<![a-z])((?:[a-z]\.){2,}[a-z]?\.?)", lambda m: m.group(1).replace(".", ""), s)


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "").lower()
    s = _acronyms(s)
    s = s.replace("ハイニュー", "hi ν").replace("ニュー", "ν") if "ニューガンダム" in s or "ハイニュー" in s else s
    s = s.replace("ν", " nu ").replace("ξ", " xi ")   # "νGUNDAM", "Hi-νガンダム" -> separate word
    s = s.replace("∀", " turna ").replace("ターンエー", " turna ")   # ∀ガンダム = Turn A Gundam
    s = re.sub(r"(?<=[a-z])['’](?=[a-z])", "", s)       # char's -> chars
    return re.sub(r"[\s・\-_/.,:;!?'\"()\[\]（）「」【】<>＜＞~〜♦️♦]+", " ", s).strip()


def _has_cjk(s: str) -> bool:
    return any(ord(c) > 0x2E80 for c in s)


def model_codes(text: str) -> list[str]:
    """Model numbers in the user's own spelling, e.g. ['MS-07B-3']. Grade words like RE100 excluded."""
    raw = unicodedata.normalize("NFKC", text or "")
    out = []
    for m in MODEL_RE.findall(raw):
        if m.lower().replace("-", "") in GRADE_WORDS or m.lower() in ("re100",):
            continue
        if m not in out:
            out.append(m)
    return out


def _compact(s: str) -> str:
    return norm(s).replace(" ", "")


ROMAN = {"ii": "2", "iii": "3", "iv": "4", "vi": "6"}          # "v" left out: V Gundam
# Toy lines / size classes / series labels: nice to match, never required
# (an "MP-52 Starscream" listing often doesn't say "Masterpiece").
OPTIONAL_WORDS = {"masterpiece", "studio", "series", "legacy", "generations", "kingdom", "siege", "earthrise",
                  "deluxe", "voyager", "leader", "commander", "titan", "core", "class", "takara", "tomy", "hasbro",
                  "premium", "finish", "dx", "chogokin", "soul", "metal", "build", "riobot", "sentinel",
                  "figure", "action", "toy", "toys", "re", "edition", "limited", "exclusive"}
# Words that mean the same thing in listings.
TOKEN_SYNONYMS = {
    "gouf": {"グフ"}, "custom": {"カスタム"}, "zaku": {"ザク"}, "dom": {"ドム"}, "rick": {"リック"},
    "gelgoog": {"ゲルググ"}, "sazabi": {"サザビー"}, "jegan": {"ジェガン"}, "char": {"シャア"}, "chars": {"シャア"},
    "turna": {"∀", "ターンエー"}, "griffon": {"グリフォン"}, "scopedog": {"スコープドッグ"}, "reginleif": {"レギンレイヴ"},
    "eva": {"evangelion", "エヴァンゲリオン", "エヴァ"}, "evangelion": {"eva", "エヴァンゲリオン", "エヴァ"},
    "mk": {"mark"}, "mark": {"mk"}, "86": {"eighty", "エイティシックス"},
    "valkyrie": {"バルキリー"}, "ingram": {"イングラム"}, "lancelot": {"ランスロット"},
    "starscream": {"スタースクリーム"}, "optimus": {"コンボイ", "convoy"}, "megatron": {"メガトロン"},
}
# Unit numbers -> canonical model code, plus how Japanese listings write them.
MODEL_CANON = {"model02": "unit02", "productionmodel02": "unit02", "type01": "unit01", "testtype01": "unit01",
               "prototype00": "unit00", "eva00": "unit00", "eva01": "unit01", "eva02": "unit02", "eva03": "unit03", "eva04": "unit04",
               "eva08": "unit08", "eva13": "unit13", "evaunit01": "unit01", "evaunit02": "unit02"}
MODEL_JP = {"unit00": ["零号機"], "unit01": ["初号機", "testtype"], "unit02": ["2号機", "弐号機", "productionmodel"],
            "unit03": ["3号機", "参号機"], "unit04": ["4号機"], "unit08": ["8号機"], "unit13": ["13号機"]}
_JP_TO_MODEL = {jp: m for m, jps in MODEL_JP.items() for jp in jps if not jp.isascii()}


def canon_model(m: str) -> str:
    c = _compact(m)
    c = re.sub(r"^unit0*(\d)$", lambda x: f"unit0{x.group(1)}", c)   # unit1 -> unit01
    return MODEL_CANON.get(c, c)


def title_models(title: str) -> set[str]:
    raw = unicodedata.normalize("NFKC", title or "")
    out = {canon_model(m) for m in model_codes(raw)}
    out |= {m for jp, m in _JP_TO_MODEL.items() if jp in raw}
    return out


def _model_prefix(m: str) -> str:
    x = re.match(r"[a-z]+", m)
    return x.group(0) if x else ""


def model_conflict(q_models: list[str], t_models: set[str]) -> bool:
    """True if the title names a *different* unit/model of the same family (VF-1J vs VF-1S,
    Unit-02 vs Unit-01, GP02 vs GP01). A title with no model number is never a conflict."""
    for qm in q_models:
        same = [tm for tm in t_models if _model_prefix(tm) and _model_prefix(tm) == _model_prefix(qm)]
        if same and not any(tm.startswith(qm) or qm.startswith(tm) for tm in same):
            return True
    return False


def _num(w: str) -> str | None:
    if w.isdigit() and len(w) <= 2:
        return str(int(w))
    return ROMAN.get(w)


def number_pairs(text: str) -> dict[str, set[str]]:
    """'zaku ii' -> {zaku: {2}}, 'ingram 3' -> {ingram: {3}}, 'mk-ii' -> {mark: {2}}"""
    words = norm(jp_prep(text)).split()
    out: dict[str, set[str]] = {}
    skip = ("scale", "no", "ver", "version", "vol", "unit", "type", "number")
    for i in range(len(words) - 1):
        w = words[i]
        if not (w.isalpha() and len(w) >= 2) or w in GRADE_WORDS or w in skip:
            continue
        n = _num(words[i + 1])
        # "Ingram Unit 2", "Ingram No. 3"
        if not n and words[i + 1] in ("unit", "no", "type", "number") and i + 2 < len(words):
            n = _num(words[i + 2])
        if n:
            out.setdefault("mark" if w == "mk" else w, set()).add(n)
    return out


class Query:
    """Parsed query: grade, core words (must all appear), optional words (bonus), model numbers (bonus)."""

    def __init__(self, text: str):
        self.text = text
        self.models = [canon_model(m) for m in model_codes(apply_synonyms(text))]
        self.pairs = number_pairs(apply_synonyms(text))
        raw = unicodedata.normalize("NFKC", apply_synonyms(text)).lower()
        for m in model_codes(raw):                 # take model numbers out before splitting words
            raw = raw.replace(m.lower(), " ")
        words = norm(raw).split()
        self.grade: str | None = None
        self.core: list[set[str]] = []
        self.core_words: list[str] = []      # what was actually typed, one per core slot
        self.generic: list[str] = []
        self.optional: list[str] = []
        i = 0
        while i < len(words):
            w = words[i]
            two = " ".join(words[i:i + 2])
            g = GRADE_WORDS.get(w) or next((k for k, forms in GRADES.items() if two in forms and " " in two), None)
            if g:
                if not self.grade:
                    self.grade = g
                # a repeated grade ("Entry Grade ... EG") is just noise
                i += 2 if (" " in two and two in GRADES.get(g, [])) else 1
                continue
            if w in ("ver", "version") and i + 1 < len(words):
                # "ver. A.N.I.M.E.", "Ver.Ka": a line tag; nice to match, not required
                self.optional.append(words[i + 1])
                i += 2
                continue
            if (any(c.isdigit() for c in w) and not _has_cjk(w)) or w in OPTIONAL_WORDS:
                self.optional.append(w)        # stray numbers / codes / toy-line labels never decide a match
            elif w in GENERIC:
                self.generic.append(w)
            elif w == "v" and (i + 1 < len(words) and words[i + 1] in ("gundam", "ガンダム")):
                # "V Gundam" is how ν is often typed, but V (Victory) Gundam is also real: accept both.
                self.core.append({"v", "nu"})
                self.core_words.append("nu")
            elif w in ROMAN:
                self.core.append({w, ROMAN[w]})
                self.core_words.append(w)
            else:
                self.core.append({w} | TOKEN_SYNONYMS.get(w, set()))
                self.core_words.append(w)
            i += 1


def apply_synonyms(q: str) -> str:
    low = jp_prep(q).lower()
    for a, b in SYNONYMS_EN.items():
        low = re.sub(rf"\b{re.escape(a)}\b", b, low)
    return low


def _title_grades(nt: str) -> set[str]:
    padded = f" {nt} "
    return {k for k, forms in GRADES.items() if any(f" {f} " in padded for f in forms)}


def score(query: str | Query, title: str) -> float:
    """0 = not this item. Higher = better (same grade, fewer unexplained extra words)."""
    q = query if isinstance(query, Query) else Query(query)
    if not title:
        return 0.0
    nt = norm(title)
    words = nt.split()
    compact = nt.replace(" ", "")
    # A different unit of the same family is a different item, however well the name matches.
    if q.models and model_conflict(q.models, title_models(title)):
        return 0.0
    if q.pairs:
        tp = number_pairs(title)
        if any(w in tp and not (nums & tp[w]) for w, nums in q.pairs.items()):
            return 0.0      # Zaku II vs Zaku III, Ingram 1 vs Ingram 3
    nq = norm(q.text)
    # Whole query present as a phrase (word-bounded, so "nu gundam" doesn't hit "hi-nu gundam");
    # Japanese has no spaces, so compare compacted strings there.
    if nq and len(nq) >= 4 and (f" {nq} " in f" {nt} " or (_has_cjk(nq) and nq.replace(" ", "") in compact)):
        base = 1.0
    else:
        base = None

    matched_idx: list[int] = []
    # All core words run together ("new arhan" -> "newarhan" in a romanised slug) also counts.
    joined = "".join(q.core_words)
    if base is None and len(q.core) > 1 and len(joined) >= 6 and joined in compact:
        base = 0.6
    for alts in q.core:
        idx = next((i for i, w in enumerate(words) if w in alts), None)
        if idx is None:
            # Longer words / Japanese can sit inside a longer token ("AGX-04Reginleif", "νガンダム用",
            # romanised slugs like "rickdias").
            if any((len(a) >= 4 or _has_cjk(a)) and a in compact for a in alts):
                continue
            if base is None:
                return 0.0
        else:
            matched_idx.append(idx)

    model_hits = sum(1 for m in q.models if m and (m in compact or any(_compact(j) in compact for j in MODEL_JP.get(m, []))))
    if not q.core:
        if q.models:      # only a model number to go on ("RX-78-2 Gundam"): it must be there
            if not model_hits:
                return 0.0
        elif not all(w in words for w in q.generic):   # e.g. "eg gundam": require every word
            return 0.0

    s = base if base is not None else 0.6
    tg = _title_grades(nt)
    if q.grade:
        if q.grade in tg:
            s += 0.25
        elif tg:
            return 0.0         # RG asked, HGUC/MG listing: a different kit
    if q.generic:
        s += 0.1 * sum(1 for w in q.generic if w in words) / len(q.generic)
    s += min(0.1, 0.05 * model_hits)
    s += min(0.1, 0.05 * sum(1 for w in q.optional if w in words or (len(w) >= 3 and w in compact)))
    # Unexplained words right next to the core word usually mean a different MS
    # ("Hi-Nu" when you asked for "Nu", "FA-93HWS Nu").
    query_words = {w for alts in q.core for w in alts} | set(q.generic) | set(q.optional)
    raw = unicodedata.normalize("NFKC", title).lower().replace("ν", "nu")
    # Slight preference for the plain kit over recolours/bundles with long extra names.
    extra = [w for w in words if w not in query_words and w not in GENERIC and not _title_grades(w)
             and not any(c.isdigit() for c in w)]
    s -= min(0.15, 0.015 * len(extra))
    for i in matched_idx:
        for j in (i - 1, i + 1):
            if 0 <= j < len(words):
                w = words[j]
                if w in query_words or w in GENERIC or _title_grades(w) or any(c.isdigit() for c in w):
                    continue   # model numbers (MS-18E, RX-93) are fine next to the name
                pair = f"{w}-{words[i]}" if j < i else f"{words[i]}-{w}"
                s -= 0.25 if pair in raw else 0.08   # hyphen-joined = a different name ("Hi-Nu")
    return round(s, 3)


# Add-ons sold for a kit ("Water Decal for RG RX-78-2", "LED Unit for MG...", "νガンダム用 拡張パーツ").
ACCESSORY = re.compile(r"\bfor\b|(?<![専汎兼])用(?!途)|\b(?:led unit|detail[- ]?up|upgrade (?:parts|kit)|conversion|weapon set|"
                       r"effect parts|action base|display stand|photo-?etch|metal parts|resin|water slide|"
                       r"dry transfer|panel line|tool|nipper|paint|primer|thinner|brush)\b|拡張|改造|エッチング|水転写",
                       re.I)


def rank(query: str, items: list[tuple[str, str]], min_score: float = 0.3, limit: int = 4) -> list[tuple[str, str, float]]:
    """items: [(title, url)] -> best matches [(title, url, score)], merchandise and add-ons dropped."""
    q = Query(query)
    best: dict[str, tuple[str, str, float]] = {}
    want_acc = bool(ACCESSORY.search(query))
    for title, url in items:
        if not url or JUNK_TITLE.search(title or "") or (not want_acc and ACCESSORY.search(title or "")):
            continue
        s = score(q, title)
        if s >= min_score and (url not in best or s > best[url][2]):
            best[url] = (title, url, s)
    return sorted(best.values(), key=lambda x: -x[2])[:limit]


# Words that appear in many kit names, so they make poor search keywords on their own.
COMMON_NAME_WORDS = {"custom", "type", "unit", "armor", "armour", "full", "heavy", "mass", "production", "commander",
                     "char", "char's", "chars", "kai", "special", "mobility", "ground", "assault", "plus", "set",
                     "high", "space", "colony", "test", "prototype", "kit", "weapon", "weapons", "option", "parts",
                     "clear", "color", "colour", "limited", "titanium", "finish", "coating", "metallic", "team",
                     "カスタム", "タイプ", "専用", "量産型", "セット"}


def priority_keyword(query: str) -> str | None:
    """The single most distinctive word, in the spelling Bandai's sites use (ν, ξ).
    Their search ORs words and sorts by date, so one rare word + reading every
    results page beats the full name."""
    q = Query(query)
    words = [("ν" if "nu" in alts else "ξ" if "xi" in alts else max(alts, key=len)) for alts in q.core]
    if not words:
        return None
    for greek in ("ν", "ξ"):
        if greek in words:
            return greek
    rare = [w for w in words if norm(w) not in COMMON_NAME_WORDS] or words
    return max(reversed(rare), key=len)   # ties -> later word ("rick dom zwei" -> zwei)


def cjk_phrases(text: str) -> list[str]:
    """Japanese name pieces exactly as typed ("グフ・カスタム"), brand-only pieces dropped, longest first."""
    out = []
    for w in unicodedata.normalize("NFKC", text or "").split():
        w = w.strip("<>＜＞()（）[]【】「」")
        if _has_cjk(w) and norm(w) not in GENERIC and norm(w).replace(" ", "") not in GENERIC:
            out.append(w)
    return sorted(dict.fromkeys(out), key=len, reverse=True)


def search_variants(query: str, max_variants: int = 4) -> list[str]:
    """Ways to phrase the query for a shop's own search box, best first."""
    q = apply_synonyms(query)
    words = q.split()
    spell = lambda ws: " ".join(GRADE_SPELLED.get(w.lower(), w) for w in ws)
    to_nu = lambda ws: ["nu" if w.lower() == "v" else w for w in ws]
    has_v = any(w.lower() == "v" for w in words)
    out = [spell(words)]
    if has_v:
        out.append(spell(to_nu(words)))
    out += [q, query]
    if has_v:
        out.append(" ".join(to_nu(words)))
    # Core words only (+ "gundam"), for engines that choke on grade words.
    parsed = Query(query)
    if _has_cjk(query):   # keep the user's own spelling (ν, katakana) and try it second
        core = " ".join(w for w in query.split() if w.lower() not in GRADE_WORDS and norm(w) not in GENERIC)
        if core and core != query:
            out.insert(1, core)
    else:
        core = " ".join(parsed.core_words)
        if core:
            out.append(f"{core} {'gundam' if 'gundam' in parsed.generic else ''}".strip())
    seen, res = set(), []
    for v in out:
        v = re.sub(r"\s+", " ", v).strip()
        if v and v.lower() not in seen:
            seen.add(v.lower())
            res.append(v)
    return res[:max_variants]


async def gather(query: str, fetch: Callable[[str], Awaitable[list[tuple[str, str]]]], limit: int,
                 max_variants: int = 3, variants: list[str] | None = None) -> list[tuple[str, str, float]]:
    """Run the shop search with several phrasings until enough good matches turn up.
    Every candidate is scored against the user's original query."""
    pool: list[tuple[str, str]] = []
    errors: list[str] = []
    q = Query(query)
    good_bar = 0.8 if q.grade else 0.6          # with a grade given, "good" means grade matched too
    for n, v in enumerate(variants if variants is not None else search_variants(query, max_variants), 1):
        try:
            pool.extend(await fetch(v))
        except Exception as e:   # one phrasing failing shouldn't sink the others
            errors.append(f"{v!r}: {e}")
            continue
        good = [r for r in rank(query, pool, limit=limit) if r[2] >= good_bar]
        if len(good) >= limit or (good and n >= 2):
            break
    if not pool and errors:
        raise RuntimeError("; ".join(errors))
    ranked = rank(query, pool, limit=limit)
    if ranked and ranked[0][2] >= good_bar:
        # The exact grade exists: leave other grades (RG/MG ν when you asked for EG) out.
        ranked = [r for r in ranked if r[2] >= 0.6]
    return ranked


# English series names -> how Japanese-sourced sites romanise them.
SERIES_ALIASES = {
    "mobile suit": "kidou senshi", "mobile police": "kidou keisatsu", "char's counterattack": "gyakushuu no char",
    "chars counterattack": "gyakushuu no char", "iron-blooded orphans": "tekketsu no orphans",
    "iron blooded orphans": "tekketsu no orphans", "witch from mercury": "suisei no majo",
    "08th ms team": "08 shotai", "stardust memory": "0083", "war in the pocket": "0080",
    "evangelion": "evangelion", "neon genesis": "shinseiki", "super dimension fortress": "choujikuu yousai",
    "gundam wing": "gundam wing", "g gundam": "g gundam", "gurren lagann": "gurren lagann",
    "eureka seven": "eureka seven", "knights of sidonia": "sidonia no kishi", "patlabor": "patlabor",
}


def series_score(user: str, title: str) -> float:
    """How well a typed series name matches a (romanised) series title: share of words found."""
    u = user.lower()
    for a, b in SERIES_ALIASES.items():
        u = u.replace(a, b)
    words = [w for w in norm(u).split() if w not in ("the", "of", "no", "movie")]
    if not words:
        return 0.0
    nt = norm(title)
    tw, compact = nt.split(), nt.replace(" ", "")
    hits = sum(1 for w in words if w in tw or (len(w) >= 4 and w in compact))
    return hits / len(words)


# ---------------------------------------------------------------- variant / product line
# Different spellings of the same line, folded to one token before comparing.
LINE_FOLD = [
    (r"\bmasterpiece\b|マスターピース", " mp "),
    (r"\bstudio series\b|スタジオシリーズ", " ss "),
    (r"\brobot\s*(?:spirits|damashii|tamashii)\b|robot魂|ロボット魂|ロボ魂", " robotspirits "),
    (r"\bmetal build\b|メタルビルド", " metalbuild "),
    (r"\bmetal robot\b|メタルロボット", " metalrobot "),
    (r"\bclassic class\b", " classicclass "),
    (r"\bgalaxy version\b", " galaxyversion "),
    (r"\bamk pro\b", " amkpro "),
    (r"\bver(?:sion)?\.?\s*ka\b|ver\.?ka\b", " verka "),
    (r"\bver(?:sion)?\.?\s*a\.?n\.?i\.?m\.?e\.?", " veranime "),
    (r"\bmoderoid\b|モデロイド", " moderoid "),
    (r"\bplamax\b|プラマックス", " plamax "),
    (r"\bhmm\b|highend master model", " hmm "),
    (r"\blegacy\b|レガシー", " legacy "),
    (r"\bgenerations?\b|ジェネレーションズ", " generations "),
    (r"\bdeluxe\b|デラックス", " deluxe "),
    (r"\bvoyager\b|ボイジャー", " voyager "),
    (r"\bleader\b|リーダー", " leader "),
    (r"\bcommander\b|コマンダー", " commander "),
]
_VARIANT_SKIP = {"ver", "version", "class", "series", "the", "of", "and", "1", "edition"}


def _fold(text: str) -> str:
    s = _acronyms(unicodedata.normalize("NFKC", text or "").lower())
    s = " " + re.sub(r"[-_/]+", " ", jp_prep(s)) + " "      # STUDIO-SERIES-86 -> studio series 86
    for rx, rep in LINE_FOLD:
        s = re.sub(rx, rep, s, flags=re.I)
    s = re.sub(r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])", " ", norm(s))     # "ss86-12" -> "ss 86 12"
    return " " + s + " "


def variant_ok(variant: str | None, title: str | None) -> bool:
    """Every part of the Variant / product line field has to be in the result's title:
    its grade (RG = Real Grade), model/ID numbers (MP-52, 86-12), line names (Studio Series = SS,
    Masterpiece = MP, Robot Spirits = ROBOT魂) and any other word or number."""
    if not variant or not variant.strip():
        return True
    if not title:
        return False
    v = Query(variant)
    ft = _fold(title)
    words = ft.split()
    compact = ft.replace(" ", "")
    if v.grade and v.grade not in _title_grades(norm(title)) and v.grade not in words:
        return False
    spaced = [ft, " " + re.sub(r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])", " ", norm(title)) + " "]
    checked: list[str] = []
    for code in model_codes(variant):               # MP-52, 86-12, MS-07B-3 (MP-5 isn't MP-52)
        m = canon_model(code)
        if not m or re.match(r"(?:series|class|ver|version|edition|wave)\d", m):
            continue                                # "Studio-Series-86": a line + number, not a model code
        groups = re.findall(r"[a-z]+|\d+", m)
        pat = r"(?<![a-z0-9])" + r"\s*".join(map(re.escape, groups)) + r"(?![0-9])"
        if not any(re.search(pat, t) for t in spaced):
            return False
        checked.append(code)
    fv = _fold(variant)
    for code in checked:                            # their words are already checked as models
        for part in re.findall(r"[a-z]+|\d+", norm(code)):
            fv = fv.replace(f" {part} ", " ")
    for w in fv.split():
        grade_words = {x for f in GRADES.get(v.grade or "", []) for x in f.split()}
        if w in _VARIANT_SKIP or (v.grade and (GRADE_WORDS.get(w) == v.grade or w in grade_words)):
            continue
        if w in words or (len(w) >= 4 and w in compact) or (_has_cjk(w) and w in compact):
            continue
        return False
    return True
