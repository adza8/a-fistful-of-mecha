# A Fistful of Mecha

I design mecha, so I keep a large collection of other people's to learn from. The trouble is that good pictures of any one machine are scattered over shops, wikis and review blogs, a fair few of them in Japanese, and the best angles are often forty seconds of a twenty-minute review.

This finds them for you. Type a name and it searches all of those places at once, shows you what it found, and saves whatever you pick at full resolution, properly named, in the right folder. Videos open in a trimmer, so you keep the forty seconds and leave the rest.

It runs on your own computer and opens in your browser. There's no account and there are no API keys.

(The name is from *A Fistful of Dollars*, Leone's 1964 western, which was itself borrowed from Kurosawa's *Yojimbo*.)

---

# The manual

## Setting it up

You'll need Windows. Open PowerShell and install the three things it leans on:

```powershell
winget install -e --id Python.Python.3.12
winget install -e --id Gyan.FFmpeg
winget install -e --id DenoLand.Deno
```

Python runs it, FFmpeg cuts the video, and Deno is what the YouTube downloader needs to read YouTube's pages. Close PowerShell afterwards so Windows notices them.

Then get the app itself. At the top of this page, press **Code → Download ZIP**, extract it wherever you'd like to keep it, and open the folder. Double-click `setup.bat` once, which downloads everything else it needs and can take a few minutes, and `run.bat` whenever you want to use it.

It opens in your browser at <http://127.0.0.1:8765/>. That address is your own computer, so nobody else can see it, and closing the black window stops it.

## Searching

1. **English name.** The only thing a search can't do without. Names you've used before autocomplete and fill in the rest.
2. **Japanese name.** Optional, but it finds a lot more. Press *Suggest* and it'll try to look the name up for you.
3. **Short name** and **variant** make the filename. The variant is also a strict filter: type `RG`, `MP-52` or `Robot Damashii` and product photos and reviews of anything else are thrown out.
4. **Category** is the folder it all goes into.
5. **Tick what you want:** product photos, drawings and sketches, YouTube reviews, anime clips. Anime clips only turn up when you ask for them.

Every site can be switched off by itself, and the *sources* panel tells you what each one returned, or why it didn't.

Click pictures to select them, press ⤢ to see one full size, then *Save selected*.

## Trimming a video

Click a video to open it. Click the timeline once where you'd like to start and again where you'd like to stop, and that stretch is kept. Keep as many as you like; each becomes its own file.

| | |
|---|---|
| `I` / `O` | start / end at the playhead |
| `Esc` | cancel a half-made range |
| `Shift` + click | move the playhead without marking anything |
| drag an edge | adjust a range |
| click a chapter | keep or drop the whole chapter |

The purple shape along the timeline is where other viewers replayed the most, which in a review tends to be a good place to look first. Sponsor reads and intros are already marked as cut, using [SponsorBlock](https://sponsor.ajay.app/), and you can untick any of them.

*Download kept ranges* fetches only those seconds, at up to 1080p, in a format a phone will play.

## Where it all goes

```
C:\Archive\<Category>\<SHORTNAME>-<VARIANT>_<SOURCE>_<NN>.<ext>
C:\Archive\Mobile Suits\NU-GUNDAM-EG_HLJ_01.jpg
```

Numbers carry on from the last one used, and nothing is ever overwritten. A small database in `C:\Archive\.archiver` remembers which page each file came from, so you can always find your way back to it.

To keep the archive somewhere else, set `ARCHIVE_ROOT` before starting `run.bat`.

---

# How it works

Downloading a picture is easy. Most of the work here went into knowing whether it's a picture of the right robot.

## Telling one robot from another

Ask a shop for an *EG Nu Gundam* and its search engine will happily return every Gundam it sells, along with anything that has "eg" in it, *Aegis* included. To a search engine they're nearly the same words. To anyone who cares, they're different machines.

So the tool reads names the way a collector would, and sorts the words in them into three kinds:

- **The grade** – EG, HG, RG, MG, PG and so on, however they're spelt. If you asked for a Real Grade, a Master Grade is a different kit, and it goes.
- **The words everything has** – *Gundam*, *mobile suit*, *1/144*. Matching these proves almost nothing, so they count for almost nothing.
- **The words that identify it** – *Nu*, *Reginleif*, *Barbatos*. Every one of these has to be in the title.

Numbers get the same suspicion. If a title names a different machine from the same family, it's rejected however well the rest of it fits: *Unit-01* won't return Unit-02, *VF-1S* won't return VF-1J, and *Zaku II* won't return Zaku III. A title with no number at all gets the benefit of the doubt.

What's left is scored. The full name in one piece scores highest, a matching grade adds to it, and unexplained words beside the name take away from it, more so if they're joined by a hyphen. That's how *Hi-Nu* ends up below *Nu*, though it contains the whole of the name you typed. Decals, keyrings and upgrade parts "for" the kit are dropped along the way.

## Asking twice, in two languages

Shops disagree about what things are called, so one search is really several. If `EG` finds little, it tries *Entry Grade*, and then the name without its grade. Whatever comes back is judged against what you typed, and not against the phrasing that happened to find it.

Japanese listings get the same treatment. ν, ニュー and *Nu* are one word, 3号機 is a 3, and ROBOT魂 is Robot Spirits.

If you don't know the Japanese name, *Suggest* looks in three places: the info box on the machine's wiki page, the Japanese half of a hobby shop that lists the same item number in both languages, and AniList for the name of the series. It only offers suggestions, and nothing's saved until you choose one.

## Knowing which wiki to open

The name also decides where to look. *Lancelot* means Code Geass, *VF-1S* means Macross and *Starscream* means Transformers, so each goes to its own wiki. If it doesn't recognise the show, it guesses the wiki's address from the series name and checks that it exists before using it.

## Not showing you the same picture nine times

Every shop uses the same official photos, resized and compressed differently, so no two files match exactly even when the pictures do. Each image is therefore boiled down to a 64-bit fingerprint of its light and dark shapes (a *perceptual hash*), which survives resizing. If two fingerprints differ by six bits or fewer, they're treated as one picture, and you're shown the largest copy. The `+N` badge has the others.

## Being a decent guest

These are mostly small shops and fan sites, and I'd like them to stay up. The tool asks any one site for about one thing a second, slower for those that mind, and keeps the pages it's read so a repeated search needn't ask again.

Some sites aren't here because they'd rather not be. Hasbro Pulse, BigBadToyStore, Blokees, TFW2005, Tformers and Showzstore turn automated visitors away in one form or another, and I haven't tried to get around that.

---

# What it can't do

- **It breaks when websites change.** Each site has its own small reader in `app/sources`, and a redesign can stop one working. The others carry on without it. `probe.bat` tests them all and tells you which.
- **It believes titles.** If a seller mislabels a kit, so will it.
- **It doesn't own the pictures, and neither do you.** They belong to the people who took them. I use mine for reference, and I'd ask you to do the same.

## What's where

| | |
|---|---|
| `app/sources/match.py` | telling one robot from another |
| `app/sources/` | one file per website |
| `app/franchise.py` | which show, and so which wiki |
| `app/jpname.py` | the Japanese name suggestions |
| `app/images.py`, `app/naming.py` | fingerprints, filenames and saving |
| `static/` | the page you see, trimmer included |
| `tools/probe.py` | the check behind `probe.bat` |

Settings live in `C:\Archive\.archiver\config.json`, and most can be changed from inside the app.

Built on [FastAPI](https://fastapi.tiangolo.com/), [yt-dlp](https://github.com/yt-dlp/yt-dlp), [Playwright](https://playwright.dev/), [ImageHash](https://github.com/JohannesBuchner/imagehash) and [SponsorBlock](https://sponsor.ajay.app/).
