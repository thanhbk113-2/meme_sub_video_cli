"""Step A0/A1: SRT parsing/writing, text box detection, and cue-to-bubble matching."""
import re
import cv2
import numpy as np
from .probe import read_frame


def _ts_to_sec(ts: str) -> float:
    h, m, rest = ts.strip().split(":")
    s, ms = rest.replace(".", ",").split(",")
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0


def fmt_srt_time(sec: float) -> str:
    ms = max(0, round(sec * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _split_srt_blocks(text: str) -> list[list[str]]:
    """Split SRT into cue line-lists, tolerating missing blank lines between cues."""
    blocks, cur = [], []
    lines = [ln.strip() for ln in text.splitlines()]
    for i, ln in enumerate(lines):
        if not ln:
            if cur:
                blocks.append(cur)
                cur = []
            continue
        if cur and ln.isdigit() and i + 1 < len(lines) and "-->" in lines[i + 1]:
            blocks.append(cur)
            cur = []
        cur.append(ln)
    if cur:
        blocks.append(cur)
    return blocks


def parse_lyric_srt(path: str) -> list[tuple[float, float, str, str]]:
    with open(path, "r", encoding="utf-8-sig") as f:
        blocks = _split_srt_blocks(f.read())
    out = []
    for lines in blocks:
        if len(lines) >= 3 and "-->" in lines[1]:
            t0, t1 = (_ts_to_sec(x) for x in lines[1].split("-->"))
            zh = lines[2] if len(lines) >= 4 else ""
            vi = lines[3] if len(lines) >= 4 else lines[2]
            out.append((t0, t1, zh, vi))
    return out


def parse_dialog_srt(path: str) -> tuple[tuple[float, float, str], list[tuple[float, float, str | None, str]]]:
    """Cue #1 is the global title; following cues are `[Role] text`."""
    with open(path, "r", encoding="utf-8-sig") as f:
        blocks = _split_srt_blocks(f.read())
    cues = []
    for lines in blocks:
        if len(lines) >= 3 and "-->" in lines[1]:
            t0, t1 = (_ts_to_sec(x) for x in lines[1].split("-->"))
            body = " ".join(lines[2:])
            cues.append((t0, t1, body))
    if not cues:
        raise ValueError(f"Empty or invalid dialog SRT: {path}")
    title_cue = cues[0]
    dialogs = []
    for t0, t1, body in cues[1:]:
        m = re.match(r"^\[([^\]]+)\]\s*(.*)$", body)
        if m:
            dialogs.append((t0, t1, m.group(1).strip(), m.group(2).strip()))
        else:
            dialogs.append((t0, t1, None, body))
    return title_cue, dialogs


def write_dialog_srt(path: str, entries: list[tuple[float, float, str]]) -> None:
    with open(path, "w", encoding="utf-8") as f:
        for idx, (t0, t1, txt) in enumerate(entries, 1):
            f.write(f"{idx}\n{fmt_srt_time(t0)} --> {fmt_srt_time(t1)}\n{txt}\n\n")


def shift_cues(cues: list[tuple], offset: float, clamp_first: bool = False) -> list[tuple]:
    """Shift cue tuples earlier by `offset` seconds, dropping cues that end <= 0."""
    if offset <= 0:
        return list(cues)
    out = []
    for i, cue in enumerate(cues):
        t0, t1 = cue[0] - offset, cue[1] - offset
        if i == 0 and clamp_first:
            t0, t1 = 0.0, max(0.5, t1)
        elif t1 <= 0:
            continue
        elif t0 < 0:
            t0 = 0.0
        if t1 <= t0:
            t1 = t0 + 0.5
        out.append((t0, t1, *cue[2:]))
    return out


def shift_srt_file(src: str, dst: str, offset: float) -> int:
    """Write dst with every cue shifted earlier by `offset` seconds.

    Cue #1 (the global title) is always kept, clamped to start at 0, because
    cli.py treats the first cue as the persistent title overlay. Later cues
    that end before 0 are dropped. Returns the number of written cues.
    """
    if offset <= 0:
        raise ValueError("offset must be > 0")
    with open(src, "r", encoding="utf-8-sig") as f:
        blocks = _split_srt_blocks(f.read())
    kept = []
    for bi, lines in enumerate(blocks):
        if len(lines) >= 3 and "-->" in lines[1]:
            t0s, t1s = lines[1].split("-->", 1)
            t0 = _ts_to_sec(t0s) - offset
            t1 = _ts_to_sec(t1s) - offset
            if t1 <= 0 and bi != 0:
                continue
            if t1 <= 0:
                t0, t1 = 0.0, 0.5
            t0 = max(0.0, t0)
            if t1 <= t0:
                t1 = t0 + 0.5
            kept.append([lines[0], f"{fmt_srt_time(t0)} --> {fmt_srt_time(t1)}", *lines[2:]])
        elif lines:
            kept.append(lines)
    with open(dst, "w", encoding="utf-8") as f:
        for lines in kept:
            f.write("\n".join(lines) + "\n\n")
    return len(kept)


def _extract_boxes(
    imgs: list[np.ndarray],
    ymin: int,
    ymax: int,
    is_yellow: bool,
    s_scale: float,
    allow_red: bool = False,
) -> list[tuple[int, int, int, int]]:
    W = imgs[0].shape[1]
    ms = []
    k9 = max(5, int(round(9 * s_scale)) | 1)
    for im in imgs:
        sub = im[ymin:ymax, :]
        B, G, R = sub[:, :, 0].astype(int), sub[:, :, 1].astype(int), sub[:, :, 2].astype(int)
        # Compression lifts black outlines into gray on both subtitles and labels.
        dark = (B < 65) & (G < 65) & (R < 65)
        near_dark = cv2.dilate(dark.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k9, k9))) > 0
        if is_yellow:
            # Reject orange costume trim that otherwise forms nested false label boxes.
            color = (R > 175) & (G > 140) & (B < 95) & (R - G < 45)
            if allow_red:
                color = color | ((R > 165) & (G < 95) & (B < 95))
        else:
            color = (R > 220) & (G > 220) & (B > 220)
        fg = color & near_dark
        ms.append(fg)
    # Keep dialogue when animation obscures a minority of the sampled frames.
    stable = np.mean(ms, axis=0) > (0.75 if is_yellow else 0.6)
    # Yellow labels need a tighter join so nearby stage highlights stay separate.
    dx = max(4, int(round(16 * s_scale))) if is_yellow else max(12, int(round(22 * s_scale)))
    dy = max(8, int(round(13 * s_scale)))
    dil = cv2.dilate(stable.astype(np.uint8) * 255, cv2.getStructuringElement(cv2.MORPH_RECT, (dx, dy)))
    num, _, st, _ = cv2.connectedComponentsWithStats(dil)
    out = []
    min_px = int(40 * s_scale * s_scale)
    min_w = int(20 * s_scale)
    min_h = int(12 * s_scale)
    pad = max(2, int(round(3 * s_scale)))
    for k in range(1, num):
        x, y, w, h, _ = st[k]
        ys, xs = np.where(stable[y:y + h, x:x + w])
        if len(ys) < min_px:
            continue
        tw = max(1, int(xs.max() - xs.min()) + 1)
        th = max(1, int(ys.max() - ys.min()) + 1)
        if (not allow_red) and (len(ys) / (tw * th)) < (0.08 if is_yellow else (0.09 if tw >= 1.5 * th else 0.11)):
            continue
        x0 = max(0, int(x + xs.min()) - pad)
        y0 = max(0, int(y + ys.min()) - pad) + ymin
        x1 = min(W - 1, int(x + xs.max()) + pad)
        y1 = min(imgs[0].shape[0] - 1, int(y + ys.max()) + pad) + ymin
        if is_yellow and ((x1 - x0) < min_w or (y1 - y0) < min_h):
            continue
        out.append((x0, y0, x1, y1))
    if not is_yellow:
        # Join spaced punctuation (including full-width commas) and detached glyph parts.
        gap = max(6, int(round(22 * s_scale)))
        comma_gap = max(10, int(round(35 * s_scale)))
        merged = []
        for box in sorted(out):
            x0, y0, x1, y1 = box
            for i, (a0, b0, a1, b1) in enumerate(merged):
                overlap_y = min(y1, b1) - max(y0, b0)
                min_bh = min(y1 - y0, b1 - b0)
                dx = x0 - a1
                if (dx <= gap and overlap_y >= 0.5 * min_bh) or (dx <= comma_gap and overlap_y >= 0.75 * min_bh):
                    merged[i] = (min(x0, a0), min(y0, b0), max(x1, a1), max(y1, b1))
                    break
            else:
                merged.append(box)
        # Apply size limits after joining narrow punctuation to its sentence.
        min_dlg_h = max(14, int(26 * s_scale))
        out = [
            b for b in merged
            if b[2] - b[0] >= max(min_w, int(0.8 * (b[3] - b[1]))) and b[3] - b[1] >= min_dlg_h
        ]
        out = [
            b for b in merged
            if b[2] - b[0] >= max(min_w, int(0.8 * (b[3] - b[1]))) and b[3] - b[1] >= min_dlg_h
        ]
    return sorted(out, key=lambda b: ((b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0))


def detect_title_box(frames_dir: str, H: int, W: int) -> tuple[int, int, int, int]:
    s_scale = H / 720.0
    im1 = read_frame(frames_dir, 1)
    boxes = _extract_boxes([im1], 0, int(105 * s_scale), is_yellow=True, s_scale=s_scale, allow_red=True)
    if boxes:
        x0 = min(b[0] for b in boxes)
        y0 = min(b[1] for b in boxes)
        x1 = max(b[2] for b in boxes)
        y1 = max(b[3] for b in boxes)
        return (x0, y0, x1, y1)
    return (int(50 * W / 960), int(10 * s_scale), int(W - 50 * W / 960), int(66 * s_scale))


def _overlap_ratio(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    """Fraction of box `a` covered by box `b` (a label only grazing a bubble must survive)."""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    area = max(1, (a[2] - a[0]) * (a[3] - a[1]))
    return (w * h) / area if w > 0 and h > 0 else 0.0


def detect_subsegment_boxes(frames_dir: str, s: int, e: int, H: int) -> tuple[list[tuple[int, int, int, int]], list[tuple[int, int, int, int]]]:
    s_scale = H / 720.0
    ids = np.linspace(min(e, s + 2), max(s, e - 2), min(7, e - s + 1)).astype(int)
    imgs = [read_frame(frames_dir, int(i)) for i in ids]
    dialogs = _extract_boxes(imgs, int(180 * s_scale), int(575 * s_scale), is_yellow=False, s_scale=s_scale)
    labels = [
        lb for lb in _extract_boxes(imgs, int(160 * s_scale), int(715 * s_scale), is_yellow=True, s_scale=s_scale)
        if not any(_overlap_ratio(lb, wb) > 0.3 for wb in dialogs)
    ]
    return dialogs, labels


def match_cues_to_subsegments(
    subsegments: list[tuple[int, int, int]],
    frames_dir: str,
    H: int,
    fps: float,
    dialog_cues: list[tuple[float, float, str | None, str]],
    main_dur: float,
    total_subsegments: list[tuple[int, int, int, int, int]] | None = None,
    extra_labels: list[str] | None = None,
    diag: list[tuple[int, int, int, int, int]] | None = None,
) -> list[tuple[int, int, int, list[tuple[str, tuple[int, int, int, int], str, str | None]]]]:
    """
    Match `dich.srt` cues to detected white/yellow boxes per sub-segment (left->right).
    Supports label-only `[Role]` cues, `--labels`, and 2D role tracking across stacked characters.
    """
    base_cache = {}
    work_subs = total_subsegments if total_subsegments is not None else [(s, e, s, e, si) for s, e, si in subsegments]
    # Cue changes must not disappear inside a long visually stable segment.
    boundaries = {int(round(t * fps)) + 1 for cue in dialog_cues for t in cue[:2]}
    cue_end = max((cue[1] for cue in dialog_cues), default=0.0)
    if main_dur > 0 and work_subs:
        for loop in range(1, int(work_subs[-1][1] / fps / main_dur) + 1):
            boundaries.update(
                int(round((t + loop * main_dur) * fps)) + 1
                for cue in dialog_cues for t in cue[:2]
                if 0 <= t <= main_dur and t + loop * main_dur >= cue_end
            )
    refined = []
    for s, e, orig_s, orig_e, si in work_subs:
        cuts = [s, *sorted(b for b in boundaries if s < b <= e), e + 1]
        for a, b in zip(cuts, cuts[1:]):
            refined.append((a, b - 1, orig_s + a - s, orig_s + b - s - 1, si))
    work_subs = refined
    warned_loop_wrap = False
    role_by_pos: list[tuple[float, float, str]] = []
    matched_segs = []
    for s, e, orig_s, orig_e, si in work_subs:
        t0, t1 = (s - 1) / fps, e / fps
        dur = max(0.05, t1 - t0)
        cues_here = [
            c for c in dialog_cues
            if (min(t1, c[1]) - max(t0, c[0])) / dur > 0.5
        ]
        if not cues_here and t0 >= main_dur - 0.05 and main_dur > 0:
            wt0, wt1 = t0 % main_dur, (t1 % main_dur) or main_dur
            cues_here = [
                c for c in dialog_cues
                if (min(wt1, c[1]) - max(wt0, c[0])) / dur > 0.5
            ]
            if cues_here and not warned_loop_wrap:
                print("[WARN] dich.srt ends before extended video; repeating round-1 cues on loops.")
                warned_loop_wrap = True

        pair = base_cache.get((orig_s, orig_e))
        if pair is None:
            pair = detect_subsegment_boxes(frames_dir, orig_s, orig_e, H)
            base_cache[(orig_s, orig_e)] = pair
        w_boxes, y_boxes = pair
        speech_cues = [c for c in cues_here if c[3]]
        label_cues = [c for c in cues_here if not c[3] and c[2]]
        if diag is not None:
            diag.append((s, e, len(w_boxes), len(speech_cues), len(label_cues)))
        if len(w_boxes) != len(speech_cues) and (w_boxes or speech_cues):
            print(f"[WARN] Seg {s}-{e} ({t0:.2f}s..{t1:.2f}s): {len(w_boxes)} white boxes vs {len(speech_cues)} SRT cues.")

        items = []
        used_labels = set()
        for box, (_, _, role, text) in zip(w_boxes, speech_cues):
            items.append(("dialog", box, text, role))
            if role and y_boxes:
                dx = (box[0] + box[2]) / 2.0
                dy = (box[1] + box[3]) / 2.0
                best_i, best_d = None, 1e18
                for li, lb in enumerate(y_boxes):
                    if li in used_labels:
                        continue
                    lx, ly = (lb[0] + lb[2]) / 2.0, (lb[1] + lb[3]) / 2.0
                    dist = abs(lx - dx) + (0 if ly > dy else 500) + abs(ly - dy) * 0.25
                    if dist < best_d:
                        best_d, best_i = dist, li
                if best_i is not None:
                    used_labels.add(best_i)
                    lb = y_boxes[best_i]
                    items.append(("label", lb, role, None))
                    role_by_pos.append(((lb[0] + lb[2]) / 2.0, (lb[1] + lb[3]) / 2.0, role))

        unused = [(li, y_boxes[li]) for li in range(len(y_boxes)) if li not in used_labels]
        for (li, lb), (_, _, role, _) in zip(unused, label_cues):
            used_labels.add(li)
            items.append(("label", lb, role, None))
            role_by_pos.append(((lb[0] + lb[2]) / 2.0, (lb[1] + lb[3]) / 2.0, role))

        still_unused = [(li, y_boxes[li]) for li in range(len(y_boxes)) if li not in used_labels]
        extra_idx = 0
        for li, lb in still_unused:
            lx, ly = (lb[0] + lb[2]) / 2.0, (lb[1] + lb[3]) / 2.0
            matched_prev = None
            if role_by_pos:
                cx, cy, r_name = min(role_by_pos, key=lambda p: abs(p[0] - lx) + abs(p[1] - ly))
                if abs(cx - lx) + abs(cy - ly) <= 120 * (H / 720.0):
                    matched_prev = r_name
            if matched_prev:
                items.append(("label", lb, matched_prev, None))
            elif extra_labels and extra_idx < len(extra_labels):
                r_name = extra_labels[extra_idx]
                extra_idx += 1
                items.append(("label", lb, r_name, None))
                role_by_pos.append((lx, ly, r_name))
        matched_segs.append((s, e, si, items))
    return matched_segs