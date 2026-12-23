/* A Fistful of Mecha — main UI (search, results, saving). */
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const h = (tag, attrs = {}, ...kids) => {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (v !== null && v !== undefined && v !== false) el.setAttribute(k, v);
  }
  for (const kid of kids.flat()) if (kid !== null && kid !== undefined) el.append(kid);
  return el;
};

async function api(path, opts = {}) {
  const init = { headers: {} };
  if (opts.body !== undefined) {
    init.method = opts.method || "POST";
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(opts.body);
  }
  const r = await fetch(path, init);
  if (!r.ok) {
    let msg = `HTTP ${r.status}`;
    try { const j = await r.json(); msg = j.detail || msg; } catch {}
    throw new Error(msg);
  }
  return r.json();
}

function toast(msg, kind = "") {
  const t = h("div", { class: `toast ${kind}` }, msg);
  $("#toasts").append(t);
  setTimeout(() => t.remove(), kind === "err" ? 8000 : 4000);
}

const fmtTime = (s) => {
  if (s == null || isNaN(s)) return "–";
  s = Math.max(0, s);
  const hh = Math.floor(s / 3600), mm = Math.floor((s % 3600) / 60), ss = s % 60;
  const sec = ss.toFixed(1).padStart(4, "0");
  return hh ? `${hh}:${String(mm).padStart(2, "0")}:${sec}` : `${mm}:${sec}`;
};
const fmtDur = (s) => {
  if (!s) return "–";
  s = Math.round(s);
  const hh = Math.floor(s / 3600), mm = Math.floor((s % 3600) / 60), ss = s % 60;
  return hh ? `${hh}:${String(mm).padStart(2, "0")}:${String(ss).padStart(2, "0")}` : `${mm}:${String(ss).padStart(2, "0")}`;
};
const token = (s) => (s || "").trim().toUpperCase().replace(/[\s_]+/g, "-").replace(/[^A-Z0-9-]/g, "").replace(/-+/g, "-").replace(/^-|-$/g, "");

const LABELS = {};   // source -> filename tag, filled from /api/state

const S = {
  state: null,
  settings: null,
  search: null,          // the form values used for the current results
  images: [],            // {id, hit, meta, status, group}
  groups: [],            // {rep, members[]}
  selected: new Set(),   // group ids
  hiddenSources: new Set(),
  videos: new Map(),     // id -> hit
  pick: null,            // Set of photo sources switched on for the next search
  view: "images",        // results tab: images (photos) | design (drawings & sketches) | videos
};

/* ------------------------------------------------- per-search source picker */
const PICK_KEY = "archiver.photoSources";
const toggleOf = (name) => (S.state.sources.find((s) => s.name === name) || {}).toggle || "photos";
function photoSources(group) {
  return S.state.sources.filter((s) => s.kind === "images" && s.enabled && s.available && (!group || s.toggle === group));
}
/* "Auto" sources (Tamashii): off unless the name looks like one of theirs. A click overrides
   that until the name's verdict changes. */
const autoSources = () => photoSources().filter((s) => s.auto);
S.autoManual = {}; S.autoLast = {};
function applyAuto() {
  const text = `${$("#fEnglish").value} ${$("#fJapanese").value}`;
  let changed = false;
  for (const s of autoSources()) {
    let re; try { re = new RegExp(s.auto, "i"); } catch { continue; }
    const verdict = re.test(text);
    if (S.autoLast[s.name] !== verdict) { delete S.autoManual[s.name]; S.autoLast[s.name] = verdict; }
    const on = s.name in S.autoManual ? S.autoManual[s.name] : verdict;
    if (on !== S.pick.has(s.name)) { on ? S.pick.add(s.name) : S.pick.delete(s.name); changed = true; }
  }
  if (changed) { renderPick(); updateNamePreview(); }
}
function loadPick() {
  const all = photoSources().map((s) => s.name);
  let saved = null;
  try { saved = JSON.parse(localStorage.getItem(PICK_KEY) || "null"); } catch {}
  if (Array.isArray(saved)) saved = { on: saved, known: all.filter((n) => ["hlj","bandai_hobby","tamashii","pbandai","vca","gunpla_wiki","reddit"].includes(n)) };
  if (!saved || !Array.isArray(saved.on)) { S.pick = new Set(all); for (const s of autoSources()) S.pick.delete(s.name); return; }
  const known = new Set(saved.known || []);
  // sources added since you last chose start switched on
  S.pick = new Set(all.filter((n) => saved.on.includes(n) || !known.has(n)));
  for (const s of autoSources()) S.pick.delete(s.name);
}
function setPick(names) {
  const all = photoSources().map((s) => s.name);
  S.pick = new Set(names.filter((n) => all.includes(n)));
  try { localStorage.setItem(PICK_KEY, JSON.stringify({ on: [...S.pick], known: all })); } catch {}
  renderPick();
  updateNamePreview();
}
function renderPick() {
  renderPickGroup($("#srcPick"), "photos", $("#tPhotos").checked);
  renderPickGroup($("#designPick"), "design", $("#tDesign").checked);
  $("#seriesRow").classList.toggle("dim", !$("#tDesign").checked);
}
const PHOTO_GROUPS = [["gundam", "Gundam"], ["transformers", "Transformers"], ["general", "General"]];
function sourceChip(s) {
  return h("button", { type: "button", class: `chip ${S.pick.has(s.name) ? "on" : ""}`,
    title: s.auto ? `${s.label}: switches on by itself when the name looks like one of its products (click to override)` : `Search ${s.label}`,
    onclick: () => {
      const n = new Set(S.pick); n.has(s.name) ? n.delete(s.name) : n.add(s.name);
      if (s.auto) S.autoManual[s.name] = n.has(s.name);
      setPick([...n]);
    } }, s.label);
}
function renderPickGroup(box, group, on) {
  box.innerHTML = "";
  const srcs = photoSources(group);
  const na = S.state.sources.filter((x) => x.kind === "images" && x.toggle === group && x.enabled && !x.available);
  const naChip = (s) => h("button", { type: "button", class: "chip na", disabled: true, title: s.unavailable_reason || "unavailable" }, s.label);
  if (group === "photos") {
    // one row per franchise group; the same chips, just sorted so the right ones are easy to find
    for (const [g, label] of PHOTO_GROUPS) {
      const mineG = srcs.filter((s) => (s.group || "general") === g);
      const naG = na.filter((s) => (s.group || "general") === g);
      if (!mineG.length && !naG.length) continue;
      box.append(h("div", { class: "pick-row" }, h("span", { class: "pick-label" }, label), ...mineG.map(sourceChip), ...naG.map(naChip)));
    }
  } else {
    srcs.forEach((s) => box.append(sourceChip(s)));
    na.forEach((s) => box.append(naChip(s)));
  }
  const mine = srcs.map((s) => s.name);
  box.append(h("span", { class: "pick-all" },
    h("button", { type: "button", class: "chip-all", onclick: () => setPick([...new Set([...S.pick, ...mine])]) }, "all"),
    h("button", { type: "button", class: "chip-all", onclick: () => setPick([...S.pick].filter((n) => !mine.includes(n))) }, "none")));
  box.classList.toggle("dim", !on);
}

/* ------------------------------------------------------------------ boot */
async function boot() {
  S.state = await api("/api/state");
  for (const src of S.state.sources) LABELS[src.name] = src.tag;
  S.settings = await api("/api/settings");
  $("#archiveRoot").innerHTML = "";
  $("#archiveRoot").append("archive ", h("b", {}, S.state.archive_root));
  fillCategories(S.state.categories);
  if (S.state.jp_suggest) $("#jpSuggestBtn").classList.remove("hidden");
  loadPick();
  renderPick();
  $("#tPhotos").addEventListener("change", renderPick);
  $("#tDesign").addEventListener("change", renderPick);
  for (const [mod, err] of Object.entries(S.state.import_errors || {})) toast(`Adapter ${mod} failed to load: ${err}`, "err");
  updateNamePreview();
  pollJobs();
}

function fillCategories(cats, select) {
  const sel = $("#fCategory");
  const prev = select || sel.value;
  sel.innerHTML = "";
  if (!cats.length) sel.append(h("option", { value: "" }, "— create a category first —"));
  for (const c of cats) sel.append(h("option", { value: c }, c));
  if (prev && cats.includes(prev)) sel.value = prev;
}

$("#newCatBtn").addEventListener("click", async () => {
  const name = prompt("New category folder name (e.g. Mobile Suits, Patlabor):");
  if (!name) return;
  try {
    const r = await api("/api/categories", { body: { name } });
    fillCategories(r.categories, r.name);
    updateNamePreview();
    toast(`Created ${r.name}`, "ok");
  } catch (e) { toast(e.message, "err"); }
});

/* ---------------------------------------------------------- autocomplete */
let acTimer = null, acItems = [], acIndex = -1;
$("#fJapanese").addEventListener("input", applyAuto);
$("#fEnglish").addEventListener("input", () => {
  applyAuto();
  clearTimeout(acTimer);
  acTimer = setTimeout(runAutocomplete, 150);
});
$("#fEnglish").addEventListener("focus", runAutocomplete);
$("#fEnglish").addEventListener("blur", () => setTimeout(() => $("#acList").classList.add("hidden"), 150));
$("#fEnglish").addEventListener("keydown", (e) => {
  const list = $("#acList");
  if (list.classList.contains("hidden") || !acItems.length) return;
  if (e.key === "ArrowDown") { acIndex = Math.min(acIndex + 1, acItems.length - 1); e.preventDefault(); }
  else if (e.key === "ArrowUp") { acIndex = Math.max(acIndex - 1, 0); e.preventDefault(); }
  else if (e.key === "Enter" && acIndex >= 0) { e.preventDefault(); applyAlias(acItems[acIndex]); return; }
  else if (e.key === "Escape") { list.classList.add("hidden"); return; }
  $$(".ac-item", list).forEach((el, i) => el.classList.toggle("active", i === acIndex));
});

async function runAutocomplete() {
  const q = $("#fEnglish").value;
  try { acItems = await api(`/api/aliases?q=${encodeURIComponent(q)}`); } catch { acItems = []; }
  const list = $("#acList");
  list.innerHTML = "";
  acIndex = -1;
  if (!acItems.length) { list.classList.add("hidden"); return; }
  for (const it of acItems) {
    list.append(h("div", { class: "ac-item", onmousedown: () => applyAlias(it) },
      h("span", { class: "tag" }, [it.shortname, it.variant].filter(Boolean).join("-")),
      it.english, it.japanese ? h("span", { class: "jp" }, it.japanese) : null));
  }
  list.classList.remove("hidden");
}

function applyAlias(it) {
  $("#fEnglish").value = it.english;
  $("#fJapanese").value = it.japanese || "";
  setTimeout(applyAuto, 0);
  $("#fSeries").value = it.series || "";
  if (it.shortname) $("#fShort").value = it.shortname;
  if (it.variant) $("#fVariant").value = it.variant;
  if (it.category) {
    const cats = [...$("#fCategory").options].map((o) => o.value);
    if (cats.includes(it.category)) $("#fCategory").value = it.category;
  }
  if (it.sources) {   // the sources you used last time for this item
    try { const src = JSON.parse(it.sources); if (Array.isArray(src)) setPick(src); } catch {}
  }
  $("#acList").classList.add("hidden");
  updateNamePreview();
}

/* ------------------------------------------- JP name + series suggestions */
// Runs by itself when you leave the English name with the Japanese name or series
// still empty (or on "Suggest"). Nothing is saved until you click a suggestion.
let suggestFor = "";
async function runSuggest(force = false) {
  const english = $("#fEnglish").value.trim();
  if (!english) return force && toast("Type the English name first", "err");
  if (!force && (english === suggestFor || ($("#fJapanese").value.trim() && $("#fSeries").value.trim()))) return;
  suggestFor = english;
  const box = $("#jpSuggest");
  box.className = "suggest-box";
  box.innerHTML = "";
  box.append(h("div", { class: "sg-head" }, "looking up the Japanese name & series (wikis, 1999.co.jp, AniList)…"));
  let r;
  try { r = await api("/api/suggest", { body: { english, series: $("#fSeries").value.trim() || null } }); }
  catch (e) { box.firstChild.textContent = e.message; return; }
  if ($("#fEnglish").value.trim() !== english) return;      // you moved on meanwhile
  box.innerHTML = "";
  if (!r.japanese.length && !r.series.length) {
    box.append(h("div", { class: "sg-head" }, r.ok ? "no suggestions found; enter them yourself" : `lookup failed: ${r.error}`));
    return;
  }
  box.append(h("div", { class: "sg-head" }, "click to use (saved with the name when you search):"));
  for (const c of r.japanese) {
    box.append(h("button", { type: "button", class: "sg", title: c.note || "", onclick: async () => {
      $("#fJapanese").value = c.value;
      applyAuto();
      try { await api("/api/aliases/japanese", { body: { english, japanese: c.value } }); } catch {}
      toast("Japanese name set", "ok");
    } }, h("span", { class: "k" }, "jp"), h("span", { class: "v" }, c.value), h("span", { class: "src" }, c.source)));
  }
  for (const c of r.series) {
    const label = c.romaji || c.english;
    box.append(h("button", { type: "button", class: "sg", title: [c.english, c.native, c.year].filter(Boolean).join(" · "), onclick: () => {
      $("#fSeries").value = label;
      if (!$("#tDesign").checked) { $("#tDesign").checked = true; renderPick(); }
      toast("Series set", "ok");
    } }, h("span", { class: "k" }, "series"), h("span", { class: "v" }, label), h("span", { class: "src" }, c.english && c.english !== label ? c.english : "anilist")));
  }
}
$("#jpSuggestBtn").addEventListener("click", () => runSuggest(true));
$("#fEnglish").addEventListener("change", () => setTimeout(() => runSuggest(false), 200));

/* ----------------------------------------------------------- name preview */
["#fShort", "#fVariant", "#fCategory"].forEach((s) => $(s).addEventListener("input", updateNamePreview));
function updateNamePreview() {
  const sn = token($("#fShort").value), v = token($("#fVariant").value), cat = $("#fCategory").value;
  const first = S.pick && [...S.pick][0];
  const tag = first ? `_${LABELS[first] || first.toUpperCase()}` : "";
  $("#namePreview").textContent = sn ? `${cat || "<category>"}\\${sn}${v ? "-" + v : ""}${tag}_01.jpg` : "";
}

/* ----------------------------------------------------------------- search */
$("#searchForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("#acList").classList.add("hidden");
  const form = {
    english: $("#fEnglish").value.trim(),
    japanese: $("#fJapanese").value.trim() || null,
    shortname: token($("#fShort").value),
    variant: token($("#fVariant").value),
    variant_text: $("#fVariant").value.trim() || null,
    category: $("#fCategory").value,
    photos: $("#tPhotos").checked,
    design: $("#tDesign").checked,
    reviews: $("#tReviews").checked,
    anime: $("#tAnime").checked,
    sources: [...S.pick],
    series: $("#fSeries").value.trim() || null,
  };
  if (!form.shortname) return toast("Short name is needed for filenames", "err");
  if (!form.category) return toast("Pick or create a category", "err");
  if (!form.photos && !form.design && !form.reviews && !form.anime) return toast("Turn on at least one of photos / drawings & sketches / reviews / anime", "err");
  if ((form.photos || form.design) && !form.sources.length && !form.reviews && !form.anime) return toast("Pick at least one source", "err");

  let plan;
  try { plan = await api("/api/search/plan", { body: form }); } catch (err) { return toast(err.message, "err"); }
  S.search = { ...form, item_id: plan.item_id };
  resetResults();
  const btn = $("#searchBtn");
  btn.disabled = true;
  const status = $("#sourceStatus");
  status.innerHTML = "";
  if (!plan.tasks.length) status.append(h("p", { class: "muted" }, "No sources enabled for these toggles."));

  await Promise.all(plan.tasks.map(async (t) => {
    const label = `${t.label} · ${t.lang.toUpperCase()}${t.kind === "videos" ? " · " + t.mode : ""}`;
    const row = h("div", { class: "src running" }, h("span", { class: "dot" }), h("span", {}, label), h("span", { class: "n" }, "…"));
    status.append(row);
    try {
      const qs = new URLSearchParams({ source: t.source, lang: t.lang, q: t.query, mode: t.mode,
                                       series: form.series || "", japanese: form.japanese || "",
                                       variant: form.variant_text || "" });
      const r = await api(`/api/search/run?${qs}`);
      if (!r.ok) throw new Error(r.error);
      row.className = `src ${r.results.length ? "ok" : "zero"}`;
      $(".n", row).textContent = `${r.results.length}${r.dropped ? ` (−${r.dropped} not ${form.variant_text})` : ""}${r.ms ? ` · ${(r.ms / 1000).toFixed(1)}s` : ""}`;
      if (r.dropped_titles && r.dropped_titles.length) row.title = "Dropped (not " + form.variant_text + "):\n" + r.dropped_titles.join("\n");
      if (t.kind === "images") addImages(r.results);
      else addVideos(r.results);
    } catch (err) {
      row.className = "src error";
      $(".n", row).textContent = "failed";
      row.append(h("div", { class: "err" }, err.message));
    }
  }));
  btn.disabled = false;
});

function resetResults() {
  S.images = []; S.groups = []; S.selected.clear(); S.videos.clear(); S.hiddenSources.clear();
  $("#imageGrid").innerHTML = ""; $("#videoRows").innerHTML = ""; $("#imgFilters").innerHTML = "";
  updateCounts();
}

/* ----------------------------------------------------------------- images */
const fetchQueue = [];
let fetchActive = 0;
const FETCH_PARALLEL = 6;

function addImages(hits) {
  const known = new Set(S.images.map((i) => i.hit.url));
  for (const hit of hits) {
    if (known.has(hit.url)) continue;
    known.add(hit.url);
    if (isJunkShape(hit.width, hit.height)) continue;
    const img = { id: S.images.length, hit, meta: null, status: hit.lazy ? "lazy" : "pending", group: null,
                  cat: toggleOf(hit.source) === "design" ? "design" : "images" };
    S.images.push(img);
    const g = { id: S.groups.length, rep: img, members: [img] };
    img.group = g;
    S.groups.push(g);
    if (!hit.lazy) fetchQueue.push(img);   // lazy: big originals, fetched only when saved
  }
  renderFilters();
  renderGrid();
  pumpFetch();
}

/* Banners, strips and icons (shop headers, "Real Grade / High Grade" grade strips, spacer gifs)
   are never reference photos. */
const isJunkShape = (w, h) => !!(w && h) && (Math.max(w, h) / Math.min(w, h) > 3.2 || Math.min(w, h) < 200);

function pumpFetch() {
  while (fetchActive < FETCH_PARALLEL && fetchQueue.length) {
    const img = fetchQueue.shift();
    fetchActive++;
    api("/api/images/fetch", { body: { url: img.hit.url, referer: img.hit.page_url } })
      .then((r) => {
        if (r.ok && isJunkShape(r.width, r.height)) { img.meta = r; img.status = "junk"; }
        else if (r.ok) { img.meta = r; img.status = "ok"; regroup(img); }
        else { img.status = "failed"; img.error = r.error; }
      })
      .catch((e) => { img.status = "failed"; img.error = e.message; })
      .finally(() => { fetchActive--; scheduleRender(); pumpFetch(); });
  }
}

let renderTimer = null;
function scheduleRender() {
  if (renderTimer) return;
  renderTimer = setTimeout(() => { renderTimer = null; renderGrid(); }, 120);
}

function hamming(a, b) {
  let x = BigInt("0x" + a) ^ BigInt("0x" + b), n = 0;
  while (x) { n += Number(x & 1n); x >>= 1n; }
  return n;
}

/* Collapse perceptual duplicates; the highest-resolution copy represents the group. */
const thumbUrl = (hit) => `/api/thumb?url=${encodeURIComponent(hit.thumb || hit.url)}${hit.page_url ? "&referer=" + encodeURIComponent(hit.page_url) : ""}`;

function regroup(img) {
  const thr = (S.settings && S.settings.dedupe_hamming_threshold) ?? 6;
  const area = (i) => (i.meta ? i.meta.width * i.meta.height : 0);
  for (const g of S.groups) {
    if (g === img.group || !g.members.length || g.rep.cat !== img.cat) continue;
    const rep = g.rep;
    if (!rep.meta || rep.status !== "ok" || img.hit.lazy) continue;
    if (hamming(rep.meta.phash, img.meta.phash) <= thr) {
      const old = img.group;
      old.members = old.members.filter((m) => m !== img);
      if (S.selected.has(old.id)) { S.selected.delete(old.id); S.selected.add(g.id); }
      g.members.push(img);
      img.group = g;
      if (area(img) > area(rep)) g.rep = img;
      return;
    }
  }
}

function renderFilters() {
  const box = $("#imgFilters");
  box.innerHTML = "";
  const sources = [...new Set(S.images.filter((i) => i.cat === S.view).map((i) => i.hit.source))];
  for (const s of sources) {
    box.append(h("button", { class: S.hiddenSources.has(s) ? "off" : "", onclick: () => {
      S.hiddenSources.has(s) ? S.hiddenSources.delete(s) : S.hiddenSources.add(s);
      renderFilters(); renderGrid();
    } }, LABELS[s] || s));
  }
}

function visibleGroups(view = S.view) {
  return S.groups.filter((g) => g.members.length && g.rep.cat === view && !S.hiddenSources.has(g.rep.hit.source) && g.rep.status !== "failed" && g.rep.status !== "junk");
}

function renderGrid() {
  const grid = $("#imageGrid");
  grid.innerHTML = "";
  const groups = visibleGroups();
  const failed = S.groups.filter((g) => g.members.length && g.rep.cat === S.view && g.rep.status === "failed").length;
  for (const g of groups) {
    const img = g.rep, m = img.meta, lazy = img.status === "lazy";
    const res = m ? `${m.width}×${m.height}` : lazy ? "full size on save" : img.status === "pending" ? "fetching…" : "";
    const low = m && Math.max(m.width, m.height) < 800;
    const card = h("div", { class: `card ${S.selected.has(g.id) ? "sel" : ""}`, title: img.hit.title || img.hit.url,
      onclick: () => { S.selected.has(g.id) ? S.selected.delete(g.id) : S.selected.add(g.id); card.classList.toggle("sel"); updateSaveBar(); } },
      h("div", { class: "img", style: m ? `background-image:url(/api/cache/${m.key}/thumb)` : lazy ? `background-image:url('${thumbUrl(img.hit)}')` : "" }, m || lazy ? "" : res),
      h("span", { class: "chk" }),
      g.members.length > 1 ? h("span", { class: "dups", title: g.members.map((x) => `${LABELS[x.hit.source] || x.hit.source} ${x.meta ? x.meta.width + "×" + x.meta.height : ""}`).join("\n") }, `+${g.members.length - 1}`) : null,
      img.hit.already_saved ? h("span", { class: "saved" }, "IN ARCHIVE") : null,
      m || lazy ? h("button", { class: "zoom", title: "View full size", onclick: (e) => { e.stopPropagation(); openLightbox(img); } }, "⤢") : null,
      h("div", { class: "meta" }, h("span", { class: "src-tag" }, LABELS[img.hit.source] || img.hit.source), h("span", { class: `res ${low ? "low" : ""} ${lazy ? "lazy" : ""}` }, res)));
    grid.append(card);
  }
  if (failed) {
    const bad = S.groups.filter((g) => g.members.length && g.rep.cat === S.view && g.rep.status === "failed").map((g) => g.rep);
    const why = {};
    for (const b of bad) { const k = `${LABELS[b.hit.source] || b.hit.source}: ${b.error || "unknown error"}`; why[k] = (why[k] || 0) + 1; }
    grid.append(h("details", { class: "failed-list" },
      h("summary", {}, `${failed} image(s) couldn't be downloaded and are hidden`),
      h("ul", {}, Object.entries(why).map(([k, n]) => h("li", {}, `${n}× ${k}`))),
      h("p", { class: "muted small" }, "Full list: .archiver/logs/fetch_errors.log")));
  }
  updateCounts();
  updateSaveBar();
}

function openLightbox(img) {
  if (!img.meta) {   // lazy source: show the full file straight from the site
    $("#lbImg").src = `/api/thumb?url=${encodeURIComponent(img.hit.url)}`;
    $("#lbMeta").textContent = `loading full size… · ${img.hit.url}`;
    $("#lbImg").onload = () => { $("#lbMeta").textContent = `${$("#lbImg").naturalWidth}×${$("#lbImg").naturalHeight} · ${img.hit.url}`; };
    $("#lightbox").classList.remove("hidden");
    return;
  }
  $("#lbImg").onload = null;
  $("#lbImg").src = `/api/cache/${img.meta.key}/full`;
  $("#lbMeta").textContent = `${img.meta.width}×${img.meta.height} · ${(img.meta.bytes / 1024).toFixed(0)} KB · ${img.hit.url}`;
  $("#lightbox").classList.remove("hidden");
}
$("#lightbox").addEventListener("click", () => $("#lightbox").classList.add("hidden"));

function updateCounts() {
  $("#imgCount").textContent = visibleGroups("images").length;
  $("#designCount").textContent = visibleGroups("design").length;
  $("#vidCount").textContent = S.videos.size;
  $("#imgEmpty").classList.toggle("hidden", S.images.some((i) => i.cat === S.view));
  $("#vidEmpty").classList.toggle("hidden", S.videos.size > 0);
}

function updateSaveBar() {
  const n = S.selected.size;
  const onImages = S.view !== "videos";
  $("#saveBar").classList.toggle("hidden", !(n && onImages));
  $("#selCount").textContent = `${n} selected`;
  if (S.search) {
    const sn = S.search.shortname, v = S.search.variant;
    $("#savePreview").textContent = `→ ${S.search.category}\\${sn}${v ? "-" + v : ""}_<SOURCE>_NN`;
  }
}

$("#selAll").addEventListener("click", () => { visibleGroups().forEach((g) => (g.rep.meta || g.rep.status === "lazy") && S.selected.add(g.id)); renderGrid(); });
$("#selNone").addEventListener("click", () => { S.selected.clear(); renderGrid(); });

$("#saveImagesBtn").addEventListener("click", async () => {
  const btn = $("#saveImagesBtn");
  btn.disabled = true;
  // Lazy sources: download the full-size originals of the selected ones now.
  const lazy = S.groups.filter((g) => S.selected.has(g.id) && g.rep.status === "lazy");
  if (lazy.length) {
    toast(`Downloading ${lazy.length} full-size file(s)…`);
    await Promise.all(lazy.map(async (g) => {
      try {
        const r = await api("/api/images/fetch", { body: { url: g.rep.hit.url, referer: g.rep.hit.page_url } });
        if (r.ok) { g.rep.meta = r; g.rep.status = "ok"; } else { g.rep.error = r.error; toast(`Couldn't download ${g.rep.hit.url}: ${r.error}`, "err"); }
      } catch (e) { toast(e.message, "err"); }
    }));
  }
  const groups = S.groups.filter((g) => S.selected.has(g.id) && g.rep.meta);
  if (!groups.length) { btn.disabled = false; return; }
  try {
    const r = await api("/api/images/save", { body: {
      items: groups.map((g) => ({ key: g.rep.meta.key, source: g.rep.hit.source, page_url: g.rep.hit.page_url })),
      category: S.search.category, shortname: S.search.shortname, variant: S.search.variant, english: S.search.english,
    } });
    for (const g of groups) { g.rep.hit.already_saved = true; S.selected.delete(g.id); }
    renderGrid();
    toast(`Saved ${r.saved.length} image(s): ${r.saved.map((s) => s.name).join(", ")}`, "ok");
    if (r.errors.length) toast(r.errors.join("; "), "err");
  } catch (e) { toast(e.message, "err"); }
  btn.disabled = false;
});

/* ----------------------------------------------------------------- videos */
S.vidMode = "all";
function addVideos(hits) {
  for (const v of hits) {
    if (S.videos.has(v.id)) {
      // Found by both EN and JP queries / both review and anime searches: remember both.
      const prev = S.videos.get(v.id);
      if (prev.query_lang !== v.query_lang) prev.query_lang = "en+jp";
      prev.modes.add(v.mode);
      continue;
    }
    v.modes = new Set([v.mode]);
    S.videos.set(v.id, v);
  }
  renderVideos();
}

function renderVidFilter() {
  const box = $("#vidFilter");
  box.innerHTML = "";
  const all = [...S.videos.values()];
  const n = (m) => all.filter((v) => m === "all" || v.modes.has(m)).length;
  for (const [m, label] of [["all", "All"], ["review", "Reviews"], ["anime", "Anime clips"]]) {
    box.append(h("button", { class: S.vidMode === m ? "" : "off", onclick: () => { S.vidMode = m; renderVideos(); } }, `${label} ${n(m)}`));
  }
  box.classList.toggle("hidden", !all.length);
}

function renderVideos() {
  const body = $("#videoRows");
  body.innerHTML = "";
  renderVidFilter();
  for (const v of S.videos.values()) {
    if (S.vidMode !== "all" && !v.modes.has(S.vidMode)) continue;
    body.append(h("tr", { class: "vrow", onclick: () => window.openTrimmer(v, S.search) },
      h("td", {}, h("img", { src: v.thumb || `https://i.ytimg.com/vi/${v.id}/mqdefault.jpg`, loading: "lazy", alt: "" })),
      h("td", {}, h("div", { class: "t" }, v.title)),
      h("td", { class: "mono" }, v.channel || "–"),
      h("td", { class: "mono dur" }, fmtDur(v.duration)),
      h("td", {}, h("span", { class: `pill ${v.title_lang === "ja" ? "jp" : ""}`, title: `found by the ${v.query_lang.toUpperCase()} query` },
        v.title_lang === "ja" ? "JA" : "EN"), " ", h("span", { class: "muted small" }, `q:${v.query_lang}`)),
      h("td", {}, [...v.modes].map((m) => h("span", { class: `pill ${m === "anime" ? "anime" : ""}` }, m)))));
  }
  updateCounts();
}

/* ------------------------------------------------------------------- tabs */
$$(".tab").forEach((t) => t.addEventListener("click", () => {
  S.view = t.dataset.tab;
  const grid = S.view !== "videos";
  $$(".tab").forEach((x) => x.classList.toggle("active", x === t));
  $("#tab-images").classList.toggle("hidden", !grid);
  $("#tab-videos").classList.toggle("hidden", grid);
  $("#imgFilters").classList.toggle("hidden", !grid);
  $("#imgEmpty").textContent = S.view === "design" ? "No drawings yet. Tick Drawings & sketches (and give a series for settei)." : "No images yet.";
  if (grid) { renderFilters(); renderGrid(); } else updateSaveBar();
}));

/* ------------------------------------------------------------------- jobs */
let jobsKnown = new Map();
async function pollJobs() {
  try {
    const list = await api("/api/jobs");
    const active = list.filter((j) => j.status === "queued" || j.status === "running").length;
    $("#jobsBadge").textContent = active;
    $("#jobsBadge").classList.toggle("hidden", !active);
    for (const j of list) {
      const prev = jobsKnown.get(j.id);
      if (prev && prev !== j.status && (j.status === "done" || j.status === "error")) {
        toast(j.status === "done" ? `Saved ${j.files.length} clip(s): ${j.files.join(", ")}` : `Clip download failed: ${j.error}`, j.status === "done" ? "ok" : "err");
        if (j.status === "done" && j.error) toast(j.error, "err");
      }
      jobsKnown.set(j.id, j.status);
    }
    renderJobs(list);
  } catch {}
  setTimeout(pollJobs, 1500);
}
function renderJobs(list) {
  const box = $("#jobsList");
  box.innerHTML = "";
  if (!list.length) box.append(h("p", { class: "muted" }, "No downloads yet."));
  for (const j of list) {
    box.append(h("div", { class: "job" },
      h("div", {}, j.title || j.video_id),
      h("div", { class: `st ${j.status}` }, `${j.status} · ${j.done}/${j.total} clips${j.progress != null ? ` · ${j.progress}%` : ""}`),
      j.files.length ? h("div", { class: "files" }, j.files.join("\n")) : null,
      j.error ? h("div", { class: "err" }, j.error) : null));
  }
}
$("#jobsBtn").addEventListener("click", () => $("#jobsDrawer").classList.toggle("hidden"));
$("#jobsClose").addEventListener("click", () => $("#jobsDrawer").classList.add("hidden"));

/* --------------------------------------------------------------- settings */
$("#settingsBtn").addEventListener("click", async () => {
  S.settings = await api("/api/settings");
  $("#settingsText").value = JSON.stringify(S.settings, null, 2);
  $("#settingsMsg").textContent = "";
  $("#settingsModal").classList.remove("hidden");
});
$("#settingsCancel").addEventListener("click", () => $("#settingsModal").classList.add("hidden"));
$("#settingsSave").addEventListener("click", async () => {
  let obj;
  try { obj = JSON.parse($("#settingsText").value); } catch (e) { $("#settingsMsg").textContent = "Invalid JSON: " + e.message; return; }
  try {
    S.settings = await api("/api/settings", { body: obj });
    $("#settingsModal").classList.add("hidden");
    toast("Settings saved (restart the app for rate-limit changes)", "ok");
  } catch (e) { $("#settingsMsg").textContent = e.message; }
});

window.APP = { api, h, $, $$, toast, fmtTime, fmtDur, token, S };
boot().catch((e) => toast("Failed to start: " + e.message, "err"));
