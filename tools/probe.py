"""Live check of every adapter against the real sites. Run on the laptop:

    probe.bat                      # all sources, built-in test queries
    probe.bat --only hlj tamashii  # just some
    probe.bat --en "hg nu gundam" --jp "νガンダム"

Nothing is saved into the archive folders; images go to .archiver/cache and the
test clip to .archiver/tmp (deleted afterwards). Output is mirrored to
probe_output.txt next to this project.
"""
from __future__ import annotations

import argparse
import asyncio
import importlib.metadata as md
import platform
import shutil
import sys
import time
import traceback
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "probe_output.txt"
_lines: list[str] = []


def log(s: str = "") -> None:
    print(s, flush=True)
    _lines.append(s)


DEFAULT_CASES = {
    # source: [(lang, query, mode)]
    "youtube": [("en", "robot damashii rick dom zwei", "review"), ("jp", "ROBOT魂 リック・ドム・ツヴァイ", "review")],
    "hlj": [("en", "hguc hi-nu gundam", "photos"), ("en", "robot damashii rick dom", "photos")],
    "bandai_hobby": [("en", "nu gundam", "photos"), ("jp", "νガンダム", "photos")],
    "tamashii": [("jp", "ROBOT魂 ＜SIDE MS＞ MS-07B-3 グフ・カスタム ver. A.N.I.M.E.", "photos"), ("jp", "リック・ドム", "photos")],
    "goodsmile": [("en", "moderoid ingram", "photos")],
    "dalong": [("en", "hg nu gundam", "photos")],
    "schizophonic9": [("en", "mg rick dias", "photos"), ("jp", "ROBOT魂 シャア専用ザク", "photos")],
    "settei": [("en", "Patlabor", "photos")],                 # searched with the Series field
    "mecha_alliance": [("en", "gouf custom", "photos")],
    "gunjap": [("en", "hguc gouf custom", "photos")],
    "gundamguy": [("en", "gouf custom", "photos")],
    "gkc": [("en", "hg gouf flight type", "photos")],
    "pbandai": [("en", "nu gundam", "photos"), ("jp", "νガンダム", "photos")],
    "vca": [("en", "hi-nu gundam", "photos")],
    "gunpla_wiki": [("en", "nu gundam", "photos")],
    "fandom": [("en", "gouf custom", "photos"), ("en", "av-98 ingram", "photos"), ("en", "rg eva unit-01", "photos")],
    "tfwiki_toys": [("en", "masterpiece mp-52 starscream", "photos")],
    "seibertron": [("en", "masterpiece starscream", "photos"), ("en", "studio series coronation starscream", "photos")],
    "tfu": [("en", "masterpiece mp-3 starscream", "photos"), ("en", "classics starscream", "photos")],
    "tfsafari": [("en", "magic square optimus prime", "photos")],
    "yolopark": [("en", "amk pro megatron", "photos")],
    "threezero": [("en", "mdlx starscream", "photos"), ("en", "dlx optimus prime", "photos")],
}


def env_report() -> None:
    log(f"Python {sys.version.split()[0]} on {platform.platform()}")
    for pkg in ("yt-dlp", "yt-dlp-ejs", "fastapi", "httpx", "selectolax", "imagehash", "Pillow", "playwright"):
        try:
            log(f"  {pkg:12s} {md.version(pkg)}")
        except md.PackageNotFoundError:
            log(f"  {pkg:12s} NOT INSTALLED")
    for tool in ("ffmpeg", "deno"):
        log(f"  {tool:12s} {shutil.which(tool) or 'NOT FOUND ON PATH'}")


async def probe_source(name: str, cases, do_clip: bool) -> None:
    from app import images
    from app.sources import ADAPTERS, IMPORT_ERRORS

    log(f"\n=== {name} ===")
    if name in IMPORT_ERRORS:
        log(f"  IMPORT ERROR: {IMPORT_ERRORS[name]}")
        return
    a = ADAPTERS.get(name)
    if not a:
        log("  (adapter not present yet)")
        return
    for lang, q, mode in cases:
        t0 = time.monotonic()
        try:
            hits = await asyncio.wait_for(a.search(q, lang, mode=mode), timeout=150)
        except Exception as e:
            log(f"  [{lang}] {q!r}: FAILED after {time.monotonic() - t0:.1f}s -> {type(e).__name__}: {e}")
            log("    " + traceback.format_exc().strip().splitlines()[-1])
            continue
        log(f"  [{lang}] {q!r}: {len(hits)} result(s) in {time.monotonic() - t0:.1f}s")
        for h in hits[:4]:
            d = h.to_dict()
            if a.kind == "videos":
                log(f"    - {d['id']} | {d['title'][:70]} | {d['channel']} | {d['duration']}s")
            else:
                log(f"    - {d['url'][:140]}")
                log(f"      page: {d['page_url']}  title: {(d['title'] or '')[:60]}")
        if not hits:
            continue
        if a.kind == "images":
            try:
                m = await images.fetch(hits[0].url, hits[0].page_url)
                log(f"    first image fetched: {m['width']}x{m['height']} {m['ext']} {m['bytes'] // 1024} KB phash={m['phash']}")
            except Exception as e:
                log(f"    first image FETCH FAILED: {type(e).__name__}: {e}")
        elif name == "youtube":
            await probe_video(hits[0].id, do_clip)
            do_clip = False   # one clip test is enough


async def probe_video(video_id: str, do_clip: bool) -> None:
    from app.config import TMP_DIR
    from app.sources import sponsorblock, youtube

    try:
        d = await youtube.video_details(video_id)
        log(f"    details {video_id}: duration={d['duration']} chapters={len(d['chapters'])} "
            f"heatmap={len(d['heatmap'])} heights={d['heights'][-4:]}")
    except Exception as e:
        log(f"    details FAILED: {type(e).__name__}: {e}")
        return
    try:
        sb = await sponsorblock.segments(video_id)
        log(f"    sponsorblock: ok={sb['ok']} segments={len(sb['segments'])} {sb.get('error') or ''}")
    except Exception as e:
        log(f"    sponsorblock FAILED: {type(e).__name__}: {e}")
    # A known video with SponsorBlock data, to prove the API path works.
    try:
        sb = await sponsorblock.segments("dQw4w9WgXcQ")
        log(f"    sponsorblock control video: segments={len(sb['segments'])}")
    except Exception as e:
        log(f"    sponsorblock control FAILED: {e}")
    if not do_clip:
        return
    start = min(30.0, max(0.0, (d["duration"] or 60) / 3))
    base = TMP_DIR / f"probe_{video_id}"
    for mute in (False, True):
        t0 = time.monotonic()
        try:
            f = await asyncio.to_thread(youtube.download_section_sync, video_id, start, start + 6, base, mute)
            info = ffprobe(f)
            log(f"    clip test (mute={mute}): {f.name} {f.stat().st_size // 1024} KB in {time.monotonic() - t0:.1f}s | {info}")
            f.unlink(missing_ok=True)
        except Exception as e:
            log(f"    clip test (mute={mute}) FAILED: {type(e).__name__}: {e}")
        for p in TMP_DIR.glob(base.name + "*"):
            p.unlink(missing_ok=True)


async def probe_jpname(english: str) -> None:
    from app import jpname
    log("\n=== suggestions (Japanese name + series: wikis, 1999.co.jp, AniList) ===")
    t0 = time.monotonic()
    try:
        r = await jpname.suggest(english)
        log(f"  {english!r}: {len(r['japanese'])} name(s), {len(r['series'])} series in {time.monotonic() - t0:.1f}s")
        for x in r["japanese"]:
            log(f"    jp:     {x['value']}  ({x['source']})")
        for x in r["series"]:
            log(f"    series: {x.get('romaji')}  /  {x.get('english')}  /  {x.get('native')}")
    except Exception as e:
        log(f"  FAILED: {type(e).__name__}: {e}")


def ffprobe(f: Path) -> str:
    import json
    import subprocess
    exe = shutil.which("ffprobe")
    if not exe:
        return "ffprobe not found"
    r = subprocess.run([exe, "-v", "error", "-show_entries", "stream=codec_type,codec_name,width,height:format=duration",
                        "-of", "json", str(f)], capture_output=True, text=True)
    try:
        j = json.loads(r.stdout)
        streams = ", ".join(f"{s['codec_type']}:{s['codec_name']}" + (f" {s.get('width')}x{s.get('height')}" if s['codec_type'] == 'video' else "")
                            for s in j.get("streams", []))
        return f"{streams} | {float(j['format']['duration']):.2f}s"
    except Exception:
        return r.stderr.strip()[:200]


# One query per franchise: which sources find it, and is the top title the right thing?
MATRIX = [
    ("MG Wing Gundam Zero EW", "Gundam Wing"),
    ("RG Eva Unit-01", "Neon Genesis Evangelion"),
    ("HG Lancelot Albion", "Code Geass"),
    ("Moderoid Ingram 3", "Patlabor"),
    ("HG VF-1S Valkyrie", "Macross"),
    ("HG Reginleif", "86"),
    ("Moderoid Gurren Lagann", "Tengen Toppa Gurren Lagann"),
    ("HMM Liger Zero", "Zoids"),
    ("Robot Damashii Scopedog", "Votoms"),
    ("Masterpiece MP-52 Starscream", "Transformers"),
    ("Studio Series Optimus Prime", "Transformers"),
]


async def probe_matrix(only: list[str] | None) -> None:
    from app import franchise
    from app.sources import ADAPTERS

    names = [n for n, a in ADAPTERS.items() if a.kind == "images" and (not only or n in only)]
    for english, series in MATRIX:
        fr = franchise.detect(english, series)
        try:
            wikis = await franchise.wikis_for(english, series=series)
        except Exception as e:
            wikis = [f"error {e}"]
        log(f"\n### {english}  [{series}]  franchise={fr}  wikis={', '.join(wikis) or '-'}")

        async def one(n: str):
            a = ADAPTERS[n]
            q = series if a.query_field == "series" else english
            t0 = time.monotonic()
            try:
                hits = await asyncio.wait_for(a.search(q, "en", mode="photos", series=series), timeout=150)
                top = (hits[0].title or hits[0].page_url or hits[0].url)[:70] if hits else ""
                return f"  {n:<15} {len(hits):>4}  {time.monotonic() - t0:5.1f}s  {top}"
            except Exception as e:
                return f"  {n:<15} FAIL  {time.monotonic() - t0:5.1f}s  {type(e).__name__}: {str(e)[:60]}"

        for line in await asyncio.gather(*(one(n) for n in names)):
            log(line)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*", help="adapter names to test")
    ap.add_argument("--en", help="English query to use for every source instead of the defaults")
    ap.add_argument("--jp", help="Japanese query to use for every source instead of the defaults")
    ap.add_argument("--no-clip", action="store_true", help="skip the 6-second test download")
    ap.add_argument("--matrix", action="store_true", help="one query per franchise across every image source")
    args = ap.parse_args()

    env_report()
    from app import browser, net

    names = args.only or list(DEFAULT_CASES)
    try:
        if args.matrix:
            await probe_matrix(args.only)
            return
        for name in names:
            cases = DEFAULT_CASES.get(name, [])
            if args.en or args.jp:
                mode = "review" if name == "youtube" else "photos"
                cases = ([("en", args.en, mode)] if args.en else []) + ([("jp", args.jp, mode)] if args.jp else [])
            await probe_source(name, cases, do_clip=not args.no_clip)
        if not args.only or "jpname" in args.only:
            await probe_jpname(args.en or "robot damashii gouf custom")
    finally:
        await net.close()
        await browser.close()
        OUT.write_text("\n".join(_lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
