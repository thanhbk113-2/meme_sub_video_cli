"""CLI entrypoint: E -> C -> A -> B -> B3 -> D in a single pass."""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import cv2
import numpy as np
from PIL import Image, ImageFont

from .ai_detect import build_ai_step_a, export_ai_grid, load_ai_detect, track_ai_bubbles
from .audio_mux import AUDIO_FILTERS, build_ffmpeg_cmd, compute_schedule
from .detector import (
    detect_title_box,
    match_cues_to_subsegments,
    parse_dialog_srt,
    parse_lyric_srt,
    shift_cues,
    track_moving_bubbles,
    write_dialog_srt,
)
from .layout import compute_bubble_box, fit_text_in_box, layout_segment, measure_multiline, verify_layout
from .logo_clean import clean_logo_dir, detect_logo_box
from .lyric_erase import count_lyric_pixels, erase_frame_lyrics, find_clean_refs
from .probe import (
    audio_md5,
    detect_loops,
    extract_frames,
    frame_cache_dir,
    frames_ready,
    has_capcut_endcard,
    probe_duration,
    probe_media,
    prune_frame_cache,
    read_frame,
    show_progress,
    split_scenes,
    split_subsegments,
)
from .renderer import (
    FONT_LYRIC_VI,
    FONT_LYRIC_ZH,
    FONT_UI_BOLD,
    apply_1x1_canvas,
    blend_layer,
    build_lyric_sprite,
    render_bubble_overlay,
    render_static_overlay,
    rgba_to_layer,
    validate_vn_font,
    wipe_alpha,
)


def resolve_inputs(args, exit_on_error: bool = True) -> dict:
    def _fail(msg: str):
        if exit_on_error:
            sys.exit(msg)
        raise FileNotFoundError(msg)

    d = os.path.abspath(args.dir)
    video = args.video or os.path.join(d, "videodich.mp4")
    if not os.path.isfile(video):
        _fail(f"Missing input video: {video}")
    dich = args.dich or (os.path.join(d, "dich.srt") if os.path.isfile(os.path.join(d, "dich.srt")) else None)
    ai_json = getattr(args, "ai_json", None)
    if ai_json and not os.path.isfile(ai_json):
        _fail(f"Missing AI detect JSON: {ai_json}")
    if not args.skip_a and not getattr(args, "export_grid", False) and not dich and not ai_json:
        _fail("Missing required dich.srt (pass --dich <file>, --ai-json <file>, or --skip-a).")
    if dich and not os.path.isfile(dich):
        _fail(f"Missing dich.srt: {dich}")
    if getattr(args, "only_a", False):
        loinhac, mp3 = None, None
    else:
        loinhac = args.loinhac or (os.path.join(d, "loinhac.srt") if os.path.isfile(os.path.join(d, "loinhac.srt")) else None)
        mp3 = None if getattr(args, "skip_mp3", False) else (
            args.mp3 or (os.path.join(d, "nhac.mp3") if os.path.isfile(os.path.join(d, "nhac.mp3")) else None)
        )
    return {"dir": d, "video": video, "dich": dich, "ai_json": ai_json, "loinhac": loinhac, "mp3": mp3}


def build_output_paths(
    inp: dict,
    do_e: bool,
    do_c: bool,
    do_a: bool,
    do_b: bool,
    do_b3: bool,
    ratio: str,
    out_dir: str | None,
    audio_filter: str = "none",
) -> tuple[str, str]:
    stem = os.path.splitext(os.path.basename(inp["video"]))[0]
    target_dir = os.path.abspath(out_dir) if out_dir else os.path.dirname(inp["video"])
    from .managed_files import MANAGED_DIR
    if not out_dir and os.path.basename(target_dir) == "downloads" and os.path.basename(os.path.dirname(target_dir)) == MANAGED_DIR:
        target_dir = os.path.dirname(os.path.dirname(target_dir))
    if MANAGED_DIR in os.path.normpath(os.path.abspath(target_dir)).split(os.sep):
        raise ValueError("Thư mục xuất không được nằm trong thư mục dọn rác")
    os.makedirs(target_dir, exist_ok=True)
    tags = []
    if do_a:
        tags.append("vietsub")
    if do_b:
        tags.append("lyrics")
    if do_b3:
        tags.append("nhac")
    if not do_a and not do_b and do_c:
        tags.append("xoa_loi")
    if not do_a and not do_b and not do_c and do_e:
        tags.append("xoa_logo")
    if audio_filter != "none":
        tags.append(audio_filter)
    if ratio == "1x1":
        tags.append("1x1")
    suffix = "_" + "_".join(tags) if tags else "_out"
    out_mp4 = os.path.join(target_dir, f"{stem}{suffix}.mp4")
    out_srt = os.path.join(target_dir, f"{stem}_vietsub.srt")
    # Never overwrite input SRTs
    for src_srt in (inp["dich"], inp["loinhac"]):
        if src_srt and os.path.abspath(src_srt) == os.path.abspath(out_srt):
            out_srt = os.path.join(target_dir, f"{stem}_vietsub_out.srt")
    return out_mp4, out_srt


_OUTPUT_TAGS = {"vietsub", "lyrics", "nhac", "xoa_loi", "xoa_logo", "out", "1x1"} | set(AUDIO_FILTERS)


def cleanup_stale_outputs(
    target_dir: str,
    stem: str,
    keep_paths: tuple[str, ...] = (),
    protected_paths: tuple[str, ...] = (),
) -> list[str]:
    """Delete earlier generated outputs for the same source, keeping the newest run."""
    keep = {os.path.abspath(p) for p in keep_paths if p}
    guard = {os.path.abspath(p) for p in protected_paths if p}
    removed: list[str] = []
    try:
        names = os.listdir(target_dir)
    except OSError:
        return removed
    prefix = stem + "_"
    for name in names:
        base, ext = os.path.splitext(name)
        if ext.lower() not in (".mp4", ".srt") or not base.startswith(prefix):
            continue
        tags = base[len(prefix):].split("_")
        if not tags or any(tag not in _OUTPUT_TAGS for tag in tags):
            continue
        full = os.path.abspath(os.path.join(target_dir, name))
        if full in keep or full in guard:
            continue
        try:
            os.remove(full)
            removed.append(full)
        except OSError:
            pass
    return removed


def _read_json(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_json(path: str, data: dict) -> None:
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
    except OSError:
        pass


def _prepare_frames_and_scenes(video_path: str, meta: dict, trim_sec: float, work: str, quiet: bool = False):
    W, H, fps = meta["width"], meta["height"], meta["fps"]
    try:
        cache_mb = float(os.environ.get("MEME_SUB_FRAME_CACHE_MB", "2048"))
    except ValueError:
        cache_mb = 2048.0
    est_bytes = int(meta["nb_frames"]) * W * H * 3
    cacheable = cache_mb > 0 and est_bytes <= cache_mb * 1024 * 1024
    raw_dir = frame_cache_dir(video_path, trim_sec) if cacheable else os.path.join(work, "raw")
    if cacheable:
        try:
            os.makedirs(raw_dir, exist_ok=True)
        except OSError:
            cacheable, raw_dir = False, os.path.join(work, "raw")
    analysis_path = os.path.join(raw_dir, "analysis.json")
    raw_cached = _read_json(analysis_path) if cacheable else {}
    cached = raw_cached if raw_cached.get("version") == 2 else {}

    if not quiet:
        print(f"[1/5] Tách khung ({meta['nb_frames']}f) & dò cảnh...", flush=True)
    n_frames = frames_ready(raw_dir, video_path, trim_sec) if cacheable else 0
    if n_frames:
        if not quiet:
            print(f"      -> dùng cache {raw_dir}", flush=True)
    else:
        n_frames = extract_frames(video_path, raw_dir, trim_sec)
    if cacheable:
        prune_frame_cache(video_path, keep=2)
    scenes = cached.get("scenes") or split_scenes(raw_dir, n_frames)
    loops = cached["loops"] if "loops" in cached else detect_loops(raw_dir, scenes)
    capcut = cached["capcut"] if "capcut" in cached else has_capcut_endcard(raw_dir, scenes, fps)
    if not quiet:
        print(f"      -> {n_frames}f, {len(scenes)} cảnh, capcut={capcut}", flush=True)
    return raw_dir, n_frames, scenes, loops, capcut, cacheable, analysis_path, cached


def _match_step_a(
    src_dir: str,
    H: int,
    fps: float,
    n_frames: int,
    scenes: list[tuple[int, int]],
    capcut: bool,
    schedule: list[int],
    extended: bool,
    dich_path: str,
    trim_sec: float,
    labels_str: str | None,
    diag: list | None = None,
    diag_unmatched: list | None = None,
):
    title_cue, dialog_cues = parse_dialog_srt(dich_path)
    if trim_sec > 0:
        dialog_cues = shift_cues(dialog_cues, trim_sec)
    subsegments = split_subsegments(src_dir, scenes, H)
    capcut_frames = (scenes[-1][1] - scenes[-1][0] + 1) if capcut else 0
    main_n = n_frames - capcut_frames
    main_dur = main_n / fps
    ext_subs = []
    if not extended:
        ext_subs = [(s, e, s, e, si) for s, e, si in subsegments]
    else:
        main_subs = [(s, e, si) for s, e, si in subsegments if e <= main_n]
        pos = 0
        loop_n = len(schedule) - capcut_frames
        while pos < loop_n:
            for ms, me, si in main_subs:
                if pos >= loop_n:
                    break
                span = min(me - ms + 1, loop_n - pos)
                ext_subs.append((pos + 1, pos + span, ms, ms + span - 1, si))
                pos += span
        if capcut_frames > 0:
            ext_subs.append((loop_n + 1, len(schedule), main_n + 1, n_frames, len(scenes) - 1))

    extra_labels = [x.strip() for x in labels_str.split(",") if x.strip()] if labels_str else None
    matched = match_cues_to_subsegments(
        subsegments, src_dir, H, fps, dialog_cues, main_dur,
        total_subsegments=ext_subs if extended else None,
        extra_labels=extra_labels,
        diag=diag,
        diag_unmatched=diag_unmatched,
    )
    return title_cue, matched


def _layout_step_a(
    src_dir: str,
    W: int,
    H: int,
    s_scale: float,
    title_cue,
    matched,
    title_orig_override: tuple[int, int, int, int] | None = None,
):
    from PIL import ImageDraw

    title_orig = title_orig_override if title_orig_override is not None else detect_title_box(src_dir, H, W)
    dummy = Image.new("RGBA", (W, H))
    ddraw = ImageDraw.Draw(dummy)
    f_title = ImageFont.truetype(FONT_UI_BOLD, max(14, int(round(25 * s_scale))))
    title_box = (
        compute_bubble_box(ddraw, "title", title_orig, title_cue[2], f_title, W, H, s_scale)
        if title_cue[2]
        else (0, 0, 1, 1)
    )
    seg_layouts = [(s, e, si, layout_segment(ddraw, items, W, H, s_scale)) for s, e, si, items in matched]
    return title_orig, title_box, f_title, ddraw, seg_layouts


def _clamp_box(raw, W: int, H: int) -> tuple[int, int, int, int]:
    x0 = max(0, min(W - 16, int(round(raw[0]))))
    y0 = max(0, min(H - 16, int(round(raw[1]))))
    x1 = max(x0 + 16, min(W - 1, int(round(raw[2]))))
    y1 = max(y0 + 16, min(H - 1, int(round(raw[3]))))
    return (x0, y0, x1, y1)


def _apply_layout_overrides(
    layout_json_path: str,
    title_text: str,
    title_box: tuple[int, int, int, int],
    f_title: ImageFont.FreeTypeFont,
    seg_layouts: list,
    ddraw,
    W: int,
    H: int,
    s_scale: float,
) -> tuple[str, tuple[int, int, int, int], ImageFont.FreeTypeFont, bool, set[tuple[int, int]]]:
    with open(layout_json_path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("layout-json must contain a JSON object")

    skip_title = False
    raw_title = data.get("title_box")
    if isinstance(raw_title, (list, tuple)) and len(raw_title) == 4:
        title_box = _clamp_box(raw_title, W, H)
        skip_title = True
        pad_x = int(round(14 * s_scale))
        pad_y = int(round(9 * s_scale))
        gap = max(2, int(round(4 * s_scale)))
        tw, th, _, _ = measure_multiline(ddraw, title_text, f_title, gap)
        if tw > (title_box[2] - title_box[0]) - 2 * pad_x or th > (title_box[3] - title_box[1]) - 2 * pad_y:
            title_text, f_title = fit_text_in_box(
                ddraw, title_text.replace("\n", " "), title_box, FONT_UI_BOLD, 25, 12, pad_x, pad_y, s_scale, max_lines=4
            )

    skip_bubbles: set[tuple[int, int]] = set()
    raw_bubbles = data.get("bubbles")
    if isinstance(raw_bubbles, dict):
        for key, raw_box in raw_bubbles.items():
            if not (isinstance(raw_box, (list, tuple)) and len(raw_box) == 4):
                continue
            parts = str(key).split(":", 1)
            if len(parts) != 2:
                continue
            try:
                seg_i, bi = int(parts[0]), int(parts[1])
            except ValueError:
                continue
            if not (0 <= seg_i < len(seg_layouts)) or not (0 <= bi < len(seg_layouts[seg_i][3])):
                continue
            kind, orig, _, txt, _, role = seg_layouts[seg_i][3][bi]
            new_box = _clamp_box(raw_box, W, H)
            pad_x = int(round((14 if kind == "dialog" else 12) * s_scale))
            pad_y = int(round((9 if kind == "dialog" else 6) * s_scale))
            clean_txt = txt.replace("\n", " ") if kind == "dialog" else txt
            new_txt, new_font = fit_text_in_box(
                ddraw, clean_txt, new_box, FONT_UI_BOLD, 22, 12, pad_x, pad_y, s_scale,
                max_lines=4 if kind == "dialog" else 2,
                allow_wrap=(kind == "dialog"),
            )
            seg_layouts[seg_i][3][bi] = (kind, orig, new_box, new_txt, new_font, role)
            skip_bubbles.add((seg_i, bi))
    raw_added = data.get("added_bubbles")
    if isinstance(raw_added, dict):
        for seg_key, entries in raw_added.items():
            try:
                seg_i = int(seg_key)
            except ValueError:
                continue
            if not (0 <= seg_i < len(seg_layouts)) or not isinstance(entries, list):
                continue
            for entry in entries:
                if not isinstance(entry, dict) or not isinstance(entry.get("box"), (list, tuple)) or len(entry["box"]) != 4:
                    continue
                kind = entry.get("kind") if entry.get("kind") in ("dialog", "label") else "dialog"
                txt = str(entry.get("text") or "").strip()
                if not txt:
                    continue
                role = entry.get("role")
                new_box = _clamp_box(entry["box"], W, H)
                pad_x = int(round((14 if kind == "dialog" else 12) * s_scale))
                pad_y = int(round((9 if kind == "dialog" else 6) * s_scale))
                new_txt, new_font = fit_text_in_box(
                    ddraw, txt.replace("\n", " "), new_box, FONT_UI_BOLD, 22, 12, pad_x, pad_y, s_scale,
                    max_lines=4 if kind == "dialog" else 2,
                    allow_wrap=(kind == "dialog"),
                )
                bi = len(seg_layouts[seg_i][3])
                seg_layouts[seg_i][3].append((kind, new_box, new_box, new_txt, new_font, role))
                skip_bubbles.add((seg_i, bi))
    return title_text, title_box, f_title, skip_title, skip_bubbles


def analyze_step_a_for_ui(payload: dict) -> dict:
    """Run Step 1/5 + Step 4/5 auto-layout and return editable boxes for the Web UI."""
    from types import SimpleNamespace

    mode = payload.get("mode", "full")
    if mode == "skip_a":
        raise ValueError("Chế độ --skip-a không dùng Bước A.")
    work_dir = os.path.abspath((payload.get("dir") or ".").strip() or ".")
    only_a = mode == "only_a"
    skip_mp3 = bool(payload.get("skip_mp3")) and not only_a

    def _in_work(raw: str | None) -> str | None:
        v = (raw or "").strip()
        if not v:
            return None
        return v if os.path.isabs(v) else os.path.join(work_dir, v)

    args = SimpleNamespace(
        dir=work_dir,
        video=_in_work(payload.get("video")),
        dich=_in_work(payload.get("dich")),
        ai_json=_in_work(payload.get("ai_json")),
        loinhac=_in_work(payload.get("loinhac")),
        mp3=_in_work(payload.get("mp3")),
        skip_a=False,
        only_a=only_a,
        skip_mp3=skip_mp3,
        loop_mode=payload.get("loop_mode", "extend"),
        labels=(payload.get("labels") or "").strip() or None,
        sync=bool(payload.get("sync")) and not only_a and not skip_mp3,
    )
    inp = resolve_inputs(args, exit_on_error=False)
    meta = probe_media(inp["video"])
    W, H, fps = meta["width"], meta["height"], meta["fps"]
    s_scale = H / 720.0
    ai_data = load_ai_detect(inp["ai_json"], W, H) if inp.get("ai_json") else None
    trim_sec = 0.0
    if args.sync and inp["mp3"]:
        mp3_dur = probe_duration(inp["mp3"])
        if mp3_dur > 0 and meta["duration"] > mp3_dur + (1.0 / fps):
            trim_sec = meta["duration"] - mp3_dur

    work = tempfile.mkdtemp(prefix="meme_sub_ui_")
    try:
        raw_dir, n_frames, scenes, _, capcut, _, _, _ = _prepare_frames_and_scenes(
            inp["video"], meta, trim_sec, work, quiet=True
        )
        lyrics = parse_lyric_srt(inp["loinhac"]) if inp["loinhac"] else []
        if trim_sec > 0 and lyrics:
            lyrics = shift_cues(lyrics, trim_sec)
        schedule, _, _ = compute_schedule(n_frames, fps, scenes, capcut, lyrics, inp["mp3"], args.loop_mode)
        extended = len(schedule) > n_frames

        diag: list[tuple[int, int, int, int, int]] = []
        diag_unmatched: list[list[dict]] = []
        if ai_data is not None:
            title_cue, ai_title_orig, matched, _, _, _ = build_ai_step_a(
                ai_data, W, H, fps, n_frames, scenes, capcut, schedule, extended, trim_sec, diag=diag,
            )
            title_orig, title_box, _, _, seg_layouts = _layout_step_a(
                raw_dir, W, H, s_scale, title_cue, matched, title_orig_override=ai_title_orig,
            )
        else:
            title_cue, matched = _match_step_a(
                raw_dir, H, fps, n_frames, scenes, capcut, schedule, extended,
                inp["dich"], trim_sec, args.labels, diag=diag, diag_unmatched=diag_unmatched,
            )
            title_orig, title_box, _, _, seg_layouts = _layout_step_a(raw_dir, W, H, s_scale, title_cue, matched)
        warning = None
        try:
            verify_layout(
                title_orig, title_box, seg_layouts, W, H, s_scale,
                skip_title=(not title_cue[2]), check_lyric_band=bool(lyrics),
            )
        except AssertionError as exc:
            warning = str(exc)

        segments = []
        for idx, (s, e, _, bbls) in enumerate(seg_layouts):
            _, _, nb, nc, nl = diag[idx] if idx < len(diag) else (0, 0, 0, 0, 0)
            unmatched = diag_unmatched[idx] if idx < len(diag_unmatched) else []
            segments.append({
                "index": idx,
                "s": int(s),
                "e": int(e),
                "t0": round((s - 1) / fps, 3),
                "t1": round(e / fps, 3),
                "detected_boxes": int(nb),
                "speech_cues": int(nc),
                "label_cues": int(nl),
                "mismatch": bool(nb != nc),
                "unmatched_cues": unmatched,
                "bubbles": [
                    {
                        "bi": bi,
                        "kind": kind,
                        "orig": [int(v) for v in orig],
                        "box": [int(v) for v in box],
                        "text": txt,
                        "role": role,
                    }
                    for bi, (kind, orig, box, txt, _, role) in enumerate(bbls)
                ],
            })
        return {
            "width": W,
            "height": H,
            "fps": round(fps, 3),
            "trim_sec": round(trim_sec, 3),
            "title": {
                "text": title_cue[2],
                "orig": [int(v) for v in title_orig],
                "box": [int(v) for v in title_box],
            },
            "ai_logo_box": [int(v) for v in ai_data["logo_box"]] if (ai_data and ai_data["logo_box"]) else None,
            "ai_lyric_box": [int(v) for v in ai_data["lyric_box"]] if (ai_data and ai_data["lyric_box"]) else None,
            "segments": segments,
            "warning": warning,
        }
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _render_frame(ctx: dict, out_i: int) -> tuple[np.ndarray, int, bool]:
    """Render one output frame: erase lyrics, numpy-blend overlays, then resize/pad."""
    orig_i = ctx["schedule"][out_i - 1]
    raw = read_frame(ctx["src_dir"], orig_i)
    si = ctx["frame_scene"][orig_i]
    if ctx["has_old_pink"]:
        clean_bgr, used_c2 = erase_frame_lyrics(raw, ctx["clean_refs"][si], ctx["s_scale"], orig_i, ctx["lyric_box"])
    else:
        clean_bgr, used_c2 = raw, False

    fg_bgr = clean_bgr
    if ctx["do_a"] or ctx["do_b"]:
        fg_bgr = clean_bgr.copy()
        seg = ctx["frame_to_seg"].get(out_i)
        if ctx["do_a"] and seg is not None:
            blend_layer(fg_bgr, ctx["overlay_layers"].get(seg))
            for layer, offsets in ctx.get("moving_layers", {}).get(seg, ()):
                dx, dy = offsets.get(orig_i, (0, 0))
                blend_layer(fg_bgr, layer, dx=dx, dy=dy)
        if ctx["do_b"]:
            t = (out_i - 1) / ctx["fps"]
            for t0, t1, layer, xmin, xmax in ctx["lyric_layers"]:
                if t0 <= t < t1:
                    blend_layer(fg_bgr, layer, wipe_alpha(layer, xmin, xmax, t, t0, t1), ctx["lyric_y"])
                    break

    if ctx["ratio"] == "1x1":
        out_fr = apply_1x1_canvas(fg_bgr, clean_bgr, ctx["pad"], ctx["blur"], ctx["target_1x1"], ctx["s_scale"])
    else:
        out_fr = fg_bgr if (ctx["out_w"] == ctx["W"] and ctx["out_h"] == ctx["H"]) else cv2.resize(fg_bgr, (ctx["out_w"], ctx["out_h"]))
    pink = count_lyric_pixels(clean_bgr, ctx["s_scale"], ctx["lyric_box"]) if ctx["has_old_pink"] else 0
    return out_fr, pink, used_c2


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Meme Video Vietsub CLI (E -> C -> A -> B -> B3 -> D)")
    ap.add_argument("--dir", default=".", help="Workspace directory containing videodich.mp4, dich.srt, etc.")
    ap.add_argument("--video", default=None)
    ap.add_argument("--dich", default=None)
    ap.add_argument("--ai-json", default=None, help="AI-detected JSON coordinates (bypasses color detection).")
    ap.add_argument("--loinhac", default=None)
    ap.add_argument("--mp3", default=None)
    ap.add_argument("--skip-mp3", action="store_true", help="Skip merging nhac.mp3 / Step B3 background music.")
    ap.add_argument("--out-dir", default=None)
    mode_grp = ap.add_mutually_exclusive_group()
    mode_grp.add_argument("--skip-a", action="store_true", help="Skip Work A when dich.srt is intentionally omitted.")
    mode_grp.add_argument("--only-a", action="store_true", help="Run only Work A (dialogue bubbles); skip E, C, B, and B3.")
    ap.add_argument("--ratio", choices=["keep", "1x1"], default="keep")
    ap.add_argument("--pad", choices=["blur_clean", "blur_full", "black", "crop"], default="blur_clean")
    ap.add_argument("--blur", choices=["light", "medium", "strong", "very_strong"], default="medium")
    ap.add_argument("--size-1x1", type=int, default=None, help="Target 1:1 width/height (default: source width).")
    ap.add_argument("--loop-mode", choices=["extend", "cut"], default="extend")
    ap.add_argument("--lyric-style", choices=["zh_vi", "vi_only"], default="zh_vi")
    ap.add_argument("--audio-mode", choices=["replace", "mix"], default="replace")
    ap.add_argument("--audio-filter", choices=list(AUDIO_FILTERS), default="none", help="Exported audio tone filter (e.g. sweet).")
    ap.add_argument("--box", nargs=4, type=int, default=None, metavar=("X0", "Y0", "X1", "Y1"), help="Manual logo box for Step E.")
    ap.add_argument("--lyric-box", nargs=4, type=int, default=None, metavar=("X0", "Y0", "X1", "Y1"), help="Manual lyric erase box for Step C.")
    ap.add_argument("--labels", default=None, help="Comma-separated labels for leftover yellow name tags left->right.")
    ap.add_argument("--layout-json", default=None, help="JSON file overriding auto-laid-out title/bubble boxes.")
    ap.add_argument("--preview-only", action="store_true", help="Save sample preview PNGs instead of encoding MP4.")
    ap.add_argument("--dry-run", action="store_true", help="Print per-subsegment white-box vs SRT-cue counts, then stop.")
    ap.add_argument("--export-grid", action="store_true", help="Export storyboard PNGs with 0..1000 coordinate rulers for AI reading.")
    ap.add_argument("--grid-step", type=float, default=0.5, help="Seconds between frames in --export-grid (default: 0.5).")
    ap.add_argument("--sync", action="store_true", help="Trim the video head so its length matches the MP3 (extend when shorter).")
    ap.add_argument("--keep-old-outputs", action="store_true", help="Keep earlier output variants for the same video instead of replacing them.")
    args = ap.parse_args(argv)

    if args.dry_run and args.skip_a:
        ap.error("--dry-run cannot be combined with --skip-a")

    inp = resolve_inputs(args)
    if args.export_grid:
        from .managed_files import MANAGED_DIR

        base_out = os.path.abspath(args.out_dir) if args.out_dir else os.path.dirname(inp["video"])
        if not args.out_dir and os.path.basename(base_out) == "downloads" and os.path.basename(os.path.dirname(base_out)) == MANAGED_DIR:
            base_out = os.path.dirname(os.path.dirname(base_out))
        grid_dir = os.path.join(base_out, "ai_grid")
        res = export_ai_grid(inp["video"], grid_dir, step_sec=args.grid_step)
        print(
            f"AI grid exported -> {res['dir']} ({res['frames']} khung, {res['pages']} ảnh PNG, bước {res['step_sec']}s)",
            flush=True,
        )
        return
    if not args.dry_run:
        validate_vn_font(FONT_UI_BOLD, 25)
        validate_vn_font(FONT_LYRIC_VI, 26)

    meta = probe_media(inp["video"])
    W, H, fps = meta["width"], meta["height"], meta["fps"]
    s_scale = H / 720.0
    ai_data = load_ai_detect(inp["ai_json"], W, H) if inp.get("ai_json") else None

    # --sync: trim the head when the video runs longer than the MP3.
    trim_sec = 0.0
    if args.sync and inp["mp3"]:
        mp3_dur = probe_duration(inp["mp3"])
        if mp3_dur > 0 and meta["duration"] > mp3_dur + (1.0 / fps):
            trim_sec = meta["duration"] - mp3_dur
            print(f"[sync] Video {meta['duration']:.2f}s > MP3 {mp3_dur:.2f}s -> cắt {trim_sec:.2f}s đầu", flush=True)

    work = tempfile.mkdtemp(prefix="meme_sub_")
    try:
        raw_dir, n_frames, scenes, loops, capcut, cacheable, analysis_path, cached = _prepare_frames_and_scenes(
            inp["video"], meta, trim_sec, work, quiet=False
        )

        # Step E: Bilibili / static corner overlay
        src_dir = raw_dir
        if args.only_a or args.dry_run:
            logo_box, do_e = None, False
            reason = "--dry-run" if args.dry_run else "--only-a"
            print(f"[2/5] Bước E: bỏ qua ({reason})", flush=True)
        else:
            print("[2/5] Bước E: Dò logo góc...", flush=True)
            if args.box:
                logo_box = tuple(args.box)
            elif ai_data is not None and ai_data["has_logo_box"]:
                logo_box = ai_data["logo_box"]
            elif "logo_box" in cached:
                logo_box = tuple(cached["logo_box"]) if cached["logo_box"] else None
            else:
                logo_box = detect_logo_box(raw_dir, scenes)
            do_e = logo_box is not None
            if do_e:
                e_dir = os.path.join(work, "clean_e")
                e_stats = clean_logo_dir(raw_dir, e_dir, scenes, logo_box)
                src_dir = e_dir
                print(f"Step E: cleaned box={logo_box}, stats={e_stats}", flush=True)
            else:
                print("Step E: không có logo Bilibili", flush=True)
            if cacheable:
                _save_json(analysis_path, {
                    "version": 2,
                    "scenes": scenes, "loops": loops, "capcut": capcut,
                    "logo_box": [int(v) for v in logo_box] if logo_box else None,
                })

        # Step C: Detect & erase old lyrics (pink/blue-glow/white)
        if args.lyric_box:
            lyric_box = tuple(args.lyric_box)
        elif ai_data is not None and ai_data["has_lyric_box"]:
            lyric_box = ai_data["lyric_box"]
        else:
            lyric_box = None
        if args.only_a or args.dry_run:
            has_old_pink, clean_refs = False, {}
            reason = "--dry-run" if args.dry_run else "--only-a"
            print(f"[3/5] Bước C: bỏ qua ({reason})", flush=True)
        else:
            print("[3/5] Bước C: Kiểm tra & xóa lời cũ...", flush=True)
            ai_forces_c = bool(ai_data is not None and ai_data["has_lyric_box"] and args.lyric_box is None)
            if ai_forces_c and lyric_box is None:
                has_old_pink = False
            else:
                has_old_pink = (ai_forces_c and lyric_box is not None) or any(
                    count_lyric_pixels(read_frame(src_dir, i), s_scale, lyric_box) > 20
                    for i in range(1, n_frames + 1, max(1, n_frames // 40))
                )
            clean_refs = {}
            if has_old_pink:
                refs_path = ""
                if cacheable and src_dir == raw_dir:
                    refs_key = hashlib.sha1(json.dumps(["v2", lyric_box, round(s_scale, 4), scenes]).encode()).hexdigest()[:12]
                    refs_path = os.path.join(raw_dir, f"clean_refs_{refs_key}.npz")
                    if os.path.isfile(refs_path):
                        try:
                            with np.load(refs_path) as z:
                                clean_refs = {int(k): z[k] for k in z.files}
                        except (OSError, ValueError):
                            clean_refs = {}
                if not clean_refs:
                    clean_refs = find_clean_refs(src_dir, scenes, s_scale, lyric_box)
                    if refs_path:
                        try:
                            np.savez(refs_path, **{str(k): v for k, v in clean_refs.items()})
                        except OSError:
                            pass

        # Lyrics & schedule (Step B / B3)
        lyrics = parse_lyric_srt(inp["loinhac"]) if inp["loinhac"] else []
        if trim_sec > 0 and lyrics:
            lyrics = shift_cues(lyrics, trim_sec)
        do_b = bool(lyrics)
        do_b3 = bool(inp["mp3"])
        schedule, target_dur, _ = compute_schedule(n_frames, fps, scenes, capcut, lyrics, inp["mp3"], args.loop_mode)
        extended = len(schedule) > n_frames

        # Step A: Dialogue bubbles & layout
        do_a = not args.skip_a
        seg_layouts, title_info, overlay_cache = [], None, {}
        frame_to_seg = {}
        moving_layers: dict[int, list[tuple[dict, dict[int, tuple[int, int]]]]] = {}
        match_diag: list[tuple[int, int, int, int, int]] = []
        if do_a:
            print("[4/5] Bước A/B: Khớp thoại & dàn bong bóng...", flush=True)
            seg_ai_items, ai_main_dur, ai_wrap_loops = None, 0.0, False
            if ai_data is not None:
                title_cue, ai_title_orig, matched, seg_ai_items, ai_main_dur, ai_wrap_loops = build_ai_step_a(
                    ai_data, W, H, fps, n_frames, scenes, capcut, schedule, extended, trim_sec, diag=match_diag,
                )
            else:
                title_cue, matched = _match_step_a(
                    src_dir, H, fps, n_frames, scenes, capcut, schedule, extended,
                    inp["dich"], trim_sec, args.labels, diag=match_diag,
                )
            if args.dry_run:
                from .detector import fmt_srt_time
                print(f"[dry-run] {len(match_diag)} subsegment, fps={fps:.3f}", flush=True)
                bad = 0
                for s, e, nb, nc, nl in match_diag:
                    flag = "ok" if nb == nc else "LỆCH"
                    bad += nb != nc
                    print(f"[dry-run] {(s-1)/fps:6.2f}-{e/fps:6.2f}s boxes={nb} cues={nc} labels={nl} {flag}", flush=True)
                print(f"[dry-run] lệch boxes/cues: {bad}/{len(match_diag)} subsegment", flush=True)

                lyric_check = inp.get("loinhac") or (
                    os.path.join(args.dir, "loinhac.srt")
                    if args.dir and os.path.isfile(os.path.join(args.dir, "loinhac.srt"))
                    else None
                )
                if lyric_check and not inp.get("loinhac"):
                    try:
                        lyr = parse_lyric_srt(lyric_check)
                        print(f"[dry-run] loinhac.srt: ok ({len(lyr)} câu)", flush=True)
                    except ValueError as exc:
                        print(f"[gợi ý sửa loinhac.srt] {exc}", flush=True)
                if title_cue[2].lstrip().startswith("["):
                    print("[gợi ý sửa dich.srt] Cue #1 là tiêu đề trên đỉnh video, hãy bỏ '[Tên vai]' ở đầu.", flush=True)

                i = 0
                while i < len(match_diag):
                    if match_diag[i][2] == match_diag[i][3]:
                        i += 1
                        continue
                    j = i
                    while j + 1 < len(match_diag) and match_diag[j + 1][2] != match_diag[j + 1][3]:
                        j += 1
                    rs, re_f = match_diag[i][0], match_diag[j][1]
                    rt0, rt1 = (rs - 1) / fps, re_f / fps
                    nbs = {r[2] for r in match_diag[i:j + 1]}
                    ncs = {r[3] for r in match_diag[i:j + 1]}
                    prev_ok = match_diag[i - 1] if i > 0 and match_diag[i - 1][2] == match_diag[i - 1][3] else None
                    next_ok = match_diag[j + 1] if j + 1 < len(match_diag) and match_diag[j + 1][2] == match_diag[j + 1][3] else None
                    if len(nbs) == 1 and len(ncs) == 1:
                        nb_v, nc_v = next(iter(nbs)), next(iter(ncs))
                        if prev_ok and next_ok and prev_ok[2] == next_ok[2] and nb_v != prev_ok[2]:
                            mid_f = (rs + re_f) // 2
                            print(
                                f"[gợi ý kiểm tra detector] {rt0:.2f}-{rt1:.2f}s (frame {rs}..{re_f}, giữa={mid_f}): "
                                f"hai bên đều {prev_ok[2]} hộp nhưng đoạn này báo boxes={nb_v} vs cues={nc_v}. "
                                f"Nếu hình thực tế vẫn là {nc_v} hộp thoại thì không bịa thêm cue.",
                                flush=True,
                            )
                        elif prev_ok and next_ok and nb_v == prev_ok[2] and nc_v == next_ok[3]:
                            print(
                                f"[gợi ý sửa dich.srt] Dời mốc chuyển từ {fmt_srt_time(rt0)} -> {fmt_srt_time(rt1)} "
                                f"(tới {rt1:.2f}s hình mới đổi từ {prev_ok[2]} sang {next_ok[2]} hộp thoại).",
                                flush=True,
                            )
                        elif prev_ok and next_ok and nc_v == prev_ok[3] and nb_v == next_ok[2]:
                            print(
                                f"[gợi ý sửa dich.srt] Dời mốc chuyển từ {fmt_srt_time(rt1)} -> {fmt_srt_time(rt0)} "
                                f"(từ {rt0:.2f}s hình đã đổi sang {next_ok[2]} hộp thoại).",
                                flush=True,
                            )
                        elif nc_v == 0 and nb_v > 0:
                            print(
                                f"[gợi ý sửa dich.srt] Thiếu cue thoại đoạn {fmt_srt_time(rt0)} --> {fmt_srt_time(rt1)} "
                                f"(hình có {nb_v} hộp thoại nhưng dich.srt có 0 cue).",
                                flush=True,
                            )
                        else:
                            print(
                                f"[gợi ý sửa dich.srt] Đoạn {fmt_srt_time(rt0)} --> {fmt_srt_time(rt1)}: "
                                f"hình có {nb_v} hộp thoại nhưng dich.srt có {nc_v} cue.",
                                flush=True,
                            )
                    else:
                        print(
                            f"[gợi ý kiểm tra] Đoạn lệch {fmt_srt_time(rt0)} --> {fmt_srt_time(rt1)} "
                            f"(frame {rs}..{re_f}): đối chiếu lại số hộp trên hình và mốc chuyển trong dich.srt.",
                            flush=True,
                        )
                    i = j + 1
                return
            title_orig, title_box, f_title, ddraw, seg_layouts = _layout_step_a(
                src_dir, W, H, s_scale, title_cue, matched,
                title_orig_override=ai_title_orig if ai_data is not None else None,
            )
            title_text = title_cue[2]
            skip_title, skip_bubbles = (not title_text), set()
            if args.layout_json:
                title_text, title_box, f_title, skip_title, skip_bubbles = _apply_layout_overrides(
                    args.layout_json, title_text, title_box, f_title, seg_layouts, ddraw, W, H, s_scale
                )
                skip_title = skip_title or (not title_text)
            title_info = (title_box, title_text, f_title)
            try:
                verify_layout(
                    title_orig, title_box, seg_layouts, W, H, s_scale,
                    skip_title=skip_title, skip_bubbles=skip_bubbles, check_lyric_band=do_b,
                )
            except AssertionError as exc:
                import re as _re
                from .detector import fmt_srt_time
                msg = str(exc)
                m = _re.search(r"Frames (\d+)-(\d+)", msg)
                loc = f" (khoảng {fmt_srt_time((int(m.group(1))-1)/fps)} --> {fmt_srt_time(int(m.group(2))/fps)})" if m else ""
                if "exceeds 3 lines" in msg:
                    hint = "Lời thoại quá dài (>3 dòng) -> rút gọn câu trong dich.srt"
                elif "encroaches lyric band" in msg:
                    hint = "Bong bóng thoại tràn lên vùng lời nhạc -> rút gọn câu trong dich.srt"
                elif "exceeds" in msg and "safe frame margin" in msg:
                    hint = "Hộp chữ chạm/vượt mép khung hình -> rút gọn tiêu đề hoặc lời thoại/tên vai"
                elif "bubble overlap" in msg:
                    hint = "Hai hộp chữ đè nhau -> rút gọn lời thoại/tên vai ở đoạn này (hoặc kiểm tra nhãn vàng bị tách)"
                else:
                    hint = "Kiểm tra lại độ dài câu thoại/nhãn ở đoạn này"
                print(f"[gợi ý sửa layout]{loc} {msg} -> {hint}", flush=True)
                raise
            lyric_floor_track = int(165 * s_scale) if do_b else 0
            track_cache: dict[tuple, dict[int, dict[int, tuple[int, int]]]] = {}
            for idx, (s, e, si, bbls) in enumerate(seg_layouts):
                orig_frames = [schedule[fi - 1] for fi in range(s, e + 1)]
                if seg_ai_items is not None:
                    tracks = track_ai_bubbles(
                        orig_frames, s, bbls, seg_ai_items[idx], fps, H, W,
                        title_box=title_box if title_text else None,
                        lyric_floor=lyric_floor_track,
                        main_dur=ai_main_dur,
                        wrap_loops=ai_wrap_loops,
                    )
                else:
                    tkey = (tuple(orig_frames), tuple(b[1] for b in bbls))
                    tracks = track_cache.get(tkey)
                    if tracks is None:
                        tracks = track_moving_bubbles(
                            src_dir, orig_frames, bbls, H, W,
                            title_box=title_box, lyric_floor=lyric_floor_track,
                        )
                        track_cache[tkey] = tracks
                static_bbls = [b for bi, b in enumerate(bbls) if bi not in tracks]
                overlay_cache[idx] = render_static_overlay(W, H, title_box, title_text, f_title, static_bbls, s_scale)
                for bi, offsets in tracks.items():
                    layer = rgba_to_layer(render_bubble_overlay(W, H, bbls[bi], s_scale))
                    if layer is not None:
                        moving_layers.setdefault(idx, []).append((layer, offsets))
                for out_fi in range(s, e + 1):
                    frame_to_seg[out_fi] = idx

        lyric_sprites = []
        if do_b:
            f_zh = ImageFont.truetype(FONT_LYRIC_ZH, max(12, int(round(22 * s_scale))))
            f_vi = ImageFont.truetype(FONT_LYRIC_VI, max(14, int(round(26 * s_scale))))
            lyric_sprites = [
                (t0, t1, *build_lyric_sprite(W, zh, vi.upper(), f_zh, f_vi, args.lyric_style, s_scale))
                for t0, t1, zh, vi in lyrics
            ]

        target_1x1 = args.size_1x1 or W
        target_1x1 += target_1x1 % 2
        out_w, out_h = (target_1x1, target_1x1) if args.ratio == "1x1" else (W + (W % 2), H + (H % 2))
        out_mp4, out_srt = build_output_paths(
            inp, do_e, has_old_pink, do_a, do_b, do_b3, args.ratio, args.out_dir, args.audio_filter
        )

        lyric_y = max(int(round(74 * s_scale)), (title_info[0][3] + int(round(3 * s_scale))) if (do_a and title_info and title_info[1]) else 0)
        overlay_layers = {}
        for idx, img in overlay_cache.items():
            layer = rgba_to_layer(img)
            if layer is not None:
                overlay_layers[idx] = layer
        lyric_layers = []
        for t0, t1, sp, xmin, xmax in lyric_sprites:
            layer = rgba_to_layer(sp)
            if layer is not None:
                lyric_layers.append((t0, t1, layer, xmin, xmax))
        frame_scene = [0] * (n_frames + 1)
        for si, (a, b) in enumerate(scenes):
            for i in range(a, b + 1):
                frame_scene[i] = si
        ctx = {
            "src_dir": src_dir, "schedule": schedule, "frame_scene": frame_scene,
            "clean_refs": clean_refs, "s_scale": s_scale, "lyric_box": lyric_box,
            "has_old_pink": has_old_pink, "do_a": do_a, "do_b": do_b,
            "frame_to_seg": frame_to_seg, "overlay_layers": overlay_layers,
            "moving_layers": moving_layers,
            "lyric_layers": lyric_layers, "lyric_y": lyric_y, "fps": fps,
            "W": W, "H": H, "out_w": out_w, "out_h": out_h, "ratio": args.ratio,
            "pad": args.pad, "blur": args.blur, "target_1x1": target_1x1,
        }

        if args.preview_only:
            pdir = os.path.join(os.path.dirname(out_mp4), "preview")
            os.makedirs(pdir, exist_ok=True)
            samples = sorted(set([1, len(schedule) // 4, len(schedule) // 2, (3 * len(schedule)) // 4, len(schedule)]))
            for k in samples:
                fr, _, _ = _render_frame(ctx, k)
                ok, buf = cv2.imencode(".png", fr)
                if not ok:
                    raise RuntimeError(f"Failed to encode preview frame {k}")
                buf.tofile(os.path.join(pdir, f"preview_{k:06d}.png"))
            print(f"Preview PNGs saved to {pdir}")
            return

        if do_a:
            srt_entries = [(0.0, target_dur, title_info[1].replace("\n", " "))] if title_info[1] else []
            for s, e, _, bbls in seg_layouts:
                t0, t1 = (s - 1) / fps, e / fps
                for kind, _, _, txt, _, role in bbls:
                    if kind == "dialog":
                        prefix = f"[{role}] " if role else ""
                        srt_entries.append((t0, t1, prefix + txt.replace("\n", " ")))
            write_dialog_srt(out_srt, srt_entries)

        cmd = build_ffmpeg_cmd(
            out_w, out_h, meta["fps_str"], inp["video"], out_mp4,
            inp["mp3"], args.audio_mode, target_dur, extended, meta["has_audio"],
            audio_filter=args.audio_filter, trim_sec=trim_sec,
        )
        print(f"[5/5] Render & nén MP4 ({len(schedule)}f)...", flush=True)
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        pink_after, c2_count = 0, 0
        total = len(schedule)
        workers = max(1, min(8, os.cpu_count() or 1))
        if workers > 1:
            from concurrent.futures import ThreadPoolExecutor

            with ThreadPoolExecutor(max_workers=workers) as pool:
                pending, next_i, window = {}, 1, workers * 4
                while next_i <= total or pending:
                    while next_i <= total and len(pending) < window:
                        pending[next_i] = pool.submit(_render_frame, ctx, next_i)
                        next_i += 1
                    out_i = min(pending)
                    out_fr, pink, used_c2 = pending.pop(out_i).result()
                    c2_count += int(used_c2)
                    pink_after += int(pink > 20)
                    proc.stdin.write(out_fr.tobytes())
                    show_progress("  Encode", out_i, total)
        else:
            for out_i in range(1, total + 1):
                out_fr, pink, used_c2 = _render_frame(ctx, out_i)
                c2_count += int(used_c2)
                pink_after += int(pink > 20)
                proc.stdin.write(out_fr.tobytes())
                show_progress("  Encode", out_i, total)
        proc.stdin.close()
        err = proc.stderr.read().decode("utf-8", "replace")
        if proc.wait() != 0:
            sys.exit(f"FFmpeg encode failed: {err}")

        out_meta = probe_media(out_mp4)
        assert out_meta["nb_frames"] == len(schedule), f"Frame count mismatch: {out_meta['nb_frames']} vs {len(schedule)}"
        if out_meta["has_audio"]:
            tol = 0.05 if do_b3 else 0.25
            assert abs(out_meta["duration"] - out_meta["audio_duration"]) <= tol, (
                f"AV sync drift too large: v={out_meta['duration']:.3f}s a={out_meta['audio_duration']:.3f}s"
            )
            if not do_b3 and not extended and trim_sec <= 0 and args.audio_filter == "none" and meta["has_audio"]:
                assert audio_md5(inp["video"]) == audio_md5(out_mp4), "Original audio MD5 mismatch!"

        print(f"DONE -> {out_mp4} ({out_meta['width']}x{out_meta['height']}, {out_meta['nb_frames']}f, {out_meta['duration']:.2f}s)")
        if do_a:
            print(f"SRT  -> {out_srt}")
        if has_old_pink:
            print(f"Step C: pink_after(>20px)={pink_after}, col_fallback_frames={c2_count}")
        if loops:
            print(f"Detected scene loops: {loops}")

        if not args.keep_old_outputs:
            stem = os.path.splitext(os.path.basename(inp["video"]))[0]
            kept = (out_mp4, out_srt if do_a else "")
            protected = (inp["video"], inp["dich"], inp["loinhac"], inp["mp3"])
            removed = cleanup_stale_outputs(os.path.dirname(out_mp4), stem, kept, protected)
            if removed:
                print(f"Cleanup: đã xóa {len(removed)} file xuất cũ của '{stem}'")
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
