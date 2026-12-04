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
        m = re.match(r"^\[([^\]]+)\]\s*(.+)$", body)
        if m:
            dialogs.append((t0, t1, m.group(1).strip(), m.group(2).strip()))
        else:
            dialogs.append((t0, t1, None, body))
    return title_cue, dialogs


def write_dialog_srt(path: str, entries: list[tuple[float, float, str]]) -> None:
    with open(path, "w", encoding="utf-8") as f:
        for idx, (t0, t1, txt) in enumerate(entries, 1):
            f.write(f"{idx}\n{fmt_srt_time(t0)} --> {fmt_srt_time(t1)}\n{txt}\n\n")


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
        dark = (B < 55) & (G < 55) & (R < 55)
        near_dark = cv2.dilate(dark.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k9, k9))) > 0
        if is_yellow:
            color = (R > 175) & (G > 140) & (B < 95)
            if allow_red:
                color = color | ((R > 165) & (G < 95) & (B < 95))
        else:
            color = (R > 220) & (G > 220) & (B > 220)
        fg = color & near_dark
        ms.append(fg)
    stable = np.mean(ms, axis=0) > 0.75
    dx = max(12, int(round(22 * s_scale)))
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
        x0 = max(0, int(x + xs.min()) - pad)
        y0 = max(0, int(y + ys.min()) - pad) + ymin
        x1 = min(W - 1, int(x + xs.max()) + pad)
        y1 = min(imgs[0].shape[0] - 1, int(y + ys.max()) + pad) + ymin
        if (x1 - x0) < min_w or (y1 - y0) < min_h:
            continue
        out.append((x0, y0, x1, y1))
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


def detect_subsegment_boxes(frames_dir: str, s: int, e: int, H: int) -> tuple[list[tuple[int, int, int, int]], list[tuple[int, int, int, int]]]:
    s_scale = H / 720.0
    ids = np.linspace(min(e, s + 2), max(s, e - 2), min(7, e - s + 1)).astype(int)
    imgs = [read_frame(frames_dir, int(i)) for i in ids]
    dialogs = _extract_boxes(imgs, int(180 * s_scale), int(575 * s_scale), is_yellow=False, s_scale=s_scale)
    labels = _extract_boxes(imgs, int(500 * s_scale), int(715 * s_scale), is_yellow=True, s_scale=s_scale)
    return dialogs, labels


def match_cues_to_subsegments(
    subsegments: list[tuple[int, int, int]],
    frames_dir: str,
    H: int,
    fps: float,
    dialog_cues: list[tuple[float, float, str | None, str]],
    main_dur: float,
    total_subsegments: list[tuple[int, int, int]] | None = None,
) -> list[tuple[int, int, int, list[tuple[str, tuple[int, int, int, int], str, str | None]]]]:
    """
    Match `dich.srt` cues to detected white/yellow boxes per sub-segment (left->right).
    Supports extended loops: uses exact time cues first, or wraps `(t % main_dur)` with warning.
    """
    base_cache = {}
    for s, e, si in subsegments:
        base_cache[(s, e)] = detect_subsegment_boxes(frames_dir, s, e, H)

    work_subs = total_subsegments if total_subsegments is not None else [(s, e, s, e, si) for s, e, si in subsegments]
    warned_loop_wrap = False
    role_by_x: list[tuple[float, str]] = []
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

        w_boxes, y_boxes = base_cache[(orig_s, orig_e)]
        if len(w_boxes) != len(cues_here) and (w_boxes or cues_here):
            print(f"[WARN] Seg {s}-{e} ({t0:.2f}s..{t1:.2f}s): {len(w_boxes)} white boxes vs {len(cues_here)} SRT cues.")

        items = []
        used_labels = set()
        for box, (_, _, role, text) in zip(w_boxes, cues_here):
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
                    role_by_x.append(((lb[0] + lb[2]) / 2.0, role))
        # Carry forward known role for silent frames (e.g., singing without dialogue)
        for li, lb in enumerate(y_boxes):
            if li not in used_labels and role_by_x:
                lx = (lb[0] + lb[2]) / 2.0
                cx, r_name = min(role_by_x, key=lambda p: abs(p[0] - lx))
                if abs(cx - lx) <= 120 * (H / 720.0):
                    items.append(("label", lb, r_name, None))
        matched_segs.append((s, e, si, items))
    return matched_segs
