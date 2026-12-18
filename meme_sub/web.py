"""Local HTTP server + HTML/CSS/JS UI runner for meme_sub.cli (stdlib only)."""
import argparse
import base64
import glob
import json
import mimetypes
import os
import re
import shlex
import subprocess
import sys
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import cv2

from .audio_mux import cut_mp3_file, mp3_cut_state, uncut_mp3_file
from .cli import analyze_step_a_for_ui, resolve_inputs
from .detector import parse_dialog_srt, parse_lyric_srt
from .fetch_audio import (
    download_from_link,
    download_video_from_bilibili,
    set_bili_cookie,
    verify_bili_cookie,
    bili_account_state,
)
from .probe import probe_duration
from .managed_files import backup_path, clear_managed_files, MANAGED_DIR

UI_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web_ui")
ALLOWED_MEDIA_EXTS = {".png", ".jpg", ".jpeg", ".mp4", ".srt", ".mp3"}
_DONE_RE = re.compile(r"^DONE -> (.+?) \(\d+x\d+,")

_STATE_LOCK = threading.Lock()
_FILES_LOCK = threading.Lock()
_STATE: dict = {
    "running": False,
    "proc": None,
    "pid": None,
    "exit_code": None,
    "cmd": [],
    "cmd_str": "",
    "lines": [],
    "preview_files": [],
    "output_mp4": None,
    "output_srt": None,
}


def build_cli_args(data: dict) -> list[str]:
    """Validate UI payload and return argument list for `python -m meme_sub.cli`."""
    args: list[str] = []
    work_dir = (data.get("dir") or "").strip()
    if work_dir and work_dir != ".":
        args += ["--dir", work_dir]

    mode = data.get("mode", "full")
    if mode not in ("full", "skip_a", "only_a"):
        raise ValueError(f"Invalid mode: {mode}")

    skip_mp3 = bool(data.get("skip_mp3")) and mode != "only_a"
    skip_lyric = bool(data.get("skip_lyric")) and mode != "only_a"

    for key, flag in (
        ("video", "--video"),
        ("dich", "--dich"),
        ("loinhac", "--loinhac"),
        ("mp3", "--mp3"),
        ("out_dir", "--out-dir"),
    ):
        if mode == "skip_a" and key == "dich":
            continue
        if mode == "only_a" and key in ("loinhac", "mp3"):
            continue
        if skip_lyric and key == "loinhac":
            continue
        if skip_mp3 and key == "mp3":
            continue
        val = (data.get(key) or "").strip()
        if val:
            args += [flag, val]

    if mode == "skip_a":
        args.append("--skip-a")
    elif mode == "only_a":
        args.append("--only-a")
    if skip_lyric:
        args.append("--skip-lyric")
    if skip_mp3:
        args.append("--skip-mp3")

    ratio = data.get("ratio", "keep")
    if ratio not in ("keep", "1x1"):
        raise ValueError(f"Invalid ratio: {ratio}")
    if ratio == "1x1":
        args += ["--ratio", "1x1"]
        pad = data.get("pad", "blur_clean")
        blur = data.get("blur", "medium")
        if pad not in ("blur_clean", "blur_full", "black", "crop"):
            raise ValueError(f"Invalid pad: {pad}")
        if blur not in ("light", "medium", "strong", "very_strong"):
            raise ValueError(f"Invalid blur: {blur}")
        if pad != "blur_clean" or data.get("explicit_pad_blur"):
            args += ["--pad", pad]
        if pad in ("blur_clean", "blur_full") and (blur != "medium" or data.get("explicit_pad_blur")):
            args += ["--blur", blur]
        size_1x1 = str(data.get("size_1x1") or "").strip()
        if size_1x1:
            n = int(size_1x1)
            if n <= 0:
                raise ValueError("--size-1x1 must be > 0")
            args += ["--size-1x1", str(n)]

    loop_mode = data.get("loop_mode", "extend")
    lyric_style = data.get("lyric_style", "zh_vi")
    audio_mode = data.get("audio_mode", "replace")
    audio_filter = data.get("audio_filter", "none")
    if loop_mode not in ("extend", "cut"):
        raise ValueError(f"Invalid loop_mode: {loop_mode}")
    if lyric_style not in ("zh_vi", "vi_only"):
        raise ValueError(f"Invalid lyric_style: {lyric_style}")
    if audio_mode not in ("replace", "mix"):
        raise ValueError(f"Invalid audio_mode: {audio_mode}")
    if audio_filter not in ("none", "sweet"):
        raise ValueError(f"Invalid audio_filter: {audio_filter}")
    if loop_mode != "extend":
        args += ["--loop-mode", loop_mode]
    if lyric_style != "zh_vi":
        args += ["--lyric-style", lyric_style]
    if audio_mode != "replace":
        args += ["--audio-mode", audio_mode]
    if audio_filter != "none":
        args += ["--audio-filter", audio_filter]

    labels_raw = (data.get("labels") or "").strip()
    if labels_raw and mode != "skip_a":
        args += ["--labels", labels_raw]

    for key, flag in (("box", "--box"), ("lyric_box", "--lyric-box")):
        box_raw = (data.get(key) or "").strip()
        if box_raw:
            parts = [int(p) for p in box_raw.replace(",", " ").split()]
            if len(parts) != 4:
                raise ValueError(f"{flag} requires 4 integers: X0 Y0 X1 Y1")
            args += [flag, *(str(p) for p in parts)]

    if data.get("preview_only"):
        args.append("--preview-only")
    layout_json = (data.get("layout_json") or "").strip()
    if layout_json and mode != "skip_a":
        args += ["--layout-json", layout_json]
    if data.get("dry_run"):
        args.append("--dry-run")
    if data.get("sync") and mode != "only_a" and not skip_mp3:
        args.append("--sync")
    return args


def preflight_inputs(data: dict) -> dict:
    """Check saved inputs without decoding media or creating output files."""
    from types import SimpleNamespace

    errors = {}
    work_dir = os.path.abspath((data.get("dir") or "").strip() or os.getcwd())
    mode = data.get("mode", "full")
    try:
        build_cli_args(data)
        if data.get("dry_run") and mode == "skip_a":
            raise ValueError("Chạy thử không dùng được với chế độ bỏ thoại.")
    except (ValueError, TypeError) as exc:
        errors["options"] = str(exc)
    if not os.path.isdir(work_dir):
        errors["dir"] = f"Không tìm thấy thư mục: {work_dir}"

    def path_value(key):
        value = (data.get(key) or "").strip()
        return _resolve_path(value, work_dir) if value else None

    skip_lyric = bool(data.get("skip_lyric")) and mode != "only_a"
    args = SimpleNamespace(
        dir=work_dir, video=path_value("video"),
        dich=None if mode == "skip_a" else path_value("dich"),
        loinhac=None if mode == "only_a" or skip_lyric else path_value("loinhac"),
        mp3=None if mode == "only_a" or data.get("skip_mp3") else path_value("mp3"),
        skip_a=mode == "skip_a", only_a=mode == "only_a",
        skip_mp3=bool(data.get("skip_mp3")), skip_lyric=skip_lyric,
    )
    inputs = {"dir": work_dir}
    for key, default in (("video", "videodich.mp4"), ("dich", "dich.srt"),
                         ("loinhac", "loinhac.srt"), ("mp3", "nhac.mp3")):
        ignored = (key == "dich" and args.skip_a) or (
            key in ("loinhac", "mp3") and args.only_a) or (key == "mp3" and args.skip_mp3) or (
            key == "loinhac" and args.skip_lyric)
        candidate = getattr(args, key) or os.path.join(work_dir, default)
        required = key == "video" or (key == "dich" and not args.skip_a)
        inputs[key] = None if ignored else candidate if required or getattr(args, key) or os.path.isfile(candidate) else None
        if inputs[key] and not os.path.isfile(inputs[key]):
            errors[key] = f"Không tìm thấy file: {inputs[key]}"
    if not errors:
        inputs = resolve_inputs(args, exit_on_error=False)
        if args.skip_a:
            inputs["dich"] = None
    for key, parser in (("dich", parse_dialog_srt), ("loinhac", parse_lyric_srt)):
        if inputs.get(key) and key not in errors:
            try:
                parser(inputs[key])
            except (ValueError, OSError, UnicodeError) as exc:
                errors[key] = str(exc)
    out_dir = path_value("out_dir") or os.path.dirname(inputs.get("video") or os.path.join(work_dir, "videodich.mp4"))
    if not path_value("out_dir") and os.path.basename(out_dir) == "downloads" and os.path.basename(os.path.dirname(out_dir)) == MANAGED_DIR:
        out_dir = os.path.dirname(os.path.dirname(out_dir))
    if MANAGED_DIR in os.path.normpath(out_dir).split(os.sep):
        errors["out_dir"] = "Thư mục xuất không được nằm trong thư mục dọn file tải và sao lưu."
    if os.path.exists(out_dir) and not os.path.isdir(out_dir):
        errors["out_dir"] = "Đường dẫn xuất không phải thư mục."
    steps = []
    if data.get("dry_run"):
        steps.append("Kiểm tra phụ đề (không xuất video)")
    else:
        if not args.only_a:
            steps.append("Dò và xóa logo (bỏ qua xóa lời nhạc)" if args.skip_lyric else "Dò logo và lời cũ (xóa nếu tìm thấy)")
        if not args.skip_a:
            steps.append("Chèn thoại và nhãn tên")
        if inputs.get("loinhac"):
            steps.append("Chèn lời nhạc")
        if inputs.get("mp3"):
            steps.append("Ghép MP3")
        if data.get("ratio") == "1x1":
            steps.append("Chuyển video vuông")
        if data.get("preview_only"):
            steps.append("Chỉ xuất ảnh xem trước")
    return {"ok": not errors, "inputs": inputs, "out_dir": out_dir, "steps": steps, "errors": errors}


def scan_workspace(target_dir: str) -> dict:
    """List video, subtitle, and audio files inside target_dir."""
    d = os.path.abspath(target_dir or ".")
    if not os.path.isdir(d):
        raise FileNotFoundError(f"Directory not found: {d}")
    files = {"mp4": [], "srt": [], "mp3": []}
    for name in sorted(os.listdir(d)):
        full = os.path.join(d, name)
        if not os.path.isfile(full):
            continue
        ext = os.path.splitext(name)[1].lower()
        if ext == ".mp4":
            files["mp4"].append(name)
        elif ext == ".srt":
            files["srt"].append(name)
        elif ext == ".mp3":
            files["mp3"].append(name)
    downloads = os.path.join(d, MANAGED_DIR, "downloads")
    if os.path.isdir(downloads):
        for name in sorted(os.listdir(downloads)):
            ext = os.path.splitext(name)[1].lower().lstrip(".")
            if ext in files and os.path.isfile(os.path.join(downloads, name)):
                files[ext].append(os.path.join(MANAGED_DIR, "downloads", name))
    return {"dir": d, "files": files}


def _resolve_path(path: str, default_dir: str) -> str:
    raw = (path or "").strip()
    if not raw:
        raise ValueError("Thiếu đường dẫn")
    return os.path.abspath(raw if os.path.isabs(raw) else os.path.join(default_dir, raw))


def read_srt_text(path: str) -> dict:
    """Read an SRT file for the browser editor, normalising encoding/BOM."""
    if not os.path.isfile(path):
        raise FileNotFoundError(f"File not found: {path}")
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "utf-8", "cp1258", "cp1252", "latin-1"):
        try:
            return {"path": path, "text": raw.decode(enc), "encoding": enc, "size": len(raw)}
        except UnicodeDecodeError:
            continue
    return {"path": path, "text": raw.decode("utf-8", "replace"), "encoding": "utf-8-replace", "size": len(raw)}


def save_srt_text(path: str, text: str) -> dict:
    """Write SRT text back as UTF-8, keeping a .bak of the previous content."""
    if not os.path.isfile(path):
        raise FileNotFoundError(f"File not found: {path}")
    if not path.lower().endswith(".srt"):
        raise ValueError("Chỉ cho phép ghi file .srt")
    bak = backup_path(path)
    if not os.path.exists(bak):
        import shutil

        shutil.copy2(path, bak)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text.replace("\r\n", "\n"))
    return {"path": path, "saved": True, "size": os.path.getsize(path)}


def open_in_notepad(path: str) -> dict:
    """Open the SRT in the native Notepad app so the user can edit and save."""
    if not os.path.isfile(path):
        raise FileNotFoundError(f"File not found: {path}")
    if sys.platform.startswith("win"):
        subprocess.Popen(["notepad.exe", path])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-t", path])
    else:
        subprocess.Popen(["xdg-open", path])
    return {"path": path, "opened": True}


def sync_plan(video_path: str, mp3_path: str) -> dict:
    """Compute how --sync will align the video with the MP3."""
    if not os.path.isfile(video_path):
        raise FileNotFoundError(f"Video not found: {video_path}")
    if not mp3_path or not os.path.isfile(mp3_path):
        raise FileNotFoundError("Cần chọn file MP3 để xem trước đồng bộ")

    cap = cv2.VideoCapture(video_path)
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0) or 30.0
    finally:
        cap.release()
    video_dur = probe_duration(video_path)
    mp3_dur = probe_duration(mp3_path)

    trim_sec = 0.0
    mode = "unchanged"
    if mp3_dur > 0 and video_dur > mp3_dur + (1.0 / fps):
        trim_sec = video_dur - mp3_dur
        mode = "trim"
    elif mp3_dur > video_dur + (1.0 / fps):
        mode = "extend"

    target_dur = mp3_dur if mp3_dur > 0 else video_dur
    return {
        "mode": mode,
        "video_duration": round(video_dur, 3),
        "mp3_duration": round(mp3_dur, 3),
        "trim_sec": round(trim_sec, 3),
        "target_duration": round(target_dur, 3),
        "fps": round(fps, 3),
    }


def build_sync_preview(
    video_path: str, mp3_path: str, work_dir: str, max_seconds: float = 60.0
) -> dict:
    """Render a low-res MP4 preview of the synced (trimmed/extended) video."""
    plan = sync_plan(video_path, mp3_path)
    if plan["target_duration"] <= 0:
        raise ValueError("Không xác định được độ dài video/MP3")

    work_dir = os.path.abspath(work_dir or os.getcwd())
    preview_dir = os.path.join(work_dir, ".meme_sub_preview")
    os.makedirs(preview_dir, exist_ok=True)
    out = os.path.join(preview_dir, "sync_preview.mp4")
    if os.path.exists(out):
        os.remove(out)

    limit = min(plan["target_duration"], max(0.5, float(max_seconds)))
    if plan["mode"] == "trim":
        cmd = [
            "ffmpeg", "-loglevel", "error", "-y",
            "-ss", f"{plan['trim_sec']:.3f}", "-i", video_path,
            "-i", mp3_path,
            "-map", "0:v:0", "-map", "1:a:0",
        ]
    elif plan["mode"] == "extend":
        cmd = [
            "ffmpeg", "-loglevel", "error", "-y",
            "-stream_loop", "-1", "-i", video_path,
            "-i", mp3_path,
            "-map", "0:v:0", "-map", "1:a:0",
        ]
    else:
        cmd = [
            "ffmpeg", "-loglevel", "error", "-y",
            "-i", video_path, "-i", mp3_path,
            "-map", "0:v:0", "-map", "1:a:0",
        ]
    cmd += [
        "-t", f"{limit:.3f}",
        "-vf", "scale=480:-2",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k",
        "-movflags", "+faststart", out,
    ]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not os.path.isfile(out):
        raise RuntimeError("ffmpeg không dựng được preview: " + (r.stderr.strip()[-400:] or "lỗi"))

    return {
        **plan,
        "path": out,
        "preview_seconds": round(limit, 3),
        "truncated": plan["target_duration"] > limit,
    }


def extract_video_frame(video_path: str, time_sec: float = 0.0) -> dict:
    """Decode one frame at time_sec as base64 PNG along with dimensions and duration."""
    if not os.path.isfile(video_path):
        raise FileNotFoundError(f"Video not found: {video_path}")
    cap = cv2.VideoCapture(video_path)
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0) or 30.0
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        dur = (total / fps) if (total > 0 and fps > 0) else 0.0
        target_f = max(0, int(round(max(0.0, time_sec) * fps)))
        if total > 0:
            target_f = min(total - 1, target_f)
        cap.set(cv2.CAP_PROP_POS_FRAMES, target_f)
        ok, frame = cap.read()
        if not ok or frame is None:
            raise RuntimeError(f"Failed to read frame {target_f} from {video_path}")
        ok_enc, buf = cv2.imencode(".png", frame)
        if not ok_enc:
            raise RuntimeError("Failed to encode PNG frame")
        b64 = base64.b64encode(buf.tobytes()).decode("ascii")
        return {
            "width": w,
            "height": h,
            "duration": round(dur, 2),
            "time": round(max(0.0, min(dur, time_sec)) if dur > 0 else 0.0, 2),
            "image": f"data:image/png;base64,{b64}",
        }
    finally:
        cap.release()


def _open_native_dialog(kind: str, initial_dir: str, ext_filter: str) -> str:
    # Run tkinter in a clean subprocess main thread to avoid Tcl threading errors.
    init = initial_dir if initial_dir and os.path.isdir(initial_dir) else os.getcwd()
    code = (
        "import json, sys, tkinter as tk; from tkinter import filedialog; "
        "kind, init, ext = sys.argv[1], sys.argv[2], sys.argv[3]; "
        "r = tk.Tk(); r.withdraw(); r.attributes('-topmost', True); "
        "types = {'mp4':[('Video MP4','*.mp4'),('All','*.*')],'srt':[('Subtitle SRT','*.srt'),('All','*.*')],'mp3':[('Audio MP3','*.mp3'),('All','*.*')]}.get(ext,[('All','*.*')]); "
        "p = filedialog.askdirectory(initialdir=init, parent=r) if kind=='dir' else filedialog.askopenfilename(initialdir=init, filetypes=types, parent=r); "
        "r.destroy(); print(json.dumps(p or ''))"
    )
    out = subprocess.check_output([sys.executable, "-c", code, kind, init, ext_filter], text=True)
    return json.loads(out.strip() or '""')


def _reader_thread(proc: subprocess.Popen) -> None:
    assert proc.stdout is not None
    try:
        for raw_line in iter(proc.stdout.readline, ""):
            line = raw_line.rstrip("\r\n")
            with _STATE_LOCK:
                _STATE["lines"].append(line)
                if line.startswith("Preview PNGs saved to "):
                    pdir = line[len("Preview PNGs saved to "):].strip()
                    _STATE["preview_files"] = sorted(glob.glob(os.path.join(pdir, "preview_*.png")))
                elif line.startswith("SRT  -> "):
                    _STATE["output_srt"] = line[len("SRT  -> "):].strip()
                else:
                    m = _DONE_RE.match(line)
                    if m:
                        _STATE["output_mp4"] = m.group(1).strip()
        code = proc.wait()
    finally:
        with _STATE_LOCK:
            _STATE["exit_code"] = proc.returncode if proc.returncode is not None else -1
            _STATE["running"] = False
            _STATE["proc"] = None


def _start_run(data: dict) -> dict:
    check = preflight_inputs(data)
    if not check["ok"]:
        raise ValueError("\n".join(check["errors"].values()))
    data = {**data, **check["inputs"], "out_dir": check["out_dir"]}
    work_dir = os.path.abspath((data.get("dir") or "").strip() or os.getcwd())
    if not os.path.isdir(work_dir):
        raise FileNotFoundError(f"Directory not found: {work_dir}")
    overrides = data.get("layout_overrides")
    if isinstance(overrides, dict) and (overrides.get("title_box") or overrides.get("bubbles") or overrides.get("added_bubbles")) and data.get("mode", "full") != "skip_a":
        ov_dir = os.path.join(work_dir, MANAGED_DIR)
        os.makedirs(ov_dir, exist_ok=True)
        ov_path = os.path.join(ov_dir, "layout_overrides.json")
        with open(ov_path, "w", encoding="utf-8") as f:
            json.dump(overrides, f, ensure_ascii=False)
        data = {**data, "layout_json": os.path.join(MANAGED_DIR, "layout_overrides.json")}
    cli_args = build_cli_args(data)
    cmd = [sys.executable, "-u", "-m", "meme_sub.cli", *cli_args]
    cmd_str = "python -m meme_sub.cli" + (" " + " ".join(shlex.quote(a) for a in cli_args) if cli_args else "")

    with _STATE_LOCK:
        if _STATE["running"]:
            raise RuntimeError("Task already running")
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        proc = subprocess.Popen(
            cmd,
            cwd=work_dir,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=env,
        )
        _STATE.update({
            "running": True,
            "proc": proc,
            "pid": proc.pid,
            "exit_code": None,
            "cmd": cmd,
            "cmd_str": cmd_str,
            "lines": [f"$ {cmd_str}"],
            "preview_files": [],
            "output_mp4": None,
            "output_srt": None,
        })
    threading.Thread(target=_reader_thread, args=(proc,), daemon=True).start()
    return {"pid": proc.pid, "cmd_str": cmd_str}


class WebHandler(BaseHTTPRequestHandler):
    """Serve static UI files and local CLI runner API."""

    default_dir: str = "."

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def _send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(length) if length > 0 else b"{}"
        return json.loads(raw.decode("utf-8"))

    def _serve_static(self, rel_path: str) -> None:
        clean = rel_path.lstrip("/") or "index.html"
        if clean not in ("index.html", "style.css", "app.js"):
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        full = os.path.join(UI_DIR, clean)
        if not os.path.isfile(full):
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        ctype = {"index.html": "text/html", "style.css": "text/css", "app.js": "application/javascript"}[clean]
        with open(full, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", f"{ctype}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _serve_media(self, path: str) -> None:
        if not path:
            self.send_error(HTTPStatus.BAD_REQUEST)
            return
        full = os.path.abspath(path)
        ext = os.path.splitext(full)[1].lower()
        if ext not in ALLOWED_MEDIA_EXTS or not os.path.isfile(full):
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        size = os.path.getsize(full)
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        rng = self.headers.get("Range")
        start, end = 0, size - 1
        status = 200
        if rng and rng.startswith("bytes=") and "-" in rng:
            part = rng[6:].split(",")[0].strip()
            s_str, e_str = part.split("-", 1)
            start = int(s_str) if s_str else max(0, size - int(e_str))
            end = int(e_str) if (s_str and e_str) else size - 1
            end = min(end, size - 1)
            if start > end or start < 0:
                self.send_error(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                return
            status = 206
        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        with open(full, "rb") as f:
            f.seek(start)
            rem = length
            while rem > 0:
                chunk = f.read(min(65536, rem))
                if not chunk:
                    break
                self.wfile.write(chunk)
                rem -= len(chunk)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)
        if parsed.path in ("/", "/index.html", "/style.css", "/app.js"):
            self._serve_static(parsed.path)
            return
        if parsed.path == "/api/scan":
            target = (qs.get("dir", [self.default_dir])[0]) or self.default_dir
            try:
                self._send_json(scan_workspace(target))
            except Exception as exc:
                self._send_json({"error": str(exc)}, 400)
            return
        if parsed.path == "/api/status":
            since = max(0, int((qs.get("since", ["0"])[0]) or 0))
            with _STATE_LOCK:
                lines = _STATE["lines"][since:]
                payload = {
                    "running": _STATE["running"],
                    "pid": _STATE["pid"],
                    "exit_code": _STATE["exit_code"],
                    "cmd_str": _STATE["cmd_str"],
                    "lines": lines,
                    "next_index": since + len(lines),
                    "preview_files": list(_STATE["preview_files"]),
                    "output_mp4": _STATE["output_mp4"],
                    "output_srt": _STATE["output_srt"],
                }
            self._send_json(payload)
            return
        if parsed.path == "/api/file":
            p = qs.get("path", [""])[0]
            if not p:
                work_dir = os.path.abspath((qs.get("dir", [self.default_dir])[0]) or self.default_dir)
                v = (qs.get("video", [""])[0] or "").strip() or "videodich.mp4"
                p = v if os.path.isabs(v) else os.path.join(work_dir, v)
            self._serve_media(p)
            return
        if parsed.path == "/api/frame":
            work_dir = os.path.abspath((qs.get("dir", [self.default_dir])[0]) or self.default_dir)
            video_arg = (qs.get("video", [""])[0] or "").strip() or "videodich.mp4"
            video_path = os.path.abspath(video_arg if os.path.isabs(video_arg) else os.path.join(work_dir, video_arg))
            try:
                t_sec = float((qs.get("t", ["0"])[0]) or 0.0)
                self._send_json(extract_video_frame(video_path, t_sec))
            except Exception as exc:
                self._send_json({"error": str(exc)}, 400)
            return
        if parsed.path == "/api/srt":
            try:
                p = _resolve_path(qs.get("path", [""])[0], self.default_dir)
                self._send_json(read_srt_text(p))
            except Exception as exc:
                self._send_json({"error": str(exc)}, 400)
            return
        if parsed.path == "/api/mp3-state":
            try:
                p = _resolve_path(qs.get("path", [""])[0], self.default_dir)
                self._send_json(mp3_cut_state(p))
            except Exception as exc:
                self._send_json({"error": str(exc)}, 400)
            return
        if parsed.path == "/api/bili-account":
            self._send_json(bili_account_state())
            return
        if parsed.path == "/api/duration":
            try:
                p = _resolve_path(qs.get("path", [""])[0], self.default_dir)
                self._send_json({"path": p, "duration": probe_duration(p)})
            except Exception as exc:
                self._send_json({"error": str(exc)}, 400)
            return
        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        # Serialize file mutations so cleanup cannot race downloads or backup writes.
        with _FILES_LOCK:
            self._do_POST()

    def _do_POST(self) -> None:
        parsed = urlparse(self.path)
        try:
            data = self._read_json()
        except Exception as exc:
            self._send_json({"error": f"Invalid JSON: {exc}"}, 400)
            return

        if parsed.path == "/api/cleanup":
            try:
                if data.get("confirmed") is not True:
                    raise ValueError("Cần xác nhận trước khi xóa")
                with _STATE_LOCK:
                    if _STATE["running"]:
                        self._send_json({"error": "Không thể xóa khi CLI đang chạy"}, 409)
                        return
                    result = clear_managed_files(data.get("dir") or self.default_dir)
                self._send_json(result)
            except Exception as exc:
                self._send_json({"error": str(exc)}, 400)
            return

        if parsed.path == "/api/sync-preview":
            try:
                work_dir = os.path.abspath(data.get("dir") or self.default_dir)
                video = _resolve_path(data.get("video") or "videodich.mp4", work_dir)
                if not (data.get("mp3") or "").strip():
                    raise ValueError("Chọn file MP3 trước khi xem trước đồng bộ")
                mp3 = _resolve_path(data.get("mp3", ""), work_dir)
                max_sec = float(data.get("max_seconds") or 0)
                if max_sec <= 0:
                    max_sec = max(1.0, sync_plan(video, mp3)["target_duration"])
                self._send_json(build_sync_preview(video, mp3, work_dir, max_sec))
            except Exception as exc:
                self._send_json({"error": str(exc)}, 400)
            return

        if parsed.path == "/api/bili-cookie":
            try:
                if not isinstance(data, dict):
                    raise ValueError("Payload không hợp lệ")
                cookie = data.get("cookie", "")
                state = verify_bili_cookie(cookie)
                if cookie.strip() and not state["logged_in"]:
                    self._send_json(
                        {"error": "Cookie không hợp lệ hoặc đã hết hạn (cần SESSDATA còn sống).", **state},
                        400,
                    )
                    return
                set_bili_cookie(cookie)
                self._send_json(state)
            except Exception as exc:
                self._send_json({"error": str(exc)}, 400)
            return

        if parsed.path == "/api/srt-save":
            try:
                p = _resolve_path(data.get("path", ""), self.default_dir)
                self._send_json(save_srt_text(p, data.get("text", "")))
            except Exception as exc:
                self._send_json({"error": str(exc)}, 400)
            return

        if parsed.path == "/api/notepad":
            try:
                p = _resolve_path(data.get("path", ""), self.default_dir)
                self._send_json(open_in_notepad(p))
            except Exception as exc:
                self._send_json({"error": str(exc)}, 400)
            return

        if parsed.path == "/api/mp3-cut":
            try:
                p = _resolve_path(data.get("path", ""), self.default_dir)
                self._send_json(cut_mp3_file(p, float(data.get("start", 0)), float(data.get("end", 0))))
            except Exception as exc:
                self._send_json({"error": str(exc)}, 400)
            return

        if parsed.path == "/api/mp3-uncut":
            try:
                p = _resolve_path(data.get("path", ""), self.default_dir)
                self._send_json(uncut_mp3_file(p))
            except Exception as exc:
                self._send_json({"error": str(exc)}, 400)
            return

        if parsed.path == "/api/download":
            try:
                work_dir = os.path.abspath(data.get("dir") or self.default_dir)
                kind = (data.get("kind") or "mp3").strip().lower()
                if kind == "video":
                    res = download_video_from_bilibili(
                        data.get("url", ""),
                        work_dir,
                        data.get("name") or None,
                        data.get("cookie") or None,
                    )
                elif kind == "mp3":
                    res = download_from_link(data.get("url", ""), work_dir, data.get("name") or None)
                else:
                    raise ValueError(f"Loại tải không hỗ trợ: {kind}")
                self._send_json(res)
            except Exception as exc:
                self._send_json({"error": str(exc)}, 400)
            return

        if parsed.path == "/api/analyze-bubbles":
            try:
                self._send_json(analyze_step_a_for_ui(data))
            except Exception as exc:
                self._send_json({"error": str(exc)}, 400)
            return

        if parsed.path == "/api/preflight":
            try:
                self._send_json(preflight_inputs(data))
            except Exception as exc:
                self._send_json({"error": str(exc)}, 400)
            return

        if parsed.path == "/api/run":
            try:
                res = _start_run(data)
                self._send_json(res)
            except RuntimeError as exc:
                self._send_json({"error": str(exc)}, 409)
            except Exception as exc:
                self._send_json({"error": str(exc)}, 400)
            return

        if parsed.path == "/api/stop":
            with _STATE_LOCK:
                proc = _STATE["proc"]
                if proc and _STATE["running"]:
                    proc.terminate()
                    _STATE["lines"].append("[Stopped by user]")
                    stopped = True
                else:
                    stopped = False
            self._send_json({"stopped": stopped})
            return

        if parsed.path == "/api/pick":
            try:
                picked = _open_native_dialog(
                    data.get("kind", "file"),
                    data.get("dir", self.default_dir),
                    data.get("ext", ""),
                )
                self._send_json({"path": picked})
            except Exception as exc:
                self._send_json({"error": str(exc)}, 500)
            return

        if parsed.path == "/api/open-dir":
            target = os.path.abspath(data.get("path") or self.default_dir)
            folder = target if os.path.isdir(target) else os.path.dirname(target)
            if not os.path.isdir(folder):
                self._send_json({"error": f"Folder not found: {folder}"}, 404)
                return
            if sys.platform.startswith("win"):
                if os.path.isfile(target):
                    subprocess.Popen(["explorer", f"/select,{target}"])
                else:
                    os.startfile(folder)
            self._send_json({"opened": folder})
            return

        self.send_error(HTTPStatus.NOT_FOUND)


def create_server(host: str = "127.0.0.1", port: int = 8765, default_dir: str = ".") -> ThreadingHTTPServer:
    """Create configured ThreadingHTTPServer bound to local host."""
    handler_cls = type("BoundWebHandler", (WebHandler,), {"default_dir": os.path.abspath(default_dir)})
    return ThreadingHTTPServer((host, port), handler_cls)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Meme Sub Local Web UI")
    ap.add_argument("--dir", default=".", help="Default workspace directory")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-open", action="store_true", help="Do not open browser automatically")
    args = ap.parse_args(argv)

    srv = create_server(args.host, args.port, args.dir)
    url = f"http://{args.host}:{srv.server_address[1]}/"
    print(f"Meme Sub Web UI running at {url}", flush=True)
    if not args.no_open:
        threading.Timer(0.4, webbrowser.open, args=(url,)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
