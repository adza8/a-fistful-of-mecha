# A Fistful of Mecha

A local mecha reference archiver: official photos, drawings, sketches and line art and trimmed video reviews, saved into one tidy folder.

Local web app: search official/shop photos and YouTube for one item (English + Japanese), pick images, trim videos on a timeline, and save everything into `C:\Archive\<Category>\` with consistent names.

## One-time setup (Windows)

Open **PowerShell** and run:

```powershell
winget install -e --id Python.Python.3.12
winget install -e --id Gyan.FFmpeg
winget install -e --id DenoLand.Deno      # yt-dlp needs a JavaScript runtime for YouTube
```

Close PowerShell and open a new one (so PATH picks up the new tools), then:

```powershell
cd "$env:USERPROFILE\OneDrive\Documents\archiver"
.\setup.bat
```

`setup.bat` creates a virtual environment in `%LOCALAPPDATA%\MechaArchiver\venv` (kept out of OneDrive on purpose), runs `pip install -r requirements.txt`, and installs Playwright's Chromium.

## Run

Double-click `run.bat` (or run it from a terminal). It serves on <http://127.0.0.1:8765/> and opens your browser. Close the window to stop.

## Check the scrapers against the live sites

`probe.bat` runs every adapter with built-in test queries and writes `probe_output.txt`. Options:

```
probe.bat --only hlj tamashii
probe.bat --en "hg nu gundam" --jp "νガンダム"
probe.bat --no-clip           # skip the 6-second test download
probe.bat --matrix            # one query per franchise (Gundam, Eva, Geass, Patlabor, Macross, 86,
                              # Gurren Lagann, Zoids, Votoms, Transformers) across every image source
```

## Using it

1. **English name** (required). Saved names autocomplete, and picking one fills in the rest.
2. **Japanese name** (optional). Saved with the English name, so you enter it once.
3. **Series** (in the Drawings & sketches block, optional): used by Settei Dreams, whose design-sheet galleries are per series and unnamed (001.png…). Type the show ("Patlabor", "Gundam 0083", "Char's Counterattack"); you get the whole gallery as thumbnails, and only the sheets you save are downloaded full size.
4. **Short name + Variant / product line** build the filenames, and the variant is a must for product photos and reviews: with `MP-52`, `RG`, `Studio Series 86`, `Robot Damashii ver. A.N.I.M.E.`, `AMK Pro`, a result only shows if its title has that grade / line / number (spelling variants understood: Masterpiece = MP, Studio Series = SS, Robot Damashii = ROBOT魂, Real Grade = RG). The Sources panel shows how many results each site lost to it. Drawings & sketches and anime clips ignore it. Filenames: `NU-GUNDAM` + `EG` → `NU-GUNDAM-EG_HLJ_01.jpg`.
5. **Category** is the top-level archive folder. *New…* creates one.
6. Toggles: **Product photos** (shops, official sites, reviews, builds) / **Drawings & sketches** (line art, settei and design sheets: Fandom wikis / TFWiki, Settei Dreams) / YouTube reviews / anime clips. Anime clips are searched only when that box is ticked. Each photo/drawing toggle has chips to switch individual sites off; product-photo chips are grouped Gundam / Transformers / General. Results land in separate Photos / Drawings & sketches / Videos tabs.

Leaving the English name with the Japanese name or series empty looks them up automatically (Fandom wiki infoboxes, 1999.co.jp, AniList for romanised series titles) and offers them as one-click suggestions.

**Franchises.** The name (plus the Japanese name and series, if given) decides which wikis are searched: Gundam Wiki for Gundam, the Evangelion wiki for Eva, Code Geass, 86, Patlabor, Macross, Votoms, Full Metal Panic, Zoids, Gurren Lagann, Mazinger/Getter, Eureka Seven, Armored Core, Gridman, and TFWiki for Transformers. For a show it doesn't know, it guesses `<series>.fandom.com` and checks that the wiki exists. Model numbers are matched strictly, so *Unit-01* never returns Unit-02, *Ingram 3* never returns Ingram 2, and *VF-1S* never returns VF-1J.

**Transformers.** threezero (DLX / MDLX, its own Odoo shop), Yolopark and TFSafari (Shopify stores; one photo per product when the store throttles product pages) cover the official licensed and third-party toys. Seibertron's toy galleries (100-300 photos per toy, filtered by character name through its gallery list, not its disallowed search) and TFU.info (opened only via the TFWiki toy entry's own link, so it's always the same toy) add big per-toy galleries. Hasbro Pulse, Blokees, BigBadToyStore, Tformers and TFW2005 aren't sources: their robots.txt, private data APIs or bot checks (Cloudflare, cookie tests) rule them out. Official toys (Masterpiece, Studio Series, Legacy, Generations…) come from TFWiki's per-character toy galleries (*TFWiki toys* source). Lines you name (MP-52, Studio Series) are sorted first. Character art and animation stills come from TFWiki's character pages under Drawings & sketches. Third-party lines (Yolopark, Threezero, Robosen) aren't on TFWiki, so they come from the review blogs and YouTube. Showzstore is behind a Cloudflare challenge, so it isn't a source.

Each source × language runs separately. The *Sources* panel shows each one's status, count and any error, so one broken site doesn't affect the rest.

**Images**: full-resolution originals are downloaded to a cache and perceptually hashed. Duplicates collapse into the highest-resolution copy (the `+N` badge lists the others). Click to select, ⤢ to view full size, then *Save selected*.

**Videos**: click a row to open the trimmer.
- Click the timeline once for a start and again for an end. That range is kept. Drag a range's edges to adjust, or type exact seconds in the side panel.
- `I` / `O` mark start / end at the playhead. `Esc` cancels a half-set range. Shift-click (or the ruler) only seeks.
- Click a chapter to keep or un-keep it as a whole.
- SponsorBlock segments are pre-marked as cut. A kept range that overlaps one is split around it. Untick a segment to allow it.
- *Download kept ranges* fetches only those sections with `yt-dlp --download-sections`, capped at 1080p, preferring H.264/AAC MP4 so the phone plays them. Each range becomes its own file. *Mute* drops the audio.

## Naming

`C:\Archive\<Category>\<SHORTNAME>-<VARIANT>[_<SOURCE>]_<NN>.<ext>`

- NN continues from the highest existing number for that name, and files are created exclusively, so nothing is ever overwritten.
- Image source tags: BANDAI, TAMASHII, GSC, TFWIKI, TFSAFARI, YOLOPARK, THREEZERO, SEIBERTRON, TFU, HLJ, PBANDAI, WIKI, FANDOM, DALONG, MECHAALLIANCE, GUNJAP, GKC, GUNDAMGUY, SCHIZO9, SETTEI, VCA. Clips have no tag unless you type one (e.g. `YT`).
- Every saved file's source URL is logged in `C:\Archive\.archiver\archiver.sqlite3` (table `files`), along with the page it came from and the start/end times for clips.

## Files the tool keeps

`C:\Archive\.archiver\` holds the database, `config.json` (settings, also editable in the app), the image cache (pruned after 7 days), temp downloads and logs. `C:\Archive\.stignore` contains `/.archiver`, so Syncthing never syncs it.

## Settings worth knowing (`config.json`)

- `youtube.*_queries_*`: the search templates (`{q}` = the name). Tune these to how you search.
- `franchise_wikis`: fallback wikis for names that match no known franchise and no series wiki (add any `<name>.fandom.com`). Known franchises are routed automatically (`app/franchise.py`).
- `min_interval_per_host_s`, `max_concurrency_per_host`: politeness limits per site.
- `max_products_per_source`: how many matching product pages each shop search opens.
- `disabled_sources`: e.g. `["hlj"]` to hide a source entirely.
