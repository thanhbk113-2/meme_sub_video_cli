"""Media probing, frame extraction, scene/sub-segment splitting, and loop detection."""
import json
import os
import re
import shutil
import subprocess
import sys
import cv2
import numpy as np

FRAME_BIN = "frames.bgr"
FRAME_META = "frames.json"
CACHE_DIRNAME = ".meme_sub_cache"
_MEMMAP_CACHE: dict[tuple, np.memmap] = {}
_FRAME_META_CACHE: dict[str, tuple[int, int, dict]] = {}


def show_progress(label: str, cur: int, total: int) -> None:
    """Render an inline terminal % bar, or milestone lines when stdout is piped."""
    if total <= 0:
        return
    pct = min(100, int(cur * 100 / total))
    bar = "#" * (pct // 5) + "-" * (20 - pct // 5)
    if sys.stdout.isatty():
        end = "\n" if cur >= total else ""
        sys.stdout.write(f"\r{label}: [{bar}] {pct:3d}% ({cur}/{total}){end}")
        sys.stdout.flush()
    elif cur == total or any(cur == max(1, (total * k) // 4) for k in (1, 2, 3)):
        print(f"{label}: [{bar}] {pct:3d}% ({cur}/{total})", flush=True)


def run_cmd(cmd: list[str]) -> str:
    r = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if r.returncode != 0:
        raise RuntimeError(f"Command failed ({' '.join(cmd)}): {r.stderr.strip()}")
    return r.stdout


def probe_media(path: str) -> dict:
    out = run_cmd([
        "ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", path
    ])
    data = json.loads(out)
    v = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    a = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    if v is None:
        raise ValueError(f"No video stream in {path}")
    fps_str = v.get("r_frame_rate", "30/1")
    try:
        num, den = (int(x) for x in fps_str.split("/"))
    except ValueError:
        num, den = 30, 1
    fps = num / den if den and num else 30.0
    if not den or not num:
        fps_str = "30/1"

    def _to_float(x):
        try:
            return float(x)
        except (TypeError, ValueError):
            return 0.0

    nb_frames = int(v.get("nb_frames") or round(_to_float(v.get("duration")) * fps))
    dur = _to_float(v.get("duration")) or _to_float(data["format"].get("duration"))
    # ffmpeg auto-rotates on decode, so report display dims (ffprobe reports coded dims)
    rotation = 0
    for sd in v.get("side_data_list") or []:
        if sd.get("rotation") is not None:
            rotation = int(sd["rotation"])
            break
    w, h = int(v["width"]), int(v["height"])
    if abs(rotation) % 180 == 90:
        w, h = h, w
    return {
        "width": w,
        "height": h,
        "rotation": rotation,
        "fps": fps,
        "fps_str": fps_str,
        "nb_frames": nb_frames,
        "duration": dur,
        "has_audio": a is not None,
        "audio_duration": (_to_float(a.get("duration")) or dur) if a else 0.0,
    }


def probe_duration(path: str) -> float:
    """Return container duration for any media (works for audio-only MP3)."""
    out = run_cmd([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=nw=1:nk=1", path,
    ])
    try:
        return float(out.strip())
    except ValueError:
        return 0.0


def audio_md5(path: str) -> str:
    return run_cmd([
        "ffmpeg", "-v", "error", "-i", path, "-map", "0:a", "-c:a", "copy", "-f", "md5", "-"
    ]).strip()


def invalidate_frame_cache(path_prefix: str) -> None:
    """Drop cached frame metadata and memmap handles under `path_prefix`."""
    ap = os.path.abspath(path_prefix)
    for k in [k for k in _FRAME_META_CACHE if k == ap or k.startswith(ap + os.sep)]:
        _FRAME_META_CACHE.pop(k, None)
    for k in [k for k in _MEMMAP_CACHE if k[0] == ap or k[0].startswith(ap + os.sep)]:
        _MEMMAP_CACHE.pop(k, None)


def extract_frames(video_path: str, frames_dir: str, start_sec: float = 0.0) -> int:
    """Decode to one raw bgr24 file (fast memmap reads) instead of thousands of PNGs."""
    os.makedirs(frames_dir, exist_ok=True)
    seek = ["-ss", f"{float(start_sec):.3f}"] if start_sec and start_sec > 0 else []
    # ffprobe display dims match ffmpeg's auto-rotated decode; OpenCV dims do not
    pmeta = probe_media(video_path)
    w, h = int(pmeta["width"]), int(pmeta["height"])
    frame_count = int(pmeta["nb_frames"])
    fps = float(pmeta["fps"])
    if w <= 0 or h <= 0:
        raise RuntimeError(f"Không đọc được kích thước video: {video_path}")
    raw = os.path.join(frames_dir, FRAME_BIN)
    remaining = max(0, frame_count - int(max(0.0, start_sec) * fps))
    raw_bytes = remaining * w * h * 3
    reserve = min(256 * 1024 * 1024, max(16 * 1024 * 1024, raw_bytes // 10))
    required = raw_bytes + reserve
    free = shutil.disk_usage(frames_dir).free
    if free < required:
        raise RuntimeError(
            f"Không đủ dung lượng tách khung tại {frames_dir}: "
            f"cần khoảng {required / 2**30:.2f} GiB (gồm {reserve / 2**20:.0f} MiB dự phòng), "
            f"còn {free / 2**30:.2f} GiB. "
            "Giải phóng dung lượng hoặc đặt TEMP/TMP sang ổ còn trống rồi khởi động lại ứng dụng."
        )
    meta_path = os.path.join(frames_dir, FRAME_META)
    invalidate_frame_cache(frames_dir)
    if os.path.isfile(meta_path):
        os.remove(meta_path)
    try:
        run_cmd([
            "ffmpeg", "-loglevel", "error", "-y", *seek, "-i", video_path, "-an",
            "-fps_mode", "passthrough", "-pix_fmt", "bgr24", "-f", "rawvideo", raw,
        ])
    except Exception:
        if os.path.isfile(raw):
            os.remove(raw)
        raise
    frame_bytes = w * h * 3
    n = os.path.getsize(raw) // frame_bytes
    st = os.stat(video_path)
    with open(os.path.join(frames_dir, FRAME_META), "w", encoding="utf-8") as f:
        json.dump({
            "n": n, "w": w, "h": h, "start": float(start_sec),
            "video": os.path.abspath(video_path), "size": st.st_size, "mtime": int(st.st_mtime),
        }, f)
    return n


def frame_cache_dir(video_path: str, start_sec: float = 0.0) -> str:
    """Persistent cache path keyed by the source video's size and mtime."""
    st = os.stat(video_path)
    stem = re.sub(r"[^\w.-]+", "_", os.path.splitext(os.path.basename(video_path))[0])[:60]
    key = f"{stem}-{st.st_size}-{int(st.st_mtime)}-{int(round(float(start_sec) * 1000))}"
    return os.path.join(os.path.dirname(os.path.abspath(video_path)), CACHE_DIRNAME, key)


def frames_ready(frames_dir: str, video_path: str, start_sec: float = 0.0) -> int:
    """Return cached frame count, or 0 when the cache is missing/stale."""
    meta_path = os.path.join(frames_dir, FRAME_META)
    raw = os.path.join(frames_dir, FRAME_BIN)
    if not (os.path.isfile(meta_path) and os.path.isfile(raw)):
        return 0
    try:
        with open(meta_path, encoding="utf-8") as f:
            meta = json.load(f)
        st = os.stat(video_path)
        n, w, h = int(meta["n"]), int(meta["w"]), int(meta["h"])
        if meta.get("size") != st.st_size or meta.get("mtime") != int(st.st_mtime):
            return 0
        if abs(float(meta.get("start", 0.0)) - float(start_sec)) > 1e-3:
            return 0
        if os.path.getsize(raw) < n * w * h * 3:
            return 0
        return n
    except (OSError, ValueError, KeyError):
        return 0


def prune_frame_cache(video_path: str, keep: int = 2) -> None:
    """Drop older cached frame directories of the same video, keeping the newest `keep`."""
    root = os.path.join(os.path.dirname(os.path.abspath(video_path)), CACHE_DIRNAME)
    try:
        dirs = [os.path.join(root, d) for d in os.listdir(root) if os.path.isdir(os.path.join(root, d))]
    except OSError:
        return
    dirs.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    for old in dirs[max(1, keep):]:
        import shutil

        shutil.rmtree(old, ignore_errors=True)


def _frame_memmap(raw: str, meta: dict) -> np.memmap:
    key = (os.path.abspath(raw), int(meta["n"]), int(meta["h"]), int(meta["w"]))
    mm = _MEMMAP_CACHE.get(key)
    if mm is None:
        mm = np.memmap(raw, dtype=np.uint8, mode="r", shape=(meta["n"], meta["h"], meta["w"], 3))
        _MEMMAP_CACHE[key] = mm
    return mm


def _load_frame_meta(meta_path: str) -> dict:
    ap = os.path.abspath(meta_path)
    st = os.stat(ap)
    cached = _FRAME_META_CACHE.get(ap)
    if cached is not None and cached[0] == st.st_size and cached[1] == st.st_mtime_ns:
        return cached[2]
    with open(ap, encoding="utf-8") as f:
        meta = json.load(f)
    _FRAME_META_CACHE[ap] = (st.st_size, st.st_mtime_ns, meta)
    return meta


def read_frame(frames_dir: str, idx: int) -> np.ndarray:
    raw = os.path.join(frames_dir, FRAME_BIN)
    meta_path = os.path.join(frames_dir, FRAME_META)
    if os.path.isfile(raw) and os.path.isfile(meta_path):
        meta = _load_frame_meta(meta_path)
        if idx < 1 or idx > int(meta["n"]):
            raise FileNotFoundError(f"Missing frame {idx} in {frames_dir}")
        return np.array(_frame_memmap(raw, meta)[idx - 1])
    im = cv2.imread(os.path.join(frames_dir, f"{idx:06d}.png"))
    if im is None:
        raise FileNotFoundError(f"Missing frame {idx} in {frames_dir}")
    return im


def _frame_view(frames_dir: str, idx: int) -> np.ndarray:
    """Return a zero-copy memmap frame view when frames.bgr exists; otherwise read PNG."""
    raw = os.path.join(frames_dir, FRAME_BIN)
    meta_path = os.path.join(frames_dir, FRAME_META)
    if os.path.isfile(raw) and os.path.isfile(meta_path):
        meta = _load_frame_meta(meta_path)
        if idx < 1 or idx > int(meta["n"]):
            raise FileNotFoundError(f"Missing frame {idx} in {frames_dir}")
        return _frame_memmap(raw, meta)[idx - 1]
    return read_frame(frames_dir, idx)


def split_scenes(frames_dir: str, n: int, cut_thr: float = 25.0) -> list[tuple[int, int]]:
    prev, cuts = None, [1]
    for i in range(1, n + 1):
        g = cv2.resize(cv2.cvtColor(_frame_view(frames_dir, i), cv2.COLOR_BGR2GRAY), (160, 90))
        if prev is not None and float(cv2.absdiff(g, prev).mean()) > cut_thr:
            cuts.append(i)
        prev = g
    cuts.append(n + 1)
    return [(cuts[k], cuts[k + 1] - 1) for k in range(len(cuts) - 1)]


def split_subsegments(frames_dir: str, scenes: list[tuple[int, int]], height: int, spike_thr: float | None = None) -> list[tuple[int, int, int]]:
    """Split each scene at intra-scene dialogue changes; returns (start_frame, end_frame, scene_idx)."""
    s_scale = height / 720.0
    if spike_thr is None:
        spike_thr = max(1.5, 8.0 * min(1.0, s_scale))
    y0, y1 = int(200 * s_scale), int(580 * s_scale)
    subs = []
    for si, (s, e) in enumerate(scenes):
        cuts = [s]
        prev = _frame_view(frames_dir, s)[y0:y1, :]
        for i in range(s + 1, e + 1):
            cur = _frame_view(frames_dir, i)[y0:y1, :]
            if float(cv2.absdiff(cur, prev).mean()) > spike_thr and (i - cuts[-1]) >= 8:
                cuts.append(i)
            prev = cur
        cuts.append(e + 1)
        for k in range(len(cuts) - 1):
            subs.append((cuts[k], cuts[k + 1] - 1, si))
    return subs


def detect_loops(frames_dir: str, scenes: list[tuple[int, int]], thr: float = 5.0) -> list[tuple[int, int]]:
    """Return list of (scene_idx, matched_earlier_scene_idx) when scenes repeat."""
    thumbs = []
    for s, _ in scenes:
        g = cv2.resize(cv2.cvtColor(read_frame(frames_dir, s), cv2.COLOR_BGR2GRAY), (160, 90)).astype(np.float32)
        thumbs.append(g)
    loops = []
    for i in range(1, len(thumbs)):
        for j in range(i):
            if float(np.abs(thumbs[i] - thumbs[j]).mean()) < thr:
                loops.append((i, j))
                break
    return loops


def has_capcut_endcard(frames_dir: str, scenes: list[tuple[int, int]], fps: float) -> bool:
    """Detect dark static CapCut outro scene at the end."""
    if len(scenes) < 2:
        return False
    s, e = scenes[-1]
    if (e - s + 1) / fps > 4.0:
        return False
    mid = read_frame(frames_dir, (s + e) // 2)
    if float(mid.mean()) >= 35.0:
        return False
    loops = dict(detect_loops(frames_dir, scenes))
    return (len(scenes) - 1) not in loops
