"""Archive paths: <root>/<Category>/<SHORTNAME>-<VARIANT>[_<SOURCE>]_<NN>.<ext>

Numbers continue from the highest existing NN for the same stem (across all
extensions), so a deleted file's number is never reused for something else
and nothing is ever overwritten: the final file is created with an exclusive
open, and a clash just moves on to the next number.
"""
from __future__ import annotations

import os
import re
import shutil
import threading
from pathlib import Path

from .config import ARCHIVE_ROOT

_lock = threading.Lock()

_WIN_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}

# Short labels used in filenames for each adapter.
SOURCE_LABELS = {
    "hlj": "HLJ",
    "bandai_hobby": "BANDAI",
    "tamashii": "TAMASHII",
    "pbandai": "PBANDAI",
    "vca": "VCA",
    "gunpla_wiki": "WIKI",
    "fandom": "FANDOM",
    "dalong": "DALONG",
    "mecha_alliance": "MECHAALLIANCE",
    "gunjap": "GUNJAP",
    "goodsmile": "GSC",
    "gundamguy": "GUNDAMGUY",
    "gkc": "GKC",
    "schizophonic9": "SCHIZO9",
    "settei": "SETTEI",
    "tfsafari": "TFSAFARI",
    "yolopark": "YOLOPARK",
    "threezero": "THREEZERO",
    "tfwiki_toys": "TFWIKI",
    "tfu": "TFU",
    "seibertron": "SEIBERTRON",
    "youtube": "",          # clips: no source tag unless the user types one
}


def clean_token(s: str | None) -> str:
    """SHORTNAME / VARIANT / SOURCE: upper-case letters, digits and hyphens."""
    if not s:
        return ""
    s = s.strip().upper().replace(" ", "-").replace("_", "-")
    s = re.sub(r"[^A-Z0-9\-]", "", s)
    s = re.sub(r"-{2,}", "-", s).strip("-")
    return s


def clean_category(name: str) -> str:
    """Folder names keep their case and spaces, minus characters Windows forbids."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name).strip().rstrip(".")
    if not name or name.startswith(".") or name.upper() in _WIN_RESERVED:
        raise ValueError(f"Invalid category name: {name!r}")
    return name


def list_categories() -> list[str]:
    if not ARCHIVE_ROOT.exists():
        return []
    return sorted(p.name for p in ARCHIVE_ROOT.iterdir()
                  if p.is_dir() and not p.name.startswith(".") and p.name.upper() not in _WIN_RESERVED)


def create_category(name: str) -> str:
    name = clean_category(name)
    (ARCHIVE_ROOT / name).mkdir(parents=True, exist_ok=True)
    return name


def stem_for(shortname: str, variant: str | None, source: str | None) -> str:
    sn = clean_token(shortname)
    if not sn:
        raise ValueError("Short name is required for filenames")
    stem = sn
    v = clean_token(variant)
    if v:
        stem += f"-{v}"
    src = clean_token(source)
    if src:
        stem += f"_{src}"
    return stem


def _next_number(folder: Path, stem: str) -> int:
    pat = re.compile(rf"^{re.escape(stem)}_(\d+)\.[A-Za-z0-9]+$", re.IGNORECASE)
    highest = 0
    if folder.exists():
        for p in folder.iterdir():
            m = pat.match(p.name)
            if m:
                highest = max(highest, int(m.group(1)))
    return highest + 1


def place_file(src: Path, category: str, shortname: str, variant: str | None, source: str | None,
               ext: str, move: bool = False) -> Path:
    """Copy (or move) src into the archive under the next free name. Returns the final path."""
    folder = ARCHIVE_ROOT / clean_category(category)
    folder.mkdir(parents=True, exist_ok=True)
    stem = stem_for(shortname, variant, source)
    ext = ext.lower().lstrip(".")
    with _lock:
        n = _next_number(folder, stem)
        while True:
            dest = folder / f"{stem}_{n:02d}.{ext}"
            try:
                fd = os.open(dest, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.close(fd)
                break
            except FileExistsError:
                n += 1
        try:
            if move:
                try:
                    os.replace(src, dest)
                except OSError:          # different drive
                    shutil.copyfile(src, dest)
                    Path(src).unlink(missing_ok=True)
            else:
                shutil.copyfile(src, dest)
        except Exception:
            dest.unlink(missing_ok=True)
            raise
    return dest
