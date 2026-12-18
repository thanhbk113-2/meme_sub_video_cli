const $ = (id) => document.getElementById(id);

let explicitPadBlur = false;
let logCursor = 0;
let lastStep = 0;
let pollTimer = null;
let lastOutputPath = null;
let videoMeta = { width: 0, height: 0, duration: 0 };
let dragState = null;
let bubbleLayout = null;
let bubbleOverrides = { title_box: null, bubbles: {}, addedCount: 0 };
let selectedBubbleKey = "title";
let renderedSegKey = null;

function collectAddedBubbles() {
  if (!bubbleLayout || !bubbleLayout.segments) return {};
  const added = {};
  for (const seg of bubbleLayout.segments) {
    const list = seg.bubbles.filter((b) => b.added).map((b) => {
      const k = `${seg.index}:${b.bi}`;
      return { kind: b.kind, role: b.role, text: b.text, box: bubbleOverrides.bubbles[k] || b.box };
    });
    if (list.length) added[String(seg.index)] = list;
  }
  return added;
}

function hasBubbleOverrides() {
  return Boolean(bubbleOverrides.title_box) || Object.keys(bubbleOverrides.bubbles).length > 0 || bubbleOverrides.addedCount > 0;
}

function activeBubbleOverrides() {
  if (!hasBubbleOverrides()) return null;
  const added = collectAddedBubbles();
  const regularBubbles = {};
  for (const [k, v] of Object.entries(bubbleOverrides.bubbles)) {
    if (!k.includes(":add_")) regularBubbles[k] = v;
  }
  return {
    title_box: bubbleOverrides.title_box ? [...bubbleOverrides.title_box] : null,
    bubbles: regularBubbles,
    added_bubbles: added,
  };
}

function getMode() {
  return document.querySelector('input[name="mode"]:checked').value;
}

function setMode(val) {
  const el = document.querySelector(`input[name="mode"][value="${val}"]`);
  if (el) el.checked = true;
}

function collectPayload() {
  return {
    dir: $("dir").value.trim(),
    video: $("video").value.trim(),
    dich: $("dich").value.trim(),
    loinhac: $("loinhac").value.trim(),
    mp3: $("mp3").value.trim(),
    skip_mp3: $("skip_mp3").checked,
    skip_lyric: $("skip_lyric").checked,
    out_dir: $("out_dir").value.trim(),
    mode: getMode(),
    ratio: $("ratio").value,
    pad: $("pad").value,
    blur: $("blur").value,
    explicit_pad_blur: explicitPadBlur,
    size_1x1: $("size_1x1").value.trim(),
    loop_mode: $("loop_mode").value,
    lyric_style: $("lyric_style").value,
    audio_mode: $("audio_mode").value,
    audio_filter: $("audio_filter").value,
    box: $("box").value.trim(),
    lyric_box: $("lyric_box").value.trim(),
    labels: $("labels").value.trim(),
    preview_only: $("preview_only").checked,
    dry_run: $("dry_run").checked,
    sync: $("sync").checked,
    layout_overrides: activeBubbleOverrides(),
  };
}

function quoteArg(v) {
  return /[\s"'`]/.test(v) ? `"${v.replace(/"/g, '\\"')}"` : v;
}

function buildCliString(d) {
  const args = [];
  if (d.dir && d.dir !== ".") args.push("--dir", quoteArg(d.dir));
  const files = [
    ["video", "--video"],
    ["dich", "--dich"],
    ["loinhac", "--loinhac"],
    ["mp3", "--mp3"],
    ["out_dir", "--out-dir"],
  ];
  const skipMp3 = d.skip_mp3 && d.mode !== "only_a";
  const skipLyric = d.skip_lyric && d.mode !== "only_a";
  for (const [k, flag] of files) {
    if (d.mode === "skip_a" && k === "dich") continue;
    if (d.mode === "only_a" && (k === "loinhac" || k === "mp3")) continue;
    if (skipLyric && k === "loinhac") continue;
    if (skipMp3 && k === "mp3") continue;
    if (d[k]) args.push(flag, quoteArg(d[k]));
  }
  if (d.mode === "skip_a") args.push("--skip-a");
  if (d.mode === "only_a") args.push("--only-a");
  if (skipLyric) args.push("--skip-lyric");
  if (skipMp3) args.push("--skip-mp3");
  if (d.ratio === "1x1") {
    args.push("--ratio", "1x1");
    if (d.pad !== "blur_clean" || d.explicit_pad_blur) args.push("--pad", d.pad);
    if ((d.pad === "blur_clean" || d.pad === "blur_full") && (d.blur !== "medium" || d.explicit_pad_blur)) {
      args.push("--blur", d.blur);
    }
    if (d.size_1x1) args.push("--size-1x1", d.size_1x1);
  }
  if (d.loop_mode !== "extend") args.push("--loop-mode", d.loop_mode);
  if (d.lyric_style !== "zh_vi") args.push("--lyric-style", d.lyric_style);
  if (d.audio_mode !== "replace") args.push("--audio-mode", d.audio_mode);
  if (d.audio_filter && d.audio_filter !== "none") args.push("--audio-filter", d.audio_filter);
  if (d.box) args.push("--box", d.box);
  if (d.lyric_box && !skipLyric) args.push("--lyric-box", d.lyric_box);
  if (d.labels && d.mode !== "skip_a") args.push("--labels", quoteArg(d.labels));
  if (d.preview_only) args.push("--preview-only");
  if (d.layout_overrides && d.mode !== "skip_a") {
    args.push("--layout-json", quoteArg(".meme_sub_files/layout_overrides.json"));
  }
  if (d.dry_run) args.push("--dry-run");
  if (d.sync && d.mode !== "only_a" && !skipMp3) args.push("--sync");
  return "python -m meme_sub.cli" + (args.length ? " " + args.join(" ") : "");
}

function syncUi() {
  $("btn-run").textContent = $("dry_run").checked ? "Kiểm tra phụ đề"
    : $("preview_only").checked ? "Xuất ảnh xem trước" : "Xuất video";
  const mode = getMode();
  const is1x1 = $("ratio").value === "1x1";
  const pad = $("pad").value;

  const skipMp3 = $("skip_mp3").checked;
  const skipLyric = $("skip_lyric").checked;
  const disabledMp3 = mode === "only_a" || skipMp3;
  $("wrap-dich").classList.toggle("dimmed", mode === "skip_a");
  $("wrap-labels").classList.toggle("dimmed", mode === "skip_a");
  $("labels").disabled = mode === "skip_a";
  $("btn-analyze-bubbles").disabled = mode === "skip_a";
  $("btn-preview-bubbles-bar").disabled = mode === "skip_a" || !videoMeta.width;
  $("wrap-loinhac").classList.toggle("dimmed", mode === "only_a" || skipLyric);
  const lyricRadio = document.querySelector('input[name="box_target"][value="lyric_box"]');
  if (lyricRadio) {
    lyricRadio.disabled = skipLyric;
    if (skipLyric && lyricRadio.checked) document.querySelector('input[name="box_target"][value="box"]').checked = true;
  }
  $("lyric_box").disabled = skipLyric;
  $("wrap-mp3").classList.toggle("dimmed", mode === "only_a");
  $("skip_mp3").disabled = mode === "only_a";
  $("mp3").disabled = disabledMp3;
  $("pick-mp3").disabled = disabledMp3;
  document.querySelector('#wrap-mp3 .pick-btn').disabled = disabledMp3;
  $("mp3-url").disabled = mode === "only_a";
  $("btn-download").disabled = mode === "only_a";
  $("sync").disabled = disabledMp3;
  $("btn-sync-preview").disabled = disabledMp3;
  if (disabledMp3) {
    $("sync-player").classList.add("hidden");
    $("sync-plan").textContent = "chưa tính";
  }
  $("box-1x1").classList.toggle("hidden", !is1x1);
  $("wrap-blur").classList.toggle("hidden", pad !== "blur_clean" && pad !== "blur_full");
  $("cmd-preview").textContent = buildCliString(collectPayload());
  syncBoxOverlay();
}

function activeBoxTarget() {
  return document.querySelector('input[name="box_target"]:checked').value;
}

function parseBoxValue(raw) {
  const parts = raw.trim().split(/[\s,]+/).filter(Boolean).map(Number);
  if (parts.length !== 4 || parts.some((n) => !Number.isFinite(n))) return null;
  let [x0, y0, x1, y1] = parts.map((n) => Math.round(n));
  if (x1 <= x0 || y1 <= y0) return null;
  return [x0, y0, x1, y1];
}

function syncBoxOverlay() {
  const target = activeBoxTarget();
  const isBubbles = target === "bubbles";
  $("erase-box-row").classList.toggle("hidden", isBubbles);
  $("bubble-toolbar").classList.toggle("hidden", !isBubbles);
  $("btn-default-box").classList.toggle("hidden", isBubbles);
  $("btn-clear-box").textContent = isBubbles ? "Reset ô đang chọn" : "Xóa ô đang chọn";
  const boxEl = $("drag-box");
  const bLayer = $("bubbles-layer");
  if (!videoMeta.width || !videoMeta.height) {
    boxEl.classList.add("hidden");
    bLayer.classList.add("hidden");
    return;
  }
  if (isBubbles) {
    boxEl.classList.add("hidden");
    renderBubblesOverlay(true);
    return;
  }
  bLayer.classList.add("hidden");
  boxEl.classList.toggle("logo-mode", target === "box");
  const coords = parseBoxValue($(target).value);
  if (!coords) {
    boxEl.classList.add("hidden");
    return;
  }
  const [x0, y0, x1, y1] = coords;
  boxEl.classList.remove("hidden");
  boxEl.style.left = `${(x0 / videoMeta.width) * 100}%`;
  boxEl.style.top = `${(y0 / videoMeta.height) * 100}%`;
  boxEl.style.width = `${((x1 - x0) / videoMeta.width) * 100}%`;
  boxEl.style.height = `${((y1 - y0) / videoMeta.height) * 100}%`;
  $("drag-label").textContent = `${x0}, ${y0} → ${x1}, ${y1}`;
  boxEl.setAttribute("aria-label", `${target === "box" ? "Vùng xóa logo" : "Vùng xóa lời"} ${x0},${y0}→${x1},${y1}. Mũi tên: di chuyển · Shift: 10px · Ctrl: kéo mép.`);
}

function getActiveSegment() {
  if (!bubbleLayout || !bubbleLayout.segments || !bubbleLayout.segments.length) return null;
  const vid = $("frame-video");
  const rawT = Number.isFinite(vid.currentTime) ? vid.currentTime : 0;
  const t = Math.max(0, rawT - (bubbleLayout.trim_sec || 0));
  const segs = bubbleLayout.segments;
  for (let i = 0; i < segs.length; i++) {
    const seg = segs[i];
    const last = i === segs.length - 1;
    if (t >= seg.t0 - 0.005 && (last ? t <= seg.t1 + 0.05 : t < seg.t1)) return seg;
  }
  return t < segs[0].t0 ? segs[0] : null;
}

function findBubbleEntry(key) {
  if (!bubbleLayout) return null;
  if (key === "title") {
    return { key: "title", kind: "title", text: bubbleLayout.title.text, role: null, defBox: bubbleLayout.title.box };
  }
  const [siStr, biStr] = String(key).split(":");
  const seg = bubbleLayout.segments.find((s) => String(s.index) === siStr);
  const b = seg && seg.bubbles.find((x) => String(x.bi) === biStr);
  if (!b) return null;
  return { key, kind: b.kind, text: b.text, role: b.role, defBox: b.box };
}

function getBubbleCoords(key) {
  if (key === "title") return bubbleOverrides.title_box || (bubbleLayout ? bubbleLayout.title.box : null);
  if (bubbleOverrides.bubbles[key]) return bubbleOverrides.bubbles[key];
  const entry = findBubbleEntry(key);
  return entry ? entry.defBox : null;
}

function isBubbleEdited(key) {
  return key === "title" ? Boolean(bubbleOverrides.title_box) : Boolean(bubbleOverrides.bubbles[key]);
}

function setBubbleCoords(key, x0, y0, x1, y1) {
  const W = (bubbleLayout && bubbleLayout.width) || videoMeta.width || 960;
  const H = (bubbleLayout && bubbleLayout.height) || videoMeta.height || 720;
  const cx0 = Math.max(0, Math.min(W - 16, Math.round(x0)));
  const cy0 = Math.max(0, Math.min(H - 16, Math.round(y0)));
  const cx1 = Math.max(cx0 + 16, Math.min(W - 1, Math.round(x1)));
  const cy1 = Math.max(cy0 + 16, Math.min(H - 1, Math.round(y1)));
  const box = [cx0, cy0, cx1, cy1];
  if (key === "title") bubbleOverrides.title_box = box;
  else bubbleOverrides.bubbles[key] = box;
  updateBubbleElementStyle(key, box);
  updateBubbleToolbar();
  $("cmd-preview").textContent = buildCliString(collectPayload());
}

function updateBubbleElementStyle(key, box) {
  const layer = $("bubbles-layer");
  const el = layer.querySelector(`.bubble-box[data-bkey="${key}"]`);
  const W = videoMeta.width || (bubbleLayout && bubbleLayout.width);
  const H = videoMeta.height || (bubbleLayout && bubbleLayout.height);
  if (!el || !W || !H || !box) return;
  const [x0, y0, x1, y1] = box;
  el.style.left = `${(x0 / W) * 100}%`;
  el.style.top = `${(y0 / H) * 100}%`;
  el.style.width = `${((x1 - x0) / W) * 100}%`;
  el.style.height = `${((y1 - y0) / H) * 100}%`;
  const edited = isBubbleEdited(key);
  el.classList.toggle("edited", edited);
  el.classList.toggle("selected", key === selectedBubbleKey);
  const tag = el.querySelector(".drag-label");
  if (tag) {
    const kindTxt = el.dataset.kindLabel || "";
    tag.textContent = `${kindTxt} ${x0},${y0}→${x1},${y1}${edited ? " *" : ""}`;
  }
  el.setAttribute("aria-label", `${el.dataset.kindLabel || "Ô"} ${x0},${y0}→${x1},${y1}${edited ? " (đã chỉnh)" : ""}. Mũi tên: di chuyển · Shift: 10px · Ctrl: kéo mép.`);
}

function addBoxForUnmatchedCue(segIndex, uIdx) {
  if (!bubbleLayout) return;
  const seg = bubbleLayout.segments.find((s) => s.index === segIndex);
  if (!seg || !seg.unmatched_cues || !seg.unmatched_cues[uIdx]) return;
  const cue = seg.unmatched_cues[uIdx];
  const W = bubbleLayout.width || videoMeta.width || 960;
  const H = bubbleLayout.height || videoMeta.height || 720;
  const box = [Math.round(W * 0.25), Math.round(H * 0.35), Math.round(W * 0.75), Math.round(H * 0.48)];
  const bi = `add_${seg.bubbles.length}`;
  seg.bubbles.push({ bi, kind: cue.kind || "dialog", role: cue.role, text: cue.text, orig: box, box, added: true });
  seg.unmatched_cues.splice(uIdx, 1);
  bubbleOverrides.addedCount += 1;
  selectedBubbleKey = `${seg.index}:${bi}`;
  renderBubblesOverlay(true);
  $("cmd-preview").textContent = buildCliString(collectPayload());
}

function renderSegPillsAndCues() {
  if (!bubbleLayout) {
    $("seg-pills").innerHTML = "";
    $("seg-cues-list").innerHTML = "";
    return;
  }
  const seg = getActiveSegment();
  const pillsEl = $("seg-pills");
  pillsEl.innerHTML = "";
  for (const s of bubbleLayout.segments) {
    const p = document.createElement("button");
    p.type = "button";
    p.className = `seg-pill${seg && seg.index === s.index ? " active" : ""}${s.mismatch ? " warn" : ""}`;
    p.textContent = `#${s.index + 1} ${s.t0.toFixed(1)}s${s.mismatch ? " ⚠" : ""}`;
    p.onclick = () => jumpToSegmentIndex(s.index);
    pillsEl.appendChild(p);
  }

  const cuesEl = $("seg-cues-list");
  cuesEl.innerHTML = "";
  const listItems = [
    { key: "title", kind: "title", label: "Tiêu đề", text: bubbleLayout.title.text },
    ...(seg ? seg.bubbles.map((b) => ({
      key: `${seg.index}:${b.bi}`,
      kind: b.kind,
      label: b.kind === "dialog" ? `Thoại${b.role ? " [" + b.role + "]" : ""}` : "Nhãn",
      text: b.text,
    })) : []),
  ];
  for (const it of listItems) {
    const c = getBubbleCoords(it.key);
    const row = document.createElement("div");
    row.className = `cue-row${selectedBubbleKey === it.key ? " selected" : ""}`;
    row.dataset.bkey = it.key;
    row.innerHTML = `<span class="cue-row-main"><strong>${it.label}:</strong> </span><span class="cue-row-coords">${c ? c.join(" ") : ""}</span>`;
    row.querySelector(".cue-row-main").appendChild(document.createTextNode(it.text.replace(/\n/g, " ")));
    row.onclick = () => {
      selectedBubbleKey = it.key;
      renderBubblesOverlay(false);
    };
    cuesEl.appendChild(row);
  }
  if (seg && seg.unmatched_cues && seg.unmatched_cues.length) {
    seg.unmatched_cues.forEach((uc, ui) => {
      const row = document.createElement("div");
      row.className = "cue-row unmatched";
      const lbl = `⚠ Chưa khớp ô · Thoại${uc.role ? " [" + uc.role + "]" : ""}: `;
      row.innerHTML = `<span class="cue-row-main"><strong>${lbl}</strong></span><button type="button" class="btn-sec">+ Tạo ô 4 góc</button>`;
      row.querySelector(".cue-row-main").appendChild(document.createTextNode(uc.text));
      row.querySelector("button").onclick = () => addBoxForUnmatchedCue(seg.index, ui);
      cuesEl.appendChild(row);
    });
  }
}

function updateBubbleToolbar(rebuildLists = false) {
  if (!bubbleLayout) {
    $("seg-info").textContent = 'Chưa dàn bong bóng. Bấm "Tự động dàn bong bóng (4/5)".';
    $("seg-pills").innerHTML = "";
    $("seg-cues-list").innerHTML = "";
    $("active-bubble-name").textContent = "Ô đang chọn (chưa chọn)";
    $("active-bubble-coords").value = "";
    return;
  }
  const seg = getActiveSegment();
  const total = bubbleLayout.segments.length;
  const mismatchCnt = bubbleLayout.segments.filter((s) => s.mismatch && !(s.unmatched_cues && s.unmatched_cues.length === 0 && s.bubbles.some((b) => b.added))).length;
  const matchTag = mismatchCnt > 0 ? ` · ⚠ ${mismatchCnt} đoạn lệch ô/cue` : " · ✓ Khớp tất cả";
  $("seg-info").textContent = seg
    ? `Đoạn ${seg.index + 1}/${total} (${seg.t0.toFixed(2)}s – ${seg.t1.toFixed(2)}s) · ${seg.detected_boxes ?? seg.bubbles.length} ô / ${seg.speech_cues ?? seg.bubbles.length} cue thoại${matchTag}`
    : `Ngoài đoạn thoại (${total} đoạn${matchTag})`;

  if (rebuildLists) renderSegPillsAndCues();

  const entry = findBubbleEntry(selectedBubbleKey);
  const coords = entry ? getBubbleCoords(selectedBubbleKey) : null;
  if (entry && coords) {
    const tag = entry.kind === "title" ? "Tiêu đề" : (entry.kind === "dialog" ? `Thoại${entry.role ? " [" + entry.role + "]" : ""}` : "Nhãn");
    $("active-bubble-name").textContent = `Đang chọn: ${tag} — "${entry.text.replace(/\n/g, " ")}"`;
    $("active-bubble-coords").value = coords.join(" ");
    const row = $("seg-cues-list").querySelector(`.cue-row[data-bkey="${selectedBubbleKey}"]`);
    if (row) {
      $("seg-cues-list").querySelectorAll(".cue-row").forEach((r) => r.classList.toggle("selected", r === row));
      const cSpan = row.querySelector(".cue-row-coords");
      if (cSpan) cSpan.textContent = coords.join(" ");
    }
  } else {
    $("active-bubble-name").textContent = "Chọn một ô vuông trên video";
    $("active-bubble-coords").value = "";
  }
  const editCnt = (bubbleOverrides.title_box ? 1 : 0) + Object.keys(bubbleOverrides.bubbles).length + bubbleOverrides.addedCount;
  if (editCnt > 0) {
    setMsg("bubble-msg", `Đã chỉnh/thêm ${editCnt} ô — sẽ áp dụng khi Chạy CLI.`, "ok");
  } else if (bubbleLayout.warning) {
    setMsg("bubble-msg", `Cảnh báo layout: ${bubbleLayout.warning} (kéo 4 góc để chỉnh)`, "err");
  } else if (mismatchCnt > 0) {
    setMsg("bubble-msg", `Có ${mismatchCnt} đoạn lệch ô/cue. Xem mục màu vàng rồi kéo 4 góc hoặc tạo ô mới.`, "err");
  } else {
    setMsg("bubble-msg", `Đã dàn 1 tiêu đề + ${total} đoạn. Kéo 4 góc từng ô để khớp vừa ý trước khi Chạy CLI.`, "ok");
  }
}

function renderBubblesOverlay(forceRebuild = false) {
  const bLayer = $("bubbles-layer");
  if (activeBoxTarget() !== "bubbles" || !bubbleLayout || !videoMeta.width || !videoMeta.height) {
    bLayer.classList.add("hidden");
    return;
  }
  bLayer.classList.remove("hidden");
  bLayer.classList.toggle("opaque", $("chk-opaque-preview").checked);
  const seg = getActiveSegment();
  const nextSegKey = seg ? String(seg.index) : "none";
  const rebuild = forceRebuild || renderedSegKey !== nextSegKey;
  if (rebuild) {
    renderedSegKey = nextSegKey;
    bLayer.innerHTML = "";
    const items = [
      { key: "title", kind: "title", kindLabel: "Tiêu đề", text: bubbleLayout.title.text },
      ...(seg ? seg.bubbles.map((b) => ({
        key: `${seg.index}:${b.bi}`,
        kind: b.kind,
        kindLabel: b.kind === "dialog" ? "Thoại" : "Nhãn",
        text: b.text,
      })) : []),
    ];
    if (!items.some((it) => it.key === selectedBubbleKey)) {
      selectedBubbleKey = items.length > 1 ? items[1].key : "title";
    }
    for (const it of items) {
      const box = getBubbleCoords(it.key);
      if (!box) continue;
      const div = document.createElement("div");
      div.className = `bubble-box kind-${it.kind}`;
      div.dataset.bkey = it.key;
      div.dataset.kindLabel = it.kindLabel;
      div.tabIndex = 0;
      div.setAttribute("role", "group");
      div.innerHTML = `<span class="drag-label"></span><div class="bubble-preview-text"></div>`
        + `<div class="handle nw" data-h="nw"></div><div class="handle ne" data-h="ne"></div>`
        + `<div class="handle sw" data-h="sw"></div><div class="handle se" data-h="se"></div>`;
      div.querySelector(".bubble-preview-text").textContent = it.text;
      bLayer.appendChild(div);
      updateBubbleElementStyle(it.key, box);
    }
  } else {
    bLayer.querySelectorAll(".bubble-box").forEach((el) => {
      const k = el.dataset.bkey;
      updateBubbleElementStyle(k, getBubbleCoords(k));
    });
  }
  updateBubbleToolbar(rebuild);
}

function updateFrameTimeUi() {
  const vid = $("frame-video");
  const dur = Number.isFinite(vid.duration) ? vid.duration : (videoMeta.duration || 0);
  const cur = Number.isFinite(vid.currentTime) ? vid.currentTime : 0;
  $("frame-time").max = String(Math.max(0.1, dur));
  $("frame-time").value = String(cur);
  $("frame-time-lbl").textContent = `${cur.toFixed(1)}s / ${dur.toFixed(1)}s`;
  if (activeBoxTarget() === "bubbles" && bubbleLayout) renderBubblesOverlay(false);
}

function loadVideoFrame(quiet = false) {
  const dir = $("dir").value.trim() || ".";
  const video = $("video").value.trim();
  const vid = $("frame-video");
  const showErr = (msg) => {
    vid.pause();
    $("frame-stage").classList.add("hidden");
    $("stage-empty").classList.remove("hidden");
    $("stage-empty").textContent = msg;
    videoMeta = { width: 0, height: 0, duration: 0 };
    $("box-editor-card").classList.add("hidden");
    $("error-video").textContent = msg;
    syncBoxOverlay();
    syncUi();
  };
  const nextSrc = `/api/file?dir=${encodeURIComponent(dir)}&video=${encodeURIComponent(video)}`;
  vid.onloadedmetadata = () => {
    videoMeta = { width: vid.videoWidth, height: vid.videoHeight, duration: vid.duration || 0 };
    updateFrameTimeUi();
    $("frame-stage").classList.remove("hidden");
    $("stage-empty").classList.add("hidden");
    $("box-editor-card").classList.remove("hidden");
    $("error-video").textContent = "";
    syncBoxOverlay();
    syncUi();
  };
  vid.onerror = () => {
    showErr(quiet ? "Chưa tìm thấy video trong thư mục." : "Không tải được video (kiểm tra đường dẫn hoặc chạy lại: python -m meme_sub.web).");
  };
  if (vid.dataset.baseSrc !== nextSrc) {
    bubbleLayout = null;
    bubbleOverrides = { title_box: null, bubbles: {}, addedCount: 0 };
    renderedSegKey = null;
    vid.dataset.baseSrc = nextSrc;
    vid.src = `${nextSrc}&v=${Date.now()}`;
    vid.load();
  } else if (vid.readyState >= 1) {
    vid.onloadedmetadata();
  } else {
    vid.src = `${nextSrc}&v=${Date.now()}`;
    vid.load();
  }
}

function setBoxCoords(x0, y0, x1, y1) {
  const W = videoMeta.width || 960;
  const H = videoMeta.height || 720;
  const cx0 = Math.max(0, Math.min(W - 16, Math.round(x0)));
  const cy0 = Math.max(0, Math.min(H - 16, Math.round(y0)));
  const cx1 = Math.max(cx0 + 16, Math.min(W, Math.round(x1)));
  const cy1 = Math.max(cy0 + 16, Math.min(H, Math.round(y1)));
  $(activeBoxTarget()).value = `${cx0} ${cy0} ${cx1} ${cy1}`;
  syncUi();
}

function applyPreset(id) {
  document.querySelectorAll(".preset-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.preset === id);
  });
  explicitPadBlur = false;
  $("preview_only").checked = false;

  if (id === "1") {
    setMode("full");
    $("ratio").value = "keep";
  } else if (id === "2") {
    setMode("full");
    $("ratio").value = "1x1";
    $("pad").value = "blur_clean";
    $("blur").value = "medium";
    explicitPadBlur = true;
  } else if (id === "3") {
    setMode("full");
    $("ratio").value = "1x1";
    if (!$("out_dir").value.trim()) $("out_dir").value = "out";
    $("video").focus();
  } else if (id === "4") {
    setMode("full");
    $("ratio").value = "1x1";
    $("preview_only").checked = true;
  } else if (id === "5") {
    setMode("skip_a");
    $("ratio").value = "1x1";
  } else if (id === "6") {
    setMode("only_a");
    $("ratio").value = "keep";
  }
  syncUi();
}

function fillSelect(selId, items) {
  const sel = $(selId);
  const first = sel.options[0];
  sel.innerHTML = "";
  sel.appendChild(first);
  for (const name of items) {
    const opt = document.createElement("option");
    opt.value = name;
    opt.textContent = name;
    sel.appendChild(opt);
  }
}

async function scanDir() {
  const dir = $("dir").value.trim() || ".";
  const res = await fetch(`/api/scan?dir=${encodeURIComponent(dir)}`);
  const data = await res.json();
  if (!res.ok) {
    alert(data.error || "Không quét được thư mục");
    return;
  }
  if (!$("dir").value.trim()) $("dir").value = data.dir;
  fillSelect("pick-video", data.files.mp4);
  fillSelect("pick-dich", data.files.srt);
  fillSelect("pick-loinhac", data.files.srt);
  fillSelect("pick-mp3", data.files.mp3);
  syncUi();
  loadVideoFrame(true);
}

async function pickPath(btn) {
  const res = await fetch("/api/pick", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      kind: btn.dataset.kind,
      ext: btn.dataset.ext || "",
      dir: $("dir").value.trim() || ".",
    }),
  });
  const data = await res.json();
  if (!res.ok) {
    alert(data.error || "Không mở được hộp thoại chọn file");
    return;
  }
  if (data.path) {
    $(btn.dataset.target).value = data.path;
    if (btn.dataset.target === "dir") await scanDir();
    syncUi();
  }
}

const BASE_TITLE = document.title;
let jobAttention = false;

function markJobAttention(state) {
  if (document.hasFocus()) return;
  jobAttention = true;
  document.title = (state === "done" ? "[Hoàn tất] " : "[Lỗi] ") + BASE_TITLE;
}

window.addEventListener("focus", () => {
  if (jobAttention) {
    jobAttention = false;
    document.title = BASE_TITLE;
  }
});

function setBadge(state, text) {
  const b = $("status-badge");
  b.className = `badge ${state}`;
  b.textContent = text;
  const bar = $("bar-status");
  if (bar) {
    bar.className = `bar-status ${state}`;
    bar.textContent =
      state === "running" ? "Đang chạy…" : state === "done" ? "Hoàn tất" : state === "err" ? "Lỗi" : "Sẵn sàng";
  }
}

function setProgress(step, label) {
  const pct = Math.max(0, Math.min(100, Math.round((step / 5) * 100)));
  document.documentElement.style.setProperty("--run-progress", `${pct}%`);
  const fill = $("progress-fill");
  if (fill) fill.style.width = `${pct}%`;
  const wrap = $("progress-wrap");
  if (wrap) wrap.setAttribute("aria-valuenow", String(step));
  if (label) $("progress-label").textContent = label;
}

function updateProgressFromLog(lines) {
  const matches = [...lines.join("\n").matchAll(/\[(\d)\s*\/\s*5\]/g)];
  if (!matches.length) return;
  lastStep = Number(matches[matches.length - 1][1]);
  setProgress(lastStep, `Bước ${lastStep}/5`);
}

function renderResults(data) {
  const pWrap = $("preview-wrap");
  const pGrid = $("preview-grid");
  if (data.preview_files && data.preview_files.length) {
    pWrap.classList.remove("hidden");
    const sig = data.preview_files.join("|");
    if (pGrid.dataset.sig !== sig) {
      pGrid.dataset.sig = sig;
      pGrid.innerHTML = "";
      for (const fp of data.preview_files) {
        const url = `/api/file?path=${encodeURIComponent(fp)}&t=${Date.now()}`;
        const name = fp.split(/[\\/]/).pop();
        const div = document.createElement("div");
        div.className = "preview-item";
        div.innerHTML = `<img src="${url}" alt="${name}"><span>${name}</span>`;
        div.querySelector("img").onclick = () => window.open(url, "_blank");
        pGrid.appendChild(div);
      }
      lastOutputPath = data.preview_files[0];
    }
  } else {
    pWrap.classList.add("hidden");
  }

  const vWrap = $("video-wrap");
  const player = $("video-player");
  if (data.output_mp4) {
    vWrap.classList.remove("hidden");
    const src = `/api/file?path=${encodeURIComponent(data.output_mp4)}`;
    if (player.dataset.path !== data.output_mp4) {
      player.dataset.path = data.output_mp4;
      player.src = `${src}&t=${Date.now()}`;
    }
    $("output-meta").textContent =
      `MP4: ${data.output_mp4}` + (data.output_srt ? ` | SRT: ${data.output_srt}` : "");
    lastOutputPath = data.output_mp4;
  } else {
    vWrap.classList.add("hidden");
  }

  $("btn-open-dir").classList.toggle("hidden", !lastOutputPath);
}

async function pollStatus() {
  const res = await fetch(`/api/status?since=${logCursor}`);
  const data = await res.json();
  if (data.lines && data.lines.length) {
    const box = $("log-box");
    const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
    box.textContent += (box.textContent ? "\n" : "") + data.lines.join("\n");
    logCursor = data.next_index;
    if (atBottom) box.scrollTop = box.scrollHeight;
    updateProgressFromLog(data.lines);
  }
  renderResults(data);

  if (data.running) {
    if (!lastStep) setProgress(0, "Đang chuẩn bị…");
    setBadge("running", `Đang chạy (PID ${data.pid})`);
    $("btn-run").disabled = true;
    $("btn-stop").disabled = false;
    if (!pollTimer) pollTimer = setInterval(pollStatus, 350);
  } else {
    clearInterval(pollTimer);
    pollTimer = null;
    $("btn-run").disabled = false;
    $("btn-stop").disabled = true;
    if (data.exit_code === 0) {
      lastStep = 5;
      setProgress(5, "Hoàn tất");
      setBadge("done", "Hoàn tất");
      markJobAttention("done");
    } else if (data.exit_code !== null) {
      setProgress(lastStep, lastStep ? `Lỗi ở bước ${lastStep}/5` : "Lỗi");
      setBadge("err", `Lỗi (code ${data.exit_code})`);
      markJobAttention("err");
    } else {
      lastStep = 0;
      setProgress(0, "Chưa chạy");
      setBadge("idle", "Sẵn sàng");
    }
  }
}

async function runCli(checkOnly = false) {
  if (srtHasChanges()) {
    $("preflight-summary").textContent = "SRT có thay đổi chưa lưu. Lưu trước khi kiểm tra hoặc chạy.";
    return;
  }
  if ($("btn-run").disabled) return;
  $("btn-run").disabled = true;
  $("btn-preflight").disabled = true;
  let started = false;
  try {
    const payload = collectPayload();
    for (const key of ["dir", "video", "dich", "loinhac", "mp3", "out_dir"]) {
      $("error-" + key).textContent = "";
    }
    const res = await fetch("/api/preflight", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Không kiểm tra được đầu vào");
    for (const [key, message] of Object.entries(data.errors)) {
      if (["dir", "video", "dich", "loinhac", "mp3", "out_dir"].includes(key)) {
        $("error-" + key).textContent = message;
      }
    }
    const labels = { video: "Video", dich: "Sub thoại", loinhac: "Lời nhạc", mp3: "MP3" };
    $("preflight-summary").textContent = [
      data.ok ? "Đầu vào hợp lệ." : "Cần sửa đầu vào:",
      ...Object.values(data.errors),
      ...Object.entries(labels).map(([key, label]) => `${label}: ${data.inputs[key] || "Không sử dụng"}`),
      `Thư mục xuất: ${data.out_dir || ""}`,
      `Xử lý: ${data.steps.join("; ")}`,
    ].join("\n");
    if (!data.ok || checkOnly) return;
    if (srtHasChanges() || JSON.stringify(collectPayload()) !== JSON.stringify(payload)) {
      $("preflight-summary").textContent = "Đầu vào đã thay đổi. Lưu SRT và kiểm tra lại trước khi chạy.";
      return;
    }
    const runRes = await fetch("/api/run", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const job = await runRes.json();
    if (!runRes.ok) throw new Error(job.error || "Không thể chạy CLI");
    started = true;
    logCursor = 0;
    lastStep = 0;
    setProgress(0, "Đang chuẩn bị…");
    lastOutputPath = null;
    $("log-box").textContent = "";
    $("preview-grid").dataset.sig = "";
    $("video-player").dataset.path = "";
    $("preview-wrap").classList.add("hidden");
    $("video-wrap").classList.add("hidden");
    $("btn-open-dir").classList.add("hidden");
    setBadge("running", `Đang chạy (PID ${job.pid})`);
    $("btn-stop").disabled = false;
    pollStatus();
    pollTimer = setInterval(pollStatus, 350);
  } catch (err) {
    $("preflight-summary").textContent = `Lỗi: ${err.message}`;
  } finally {
    if (!started) $("btn-run").disabled = false;
    $("btn-preflight").disabled = false;
  }
}

$("btn-preflight").addEventListener("click", () => runCli(true));

document.querySelectorAll(".preset-btn").forEach((b) => {
  b.addEventListener("click", () => applyPreset(b.dataset.preset));
});
$("cli-form").addEventListener("input", () => { explicitPadBlur = false; syncUi(); });
$("cli-form").addEventListener("change", () => syncUi());
$("lyric_box").addEventListener("input", syncUi);
$("video").addEventListener("change", () => loadVideoFrame(true));
document.querySelectorAll('input[name="box_target"]').forEach((r) => {
  r.addEventListener("change", syncBoxOverlay);
});
$("btn-load-frame").addEventListener("click", () => {
  $("frame-video").dataset.baseSrc = "";
  loadVideoFrame(false);
});
$("btn-play-pause").addEventListener("click", () => {
  const vid = $("frame-video");
  if (!vid.src) { loadVideoFrame(false); return; }
  if (vid.paused) vid.play();
  else vid.pause();
});
$("btn-step-back").addEventListener("click", () => {
  const vid = $("frame-video");
  if (!vid.src) return;
  vid.pause();
  vid.currentTime = Math.max(0, vid.currentTime - 1);
});
$("btn-step-fwd").addEventListener("click", () => {
  const vid = $("frame-video");
  if (!vid.src) return;
  vid.pause();
  vid.currentTime = Math.min(vid.duration || 0, vid.currentTime + 1);
});
$("frame-video").addEventListener("timeupdate", updateFrameTimeUi);
$("frame-video").addEventListener("seeked", updateFrameTimeUi);
$("frame-video").addEventListener("play", () => { $("btn-play-pause").textContent = "⏸ Tạm dừng"; });
$("frame-video").addEventListener("pause", () => { $("btn-play-pause").textContent = "▶ Phát"; });
$("frame-video").addEventListener("ended", () => { $("btn-play-pause").textContent = "▶ Phát"; });
$("frame-time").addEventListener("input", () => {
  const vid = $("frame-video");
  const t = Number($("frame-time").value);
  if (vid.readyState >= 1) vid.currentTime = t;
  $("frame-time-lbl").textContent = `${t.toFixed(1)}s / ${Number(videoMeta.duration).toFixed(1)}s`;
  if (activeBoxTarget() === "bubbles" && bubbleLayout) renderBubblesOverlay(false);
});

async function analyzeBubblesForUi(scrollToEditor = false) {
  const btn = $("btn-analyze-bubbles");
  const barBtn = $("btn-preview-bubbles-bar");
  btn.disabled = true;
  barBtn.disabled = true;
  setMsg("bubble-msg", "Đang phân tích & dàn bong bóng tự động (4/5)...", "");
  document.querySelector('input[name="box_target"][value="bubbles"]').checked = true;
  syncUi();
  if (scrollToEditor) $("box-editor-card").scrollIntoView({ behavior: "smooth", block: "start" });
  try {
    const data = await postJson("/api/analyze-bubbles", collectPayload());
    bubbleLayout = data;
    bubbleOverrides = { title_box: null, bubbles: {}, addedCount: 0 };
    renderedSegKey = null;
    selectedBubbleKey = (data.segments && data.segments[0] && data.segments[0].bubbles[0])
      ? `${data.segments[0].index}:${data.segments[0].bubbles[0].bi}`
      : "title";
    if (!videoMeta.width) loadVideoFrame(true);
    renderBubblesOverlay(true);
    syncUi();
  } catch (err) {
    setMsg("bubble-msg", err.message, "err");
  } finally {
    const dis = getMode() === "skip_a";
    btn.disabled = dis;
    barBtn.disabled = dis;
  }
}

$("btn-analyze-bubbles").addEventListener("click", () => analyzeBubblesForUi(false));
$("btn-preview-bubbles-bar").addEventListener("click", () => analyzeBubblesForUi(true));
$("chk-opaque-preview").addEventListener("change", () => renderBubblesOverlay(false));

function jumpToSegmentIndex(idx) {
  if (!bubbleLayout || !bubbleLayout.segments || !bubbleLayout.segments.length) return;
  const segs = bubbleLayout.segments;
  const clamped = Math.max(0, Math.min(segs.length - 1, idx));
  const target = segs[clamped];
  const vid = $("frame-video");
  vid.pause();
  const seekT = Math.min(target.t1, target.t0 + 0.05) + (bubbleLayout.trim_sec || 0);
  if (vid.readyState >= 1) vid.currentTime = seekT;
  selectedBubbleKey = target.bubbles[0] ? `${target.index}:${target.bubbles[0].bi}` : "title";
  renderBubblesOverlay(true);
}

function jumpSegment(delta) {
  if (!bubbleLayout || !bubbleLayout.segments || !bubbleLayout.segments.length) return;
  const cur = getActiveSegment();
  jumpToSegmentIndex(cur ? cur.index + delta : 0);
}

$("btn-seg-prev").addEventListener("click", () => jumpSegment(-1));
$("btn-seg-next").addEventListener("click", () => jumpSegment(1));

function resetSelectedBubble() {
  if (!bubbleLayout) return;
  if (selectedBubbleKey === "title") bubbleOverrides.title_box = null;
  else delete bubbleOverrides.bubbles[selectedBubbleKey];
  renderBubblesOverlay(false);
  syncUi();
}

$("btn-bubble-reset-one").addEventListener("click", resetSelectedBubble);
$("btn-bubble-reset-all").addEventListener("click", () => {
  bubbleOverrides = { title_box: null, bubbles: {}, addedCount: 0 };
  analyzeBubblesForUi(false);
});
$("active-bubble-coords").addEventListener("change", () => {
  if (!bubbleLayout || !selectedBubbleKey) return;
  const coords = parseBoxValue($("active-bubble-coords").value);
  if (coords) setBubbleCoords(selectedBubbleKey, ...coords);
});

$("btn-default-box").addEventListener("click", () => {
  const W = videoMeta.width || 960;
  const H = videoMeta.height || 720;
  if (activeBoxTarget() === "lyric_box") {
    setBoxCoords(W * 0.34, 92 * H / 720, W * 0.66, 162 * H / 720);
  } else if (activeBoxTarget() === "box") {
    setBoxCoords(10, 10, W * 0.28, 100 * H / 720);
  }
});
$("btn-clear-box").addEventListener("click", () => {
  if (activeBoxTarget() === "bubbles") {
    resetSelectedBubble();
    return;
  }
  $(activeBoxTarget()).value = "";
  syncUi();
});

$("frame-stage").addEventListener("pointerdown", (e) => {
  if (!videoMeta.width || !videoMeta.height) return;
  const rect = $("frame-stage").getBoundingClientRect();
  const targetMode = activeBoxTarget();
  if (targetMode === "bubbles") {
    const bEl = e.target.closest(".bubble-box");
    if (!bEl) return;
    const key = bEl.dataset.bkey;
    selectedBubbleKey = key;
    const cur = getBubbleCoords(key);
    if (!cur) return;
    const h = e.target.dataset && e.target.dataset.h;
    dragState = { mode: "bubbles", key, kind: h || "move", startX: e.clientX, startY: e.clientY, orig: cur, rect };
    renderBubblesOverlay(false);
    e.preventDefault();
    return;
  }
  const px = ((e.clientX - rect.left) / rect.width) * videoMeta.width;
  const py = ((e.clientY - rect.top) / rect.height) * videoMeta.height;
  const h = e.target.dataset && e.target.dataset.h;
  const cur = parseBoxValue($(targetMode).value);
  if (h && cur) {
    dragState = { mode: "erase", kind: h, startX: e.clientX, startY: e.clientY, orig: cur, rect };
  } else if (e.target.closest("#drag-box") && cur) {
    dragState = { mode: "erase", kind: "move", startX: e.clientX, startY: e.clientY, orig: cur, rect };
  } else {
    dragState = { mode: "erase", kind: "draw", originX: px, originY: py, rect };
    setBoxCoords(px, py, px + 16, py + 16);
  }
  e.preventDefault();
});

window.addEventListener("pointermove", (e) => {
  if (!dragState) return;
  const { rect } = dragState;
  const applyBox = (x0, y0, x1, y1) => {
    if (dragState.mode === "bubbles") setBubbleCoords(dragState.key, x0, y0, x1, y1);
    else setBoxCoords(x0, y0, x1, y1);
  };
  if (dragState.kind === "draw") {
    const px = ((e.clientX - rect.left) / rect.width) * videoMeta.width;
    const py = ((e.clientY - rect.top) / rect.height) * videoMeta.height;
    applyBox(Math.min(dragState.originX, px), Math.min(dragState.originY, py), Math.max(dragState.originX, px), Math.max(dragState.originY, py));
    return;
  }
  const dx = ((e.clientX - dragState.startX) / rect.width) * videoMeta.width;
  const dy = ((e.clientY - dragState.startY) / rect.height) * videoMeta.height;
  let [x0, y0, x1, y1] = dragState.orig;
  if (dragState.kind === "move") {
    const w = x1 - x0, h = y1 - y0;
    x0 = Math.max(0, Math.min(videoMeta.width - w, x0 + dx));
    y0 = Math.max(0, Math.min(videoMeta.height - h, y0 + dy));
    applyBox(x0, y0, x0 + w, y0 + h);
  } else {
    if (dragState.kind.includes("w")) x0 = Math.min(x1 - 16, x0 + dx);
    if (dragState.kind.includes("e")) x1 = Math.max(x0 + 16, x1 + dx);
    if (dragState.kind.includes("n")) y0 = Math.min(y1 - 16, y0 + dy);
    if (dragState.kind.includes("s")) y1 = Math.max(y0 + 16, y1 + dy);
    applyBox(x0, y0, x1, y1);
  }
});

window.addEventListener("pointerup", () => { dragState = null; });
$("frame-stage").addEventListener("keydown", (e) => {
  const step = e.shiftKey ? 10 : 1;
  const dx = e.key === "ArrowRight" ? step : e.key === "ArrowLeft" ? -step : 0;
  const dy = e.key === "ArrowDown" ? step : e.key === "ArrowUp" ? -step : 0;
  if (!dx && !dy && !e.ctrlKey) return;
  const target = activeBoxTarget();
  let key = null;
  let cur = null;
  if (target === "bubbles") {
    const bEl = document.activeElement && document.activeElement.closest(".bubble-box");
    if (!bEl) return;
    key = bEl.dataset.bkey;
    cur = getBubbleCoords(key);
  } else {
    if (document.activeElement !== $("drag-box")) return;
    cur = parseBoxValue($(target).value);
  }
  if (!cur) return;
  e.preventDefault();
  const box = [...cur];
  if (e.ctrlKey) {
    if (e.key === "ArrowLeft") box[0] -= step;
    else if (e.key === "ArrowRight") box[2] += step;
    else if (e.key === "ArrowUp") box[1] -= step;
    else if (e.key === "ArrowDown") box[3] += step;
    else return;
  } else {
    box[0] += dx; box[1] += dy; box[2] += dx; box[3] += dy;
  }
  if (key) setBubbleCoords(key, ...box);
  else setBoxCoords(...box);
});
document.querySelectorAll(".file-select").forEach((sel) => {
  sel.addEventListener("change", () => {
    if (sel.value) $(sel.dataset.target).value = sel.value;
    syncUi();
    if (sel.dataset.target === "video") loadVideoFrame(true);
    if (sel.dataset.target === "mp3") refreshMp3State();
  });
});
document.querySelectorAll(".pick-btn").forEach((btn) => {
  btn.addEventListener("click", () => pickPath(btn));
});
$("btn-scan").addEventListener("click", scanDir);
$("btn-run").addEventListener("click", () => runCli());
$("btn-stop").addEventListener("click", async () => {
  await fetch("/api/stop", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
  pollStatus();
});
$("btn-copy").addEventListener("click", async () => {
  await navigator.clipboard.writeText($("cmd-preview").textContent);
  $("btn-copy").textContent = "Đã copy!";
  setTimeout(() => { $("btn-copy").textContent = "Copy lệnh"; }, 1200);
});
$("btn-copy-log").addEventListener("click", async () => {
  const button = $("btn-copy-log");
  button.disabled = true;
  try {
    await navigator.clipboard.writeText($("log-box").textContent);
    button.textContent = "Đã copy!";
  } catch (err) {
    button.textContent = "Copy thất bại";
  } finally {
    setTimeout(() => {
      button.textContent = "Copy";
      button.disabled = false;
    }, 1200);
  }
});
$("btn-open-dir").addEventListener("click", async () => {
  if (!lastOutputPath) return;
  await fetch("/api/open-dir", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path: lastOutputPath }),
  });
});

function setMsg(id, text, kind) {
  const el = $(id);
  el.textContent = text || "";
  el.className = `muted msg-line${kind ? " " + kind : ""}`;
}

async function withBtnBusy(btn, busyText, msgId, run) {
  if (btn.disabled) return;
  const origLabel = btn.textContent;
  btn.disabled = true;
  btn.textContent = busyText;
  try {
    await run();
  } catch (err) {
    if (msgId) setMsg(msgId, err.message, "err");
  } finally {
    btn.textContent = origLabel;
    btn.disabled = false;
  }
}

function absPathOrEmpty(p) {
  return (p || "").trim();
}

async function postJson(url, body) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

function refreshMp3Player() {
  const p = absPathOrEmpty($("mp3").value);
  const player = $("mp3-player");
  if (!p) {
    player.removeAttribute("src");
    player.load();
    return;
  }
  const isAbs = /^([a-zA-Z]:[\\/]|\\\\|\/)/.test(p);
  const url = isAbs
    ? `/api/file?path=${encodeURIComponent(p)}&t=${Date.now()}`
    : `/api/file?dir=${encodeURIComponent($("dir").value.trim() || ".")}&video=${encodeURIComponent(p)}&t=${Date.now()}`;
  player.src = url;
  player.load();
}

async function refreshMp3State() {
  const p = absPathOrEmpty($("mp3").value);
  const state = $("mp3-state");
  if (!p) {
    state.textContent = "chưa chọn file";
    state.className = "muted";
    return;
  }
  try {
    const res = await fetch(`/api/mp3-state?path=${encodeURIComponent(p)}`);
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "không đọc được MP3");
    const dur = Number(data.duration || 0);
    state.textContent = `${data.cut ? "ĐÃ CẮT" : "bản gốc"} · ${dur.toFixed(2)}s`;
    state.className = `muted ${data.cut ? "warn" : "ok"}`;
    if (!$("mp3-end").value || Number($("mp3-end").value) <= 0) {
      $("mp3-end").value = dur.toFixed(2);
    }
    $("mp3-player").dataset.duration = String(dur);
    $("btn-uncut").disabled = !data.cut;
    $("btn-cut").disabled = false;
    refreshMp3Player();
  } catch (err) {
    state.textContent = err.message;
    state.className = "muted err";
  }
}

$("mp3").addEventListener("change", refreshMp3State);
$("mp3").addEventListener("blur", refreshMp3State);

$("btn-download").addEventListener("click", async () => {
  const url = $("mp3-url").value.trim();
  if (!url) { setMsg("download-msg", "Dán link trước đã.", "err"); return; }
  setMsg("download-msg", "Đang tải MP3...", "");
  await withBtnBusy($("btn-download"), "Đang tải…", "download-msg", async () => {
    const data = await postJson("/api/download", { url, kind: "mp3", dir: $("dir").value.trim() || "." });
    $("mp3").value = data.path;
    setMsg("download-msg", `Đã tải: ${data.path.split(/[\\/]/).pop()}`, "ok");
    await scanDir();
    await refreshMp3State();
    syncUi();
  });
});

$("btn-mp3-load").addEventListener("click", () => withBtnBusy($("btn-mp3-load"), "Đang đọc…", "", refreshMp3State));

$("btn-video-download").addEventListener("click", async () => {
  const url = $("video-url").value.trim();
  if (!url) { setMsg("video-download-msg", "Dán link Bilibili trước đã.", "err"); return; }
  setMsg("video-download-msg", "Đang tải MP4...", "");
  await withBtnBusy($("btn-video-download"), "Đang tải…", "video-download-msg", async () => {
    const data = await postJson("/api/download", { url, kind: "video", dir: $("dir").value.trim() || "." });
    $("video").value = data.path;
    setMsg("video-download-msg", `Đã tải: ${data.path.split(/[\\/]/).pop()}`, "ok");
    await scanDir();
    loadVideoFrame(true);
    syncUi();
  });
});

function renderBiliAccount(state) {
  const el = $("bili-account");
  const logged = Boolean(state && state.logged_in);
  if (logged) {
    const name = state.uname ? ` — ${state.uname}` : "";
    el.textContent = `đã lưu cookie tài khoản${name} (video chất lượng cao)`;
  } else if (state && state.verified === false && state.source === "guest") {
    el.textContent = "cookie không hợp lệ hoặc đã hết hạn (dùng cookie khách)";
  } else {
    el.textContent = "chưa đăng nhập (dùng cookie khách)";
  }
  el.className = `muted msg-line ${logged ? "ok" : (state && state.verified === false ? "err" : "")}`;
}

async function refreshBiliAccount() {
  try {
    const res = await fetch("/api/bili-account");
    renderBiliAccount(await res.json());
  } catch (err) {
    renderBiliAccount(null);
  }
}

$("btn-bili-cookie").addEventListener("click", async () => {
  const cookie = $("bili-cookie").value.trim();
  if (!cookie) { setMsg("video-download-msg", "Dán SESSDATA hoặc cookie trước đã.", "err"); return; }
  try {
    const state = await postJson("/api/bili-cookie", { cookie });
    $("bili-cookie").value = "";
    renderBiliAccount(state);
    setMsg("video-download-msg", "Đã lưu cookie tài khoản Bilibili.", "ok");
  } catch (err) {
    renderBiliAccount({ logged_in: false, verified: false, source: "guest" });
    setMsg("video-download-msg", err.message, "err");
  }
});

$("btn-bili-cookie-clear").addEventListener("click", async () => {
  try {
    const state = await postJson("/api/bili-cookie", { cookie: "" });
    $("bili-cookie").value = "";
    renderBiliAccount(state);
    setMsg("video-download-msg", "Đã xóa cookie, quay về cookie khách.", "ok");
  } catch (err) {
    setMsg("video-download-msg", err.message, "err");
  }
});

$("btn-sync-preview").addEventListener("click", async () => {
  const mp3 = absPathOrEmpty($("mp3").value);
  if (!mp3) { setMsg("sync-msg", "Chọn MP3 trước.", "err"); return; }
  setMsg("sync-msg", "Đang dựng preview đồng bộ...", "");
  await withBtnBusy($("btn-sync-preview"), "Đang dựng…", "sync-msg", async () => {
    const full = $("sync-preview-full").checked;
    const data = await postJson("/api/sync-preview", {
      dir: $("dir").value.trim() || ".",
      video: $("video").value.trim(),
      mp3,
      max_seconds: full ? 0 : 60,
    });
    const modeTxt = data.mode === "trim"
      ? `cắt ${data.trim_sec.toFixed(2)}s đầu`
      : data.mode === "extend"
        ? `lặp thêm ${(data.target_duration - data.video_duration).toFixed(2)}s`
        : "không đổi";
    $("sync-plan").textContent =
      `video ${data.video_duration.toFixed(2)}s · MP3 ${data.mp3_duration.toFixed(2)}s → ${modeTxt}`;
    $("sync-plan").className = `muted ${data.mode === "unchanged" ? "ok" : "warn"}`;
    const player = $("sync-player");
    player.classList.remove("hidden");
    player.src = `/api/file?path=${encodeURIComponent(data.path)}&t=${Date.now()}`;
    player.load();
    const tail = data.truncated ? ` (chỉ ${data.preview_seconds.toFixed(0)}s đầu)` : "";
    setMsg("sync-msg", `Preview ${data.target_duration.toFixed(2)}s${tail}`, "ok");
  });
});

$("btn-cut").addEventListener("click", async () => {
  const p = absPathOrEmpty($("mp3").value);
  if (!p) { setMsg("download-msg", "Chọn MP3 trước.", "err"); return; }
  const start = Number($("mp3-start").value || 0);
  const end = Number($("mp3-end").value || 0);
  setMsg("download-msg", "Đang cắt MP3...", "");
  await withBtnBusy($("btn-cut"), "Đang cắt…", "download-msg", async () => {
    const data = await postJson("/api/mp3-cut", { path: p, start, end });
    setMsg("download-msg", `Đã cắt ${data.start.toFixed(2)}s → ${data.end.toFixed(2)}s (${data.duration.toFixed(2)}s)`, "ok");
    await refreshMp3State();
  });
});

$("btn-uncut").addEventListener("click", async () => {
  // ponytail: manual busy state here, refreshMp3State owns btn-uncut.disabled
  const p = absPathOrEmpty($("mp3").value);
  if (!p) { setMsg("download-msg", "Chọn MP3 trước.", "err"); return; }
  const btn = $("btn-uncut");
  const origLabel = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Đang khôi phục…";
  try {
    const data = await postJson("/api/mp3-uncut", { path: p });
    setMsg("download-msg", `Đã hủy cắt, MP3 về ${data.duration.toFixed(2)}s`, "ok");
    await refreshMp3State();
  } catch (err) {
    setMsg("download-msg", err.message, "err");
    btn.disabled = false;
  } finally {
    btn.textContent = origLabel;
  }
});

let srtPath = "";
let srtSavedText = "";
let srtBusy = false;

function srtHasChanges() {
  return $("srt-text").value !== srtSavedText;
}

function updateSrtDirty() {
  $("srt-dirty").textContent = srtHasChanges() ? "Chưa lưu" : "";
}

function confirmSrtDiscard() {
  return !srtHasChanges() || confirm("SRT có thay đổi chưa lưu. Bỏ các thay đổi này?");
}

$("srt-text").addEventListener("input", updateSrtDirty);
window.addEventListener("beforeunload", event => {
  if (!srtHasChanges()) return;
  event.preventDefault();
  event.returnValue = "";
});

function srtTargetPath(which) {
  const typed = absPathOrEmpty($(which).value);
  if (typed) return typed;
  const dir = $("dir").value.trim() || ".";
  return `${dir.replace(/[\\/]+$/, "")}/${which === "dich" ? "dich.srt" : "loinhac.srt"}`;
}

async function openSrt(which) {
  if (srtBusy || !confirmSrtDiscard()) return;
  const path = srtTargetPath(which);
  const previousText = $("srt-text").value;
  srtBusy = true;
  try {
    const res = await fetch(`/api/srt?path=${encodeURIComponent(path)}`);
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "không đọc được SRT");
    if ($("srt-text").value !== previousText && !confirmSrtDiscard()) return;
    srtPath = data.path;
    $("srt-text").value = data.text;
    srtSavedText = $("srt-text").value;
    updateSrtDirty();
    $("srt-path").textContent = `${data.path}  ·  ${data.encoding}  ·  ${data.size} bytes`;
    setMsg("srt-msg", "Đã nạp file. Sửa xong bấm Lưu.", "ok");
  } catch (err) {
    setMsg("srt-msg", err.message, "err");
  } finally {
    srtBusy = false;
  }
}

$("btn-srt-dich").addEventListener("click", () => openSrt("dich"));
$("btn-srt-loinhac").addEventListener("click", () => openSrt("loinhac"));
$("btn-srt-reload").addEventListener("click", async () => {
  if (!srtPath) { setMsg("srt-msg", "Chưa mở file nào.", "err"); return; }
  if (srtBusy || !confirmSrtDiscard()) return;
  const previousText = $("srt-text").value;
  srtBusy = true;
  try {
    const res = await fetch(`/api/srt?path=${encodeURIComponent(srtPath)}`);
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "lỗi đọc file");
    if ($("srt-text").value !== previousText && !confirmSrtDiscard()) return;
    $("srt-text").value = data.text;
    srtSavedText = $("srt-text").value;
    updateSrtDirty();
    setMsg("srt-msg", "Đã đọc lại từ đĩa.", "ok");
  } catch (err) {
    setMsg("srt-msg", err.message, "err");
  } finally {
    srtBusy = false;
  }
});

$("btn-srt-save").addEventListener("click", async () => {
  if (!srtPath) { setMsg("srt-msg", "Mở file trước đã.", "err"); return; }
  if (srtBusy) return;
  const text = $("srt-text").value;
  srtBusy = true;
  try {
    const data = await postJson("/api/srt-save", { path: srtPath, text });
    srtSavedText = text;
    updateSrtDirty();
    setMsg("srt-msg", `Đã lưu (${data.size} bytes).`, "ok");
  } catch (err) {
    setMsg("srt-msg", err.message, "err");
  } finally {
    srtBusy = false;
  }
});

$("btn-srt-notepad").addEventListener("click", async () => {
  if (!srtPath) { setMsg("srt-msg", "Mở file trước đã.", "err"); return; }
  try {
    await postJson("/api/notepad", { path: srtPath });
    setMsg("srt-msg", "Đã mở Notepad. Sửa rồi bấm Lưu bên Notepad, sau đó bấm Đọc lại.", "ok");
  } catch (err) {
    setMsg("srt-msg", err.message, "err");
  }
});

const DROP_RULES = [
  { test: /\.(mp4|webm|mkv|mov)$/i, target: "video", msg: "error-video" },
  { test: /\.(mp3|wav|m4a|flac)$/i, target: "mp3", msg: "error-mp3" },
  { test: /\.srt$/i, targets: ["dich", "loinhac"] },
];

function assignDroppedFile(name) {
  for (const rule of DROP_RULES) {
    if (!rule.test.test(name)) continue;
    if (rule.target) return rule;
    for (const id of rule.targets) {
      if (!$(id).value.trim()) return { target: id, msg: `error-${id}` };
    }
    return null;
  }
  return null;
}

let dropDepth = 0;
const hasDropFiles = (e) => Boolean(e.dataTransfer) && [...e.dataTransfer.types].includes("Files");

window.addEventListener("dragenter", (e) => {
  if (!hasDropFiles(e)) return;
  dropDepth += 1;
  $("drop-overlay").classList.remove("hidden");
});
window.addEventListener("dragleave", () => {
  dropDepth = Math.max(0, dropDepth - 1);
  if (!dropDepth) $("drop-overlay").classList.add("hidden");
});
window.addEventListener("dragover", (e) => {
  if (hasDropFiles(e)) e.preventDefault();
});
window.addEventListener("drop", async (e) => {
  if (!hasDropFiles(e)) return;
  e.preventDefault();
  dropDepth = 0;
  $("drop-overlay").classList.add("hidden");
  const files = [...e.dataTransfer.files];
  if (!files.length) return;
  const gotMp3 = [];
  const skipped = [];
  for (const f of files) {
    const rule = assignDroppedFile(f.name);
    if (rule) {
      $(rule.target).value = f.name;
      setMsg(rule.msg, `Đã nhận: ${f.name}`, "ok");
      if (rule.target === "mp3") gotMp3.push(true);
    } else {
      skipped.push(f.name);
    }
  }
  if (skipped.length) setMsg("error-dir", `Bỏ qua file không hỗ trợ: ${skipped.join(", ")}`, "err");
  syncUi();
  if (gotMp3.length) refreshMp3State();
  await scanDir();
});

scanDir();
syncUi();
refreshBiliAccount();
pollStatus();

$("btn-cleanup").addEventListener("click", async () => {
  const dir = $("dir").value.trim() || ".";
  if (!confirm(`Xóa vĩnh viễn thư mục ${dir}/.meme_sub_files?
Bao gồm video/MP3 đã tải và bản sao lưu .bak. Không thể khôi phục sau khi xóa.`)) return;
  const button = $("btn-cleanup");
  button.disabled = true;
  try {
    for (const id of ["frame-video", "mp3-player", "sync-player"]) {
      const player = $(id);
      player.pause();
      player.removeAttribute("src");
      player.load();
    }
    const data = await postJson("/api/cleanup", { dir, confirmed: true });
    $("log-box").textContent += `
Đã xóa: ${data.path}`;
  } catch (err) {
    alert(err.message);
  } finally {
    button.disabled = false;
  }
});
