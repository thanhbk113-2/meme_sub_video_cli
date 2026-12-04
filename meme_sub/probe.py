"""Media probing, frame extraction, scene/sub-segment splitting, and loop detection."""
import json
import os
import subprocess
import sys
import cv2
import numpy as np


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
    r = subprocess.run(cmd, capture_output=True, text=True)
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
    num, den = (int(x) for x in fps_str.split("/"))
    fps = num / den
    nb_frames = int(v.get("nb_frames") or round(float(v.get("duration", 0)) * fps))
    dur = float(v.get("duration") or data["format"].get("duration", 0))
    return {
        "width": int(v["width"]),
        "height": int(v["height"]),
        "fps": fps,
        "fps_str": fps_str,
        "nb_frames": nb_frames,
        "duration": dur,
        "has_audio": a is not None,
        "audio_duration": float(a.get("duration", dur)) if a else 0.0,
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


def extract_frames(video_path: str, frames_dir: str, start_sec: float = 0.0) -> int:
    os.makedirs(frames_dir, exist_ok=True)
    seek = ["-ss", f"{float(start_sec):.3f}"] if start_sec and start_sec > 0 else []
    run_cmd([
        "ffmpeg", "-loglevel", "error", "-y", *seek, "-i", video_path,
        "-fps_mode", "passthrough", os.path.join(frames_dir, "%06d.png")
    ])
    return len([f for f in os.listdir(frames_dir) if f.endswith(".png")])


def read_frame(frames_dir: str, idx: int) -> np.ndarray:
    im = cv2.imread(os.path.join(frames_dir, f"{idx:06d}.png"))
    if im is None:
        raise FileNotFoundError(f"Missing frame {idx} in {frames_dir}")
    return im


def split_scenes(frames_dir: str, n: int, cut_thr: float = 25.0) -> list[tuple[int, int]]:
    prev, cuts = None, [1]
    for i in range(1, n + 1):
        g = cv2.resize(cv2.cvtColor(read_frame(frames_dir, i), cv2.COLOR_BGR2GRAY), (160, 90)).astype(np.float32)
        if prev is not None and float(np.abs(g - prev).mean()) > cut_thr:
            cuts.append(i)
        prev = g
    cuts.append(n + 1)
    return [(cuts[k], cuts[k + 1] - 1) for k in range(len(cuts) - 1)]


def split_subsegments(frames_dir: str, scenes: list[tuple[int, int]], height: int, spike_thr: float = 8.0) -> list[tuple[int, int, int]]:
    """Split each scene at intra-scene dialogue changes; returns (start_frame, end_frame, scene_idx)."""
    s_scale = height / 720.0
    y0, y1 = int(200 * s_scale), int(580 * s_scale)
    subs = []
    for si, (s, e) in enumerate(scenes):
        cuts = [s]
        prev = read_frame(frames_dir, s)[y0:y1, :].astype(np.float32)
        for i in range(s + 1, e + 1):
            cur = read_frame(frames_dir, i)[y0:y1, :].astype(np.float32)
            if float(np.abs(cur - prev).mean()) > spike_thr and (i - cuts[-1]) >= 8:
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
