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
  return "python -m meme_sub.cli" + (args.length ? " " + args.join(" ") : "");
}

function syncUi() {
  const mode = getMode();
  const is1x1 = $("ratio").value === "1x1";
  const pad = $("pad").value;

  const skipMp3 = $("skip_mp3").checked;
  $("wrap-dich").classList.toggle("dimmed", mode === "skip_a");
  $("wrap-labels").classList.toggle("dimmed", mode === "skip_a");
  $("labels").disabled = mode === "skip_a";
  $("wrap-loinhac").classList.toggle("dimmed", mode === "only_a");
  $("wrap-mp3").classList.toggle("dimmed", mode === "only_a");
  $("skip_mp3").disabled = mode === "only_a";
  $("mp3").disabled = mode === "only_a" || skipMp3;
  $("pick-mp3").disabled = mode === "only_a" || skipMp3;
  document.querySelector('#wrap-mp3 .pick-btn').disabled = mode === "only_a" || skipMp3;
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
$("btn-open-dir").addEventListener("click", async () => {
  if (!lastOutputPath) return;
  await fetch("/api/open-dir", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path: lastOutputPath }),
  });
});

scanDir();
syncUi();
pollStatus();
