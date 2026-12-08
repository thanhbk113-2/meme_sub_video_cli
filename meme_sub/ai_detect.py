"""AI coordinate-based detection loader, keyframe interpolation, ruler-grid exporter, and Step A builder."""
import glob
import json
import os
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .layout import FONT_UI_BOLD


def _scale_box(raw_box, coord_space: str, W: int, H: int) -> tuple[int, int, int, int]:
    if not isinstance(raw_box, (list, tuple)) or len(raw_box) != 4:
        raise ValueError(f"Invalid box (expected 4 numbers): {raw_box!r}")
    vals = [float(v) for v in raw_box]
    if coord_space == "norm1000":
        x0 = int(round(vals[0] * W / 1000.0))
        y0 = int(round(vals[1] * H / 1000.0))
        x1 = int(round(vals[2] * W / 1000.0))
        y1 = int(round(vals[3] * H / 1000.0))
    elif coord_space == "pixel":
        x0, y0, x1, y1 = (int(round(v)) for v in vals)
    else:
        raise ValueError(f"Unsupported coord_space: {coord_space!r}")
    x0 = max(0, min(W - 2, x0))
    y0 = max(0, min(H - 2, y0))
    x1 = max(x0 + 1, min(W - 1, x1))
    y1 = max(y0 + 1, min(H - 1, y1))
    return (x0, y0, x1, y1)


def parse_ai_detect_dict(raw: dict, W: int, H: int) -> dict:
    """Validate and scale an in-memory AI-detect dict to (W, H) pixels."""
    if not isinstance(raw, dict):
        raise ValueError("AI detect JSON must contain a top-level object.")

    coord_space = str(raw.get("coord_space") or "norm1000").strip().lower()
    if coord_space not in ("norm1000", "pixel"):
        raise ValueError(f"Unsupported coord_space: {coord_space!r}")

    has_logo_box = "logo_box" in raw
    logo_box = _scale_box(raw["logo_box"], coord_space, W, H) if raw.get("logo_box") is not None else None

    has_lyric_box = "lyric_box" in raw
    lyric_box = _scale_box(raw["lyric_box"], coord_space, W, H) if raw.get("lyric_box") is not None else None

    raw_title = raw.get("title")
    title_text, title_orig = "", None
    if isinstance(raw_title, dict):
        title_text = str(raw_title.get("vi") or raw_title.get("src") or "").strip()
        if raw_title.get("box") is not None:
            title_orig = _scale_box(raw_title["box"], coord_space, W, H)
    elif raw_title is not None:
        raise ValueError("AI detect JSON field 'title' must be an object or null.")

    raw_items = raw.get("items")
    if raw_items is None:
        raw_items = []
    if not isinstance(raw_items, list):
        raise ValueError("AI detect JSON field 'items' must be a list.")

    items: list[dict] = []
    for idx, entry in enumerate(raw_items):
        if not isinstance(entry, dict):
            raise ValueError(f"AI item #{idx + 1} must be an object.")
        t0 = float(entry["t0"])
        t1 = float(entry["t1"])
        if t1 <= t0:
            raise ValueError(f"AI item #{idx + 1} has t1 <= t0 ({t0} -> {t1}).")
        kind = entry.get("kind")
        if kind not in ("dialog", "label"):
            raise ValueError(f"AI item #{idx + 1} has invalid kind: {kind!r}")
        role = str(entry.get("role") or "").strip() or None
        if kind == "dialog":
            text = str(entry.get("vi") or entry.get("text") or entry.get("src") or "").strip()
            if not text:
                raise ValueError(f"AI dialog item #{idx + 1} is missing 'vi'/'text'.")
        else:
            text = role or str(entry.get("vi") or entry.get("role_src") or "").strip()
            if not text:
                raise ValueError(f"AI label item #{idx + 1} is missing 'role'.")

        kfs = None
        box = None
        if entry.get("keyframes") is not None:
            raw_kfs = entry["keyframes"]
            if not isinstance(raw_kfs, list) or not raw_kfs:
                raise ValueError(f"AI item #{idx + 1} 'keyframes' must be a non-empty list.")
            kfs = sorted(
                (
                    {"t": float(kf["t"]), "box": _scale_box(kf["box"], coord_space, W, H)}
                    for kf in raw_kfs
                ),
                key=lambda k: k["t"],
            )
            box = kfs[0]["box"]
        elif entry.get("box") is not None:
            box = _scale_box(entry["box"], coord_space, W, H)
        else:
            raise ValueError(f"AI item #{idx + 1} requires 'box' or 'keyframes'.")

        items.append({
            "t0": t0,
            "t1": t1,
            "kind": kind,
            "role": role,
            "text": text,
            "box": box,
            "keyframes": kfs,
        })

    items.sort(key=lambda it: (it["t0"], 0 if it["kind"] == "dialog" else 1, it["box"][0], it["box"][1]))
    return {
        "coord_space": coord_space,
        "has_logo_box": has_logo_box,
        "logo_box": logo_box,
        "has_lyric_box": has_lyric_box,
        "lyric_box": lyric_box,
        "title_text": title_text,
        "title_orig": title_orig,
        "items": items,
    }


def load_ai_detect(path: str, W: int, H: int) -> dict:
    """Load and validate AI-detected JSON coordinates, scaling to (W, H) pixels."""
    with open(path, "r", encoding="utf-8-sig") as f:
        raw = json.load(f)
    return parse_ai_detect_dict(raw, W, H)


def interpolate_item_box(item: dict, t: float) -> tuple[int, int, int, int]:
    """Return pixel box for an AI item at timestamp `t` (interpolating keyframes)."""
    kfs = item.get("keyframes")
    if not kfs:
        return item["box"]
    if t <= kfs[0]["t"]:
        return kfs[0]["box"]
    if t >= kfs[-1]["t"]:
        return kfs[-1]["box"]
    for a, b in zip(kfs, kfs[1:]):
        if a["t"] <= t <= b["t"]:
            span = b["t"] - a["t"]
            r = 0.0 if span <= 1e-6 else (t - a["t"]) / span
            return tuple(int(round(a["box"][c] * (1.0 - r) + b["box"][c] * r)) for c in range(4))  # type: ignore[return-value]
    return kfs[-1]["box"]


def _shift_items(items: list[dict], trim_sec: float) -> list[dict]:
    if trim_sec <= 0:
        return items
    shifted = []
    for it in items:
        t0 = max(0.0, it["t0"] - trim_sec)
        t1 = it["t1"] - trim_sec
        if t1 <= 0.0:
            continue
        kfs = (
            [{"t": kf["t"] - trim_sec, "box": kf["box"]} for kf in it["keyframes"]]
            if it["keyframes"]
            else None
        )
        shifted.append({**it, "t0": t0, "t1": t1, "keyframes": kfs})
    return shifted


def build_ai_step_a(
    ai_data: dict,
    W: int,
    H: int,
    fps: float,
    n_frames: int,
    scenes: list[tuple[int, int]],
    capcut: bool,
    schedule: list[int],
    extended: bool,
    trim_sec: float = 0.0,
    diag: list[tuple[int, int, int, int, int]] | None = None,
):
    """Build Step A title, matched segments, and per-segment AI metadata without color detection."""
    items = _shift_items(ai_data["items"], trim_sec)
    capcut_frames = (scenes[-1][1] - scenes[-1][0] + 1) if capcut else 0
    main_n = n_frames - capcut_frames
    main_dur = main_n / fps
    total_dur = len(schedule) / fps

    title_text = ai_data["title_text"]
    title_orig = ai_data["title_orig"] or (
        int(50 * W / 960), int(10 * H / 720), int(W - 50 * W / 960), int(66 * H / 720)
    )
    title_cue = (0.0, total_dur, title_text)

    if not extended:
        base_subs = [(s, e, si) for si, (s, e) in enumerate(scenes)]
    else:
        main_scenes = [(s, min(e, main_n), si) for si, (s, e) in enumerate(scenes) if s <= main_n]
        base_subs = []
        pos = 0
        loop_n = len(schedule) - capcut_frames
        while pos < loop_n and main_scenes:
            for ms, me, si in main_scenes:
                if pos >= loop_n:
                    break
                span = min(me - ms + 1, loop_n - pos)
                base_subs.append((pos + 1, pos + span, si))
                pos += span
        if capcut_frames > 0:
            base_subs.append((loop_n + 1, len(schedule), len(scenes) - 1))

    max_ai_t = max((it["t1"] for it in items), default=0.0)
    wrap_loops = bool(extended and main_dur > 0 and max_ai_t <= main_dur + 0.05)

    boundaries = {int(round(t * fps)) + 1 for it in items for t in (it["t0"], it["t1"])}
    if wrap_loops and base_subs:
        for loop in range(1, int(base_subs[-1][1] / fps / main_dur) + 1):
            boundaries.update(
                int(round((t + loop * main_dur) * fps)) + 1
                for it in items for t in (it["t0"], it["t1"])
                if 0.0 <= t <= main_dur and t + loop * main_dur >= max_ai_t
            )

    refined: list[tuple[int, int, int]] = []
    for s, e, si in base_subs:
        cuts = [s, *sorted(b for b in boundaries if s < b <= e), e + 1]
        for a, b in zip(cuts, cuts[1:]):
            refined.append((a, b - 1, si))

    matched = []
    seg_ai_items: list[list[dict]] = []
    for s, e, si in refined:
        t0, t1 = (s - 1) / fps, e / fps
        dur = max(0.05, t1 - t0)
        qt = (t0 + t1) / 2.0
        active = [it for it in items if (min(t1, it["t1"]) - max(t0, it["t0"])) / dur > 0.5]
        if not active and wrap_loops and t0 >= main_dur - 0.05:
            wt0, wt1 = t0 % main_dur, (t1 % main_dur) or main_dur
            qt = (wt0 + wt1) / 2.0
            active = [it for it in items if (min(wt1, it["t1"]) - max(wt0, it["t0"])) / dur > 0.5]

        seg_items = []
        n_dlg, n_lbl = 0, 0
        for it in active:
            orig_box = interpolate_item_box(it, qt)
            role = it["role"] if it["kind"] == "dialog" else None
            seg_items.append((it["kind"], orig_box, it["text"], role))
            if it["kind"] == "dialog":
                n_dlg += 1
            else:
                n_lbl += 1
        if diag is not None:
            diag.append((s, e, n_dlg, n_dlg, n_lbl))
        matched.append((s, e, si, seg_items))
        seg_ai_items.append(active)

    return title_cue, title_orig, matched, seg_ai_items, main_dur, wrap_loops


def track_ai_bubbles(
    orig_frames: list[int],
    seg_start_out_f: int,
    bbls: list[tuple],
    ai_items_here: list[dict],
    fps: float,
    H: int,
    W: int,
    title_box: tuple[int, int, int, int] | None = None,
    lyric_floor: int = 0,
    main_dur: float = 0.0,
    wrap_loops: bool = False,
) -> dict[int, dict[int, tuple[int, int]]]:
    """Compute per-frame bubble offsets directly from AI keyframes."""
    n = len(orig_frames)
    if n < 2 or not bbls or not ai_items_here:
        return {}
    s_scale = H / 720.0
    move_thr = max(5, int(round(8 * s_scale)))
    req_pad = max(3, int(round(6 * s_scale)))
    tracks: dict[int, dict[int, tuple[int, int]]] = {}

    for bi, (kind, orig_box, b_box, _, _, _) in enumerate(bbls):
        if bi >= len(ai_items_here):
            continue
        kfs = ai_items_here[bi].get("keyframes")
        if not kfs or len(kfs) < 2:
            continue
        ox0, oy0, ox1, oy1 = orig_box
        ocx, ocy = (ox0 + ox1) / 2.0, (oy0 + oy1) / 2.0
        bw = b_box[2] - b_box[0]
        min_y = (title_box[3] + 2) if title_box else 0
        if kind == "dialog" and lyric_floor > 0 and b_box[1] >= lyric_floor:
            min_y = max(min_y, lyric_floor)

        offsets: dict[int, tuple[int, int]] = {}
        max_disp = 0
        for i, orig_fi in enumerate(orig_frames):
            t = (seg_start_out_f + i - 1) / fps
            if wrap_loops and main_dur > 0 and t >= main_dur:
                t = t % main_dur
            fx0, fy0, fx1, fy1 = interpolate_item_box(ai_items_here[bi], t)
            fcx, fcy = (fx0 + fx1) / 2.0, (fy0 + fy1) / 2.0
            dx = int(round(fcx - ocx))
            dy = int(round(fcy - ocy))
            if dx != 0 and (fx1 - fx0) + 2 * req_pad <= bw:
                if b_box[0] + dx > fx0 - req_pad:
                    dx = int(fx0 - req_pad - b_box[0])
                if b_box[2] + dx < fx1 + req_pad:
                    dx = int(fx1 + req_pad - b_box[2])
            dx = max(-b_box[0], min((W - 1) - b_box[2], dx))
            dy = max(min_y - b_box[1], min((H - 1) - b_box[3], dy))
            max_disp = max(max_disp, abs(dx), abs(dy))
            offsets[orig_fi] = (dx, dy)
        if max_disp > move_thr:
            tracks[bi] = offsets
    return tracks


def _load_grid_font(size: int) -> ImageFont.ImageFont:
    try:
        return ImageFont.truetype(FONT_UI_BOLD, size)
    except OSError:
        return ImageFont.load_default()


def _render_grid_tile(frame_bgr: np.ndarray, t_sec: float, frame_idx: int, cell_w: int, cell_h: int) -> Image.Image:
    resized = cv2.resize(frame_bgr, (cell_w, cell_h), interpolation=cv2.INTER_AREA)
    overlay = resized.copy()
    for v in range(100, 1000, 100):
        px = int(round(v * (cell_w - 1) / 1000.0))
        py = int(round(v * (cell_h - 1) / 1000.0))
        col = (0, 235, 255) if v == 500 else (235, 210, 40)
        cv2.line(overlay, (px, 0), (px, cell_h - 1), col, 1)
        cv2.line(overlay, (0, py), (cell_w - 1, py), col, 1)
    alpha = 0.30
    blended = cv2.addWeighted(overlay, alpha, resized, 1.0 - alpha, 0.0)
    rgb = cv2.cvtColor(blended, cv2.COLOR_BGR2RGB)

    left_w, top_h, right_p, bot_p = 42, 36, 16, 12
    tile_w, tile_h = left_w + cell_w + right_p, top_h + cell_h + bot_p
    tile = Image.new("RGB", (tile_w, tile_h), (24, 26, 32))
    tile.paste(Image.fromarray(rgb), (left_w, top_h))

    draw = ImageDraw.Draw(tile)
    f_hdr = _load_grid_font(13)
    f_tick = _load_grid_font(10)
    draw.text((left_w, 3), f"t={t_sec:.2f}s (f{frame_idx})", font=f_hdr, fill=(255, 220, 60))
    draw.rectangle((left_w - 1, top_h - 1, left_w + cell_w, top_h + cell_h), outline=(110, 115, 130), width=1)

    for v in range(0, 1001, 100):
        px = left_w + int(round(v * (cell_w - 1) / 1000.0))
        py = top_h + int(round(v * (cell_h - 1) / 1000.0))
        col = (0, 235, 255) if v == 500 else (215, 220, 230)
        draw.line((px, top_h - 4, px, top_h), fill=col, width=1)
        lbl = str(v)
        bb = draw.textbbox((0, 0), lbl, font=f_tick)
        tw = bb[2] - bb[0]
        draw.text((max(left_w - 4, min(tile_w - tw - 2, px - tw // 2)), 19), lbl, font=f_tick, fill=col)

        draw.line((left_w - 4, py, left_w, py), fill=col, width=1)
        th = bb[3] - bb[1]
        draw.text((left_w - tw - 6, max(top_h - 2, min(tile_h - th - 2, py - th // 2 - 1))), lbl, font=f_tick, fill=col)
    return tile


def export_ai_grid(
    video_path: str,
    out_dir: str,
    step_sec: float = 0.5,
    cols: int = 2,
    rows: int = 4,
    cell_w: int = 600,
) -> dict:
    """Export video frames into PNG grids with 0..1000 coordinate rulers and timestamps for AI reading."""
    if not os.path.isfile(video_path):
        raise FileNotFoundError(f"Video not found: {video_path}")
    step_sec = max(0.1, float(step_sec))
    cols = max(1, int(cols))
    rows = max(1, int(rows))

    cap = cv2.VideoCapture(video_path)
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0) or 30.0
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        W = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        H = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        if W <= 0 or H <= 0:
            raise RuntimeError(f"Invalid video dimensions: {W}x{H}")

        # Sequential decode grabs exact target indices fast without keyframe-seek drift.
        if total > 0:
            dur = total / fps
            step_f = max(1, int(round(step_sec * fps)))
            target_indices = list(range(0, total, step_f))
            if target_indices[-1] != total - 1:
                target_indices.append(total - 1)
        else:
            dur = 0.0
            target_indices = []

        target_set = set(target_indices)
        sampled: list[tuple[int, float, np.ndarray]] = []
        idx = 0
        max_idx = max(target_indices) if target_indices else -1
        while True:
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            if not target_indices:
                if idx % max(1, int(round(step_sec * fps))) == 0:
                    sampled.append((idx + 1, idx / fps, frame.copy()))
            elif idx in target_set:
                sampled.append((idx + 1, idx / fps, frame.copy()))
                if idx >= max_idx:
                    break
            idx += 1
        if not dur and idx > 0:
            dur = idx / fps
    finally:
        cap.release()

    if not sampled:
        raise RuntimeError(f"No frames could be decoded from {video_path}")

    os.makedirs(out_dir, exist_ok=True)
    for old in glob.glob(os.path.join(out_dir, "grid_*.png")):
        try:
            os.remove(old)
        except OSError:
            pass

    cell_h = max(180, int(round(cell_w * H / W)))
    per_page = cols * rows
    pad = 12
    files: list[str] = []
    for p_idx in range(0, len(sampled), per_page):
        batch = sampled[p_idx:p_idx + per_page]
        tiles = [_render_grid_tile(fr, ts, fi, cell_w, cell_h) for fi, ts, fr in batch]
        tw, th = tiles[0].size
        n_rows = (len(tiles) + cols - 1) // cols
        n_cols = min(cols, len(tiles))
        sheet = Image.new("RGB", (n_cols * tw + (n_cols + 1) * pad, n_rows * th + (n_rows + 1) * pad), (14, 15, 20))
        for ti, tile in enumerate(tiles):
            r, c = divmod(ti, cols)
            sheet.paste(tile, (pad + c * (tw + pad), pad + r * (th + pad)))

        out_path = os.path.join(out_dir, f"grid_{len(files) + 1:03d}.png")
        bgr = cv2.cvtColor(np.array(sheet), cv2.COLOR_RGB2BGR)
        ok_enc, buf = cv2.imencode(".png", bgr)
        if not ok_enc:
            raise RuntimeError(f"Failed to encode {out_path}")
        buf.tofile(out_path)
        files.append(out_path)

    return {
        "dir": out_dir,
        "files": files,
        "frames": len(sampled),
        "pages": len(files),
        "step_sec": round(step_sec, 3),
        "duration": round(dur, 2),
        "width": W,
        "height": H,
    }
