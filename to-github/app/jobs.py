"""Background clip downloads. One worker thread so YouTube isn't hammered;
the UI polls /api/jobs for progress."""
from __future__ import annotations

import threading
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor

from . import db, naming
from .config import TMP_DIR
from .sources import youtube

_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="clips")
_jobs: dict[str, dict] = {}
_lock = threading.Lock()


def list_jobs() -> list[dict]:
    with _lock:
        return [dict(j) for j in sorted(_jobs.values(), key=lambda j: j["created"], reverse=True)]


def _update(jid: str, **kw) -> None:
    with _lock:
        _jobs[jid].update(kw)


def submit_clips(*, video_id: str, title: str, ranges: list[dict], mute: bool, category: str,
                 shortname: str, variant: str | None, source_label: str | None, item_id: int | None) -> str:
    jid = uuid.uuid4().hex[:10]
    with _lock:
        _jobs[jid] = {"id": jid, "video_id": video_id, "title": title, "status": "queued",
                      "done": 0, "total": len(ranges), "files": [], "error": None,
                      "progress": None, "created": db.now()}
    _pool.submit(_run, jid, video_id, ranges, mute, category, shortname, variant, source_label, item_id)
    return jid


def _run(jid, video_id, ranges, mute, category, shortname, variant, source_label, item_id):
    _update(jid, status="running")
    errors = []
    for i, r in enumerate(ranges):
        start, end = float(r["start"]), float(r["end"])
        base = TMP_DIR / f"{video_id}_{jid}_{i}"

        def prog(done_b, total_b, i=i):
            if done_b and total_b:
                _update(jid, progress=round(100 * done_b / total_b))

        try:
            f = youtube.download_section_sync(video_id, start, end, base, mute, progress=prog)
            dest = naming.place_file(f, category, shortname, variant, source_label, f.suffix, move=True)
            db.log_file(path=str(dest), category=category, item_id=item_id, kind="clip", source="youtube",
                        source_url=f"https://www.youtube.com/watch?v={video_id}&t={int(start)}s",
                        video_id=video_id, start_s=start, end_s=end, muted=int(mute),
                        bytes=dest.stat().st_size)
            with _lock:
                _jobs[jid]["files"].append(dest.name)
                _jobs[jid]["done"] = i + 1
                _jobs[jid]["progress"] = None
        except Exception as e:
            traceback.print_exc()
            errors.append(f"range {i + 1} ({start:.1f}-{end:.1f}s): {e}")
        finally:
            for leftover in TMP_DIR.glob(base.name + "*"):
                leftover.unlink(missing_ok=True)
    _update(jid, status="error" if errors and len(errors) == len(ranges) else "done",
            error="; ".join(errors) or None)
