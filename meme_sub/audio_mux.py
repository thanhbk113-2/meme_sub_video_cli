"""Step B3: Audio/video duration alignment, loop frame schedule, and FFmpeg muxing."""
import math
import os
import subprocess
from .probe import probe_duration
from .managed_files import backup_path, existing_backup


def compute_schedule(
    orig_nb_frames: int,
    fps: float,
    scenes: list[tuple[int, int]],
    has_capcut: bool,
    lyrics: list[tuple[float, float, str, str]],
    mp3_path: str | None,
    loop_mode: str,
) -> tuple[list[int], float, float | None]:
    """
    Build 1-based frame index schedule for output video.
    Returns (frame_indices, target_duration_sec, mp3_duration_or_none).
    """
    mp3_dur = probe_duration(mp3_path) if mp3_path else None
    srt_end = lyrics[-1][1] if lyrics else 0.0
    if mp3_dur is not None and srt_end > 0 and abs(mp3_dur - srt_end) > 1.0:
        print(f"[WARN] MP3 ({mp3_dur:.2f}s) differs from loinhac.srt ({srt_end:.2f}s) by > 1.0s.")

    capcut_frames = (scenes[-1][1] - scenes[-1][0] + 1) if has_capcut else 0
    main_n = orig_nb_frames - capcut_frames
    main_dur = main_n / fps
    desired_dur = mp3_dur if mp3_dur is not None else max(orig_nb_frames / fps, srt_end)

    if loop_mode == "cut" or desired_dur <= orig_nb_frames / fps + (1.0 / fps):
        indices = list(range(1, orig_nb_frames + 1))
        return indices, len(indices) / fps, mp3_dur

    # Extend: loop main frames `(t mod main_n)`, append CapCut endcard once at the end
    target_total_frames = math.ceil(desired_dur * fps)
    loop_count = max(main_n, target_total_frames - capcut_frames)
    indices = [((t % main_n) + 1) for t in range(loop_count)]
    if capcut_frames > 0:
        indices.extend(range(main_n + 1, orig_nb_frames + 1))
    return indices, len(indices) / fps, mp3_dur


def mp3_backup_path(path: str) -> str:
    """Sidecar backup used so cut MP3 can be undone at any time."""
    return existing_backup(path)


def cut_mp3_file(path: str, start: float, end: float) -> dict:
    """Trim path to [start, end] in place, keeping a `.bak` of the original."""
    if not os.path.isfile(path):
        raise FileNotFoundError(f"MP3 not found: {path}")
    dur = probe_duration(path)
    start = max(0.0, float(start))
    end = float(end)
    if end <= start:
        raise ValueError("Thời điểm kết thúc phải lớn hơn bắt đầu")
    if dur > 0 and start >= dur:
        raise ValueError(f"Bắt đầu ({start:.2f}s) vượt quá độ dài MP3 ({dur:.2f}s)")
    if dur > 0:
        end = min(end, dur)

    bak = mp3_backup_path(path)
    if not os.path.exists(bak):
        bak = backup_path(path)
        import shutil

        shutil.copy2(path, bak)

    tmp = path + ".cut.tmp.mp3"
    try:
        r = subprocess.run(
            [
                "ffmpeg", "-v", "error", "-y", "-ss", f"{start:.3f}", "-to", f"{end:.3f}",
                "-i", bak, "-vn", "-c:a", "libmp3lame", "-b:a", "192k", tmp,
            ],
            capture_output=True, text=True,
        )
        if r.returncode != 0:
            raise RuntimeError("ffmpeg không cắt được MP3: " + (r.stderr.strip()[-400:] or "lỗi"))
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)

    return {"path": path, "start": start, "end": end, "duration": probe_duration(path), "cut": True}


def uncut_mp3_file(path: str) -> dict:
    """Restore the original MP3 from its `.bak` sidecar."""
    bak = mp3_backup_path(path)
    if not os.path.exists(bak):
        raise FileNotFoundError("Không có bản gốc để hủy cắt")
    os.replace(bak, path)
    return {"path": path, "duration": probe_duration(path), "cut": False}


def mp3_cut_state(path: str) -> dict:
    return {
        "path": path,
        "exists": os.path.isfile(path),
        "cut": os.path.exists(mp3_backup_path(path)),
        "duration": probe_duration(path) if os.path.isfile(path) else 0.0,
    }


AUDIO_FILTERS: dict[str, str] = {
    "none": "",
    "sweet": (
        "highpass=f=80,"
        "equalizer=f=220:t=q:w=1.2:g=2.0,"
        "equalizer=f=2800:t=q:w=1.5:g=-2.5,"
        "treble=g=1.8:f=9500,"
        "lowpass=f=15000,"
        "acompressor=threshold=-20dB:ratio=2.2:attack=15:release=140:makeup=2"
    ),
}


def build_ffmpeg_cmd(
    out_w: int,
    out_h: int,
    fps_str: str,
    inp_video: str,
    out_video: str,
    mp3_path: str | None,
    audio_mode: str,
    target_dur: float,
    extended: bool,
    has_orig_audio: bool,
    audio_filter: str = "none",
    trim_sec: float = 0.0,
) -> list[str]:
    if audio_filter not in AUDIO_FILTERS:
        raise ValueError(f"Invalid audio_filter: {audio_filter}")
    af_extra = AUDIO_FILTERS[audio_filter]
    src_seek = ["-ss", f"{trim_sec:.3f}"] if trim_sec and trim_sec > 0 else []
    cmd = [
        "ffmpeg", "-loglevel", "error", "-y",
        "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{out_w}x{out_h}", "-r", fps_str, "-i", "-",
    ]
    fade_st = max(0.0, target_dur - 0.5)
    fade_f = f"afade=t=out:st={fade_st:.3f}:d=0.5"
    if mp3_path:
        cmd.extend(["-i", mp3_path])
        if audio_mode == "mix" and has_orig_audio:
            cmd.extend([*src_seek, "-i", inp_video, "-map", "0:v"])
            tail = ",".join(p for p in (af_extra, fade_f) if p)
            cmd.extend([
                "-filter_complex",
                f"[2:a]volume=0.18[a0];[1:a]apad=pad_dur=0.1[a1];"
                f"[a0][a1]amix=inputs=2:duration=first:dropout_transition=0,{tail}[aout]",
                "-map", "[aout]", "-c:a", "aac", "-b:a", "192k", "-t", f"{target_dur:.3f}",
            ])
        else:
            af_chain = ",".join(p for p in ("apad=pad_dur=0.1", af_extra, fade_f) if p)
            cmd.extend([
                "-map", "0:v", "-map", "1:a", "-c:a", "aac", "-b:a", "192k",
                "-af", af_chain, "-t", f"{target_dur:.3f}",
            ])
    elif has_orig_audio:
        if extended:
            af_chain = ",".join(p for p in (af_extra, fade_f) if p)
            cmd.extend([
                "-stream_loop", "-1", *src_seek, "-i", inp_video,
                "-map", "0:v", "-map", "1:a", "-c:a", "aac", "-b:a", "192k",
                "-af", af_chain, "-t", f"{target_dur:.3f}",
            ])
        elif af_extra:
            cmd.extend([
                *src_seek, "-i", inp_video, "-map", "0:v", "-map", "1:a",
                "-c:a", "aac", "-b:a", "192k", "-af", af_extra,
            ])
        else:
            cmd.extend([*src_seek, "-i", inp_video, "-map", "0:v", "-map", "1:a", "-c:a", "copy"])
    else:
        cmd.extend(["-map", "0:v"])

    cmd.extend(["-c:v", "libx264", "-preset", "faster", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", out_video])
    return cmd
