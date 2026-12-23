"""Adapter registry. Each adapter module is imported on its own so a broken
module only disables that one source (its import error shows in the UI)."""
from __future__ import annotations

import importlib
import traceback

from .base import Adapter

# (module, class) — order is the order shown in the UI
_MODULES = [
    ("youtube", "YouTube"),
    ("bandai_hobby", "BandaiHobby"),
    ("tamashii", "Tamashii"),
    ("goodsmile", "GoodSmile"),
    ("shopify", "TFSafari"),
    ("shopify", "Yolopark"),
    ("threezero", "Threezero"),
    ("hlj", "HLJ"),
    ("pbandai", "PBandai"),
    ("gunpla_wiki", "GunplaWiki"),
    ("tfwiki", "TFWikiToys"),
    ("tfwiki", "TFUInfo"),
    ("seibertron", "Seibertron"),
    ("gunpla_wiki", "FandomWikis"),
    ("dalong", "Dalong"),
    ("schizophonic", "Schizophonic9"),
    ("wordpress", "MechaAlliance"),
    ("wordpress", "Gunjap"),
    ("blogger", "GundamKitsCollection"),
    ("blogger", "GundamGuy"),
    ("vca", "VCA"),
    ("settei", "SetteiDreams"),
]

ADAPTERS: dict[str, Adapter] = {}
IMPORT_ERRORS: dict[str, str] = {}

for mod, cls in _MODULES:
    try:
        m = importlib.import_module(f".{mod}", __name__)
        a = getattr(m, cls)()
        ADAPTERS[a.name] = a
    except ModuleNotFoundError as e:
        if e.name and e.name.endswith(f".{mod}"):
            continue          # adapter not written yet
        IMPORT_ERRORS[mod] = f"{type(e).__name__}: {e}"
    except Exception as e:  # noqa: BLE001
        IMPORT_ERRORS[mod] = f"{type(e).__name__}: {e}"
        traceback.print_exc()
