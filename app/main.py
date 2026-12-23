"""A Fistful of Mecha — mecha reference archive (local web app)."""
from __future__ import annotations

import asyncio
import json
import os
import threading
import webbrowser
import time
import traceback
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import browser, db, images, jobs, naming, net
from . import config
from .config import ARCHIVE_ROOT, CACHE_DIR
from .sources import ADAPTERS, IMPORT_ERRORS
from .sources import match, sponsorblock, youtube

STATIC = Path(__file__).resolve().parent.parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    config.ensure_dirs()
    db.con()
    images.prune_cache()
    if os.environ.get("OPEN_BROWSER") == "1":
        port = os.environ.get("PORT", "8765")
        threading.Timer(1.2, webbrowser.open, args=(f"http://127.0.0.1:{port}/",)).start()
    yield
    await net.close()
    await browser.close()


app = FastAPI(title="A Fistful of Mecha", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})


# ---- state / aliases / categories ------------------------------------------

@app.get("/api/state")
def state():
    return {
        "archive_root": str(ARCHIVE_ROOT),
        "categories": naming.list_categories(),
        "sources": [
            {"name": a.name, "label": a.label, "kind": a.kind, "phase": a.phase, "toggle": a.toggle, "group": a.group, "auto": a.auto_pattern,
             "supports_jp": a.supports_jp, "enabled": a.name not in config.SETTINGS.get("disabled_sources", []),
             "available": a.available()[0], "unavailable_reason": a.available()[1],
             "tag": naming.SOURCE_LABELS.get(a.name, a.name.upper())}
            for a in ADAPTERS.values()
        ],
        "import_errors": IMPORT_ERRORS,
        "jp_suggest": _jp_suggest_available(),
    }


@app.get("/api/aliases")
def aliases(q: str = ""):
    return db.search_items(q) if q.strip() else db.rows("SELECT * FROM items ORDER BY updated_at DESC LIMIT 12")


class JapaneseIn(BaseModel):
    english: str
    japanese: str


@app.post("/api/aliases/japanese")
def confirm_japanese(body: JapaneseIn):
    db.upsert_item(body.english, body.japanese.strip(), None, None, None)
    return {"ok": True}


class CategoryIn(BaseModel):
    name: str


@app.post("/api/categories")
def new_category(body: CategoryIn):
    try:
        name = naming.create_category(body.name)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"name": name, "categories": naming.list_categories()}


# ---- search ----------------------------------------------------------------

class SearchIn(BaseModel):
    english: str
    japanese: str | None = None
    shortname: str | None = None
    variant: str | None = None
    category: str | None = None
    photos: bool = True
    design: bool = True                  # "Drawings & sketches": line art, settei, design sheets
    reviews: bool = True
    anime: bool = False
    sources: list[str] | None = None     # photo sources picked for this search (None = all enabled)
    series: str | None = None            # optional series name (Settei Dreams galleries)


@app.post("/api/search/plan")
def search_plan(body: SearchIn):
    """Save the alias and return the list of (source, language, mode) jobs to run.
    The browser runs them in parallel so each source reports its own status."""
    if not body.english.strip():
        raise HTTPException(400, "English name is required")
    item_id = db.upsert_item(body.english, (body.japanese or "").strip() or None,
                             naming.clean_token(body.shortname) or None,
                             naming.clean_token(body.variant) or None, body.category,
                             json.dumps(body.sources) if body.sources is not None else None,
                             (body.series or "").strip() or None)
    db.log_search(item_id, body.english, body.japanese, json.dumps(body.model_dump(), ensure_ascii=False))
    disabled = set(config.SETTINGS.get("disabled_sources", []))
    names = [("en", body.english.strip())]
    if body.japanese and body.japanese.strip():
        names.append(("jp", body.japanese.strip()))
    tasks = []
    for a in ADAPTERS.values():
        if a.name in disabled or not a.available()[0]:
            continue
        modes: list[str] = []
        if a.kind == "images" and body.sources is not None and a.name not in body.sources:
            continue                              # switched off for this search
        if a.kind == "images" and (body.design if a.toggle == "design" else body.photos):
            modes = ["photos"]
        elif a.kind == "videos":
            if body.reviews:
                modes.append("review")
            if body.anime:                      # anime clips ONLY when explicitly on
                modes.append("anime")
        if a.query_field == "series":           # searched with the Series field, once, if given
            if body.series and body.series.strip() and modes:
                tasks.append({"source": a.name, "label": a.label, "kind": a.kind,
                              "lang": "en", "query": body.series.strip(), "mode": modes[0]})
            continue
        for mode in modes:
            for lang, q in names:
                if lang == "jp" and not a.supports_jp:
                    continue
                tasks.append({"source": a.name, "label": a.label, "kind": a.kind,
                              "lang": lang, "query": q, "mode": mode})
    return {"item_id": item_id, "tasks": tasks}


def with_variant(q: str, variant: str | None, lang: str) -> str:
    """Add the variant to what's searched, unless the name already says it. Japanese sites get only
    its codes and grade letters (RG, MP-52), which they print as-is."""
    if not variant or not variant.strip():
        return q
    if match.variant_ok(variant, q):
        return q
    if lang == "jp":
        extra = [m for m in match.model_codes(variant)]
        vq = match.Query(variant)
        if vq.grade:
            extra.insert(0, vq.grade.upper())
        return f"{q} {' '.join(extra)}".strip() if extra else q
    return f"{q} {variant.strip()}"


@app.get("/api/search/run")
async def search_run(source: str, lang: str, q: str, mode: str = "photos",
                     series: str | None = None, japanese: str | None = None, variant: str | None = None):
    a = ADAPTERS.get(source)
    if not a:
        return {"ok": False, "error": f"unknown source {source}", "results": []}
    t0 = time.monotonic()
    try:
        # Variant / product line is a must for product photos and reviews (not for line art or anime clips).
        strict = bool(variant and variant.strip()) and (
            (a.kind == "images" and a.toggle == "photos") or (a.kind == "videos" and mode != "anime"))
        query = with_variant(q, variant, lang) if strict else q
        hits = await asyncio.wait_for(a.search(query, lang, mode=mode, series=series or None, japanese=japanese or None,
                                               variant=variant or None), timeout=120)
        dropped = 0
        dropped_titles: list[str] = []
        if strict:
            kept = [h for h in hits if match.variant_ok(variant, getattr(h, "title", None))]
            dropped = len(hits) - len(kept)
            seen_t: set[str] = set()
            for h in hits:
                t = getattr(h, "title", None) or ""
                if h not in kept and t not in seen_t:
                    seen_t.add(t)
                    dropped_titles.append(t)
            if dropped_titles:
                try:
                    with open(config.LOG_DIR / "variant_drops.log", "a", encoding="utf-8") as f:
                        for t in dropped_titles[:30]:
                            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}\t{source}\t{variant}\t{query}\t{t}\n")
                except OSError:
                    pass
            hits = kept
        results = [h.to_dict() for h in hits]
        if a.kind == "images":
            cap = a.max_results or int(config.SETTINGS.get("max_images_per_source", 40))
            results = results[:cap]
            saved = db.already_saved_urls([images.canonical(r["url"]) for r in results])
            for r in results:
                r["already_saved"] = images.canonical(r["url"]) in saved
        return {"ok": True, "results": results, "ms": int((time.monotonic() - t0) * 1000), "dropped": dropped,
                "dropped_titles": dropped_titles[:8]}
    except asyncio.TimeoutError:
        return {"ok": False, "error": "timed out after 120 s", "results": []}
    except Exception as e:  # one source failing never breaks the others
        traceback.print_exc()
        return {"ok": False, "error": f"{type(e).__name__}: {e}", "results": [],
                "ms": int((time.monotonic() - t0) * 1000)}


# ---- images ----------------------------------------------------------------

class FetchIn(BaseModel):
    url: str
    referer: str | None = None


@app.post("/api/images/fetch")
async def image_fetch(body: FetchIn):
    try:
        meta = await images.fetch(body.url, body.referer)
        return {"ok": True, **meta}
    except Exception as e:
        err = f"{type(e).__name__}: {e}"
        images.log_fetch_error(body.url, err)
        return {"ok": False, "error": err}


@app.get("/api/thumb")
async def remote_thumb(url: str, referer: str | None = None):
    """Thumbnails for lazy sources (shown without downloading the full file), cached."""
    if not url.startswith(("http://", "https://")):
        raise HTTPException(400)
    key = images.key_for("thumb:" + url)
    p = CACHE_DIR / f"{key}.remote"
    if not p.exists():
        try:
            r = await net.get(images.ascii_url(url), headers={"Referer": images.ascii_url(referer)} if referer else None)
        except Exception as e:
            raise HTTPException(502, str(e))
        p.write_bytes(r.content)
    return Response(p.read_bytes(), media_type="image/" + ("png" if url.lower().endswith(".png") else "jpeg"))


@app.get("/api/cache/{key}/thumb")
def cache_thumb(key: str):
    p = CACHE_DIR / f"{key}.thumb.jpg"
    if not p.exists() or not key.isalnum():
        raise HTTPException(404)
    return FileResponse(p)


@app.get("/api/cache/{key}/full")
def cache_full(key: str):
    meta = images.cached_meta(key) if key.isalnum() else None
    if not meta:
        raise HTTPException(404)
    return FileResponse(CACHE_DIR / meta["file"])


class SaveImage(BaseModel):
    key: str
    source: str
    page_url: str | None = None


class SaveImagesIn(BaseModel):
    items: list[SaveImage]
    category: str
    shortname: str
    variant: str | None = None
    english: str


@app.post("/api/images/save")
def images_save(body: SaveImagesIn):
    if not naming.clean_token(body.shortname):
        raise HTTPException(400, "Short name is required")
    item_id = db.upsert_item(body.english, None, None, None, body.category)
    saved, errors = [], []
    for it in body.items:
        try:
            saved.append(images.save_to_archive(it.key, category=body.category, shortname=body.shortname,
                                                variant=body.variant, source=it.source,
                                                page_url=it.page_url, item_id=item_id))
        except Exception as e:
            errors.append(f"{it.key}: {e}")
    return {"saved": saved, "errors": errors}


# ---- video / trimmer -------------------------------------------------------

@app.get("/api/youtube/{video_id}")
async def youtube_details(video_id: str):
    async def details():
        try:
            return {"ok": True, **(await youtube.video_details(video_id))}
        except Exception as e:
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    async def sb():
        try:
            return await sponsorblock.segments(video_id)
        except Exception as e:
            return {"ok": False, "error": f"{type(e).__name__}: {e}", "segments": []}

    d, s = await asyncio.gather(details(), sb())
    return {"details": d, "sponsorblock": s}


class Range(BaseModel):
    start: float = Field(ge=0)
    end: float = Field(gt=0)


class ClipsIn(BaseModel):
    video_id: str
    title: str = ""
    ranges: list[Range]
    mute: bool = False
    category: str
    shortname: str
    variant: str | None = None
    source_label: str | None = None
    english: str


@app.post("/api/clips/save")
def clips_save(body: ClipsIn):
    if not body.ranges:
        raise HTTPException(400, "No ranges marked to keep")
    if not naming.clean_token(body.shortname):
        raise HTTPException(400, "Short name is required")
    for r in body.ranges:
        if r.end <= r.start:
            raise HTTPException(400, f"Range end must be after start ({r.start}-{r.end})")
    item_id = db.upsert_item(body.english, None, None, None, body.category)
    jid = jobs.submit_clips(video_id=body.video_id, title=body.title,
                            ranges=[r.model_dump() for r in body.ranges], mute=body.mute,
                            category=body.category, shortname=body.shortname, variant=body.variant,
                            source_label=body.source_label, item_id=item_id)
    return {"job": jid}


@app.get("/api/jobs")
def jobs_list():
    return jobs.list_jobs()


# ---- settings ----------------------------------------------------------------

@app.get("/api/settings")
def get_settings():
    return config.SETTINGS


@app.post("/api/settings")
def put_settings(body: dict):
    return config.save_settings(body)


# ---- Japanese name suggestion (phase 2) -------------------------------------

def _jp_suggest_available() -> bool:
    try:
        from . import jpname  # noqa: F401
        return True
    except ImportError:
        return False


class SuggestIn(BaseModel):
    english: str
    series: str | None = None


@app.post("/api/suggest")
async def suggest(body: SuggestIn):
    """Japanese name + romanised series suggestions (Fandom wikis, 1999.co.jp, AniList)."""
    from . import jpname
    try:
        return {"ok": True, **(await asyncio.wait_for(jpname.suggest(body.english, body.series), timeout=40))}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}", "japanese": [], "series": []}
