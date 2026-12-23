"""Adapter interface. Every source is independent: an exception in one is
caught by the API layer and reported as that source's status only."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import ClassVar


@dataclass
class ImageHit:
    url: str                    # full-resolution original
    source: str                 # adapter name
    page_url: str | None = None # product page / post
    title: str | None = None
    thumb: str | None = None    # small preview if the site offers one
    width: int | None = None    # if the site states it
    height: int | None = None
    lazy: bool = False          # huge originals: show `thumb`, download the full file only when saved

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class VideoHit:
    id: str
    title: str
    channel: str | None
    duration: float | None
    url: str
    thumb: str | None
    query_lang: str             # "en" | "jp" — which query found it
    title_lang: str             # "ja" if the title has Japanese script, else "en/other"
    mode: str                   # "review" | "anime"
    upload_date: str | None = None
    view_count: int | None = None
    source: str = "youtube"
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


class Adapter:
    name: ClassVar[str]
    label: ClassVar[str]
    kind: ClassVar[str]                 # "images" | "videos"
    phase: ClassVar[int] = 1
    # Whether this source understands Japanese queries (otherwise only the English name is sent).
    supports_jp: ClassVar[bool] = True
    # Optional toggle this source belongs to in the UI.
    toggle: ClassVar[str] = "photos"
    group: ClassVar[str] = "general"        # product-photo chip row: gundam / transformers / general
    # Which search field this source is searched with: "name" (default) or "series".
    query_field: ClassVar[str] = "name"
    # Cap on images returned per search (None = the global max_images_per_source).
    max_results: ClassVar[int | None] = None

    # Short filename tag (NU-GUNDAM-EG_<TAG>_01.jpg); defaults to the adapter name.
    tag: ClassVar[str] = ""
    # JS regex (case-insensitive): source starts off and switches itself on when the name matches.
    auto_pattern: ClassVar[str] = ""

    def available(self) -> tuple[bool, str | None]:
        """(usable, reason if not). Sources that need setup report why here."""
        return True, None

    async def search(self, query: str, lang: str, **opts) -> list:
        raise NotImplementedError


def has_japanese(s: str) -> bool:
    return any("぀" <= ch <= "ヿ" or "一" <= ch <= "鿿" or "ｦ" <= ch <= "ﾟ" for ch in s)
