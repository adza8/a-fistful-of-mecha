"""YouTube via yt-dlp: search, per-video metadata (chapters + most-replayed
heatmap) and section downloads. yt-dlp is blocking, so calls run in a thread."""
from __future__ import annotations

import asyncio
import shutil
import subprocess
from pathlib import Path

import yt_dlp

from ..config import SETTINGS
from . import match
from .base import Adapter, VideoHit, has_japanese


import re

NOT_REVIEW = re.compile(r"explained|overview|\blore\b|story|recap|tier list|ranking|ranked|top \d+|every gundam|"
                        r"\bamv\b|\bmad\b|opening|\bop\b|\bed\b|ending|\bost\b|soundtrack|full episode|trailer|"
                        r"reaction|meme|解説|考察|ランキング|主題歌|オープニング", re.I)
NOT_ANIME = re.compile(r"review|unboxing|speed ?build|\bbuild\b|gunpla|model kit|\bkit\b|painting|custom|"
                       r"レビュー|素組み|製作|塗装|ガンプラ", re.I)


def relevant(q: "match.Query", title: str, mode: str, series: str | None = None) -> bool:
    """The video has to be about this item: its specific words (Turn A, Reginleif, Unit-01), not just
    the franchise word (Gundam) every video in the search shares. Reviews also respect the grade."""
    if not title:
        return False
    asked = q.text.lower()
    bad = NOT_ANIME if mode == "anime" else NOT_REVIEW
    if bad.search(title) and not bad.search(asked):
        return False
    if mode == "anime" and series and match.score(match.Query(series), title) > 0:
        return True
    if mode == "anime" and q.grade:
        q = match.Query(" ".join(w for w in q.text.split() if match.GRADE_WORDS.get(w.lower()) is None))
    if not q.core and not q.models:
        return True        # nothing specific to check against
    return match.score(q, title) > 0


def _quiet_opts(**extra) -> dict:
    opts = {"quiet": True, "no_warnings": True, "noprogress": True, "skip_download": True}
    opts.update(extra)
    return opts


def _search_sync(query: str, n: int) -> list[dict]:
    with yt_dlp.YoutubeDL(_quiet_opts(extract_flat="in_playlist")) as ydl:
        info = ydl.extract_info(f"ytsearch{n}:{query}", download=False)
    return [e for e in (info or {}).get("entries", []) if e]


def _best_thumb(e: dict) -> str | None:
    thumbs = e.get("thumbnails") or []
    if thumbs:
        return thumbs[-1].get("url")
    return f"https://i.ytimg.com/vi/{e['id']}/hqdefault.jpg" if e.get("id") else None


class YouTube(Adapter):
    name = "youtube"
    label = "YouTube"
    kind = "videos"
    toggle = "videos"   # covers both "reviews" and "anime" toggles; mode picks the queries

    async def search(self, query: str, lang: str, mode: str = "review", **opts) -> list[VideoHit]:
        yt = SETTINGS["youtube"]
        key = f"{'anime' if mode == 'anime' else 'review'}_queries_{'jp' if lang == 'jp' else 'en'}"
        templates = yt.get(key) or ["{q}"]
        n = int(yt.get("results_per_query", 15))
        seen: set[str] = set()
        out: list[VideoHit] = []
        mq = match.Query(query)
        for t in templates:
            q = t.replace("{q}", query)
            entries = await asyncio.to_thread(_search_sync, q, n)
            for e in entries:
                vid = e.get("id")
                if not vid or vid in seen or e.get("ie_key", "Youtube") not in ("Youtube", None):
                    continue
                if (e.get("live_status") or "") in ("is_live", "is_upcoming"):
                    continue
                seen.add(vid)
                title = e.get("title") or ""
                if not relevant(mq, title, mode, opts.get("series")):
                    continue
                out.append(VideoHit(
                    id=vid,
                    title=title,
                    channel=e.get("channel") or e.get("uploader"),
                    duration=e.get("duration"),
                    url=f"https://www.youtube.com/watch?v={vid}",
                    thumb=_best_thumb(e),
                    query_lang=lang,
                    title_lang="ja" if has_japanese(title) else "en",
                    mode=mode,
                    view_count=e.get("view_count"),
                    extra={"query": q},
                ))
        return out


# ---- per-video details ------------------------------------------------------

def _info_sync(video_id: str) -> dict:
    with yt_dlp.YoutubeDL(_quiet_opts()) as ydl:
        return ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False) or {}


async def video_details(video_id: str) -> dict:
    info = await asyncio.to_thread(_info_sync, video_id)
    chapters = [
        {"start": c.get("start_time"), "end": c.get("end_time"), "title": c.get("title")}
        for c in (info.get("chapters") or [])
    ]
    heatmap = [
        {"start": h.get("start_time"), "end": h.get("end_time"), "value": h.get("value")}
        for h in (info.get("heatmap") or [])
    ]
    heights = sorted({f.get("height") for f in info.get("formats", []) if f.get("height")})
    return {
        "id": video_id,
        "title": info.get("title"),
        "channel": info.get("channel") or info.get("uploader"),
        "duration": info.get("duration"),
        "chapters": chapters,
        "heatmap": heatmap,
        "language": info.get("language"),
        "heights": heights,
    }


# ---- section download -------------------------------------------------------

def _format_for(mute: bool) -> str:
    h = int(SETTINGS.get("video_max_height", 1080))
    if mute:
        return f"bv*[height<={h}]/b[height<={h}]"
    return f"bv*[height<={h}]+ba/b[height<={h}]"


def download_section_sync(video_id: str, start: float, end: float, out_base: Path, mute: bool,
                          progress=None) -> Path:
    """Download one [start, end] range. Returns the produced file (in the temp dir)."""
    def hook(d):
        if progress and d.get("status") == "downloading":
            progress(d.get("downloaded_bytes"), d.get("total_bytes") or d.get("total_bytes_estimate"))

    opts = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "format": _format_for(mute),
        # Prefer H.264/AAC at the chosen height so clips play everywhere (phone gallery included).
        "format_sort": [f"res:{SETTINGS.get('video_max_height', 1080)}", "vcodec:h264", "acodec:m4a"],
        "merge_output_format": "mp4",
        "outtmpl": str(out_base) + ".%(ext)s",
        "download_ranges": yt_dlp.utils.download_range_func(None, [(float(start), float(end))]),
        "force_keyframes_at_cuts": True,   # frame-accurate cuts (re-encodes just the edges)
        "progress_hooks": [hook],
        "overwrites": True,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.download([f"https://www.youtube.com/watch?v={video_id}"])

    produced = sorted(out_base.parent.glob(out_base.name + ".*"), key=lambda p: p.stat().st_mtime)
    produced = [p for p in produced if p.suffix not in (".part", ".ytdl") and not p.name.endswith(".temp.mp4")]
    if not produced:
        raise RuntimeError("yt-dlp finished but produced no file")
    f = produced[-1]
    if mute:
        f = _strip_audio(f)
    return f


def _strip_audio(f: Path) -> Path:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found on PATH")
    out = f.with_name(f.stem + ".muted" + f.suffix)
    subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(f), "-map", "0:v", "-c", "copy", "-an", str(out)],
                   check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    f.unlink(missing_ok=True)
    return out
