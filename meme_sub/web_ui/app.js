const $ = (id) => document.getElementById(id);

let explicitPadBlur = false;
let logCursor = 0;
let pollTimer = null;
let lastOutputPath = null;
let videoMeta = { width: 0, height: 0, duration: 0 };
let dragState = null;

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
  for (const [k, flag] of files) {
    if (d.mode === "skip_a" && k === "dich") continue;
    if (d.mode === "only_a" && (k === "loinhac" || k === "mp3")) continue;
    if (skipMp3 && k === "mp3") continue;
    if (d[k]) args.push(flag, quoteArg(d[k]));
  }
  if (d.mode === "skip_a") args.push("--skip-a");
  if (d.mode === "only_a") args.push("--only-a");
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
  if (d.lyric_box) args.push("--lyric-box", d.lyric_box);
  if (d.labels && d.mode !== "skip_a") args.push("--labels", quoteArg(d.labels));
  if (d.preview_only) args.push("--preview-only");
  if (d.dry_run) args.push("--dry-run");
  if (d.sync && d.mode !== "only_a" && !skipMp3) args.push("--sync");
  return "python -m meme_sub.cli" + (args.length ? " " + args.join(" ") : "");
}

function syncUi() {
  const mode = getMode();
  const is1x1 = $("ratio").value === "1x1";
  const pad = $("pad").value;

  const skipMp3 = $("skip_mp3").checked;
  const disabledMp3 = mode === "only_a" || skipMp3;
  $("wrap-dich").classList.toggle("dimmed", mode === "skip_a");
  $("wrap-labels").classList.toggle("dimmed", mode === "skip_a");
  $("labels").disabled = mode === "skip_a";
  $("wrap-loinhac").classList.toggle("dimmed", mode === "only_a");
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
  const boxEl = $("drag-box");
  if (!videoMeta.width || !videoMeta.height) {
    boxEl.classList.add("hidden");
    return;
  }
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
}

function updateFrameTimeUi() {
  const vid = $("frame-video");
  const dur = Number.isFinite(vid.duration) ? vid.duration : (videoMeta.duration || 0);
  const cur = Number.isFinite(vid.currentTime) ? vid.currentTime : 0;
  $("frame-time").max = String(Math.max(0.1, dur));
  $("frame-time").value = String(cur);
  $("frame-time-lbl").textContent = `${cur.toFixed(1)}s / ${dur.toFixed(1)}s`;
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
    syncBoxOverlay();
  };
  const nextSrc = `/api/file?dir=${encodeURIComponent(dir)}&video=${encodeURIComponent(video)}`;
  vid.onloadedmetadata = () => {
    videoMeta = { width: vid.videoWidth, height: vid.videoHeight, duration: vid.duration || 0 };
    updateFrameTimeUi();
    $("frame-stage").classList.remove("hidden");
    $("stage-empty").classList.add("hidden");
    syncBoxOverlay();
  };
  vid.onerror = () => {
    showErr(quiet ? "Chưa tìm thấy video trong thư mục." : "Không tải được video (kiểm tra đường dẫn hoặc chạy lại: python -m meme_sub.web).");
  };
  if (vid.dataset.baseSrc !== nextSrc) {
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

function setBadge(state, text) {
  const b = $("status-badge");
  b.className = `badge ${state}`;
  b.textContent = text;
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
  }
  renderResults(data);

  if (data.running) {
    setBadge("running", `Đang chạy (PID ${data.pid})`);
    $("btn-run").disabled = true;
    $("btn-stop").disabled = false;
    if (!pollTimer) pollTimer = setInterval(pollStatus, 350);
  } else {
    clearInterval(pollTimer);
    pollTimer = null;
    $("btn-run").disabled = false;
    $("btn-stop").disabled = true;
    if (data.exit_code === 0) setBadge("done", "Hoàn tất");
    else if (data.exit_code !== null) setBadge("err", `Lỗi (code ${data.exit_code})`);
    else setBadge("idle", "Sẵn sàng");
  }
}

async function runCli() {
  logCursor = 0;
  lastOutputPath = null;
  $("log-box").textContent = "";
  $("preview-grid").dataset.sig = "";
  $("video-player").dataset.path = "";
  $("preview-wrap").classList.add("hidden");
  $("video-wrap").classList.add("hidden");
  $("btn-open-dir").classList.add("hidden");

  const res = await fetch("/api/run", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(collectPayload()),
  });
  const data = await res.json();
  if (!res.ok) {
    $("log-box").textContent = `Lỗi: ${data.error || "Không thể chạy CLI"}`;
    setBadge("err", "Lỗi");
    return;
  }
  setBadge("running", `Đang chạy (PID ${data.pid})`);
  $("btn-run").disabled = true;
  $("btn-stop").disabled = false;
  pollStatus();
  pollTimer = setInterval(pollStatus, 350);
}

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
});
$("btn-default-box").addEventListener("click", () => {
  const W = videoMeta.width || 960;
  const H = videoMeta.height || 720;
  if (activeBoxTarget() === "lyric_box") {
    setBoxCoords(W * 0.34, 92 * H / 720, W * 0.66, 162 * H / 720);
  } else {
    setBoxCoords(10, 10, W * 0.28, 100 * H / 720);
  }
});
$("btn-clear-box").addEventListener("click", () => {
  $(activeBoxTarget()).value = "";
  syncUi();
});

$("frame-stage").addEventListener("pointerdown", (e) => {
  if (!videoMeta.width || !videoMeta.height) return;
  const rect = $("frame-stage").getBoundingClientRect();
  const px = ((e.clientX - rect.left) / rect.width) * videoMeta.width;
  const py = ((e.clientY - rect.top) / rect.height) * videoMeta.height;
  const h = e.target.dataset && e.target.dataset.h;
  const cur = parseBoxValue($(activeBoxTarget()).value);
  if (h && cur) {
    dragState = { kind: h, startX: e.clientX, startY: e.clientY, orig: cur, rect };
  } else if (e.target.closest("#drag-box") && cur) {
    dragState = { kind: "move", startX: e.clientX, startY: e.clientY, orig: cur, rect };
  } else {
    dragState = { kind: "draw", originX: px, originY: py, rect };
    setBoxCoords(px, py, px + 16, py + 16);
  }
  e.preventDefault();
});

window.addEventListener("pointermove", (e) => {
  if (!dragState) return;
  const { rect } = dragState;
  if (dragState.kind === "draw") {
    const px = ((e.clientX - rect.left) / rect.width) * videoMeta.width;
    const py = ((e.clientY - rect.top) / rect.height) * videoMeta.height;
    setBoxCoords(Math.min(dragState.originX, px), Math.min(dragState.originY, py), Math.max(dragState.originX, px), Math.max(dragState.originY, py));
    return;
  }
  const dx = ((e.clientX - dragState.startX) / rect.width) * videoMeta.width;
  const dy = ((e.clientY - dragState.startY) / rect.height) * videoMeta.height;
  let [x0, y0, x1, y1] = dragState.orig;
  if (dragState.kind === "move") {
    const w = x1 - x0, h = y1 - y0;
    x0 = Math.max(0, Math.min(videoMeta.width - w, x0 + dx));
    y0 = Math.max(0, Math.min(videoMeta.height - h, y0 + dy));
    setBoxCoords(x0, y0, x0 + w, y0 + h);
  } else {
    if (dragState.kind.includes("w")) x0 = Math.min(x1 - 16, x0 + dx);
    if (dragState.kind.includes("e")) x1 = Math.max(x0 + 16, x1 + dx);
    if (dragState.kind.includes("n")) y0 = Math.min(y1 - 16, y0 + dy);
    if (dragState.kind.includes("s")) y1 = Math.max(y0 + 16, y1 + dy);
    setBoxCoords(x0, y0, x1, y1);
  }
});

window.addEventListener("pointerup", () => { dragState = null; });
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
$("btn-run").addEventListener("click", runCli);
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
  const btn = $("btn-download");
  btn.disabled = true;
  setMsg("download-msg", "Đang tải MP3...", "");
  try {
    const data = await postJson("/api/download", { url, kind: "mp3", dir: $("dir").value.trim() || "." });
    $("mp3").value = data.path;
    setMsg("download-msg", `Đã tải: ${data.path.split(/[\\/]/).pop()}`, "ok");
    await scanDir();
    await refreshMp3State();
    syncUi();
  } catch (err) {
    setMsg("download-msg", err.message, "err");
  } finally {
    btn.disabled = false;
  }
});

$("btn-mp3-load").addEventListener("click", refreshMp3State);

$("btn-video-download").addEventListener("click", async () => {
  const url = $("video-url").value.trim();
  if (!url) { setMsg("video-download-msg", "Dán link Bilibili trước đã.", "err"); return; }
  const btn = $("btn-video-download");
  btn.disabled = true;
  setMsg("video-download-msg", "Đang tải MP4...", "");
  try {
    const data = await postJson("/api/download", { url, kind: "video", dir: $("dir").value.trim() || "." });
    $("video").value = data.path;
    setMsg("video-download-msg", `Đã tải: ${data.path.split(/[\\/]/).pop()}`, "ok");
    await scanDir();
    loadVideoFrame(true);
    syncUi();
  } catch (err) {
    setMsg("video-download-msg", err.message, "err");
  } finally {
    btn.disabled = false;
  }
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
  const btn = $("btn-sync-preview");
  btn.disabled = true;
  setMsg("sync-msg", "Đang dựng preview đồng bộ...", "");
  try {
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
  } catch (err) {
    setMsg("sync-msg", err.message, "err");
  } finally {
    btn.disabled = false;
  }
});

$("btn-cut").addEventListener("click", async () => {
  const p = absPathOrEmpty($("mp3").value);
  if (!p) { setMsg("download-msg", "Chọn MP3 trước.", "err"); return; }
  const start = Number($("mp3-start").value || 0);
  const end = Number($("mp3-end").value || 0);
  const btn = $("btn-cut");
  btn.disabled = true;
  setMsg("download-msg", "Đang cắt MP3...", "");
  try {
    const data = await postJson("/api/mp3-cut", { path: p, start, end });
    setMsg("download-msg", `Đã cắt ${data.start.toFixed(2)}s → ${data.end.toFixed(2)}s (${data.duration.toFixed(2)}s)`, "ok");
    await refreshMp3State();
  } catch (err) {
    setMsg("download-msg", err.message, "err");
  } finally {
    btn.disabled = false;
  }
});

$("btn-uncut").addEventListener("click", async () => {
  const p = absPathOrEmpty($("mp3").value);
  if (!p) { setMsg("download-msg", "Chọn MP3 trước.", "err"); return; }
  try {
    const data = await postJson("/api/mp3-uncut", { path: p });
    setMsg("download-msg", `Đã hủy cắt, MP3 về ${data.duration.toFixed(2)}s`, "ok");
    await refreshMp3State();
  } catch (err) {
    setMsg("download-msg", err.message, "err");
  }
});

let srtPath = "";

function srtTargetPath(which) {
  const typed = absPathOrEmpty($(which).value);
  if (typed) return typed;
  const dir = $("dir").value.trim() || ".";
  return `${dir.replace(/[\\/]+$/, "")}/${which === "dich" ? "dich.srt" : "loinhac.srt"}`;
}

async function openSrt(which) {
  const path = srtTargetPath(which);
  try {
    const res = await fetch(`/api/srt?path=${encodeURIComponent(path)}`);
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "không đọc được SRT");
    srtPath = data.path;
    $("srt-text").value = data.text;
    $("srt-path").textContent = `${data.path}  ·  ${data.encoding}  ·  ${data.size} bytes`;
    setMsg("srt-msg", "Đã nạp file. Sửa xong bấm Lưu.", "ok");
  } catch (err) {
    setMsg("srt-msg", err.message, "err");
  }
}

$("btn-srt-dich").addEventListener("click", () => openSrt("dich"));
$("btn-srt-loinhac").addEventListener("click", () => openSrt("loinhac"));
$("btn-srt-reload").addEventListener("click", async () => {
  if (!srtPath) { setMsg("srt-msg", "Chưa mở file nào.", "err"); return; }
  const res = await fetch(`/api/srt?path=${encodeURIComponent(srtPath)}`);
  const data = await res.json();
  if (!res.ok) { setMsg("srt-msg", data.error || "lỗi đọc file", "err"); return; }
  $("srt-text").value = data.text;
  setMsg("srt-msg", "Đã đọc lại từ đĩa.", "ok");
});

$("btn-srt-save").addEventListener("click", async () => {
  if (!srtPath) { setMsg("srt-msg", "Mở file trước đã.", "err"); return; }
  try {
    const data = await postJson("/api/srt-save", { path: srtPath, text: $("srt-text").value });
    setMsg("srt-msg", `Đã lưu (${data.size} bytes).`, "ok");
  } catch (err) {
    setMsg("srt-msg", err.message, "err");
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
