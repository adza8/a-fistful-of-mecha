/* Trimmer: YouTube IFrame preview + custom timeline with keep ranges. */
"use strict";
(() => {
  const { api, h, $, $$, toast, fmtTime, token } = window.APP;

  let ytReady = !!(window.YT && window.YT.Player);
  const ytWaiters = [];
  window.onYouTubeIframeAPIReady = () => { ytReady = true; ytWaiters.splice(0).forEach((f) => f()); };
  const whenYT = () => new Promise((res) => (ytReady ? res() : ytWaiters.push(res)));

  const SB_COLORS = { sponsor: "#FFB86C", selfpromo: "#F1FA8C", intro: "#8BE9FD", outro: "#6272A4", interaction: "#FF79C6" };
  const MIN_LEN = 0.5;               // seconds; shorter pieces are dropped
  const memory = new Map();          // videoId -> {keeps, cutOff:Set}

  const T = {
    video: null, search: null, player: null, duration: 0,
    chapters: [], segments: [], keeps: [], pending: null, timer: null, dragging: null, suppressClick: false,
  };

  /* -------------------------------------------------------------- open */
  window.openTrimmer = async (video, search) => {
    if (!search) return toast("Run a search first", "err");
    T.video = video; T.search = search;
    T.duration = video.duration || 0;
    T.chapters = []; T.segments = []; T.pending = null;
    const mem = memory.get(video.id) || { keeps: [], cutOff: new Set() };
    memory.set(video.id, mem);
    T.keeps = mem.keeps;
    T.sel = null;

    $("#tTitle").textContent = video.title;
    $("#tMeta").textContent = `${video.channel || ""} · loading chapters, heatmap and SponsorBlock…`;
    $("#cShort").value = search.shortname || "";
    $("#cVariant").value = video.mode === "anime" ? "ANIME" : (search.variant || "");
    $("#cSource").value = "";
    $("#cMute").checked = false;
    $("#playerMsg").classList.add("hidden");
    $("#trimmer").classList.remove("hidden");
    render();

    whenYT().then(() => {
      if (T.video !== video) return;
      if (T.player && T.player.loadVideoById) {
        T.player.cueVideoById(video.id);
      } else {
        T.player = new YT.Player("ytPlayer", {
          videoId: video.id,
          playerVars: { rel: 0, modestbranding: 1, playsinline: 1, origin: location.origin },
          events: {
            onReady: () => { if (!T.duration) { T.duration = T.player.getDuration() || 0; render(); } },
            onError: (e) => {
              const msg = $("#playerMsg");
              msg.innerHTML = "";
              msg.append(h("div", {},
                `The owner doesn't allow embedding (error ${e.data}). You can still mark ranges by time; `,
                h("a", { href: `https://www.youtube.com/watch?v=${T.video.id}`, target: "_blank" }, "watch it on YouTube"),
                " to find the timestamps."));
              msg.classList.remove("hidden");
            },
          },
        });
      }
      clearInterval(T.timer);
      T.timer = setInterval(tick, 200);
    });
    try {
      const r = await api(`/api/youtube/${video.id}`);
      if (T.video !== video) return;     // user switched videos meanwhile
      const d = r.details, sb = r.sponsorblock;
      const bits = [video.channel || ""];
      if (d.ok) {
        T.duration = d.duration || T.duration;
        T.chapters = d.chapters || [];
        T.heatmap = d.heatmap || [];
        bits.push(`${T.chapters.length} chapters`, T.heatmap.length ? "heatmap ✓" : "no heatmap");
        if (d.heights && d.heights.length) bits.push(`up to ${Math.min(Math.max(...d.heights), 1080)}p`);
      } else {
        T.heatmap = [];
        bits.push(`details failed: ${d.error}`);
      }
      if (sb.ok) {
        T.segments = sb.segments.map((s) => ({ ...s, cut: !mem.cutOff.has(s.uuid) }));
        bits.push(`${T.segments.length} SponsorBlock segment(s)`);
      } else bits.push(`SponsorBlock failed: ${sb.error}`);
      $("#tMeta").textContent = bits.filter(Boolean).join(" · ");
      render();
    } catch (e) {
      $("#tMeta").textContent = `Couldn't load details: ${e.message}`;
    }
  };

  function close() {
    $("#trimmer").classList.add("hidden");
    clearInterval(T.timer);
    try { T.player && T.player.pauseVideo(); } catch {}
    T.pending = null;
  }
  $("#tClose").addEventListener("click", close);

  /* ------------------------------------------------------------ helpers */
  const now = () => { try { return T.player.getCurrentTime() || 0; } catch { return 0; } };
  const seek = (t) => { try { T.player.seekTo(t, true); } catch {} };
  const pct = (t) => (T.duration ? (100 * t) / T.duration : 0);
  const clamp = (t) => Math.max(0, Math.min(T.duration || t, t));
  function tAt(e, el) {
    const r = el.getBoundingClientRect();
    return clamp(Math.round(((e.clientX - r.left) / r.width) * T.duration * 10) / 10);
  }

  /* How far a range's edges may move: up to the neighbouring ranges (touching is fine, overlapping isn't). */
  function bounds(k) {
    let lo = 0, hi = T.duration || Infinity;
    for (const o of T.keeps) {
      if (o === k) continue;
      if (o.end <= k.start + 0.001) lo = Math.max(lo, o.end);
      if (o.start >= k.end - 0.001) hi = Math.min(hi, o.start);
    }
    return { lo, hi };
  }
  function setEdge(k, edge, t) {
    const { lo, hi } = bounds(k);
    if (edge === "start") k.start = Math.max(lo, Math.min(t, k.end - MIN_LEN));
    else k.end = Math.min(hi, Math.max(t, k.start + MIN_LEN));
  }
  function selectKeep(k) { T.sel = k; renderKeeps(); renderSide(); }
  function deleteKeep(k) {
    const i = T.keeps.indexOf(k);
    if (i < 0) return;
    T.keeps.splice(i, 1);
    if (T.sel === k) T.sel = null;
    render();
  }

  function addKeep(a, b) {
    let start = Math.min(a, b), end = Math.max(a, b);
    if (end - start < MIN_LEN) return toast("Range too short", "err");
    // Merge with any range it overlaps (touching ranges stay separate files).
    for (let i = T.keeps.length - 1; i >= 0; i--) {
      const k = T.keeps[i];
      if (start < k.end - 0.01 && k.start < end - 0.01) {
        start = Math.min(start, k.start); end = Math.max(end, k.end);
        T.keeps.splice(i, 1);
      }
    }
    const k = { start, end };
    T.keeps.push(k);
    T.keeps.sort((x, y) => x.start - y.start);
    T.sel = k;
  }

  /* Keep ranges minus active cuts -> the actual files to download. */
  function piecesOf(k) {
    let pieces = [{ start: k.start, end: k.end }];
    for (const s of T.segments) {
      if (!s.cut) continue;
      const next = [];
      for (const p of pieces) {
        if (s.end <= p.start || s.start >= p.end) { next.push(p); continue; }
        if (s.start > p.start) next.push({ start: p.start, end: s.start });
        if (s.end < p.end) next.push({ start: s.end, end: p.end });
      }
      pieces = next;
    }
    return pieces.filter((p) => p.end - p.start >= MIN_LEN);
  }
  const allPieces = () => T.keeps.flatMap(piecesOf);

  /* ------------------------------------------------------------- render */
  function render() {
    renderChapters(); renderHeat(); renderSegments(); renderKeeps(); renderRuler(); renderSide(); renderLegend(); renderPreview();
  }

  function renderChapters() {
    const row = $("#tlChapters");
    row.innerHTML = "";
    if (!T.duration) return;
    for (const c of T.chapters) {
      const kept = T.keeps.some((k) => Math.abs(k.start - c.start) < 0.05 && Math.abs(k.end - c.end) < 0.05);
      row.append(h("div", { class: `chap ${kept ? "kept" : ""}`, style: `left:${pct(c.start)}%;width:${pct(c.end - c.start)}%`,
        title: `${c.title} (${fmtTime(c.start)}–${fmtTime(c.end)}) — click to ${kept ? "un-keep" : "keep"}`,
        onclick: () => toggleChapter(c) }, c.title));
    }
  }

  function toggleChapter(c) {
    const i = T.keeps.findIndex((k) => Math.abs(k.start - c.start) < 0.05 && Math.abs(k.end - c.end) < 0.05);
    if (i >= 0) T.keeps.splice(i, 1); else addKeep(c.start, c.end);
    render();
  }

  function renderHeat() {
    const svg = $("#tlHeat");
    svg.setAttribute("viewBox", "0 0 1000 100");
    svg.innerHTML = "";
    if (!T.heatmap || !T.heatmap.length || !T.duration) return;
    let d = "M0,100";
    for (const p of T.heatmap) {
      const x = (1000 * (p.start + p.end)) / 2 / T.duration;
      d += ` L${x.toFixed(1)},${(100 - (p.value || 0) * 88).toFixed(1)}`;
    }
    d += " L1000,100 Z";
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("d", d);
    svg.append(path);
  }

  function renderSegments() {
    const layer = $("#tlSegments");
    layer.innerHTML = "";
    for (const s of T.segments) {
      const cls = SB_COLORS[s.category] ? `seg-${s.category}` : "seg-other";
      layer.append(h("div", { class: `seg ${cls} ${s.cut ? "cut" : "off"}`, style: `left:${pct(s.start)}%;width:${pct(s.end - s.start)}%`,
        title: `${s.category} ${fmtTime(s.start)}–${fmtTime(s.end)}` }));
    }
  }

  function renderKeeps() {
    const layer = $("#tlKeeps");
    layer.innerHTML = "";
    T.keeps.forEach((k, i) => {
      const el = h("div", { class: `keep ${T.sel === k ? "sel" : ""}`, style: `left:${pct(k.start)}%;width:${pct(k.end - k.start)}%`,
        title: `Keep ${fmtTime(k.start)}–${fmtTime(k.end)} — click to select, Delete to remove` },
        h("span", { class: "lbl" }, String(i + 1)),
        h("div", { class: "h l", onmousedown: (e) => startDrag(e, k, "start") }),
        h("div", { class: "h r", onmousedown: (e) => startDrag(e, k, "end") }));
      el.addEventListener("click", (e) => { e.stopPropagation(); if (!T.suppressClick) { seek(k.start); selectKeep(k); } });
      layer.append(el);
    });
    const pend = $("#tlPending");
    pend.classList.toggle("hidden", T.pending == null);
    if (T.pending != null) pend.style.left = `${pct(T.pending)}%`;
  }

  function renderRuler() {
    const row = $("#tlRuler");
    row.innerHTML = "";
    if (!T.duration) return;
    const steps = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600];
    const step = steps.find((s) => T.duration / s <= 14) || 3600;
    for (let t = 0; t <= T.duration - step * 0.4; t += step) {
      row.append(h("div", { class: "tick", style: `left:${pct(t)}%` }, h("span", {}, fmtTime(t).replace(/\.\d$/, ""))));
    }
  }

  function renderLegend() {
    const lg = $("#tLegend");
    lg.innerHTML = "";
    const cats = [...new Set(T.segments.map((s) => s.category))];
    lg.append(h("span", {}, h("i", { style: "background:#50FA7B" }), "keep"));
    for (const c of cats) lg.append(h("span", {}, h("i", { style: `background:${SB_COLORS[c] || "#FF5555"}` }), c));
    if (T.heatmap && T.heatmap.length) lg.append(h("span", {}, h("i", { style: "background:#BD93F977" }), "most replayed"));
  }

  function timeInput(k, edge) {
    const inp = h("input", { type: "number", step: "0.1", min: "0", value: k[edge].toFixed(1), title: fmtTime(k[edge]) });
    inp.addEventListener("change", () => {
      const v = clamp(parseFloat(inp.value));
      if (isNaN(v)) return render();
      const before = k[edge];
      setEdge(k, edge, v);
      if (Math.abs(k[edge] - v) > 0.05 && k[edge] !== before) toast("Stopped at the next range / minimum length");
      T.keeps.sort((x, y) => x.start - y.start);
      render();
    });
    return inp;
  }

  function renderSide() {
    const list = $("#rangeList");
    list.innerHTML = "";
    if (!T.keeps.length) list.append(h("p", { class: "muted" }, "Nothing marked yet."));
    T.keeps.forEach((k, i) => {
      const pieces = piecesOf(k);
      const split = pieces.length !== 1 || pieces[0].start !== k.start || pieces[0].end !== k.end;
      list.append(h("div", { class: `rng ${T.sel === k ? "sel" : ""}`, onclick: (e) => { if (!e.target.closest("input, button")) selectKeep(k); } },
        h("div", { class: "row" },
          h("b", {}, `#${i + 1}`),
          timeInput(k, "start"), h("button", { title: "Set start to playhead", onclick: () => { setEdge(k, "start", clamp(now())); render(); } }, "⇤"),
          timeInput(k, "end"), h("button", { title: "Set end to playhead", onclick: () => { setEdge(k, "end", clamp(now())); render(); } }, "⇥"),
          h("span", { class: "spacer" }),
          h("button", { title: "Preview from start", onclick: () => { seek(k.start); try { T.player.playVideo(); } catch {} } }, "▶"),
          h("button", { title: "Delete (or select and press Delete)", onclick: () => deleteKeep(k) }, "✕")),
        h("div", { class: "muted small" }, `${fmtTime(k.start)} → ${fmtTime(k.end)} (${(k.end - k.start).toFixed(1)} s)`),
        split ? h("div", { class: "pieces" }, pieces.length ? `Cuts split this into ${pieces.length} clip(s): ${pieces.map((p) => `${fmtTime(p.start)}–${fmtTime(p.end)}`).join(", ")}` : "Entirely inside cut segments: nothing will be saved") : null));
    });

    const cuts = $("#cutList");
    cuts.innerHTML = "";
    if (!T.segments.length) cuts.append(h("p", { class: "muted small" }, "None for this video."));
    const mem = memory.get(T.video.id);
    for (const s of T.segments) {
      const cb = h("input", { type: "checkbox" });
      cb.checked = s.cut;
      cb.addEventListener("change", () => { s.cut = cb.checked; s.cut ? mem.cutOff.delete(s.uuid) : mem.cutOff.add(s.uuid); render(); });
      cuts.append(h("label", { class: "cut", title: "Unticked = allowed inside your kept ranges" }, cb,
        h("span", { class: "sw", style: `background:${SB_COLORS[s.category] || "#FF5555"}` }),
        h("span", {}, s.category), h("span", { class: "mono" }, `${fmtTime(s.start)}–${fmtTime(s.end)}`),
        h("button", { class: "small ghost", onclick: (e) => { e.preventDefault(); seek(s.start); } }, "▶")));
    }

    const chl = $("#chapterList");
    chl.innerHTML = "";
    if (!T.chapters.length) chl.append(h("p", { class: "muted small" }, "No chapters."));
    for (const c of T.chapters) {
      const kept = T.keeps.some((k) => Math.abs(k.start - c.start) < 0.05 && Math.abs(k.end - c.end) < 0.05);
      chl.append(h("div", { class: `ch ${kept ? "kept" : ""}`, onclick: () => toggleChapter(c), title: "Click to keep / un-keep this chapter" },
        h("span", {}, kept ? "■" : "□"), h("span", { class: "mono" }, fmtTime(c.start).replace(/\.\d$/, "")), h("span", {}, c.title)));
    }
  }

  function renderPreview() {
    const pieces = allPieces();
    const sn = token($("#cShort").value), v = token($("#cVariant").value), src = token($("#cSource").value);
    const stem = `${sn}${v ? "-" + v : ""}${src ? "_" + src : ""}`;
    $("#clipPreview").textContent = pieces.length
      ? `${pieces.length} clip(s), ${pieces.reduce((a, p) => a + p.end - p.start, 0).toFixed(1)} s total → ${T.search ? T.search.category : ""}\\${stem}_NN.mp4`
      : "Mark at least one range to keep.";
    $("#saveClipsBtn").disabled = !pieces.length || !sn;
  }
  ["#cShort", "#cVariant", "#cSource"].forEach((s) => $(s).addEventListener("input", renderPreview));

  /* --------------------------------------------------------- playhead */
  function tick() {
    if (!T.duration) return;
    $("#tlPlayhead").style.left = `${pct(now())}%`;
  }

  /* ------------------------------------------------------ interactions */
  const track = $("#tlTrack");
  track.addEventListener("click", (e) => {
    if (T.suppressClick) { T.suppressClick = false; return; }
    if (!T.duration) return;
    const t = tAt(e, track);
    if (e.shiftKey) return seek(t);
    seek(t);
    if (T.pending == null) { T.pending = t; }
    else { addKeep(T.pending, t); T.pending = null; }
    render();
  });
  track.addEventListener("mousemove", (e) => {
    if (!T.duration) return;
    const hov = $("#tlHover");
    const t = tAt(e, track);
    hov.textContent = fmtTime(t);
    hov.style.left = `${pct(t)}%`;
    hov.classList.remove("hidden");
  });
  track.addEventListener("mouseleave", () => $("#tlHover").classList.add("hidden"));
  $("#tlRuler").addEventListener("click", (e) => T.duration && seek(tAt(e, $("#tlRuler"))));

  function startDrag(e, k, edge) {
    e.preventDefault(); e.stopPropagation();
    T.dragging = { k, edge };
    T.sel = k;
    const move = (ev) => {
      setEdge(k, edge, tAt(ev, track));
      seek(k[edge]);
      renderKeeps();
    };
    const up = () => {
      document.removeEventListener("mousemove", move);
      document.removeEventListener("mouseup", up);
      T.dragging = null;
      T.suppressClick = true;
      setTimeout(() => (T.suppressClick = false), 50);
      T.keeps.sort((x, y) => x.start - y.start);
      render();
    };
    document.addEventListener("mousemove", move);
    document.addEventListener("mouseup", up);
  }

  document.addEventListener("keydown", (e) => {
    if ($("#trimmer").classList.contains("hidden")) return;
    if (e.target.matches("input, textarea, select")) return;
    const k = e.key.toLowerCase();
    if (k === "i") { T.pending = now(); render(); }
    else if (k === "o") {
      if (T.pending == null) return toast("Press I (or click) to set a start first");
      addKeep(T.pending, now()); T.pending = null; render();
    } else if (k === "delete" || k === "backspace") {
      if (T.sel) { e.preventDefault(); deleteKeep(T.sel); }
    } else if (k === "escape") {
      if (T.pending != null) { T.pending = null; render(); }
      else if (T.sel) { T.sel = null; render(); }
      else close();
    }
  });

  /* -------------------------------------------------------------- save */
  $("#saveClipsBtn").addEventListener("click", async () => {
    const pieces = allPieces();
    if (!pieces.length) return;
    const btn = $("#saveClipsBtn");
    btn.disabled = true;
    try {
      await api("/api/clips/save", { body: {
        video_id: T.video.id, title: T.video.title, ranges: pieces, mute: $("#cMute").checked,
        category: T.search.category, shortname: token($("#cShort").value), variant: token($("#cVariant").value) || null,
        source_label: token($("#cSource").value) || null, english: T.search.english,
      } });
      toast(`Queued ${pieces.length} clip(s). Progress is under Downloads.`, "ok");
    } catch (e) { toast(e.message, "err"); }
    btn.disabled = false;
  });
})();
