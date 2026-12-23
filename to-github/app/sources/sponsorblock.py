"""SponsorBlock: community-marked segments to pre-mark as cut in the trimmer."""
from __future__ import annotations

import json

from .. import net
from ..config import SETTINGS

API = "https://sponsor.ajay.app/api/skipSegments"


async def segments(video_id: str) -> dict:
    cats = SETTINGS.get("sponsorblock_categories") or ["sponsor"]
    r = await net.get(API, params={"videoID": video_id, "categories": json.dumps(cats)}, expect_ok=False)
    if r.status_code == 404:          # SponsorBlock's way of saying "no segments"
        return {"ok": True, "segments": []}
    if r.status_code >= 400:
        return {"ok": False, "error": f"HTTP {r.status_code}", "segments": []}
    out = []
    for s in r.json():
        seg = s.get("segment") or [0, 0]
        if s.get("actionType") not in (None, "skip", "mute"):
            continue
        out.append({"start": float(seg[0]), "end": float(seg[1]), "category": s.get("category"),
                    "uuid": s.get("UUID"), "votes": s.get("votes")})
    out.sort(key=lambda s: s["start"])
    return {"ok": True, "segments": out}
