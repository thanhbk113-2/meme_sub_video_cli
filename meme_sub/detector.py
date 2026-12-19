"""Step A0/A1: SRT parsing/writing, text box detection, and cue-to-bubble matching."""
import re
from pathlib import Path
import cv2
import numpy as np
from .probe import read_frame


def _suggest_ts_fix(raw: str) -> str:
    parts = raw.split(":")
    if not raw:
        return "Mốc thời gian bị trống -> đúng chuẩn: HH:MM:SS,mmm (ví dụ 00:00:03,850)"
    if len(parts) == 2:
        if "," in parts[1] or "." in parts[1]:
            return f"Thiếu cụm giờ '00:' ở đầu -> sửa '{raw}' thành '00:{raw.replace('.', ',')}'"
        if parts[0].isdigit() and parts[1].isdigit() and len(parts[1]) == 3:
            return f"Thiếu '00:' ở đầu và nhầm ',' thành ':' -> sửa '{raw}' thành '00:00:{parts[0].zfill(2)},{parts[1]}'"
        return "Thiếu cụm giờ '00:' -> đúng chuẩn phải đủ 3 cụm HH:MM:SS,mmm (ví dụ 00:00:03,850)"
    if len(parts) == 4 and all(x.isdigit() for x in parts):
        return f"Nhầm dấu ':' thành ',' trước mili-giây -> sửa '{raw}' thành '{parts[0]}:{parts[1]}:{parts[2]},{parts[3]}'"
    if len(parts) == 3 and "," not in parts[2] and "." not in parts[2]:
        if parts[0] == "00" and parts[1].isdigit() and parts[2].isdigit() and len(parts[2]) == 3:
            return f"Thiếu '00:' ở đầu và nhầm ',' thành ':' -> sửa '{raw}' thành '00:00:{parts[1].zfill(2)},{parts[2]}'"
        if all(x.isdigit() for x in parts):
            return f"Thiếu phần mili-giây ',mmm' -> sửa '{raw}' thành '{raw},000'"
    return f"Sai định dạng '{raw}' -> đúng chuẩn: HH:MM:SS,mmm (ví dụ 00:00:03,850)"


def _ts_to_sec(ts: str) -> float:
    raw = ts.strip()
    parts = raw.split(":")
    if len(parts) != 3:
        raise ValueError(_suggest_ts_fix(raw))
    h_s, m_s, rest = parts
    norm = rest.replace(".", ",")
    if "," not in norm:
        raise ValueError(_suggest_ts_fix(raw))
    s_s, ms_s = norm.split(",", 1)
    if not (h_s.isdigit() and m_s.isdigit() and s_s.isdigit() and ms_s.isdigit()):
        raise ValueError(_suggest_ts_fix(raw))
    h, m, s, ms = int(h_s), int(m_s), int(s_s), int(ms_s)
    if m >= 60 or s >= 60:
        raise ValueError(f"Phút/giây phải < 60 ở '{raw}' -> sửa lại mốc phút:giây hợp lệ")
    if len(ms_s) > 3:
        raise ValueError(f"Mili-giây chỉ dùng 3 chữ số ở '{raw}' -> sửa thành '{h_s}:{m_s}:{s_s},{ms_s[:3]}'")
    return h * 3600 + m * 60 + s + ms / 1000.0


def _parse_time_range(line: str, fname: str, cue_label: str) -> tuple[float, float]:
    if "-->" not in line:
        raise ValueError(
            f"[{fname} | {cue_label}] Sai mũi tên thời gian ở '{line}' -> "
            "Gợi ý: dùng đúng '-->' (ví dụ: 00:00:01,000 --> 00:00:03,500)"
        )
    halves = line.split("-->")
    if len(halves) != 2 or not halves[0].strip() or not halves[1].strip():
        raise ValueError(
            f"[{fname} | {cue_label}] Dòng thời gian thiếu mốc đầu hoặc cuối: '{line}' -> "
            "Gợi ý: HH:MM:SS,mmm --> HH:MM:SS,mmm"
        )
    try:
        t0 = _ts_to_sec(halves[0])
        t1 = _ts_to_sec(halves[1])
    except ValueError as exc:
        raise ValueError(f"[{fname} | {cue_label}] Lỗi mốc '{line}': {exc}") from exc
    if t1 <= t0:
        raise ValueError(
            f"[{fname} | {cue_label}] Thời gian kết thúc phải lớn hơn bắt đầu ở '{line}' -> "
            "Gợi ý: tăng mốc sau '-->' lớn hơn mốc trước"
        )
    return t0, t1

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


def _iter_validated_srt_blocks(path: str) -> list[tuple[str, list[str]]]:
    fname = Path(path).name
    with open(path, "r", encoding="utf-8-sig") as f:
        blocks = _split_srt_blocks(f.read())
    validated = []
    for bi, lines in enumerate(blocks, 1):
        cue_label = f"Cue #{lines[0]}" if lines and lines[0].isdigit() else f"Block #{bi}"
        if lines and ("-->" in lines[0] or "->" in lines[0]):
            raise ValueError(
                f"[{fname} | {cue_label}] Thiếu dòng số thứ tự cue trước '{lines[0]}' -> "
                f"Gợi ý: thêm số {bi} ở dòng phía trên"
            )
        if len(lines) == 1:
            raise ValueError(
                f"[{fname} | {cue_label}] Cue bị lẻ dòng '{lines[0]}' -> "
                "Gợi ý: xóa dòng trống thừa giữa số cue, mốc thời gian và nội dung"
            )
        if len(lines) == 2:
            raise ValueError(
                f"[{fname} | {cue_label}] Cue thiếu dòng chữ sau '{lines[1]}' -> "
                "Gợi ý: thêm nội dung thoại/lời nhạc ngay dưới mốc thời gian"
            )
        validated.append((cue_label, lines))
    return validated


def parse_lyric_srt(path: str) -> list[tuple[float, float, str, str]]:
    fname = Path(path).name
    out = []
    for cue_label, lines in _iter_validated_srt_blocks(path):
        t0, t1 = _parse_time_range(lines[1], fname, cue_label)
        zh = lines[2] if len(lines) >= 4 else ""
        vi = lines[3] if len(lines) >= 4 else lines[2]
        out.append((t0, t1, zh, vi))
    return out


def parse_dialog_srt(path: str) -> tuple[tuple[float, float, str], list[tuple[float, float, str | None, str]]]:
    """Cue #1 is the global title; following cues are `[Role] text`."""
    fname = Path(path).name
    cues = []
    for cue_label, lines in _iter_validated_srt_blocks(path):
        t0, t1 = _parse_time_range(lines[1], fname, cue_label)
        body = " ".join(lines[2:])
        cues.append((cue_label, t0, t1, body))
    if not cues:
        raise ValueError(f"Empty or invalid dialog SRT: {path}")
    title_cue = (cues[0][1], cues[0][2], cues[0][3])
    dialogs = []
    for cue_label, t0, t1, body in cues[1:]:
        if body.startswith("[") and "]" not in body:
            raise ValueError(
                f"[{fname} | {cue_label}] Thiếu dấu đóng ngoặc ']' ở '{body}' -> "
                "Gợi ý: sửa thành '[Tên vai] Lời thoại'"
            )
        if body.startswith("【") and "】" in body:
            fixed = "[" + body[1:].replace("】", "]", 1)
            raise ValueError(
                f"[{fname} | {cue_label}] Dùng ngoặc '【...】' sai chuẩn ở '{body}' -> "
                f"Gợi ý: đổi sang ngoặc vuông ASCII '{fixed}'"
            )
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

def _ends_with_low_punct(stable: np.ndarray, box: tuple[int, int, int, int], ymin: int, s_scale: float) -> bool:
    x0, y0, x1, y1 = box
    ys, xs = np.where(stable[max(0, y0 - ymin):max(1, y1 - ymin + 1), x0:x1 + 1])
    if not len(ys):
        return False
    th = max(1, int(ys.max() - ys.min()) + 1)
    cut_x = max(0, int(xs.max()) - max(2, int(round(8 * s_scale))))
    tail = ys[xs >= cut_x]
    return bool(len(tail)) and int(tail.min()) >= int(ys.min()) + int(round(0.42 * th))


def _extract_boxes(
    imgs: list[np.ndarray],
    ymin: int,
    ymax: int,
    is_yellow: bool,
    s_scale: float,
    allow_red: bool = False,
    min_yellow_aspect: float = 0.8,
) -> list[tuple[int, int, int, int]]:
    H_full, W = imgs[0].shape[:2]
    ms = []
    k9 = max(5, int(round(9 * s_scale)) | 1)
    k_dark = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k9, k9))
    for im in imgs:
        sub = im[ymin:ymax, :]
        B, G, R = sub[:, :, 0].astype(np.int16), sub[:, :, 1].astype(np.int16), sub[:, :, 2].astype(np.int16)
        # Compression lifts black outlines into gray; dimmed/pulsing frames pull white text down to ~180..229.
        p99 = float(np.percentile(sub.min(axis=2), 99))
        dimmed = (not is_yellow) and (160.0 <= p99 < 230.0)
        d_thr = 85 if dimmed else 65
        dark = (B < d_thr) & (G < d_thr) & (R < d_thr)
        near_dark = cv2.dilate(dark.astype(np.uint8), k_dark) > 0
        if is_yellow:
            # Reject orange costume trim that otherwise forms nested false label boxes.
            color = (R > 175) & (G > 140) & (B < 95) & (R - G < 45)
            if allow_red:
                color = color | ((R > 165) & (G < 95) & (B < 95))
        else:
            w_thr = 180 if dimmed else 220
            color = (R > w_thr) & (G > w_thr) & (B > w_thr)
        ms.append(color & near_dark)

    dx = max(4, int(round(16 * s_scale))) if is_yellow else max(8, int(round(14 * s_scale)))
    dy = max(8, int(round(13 * s_scale)))
    k_join = cv2.getStructuringElement(cv2.MORPH_RECT, (dx, dy))
    min_px = int(40 * s_scale * s_scale)
    min_w = int(20 * s_scale)
    min_h = int(12 * s_scale)
    pad = max(2, int(round(3 * s_scale)))

    def _from_mask(stable: np.ndarray) -> list[tuple[int, int, int, int]]:
        # Yellow labels and white dialogues need tighter horizontal join so adjacent speakers stay separate.
        dil = cv2.dilate(stable.astype(np.uint8) * 255, k_join)
        num, _, st, _ = cv2.connectedComponentsWithStats(dil)
        out = []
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
            y1 = min(H_full - 1, int(y + ys.max()) + pad) + ymin
            if is_yellow and (
                (x1 - x0) < (min_w if allow_red else max(min_w, int(min_yellow_aspect * (y1 - y0))))
                or (y1 - y0) < min_h
            ):
                continue
            if not is_yellow:
                # Reject horizontal window blinds / smooth bright wall surfaces at edges.
                bw, bh = x1 - x0, y1 - y0
                is_tall_band = bh > max(26, int(round(52 * s_scale)))
                is_edge_band = (x0 <= 3 or x1 >= W - 4) and bw > max(40, int(round(80 * s_scale))) and bh >= min_h
                if is_tall_band or is_edge_band:
                    patch = stable[max(0, y0 - ymin):max(1, y1 - ymin + 1), x0:x1 + 1]
                    row_has = patch.any(axis=1)
                    if patch.shape[1] >= 2 and row_has.any():
                        row_trans = np.abs(np.diff(patch[row_has].astype(np.int8), axis=1)).sum(axis=1)
                        if float(np.median(row_trans)) < (8.0 if is_tall_band else 6.0):
                            continue
            out.append((x0, y0, x1, y1))
        if not is_yellow:
            # Join spaced punctuation and detached glyphs without merging two separate speaker boxes.
            wide_gap = max(2, int(round(8 * s_scale)))
            same_line_gap = max(6, int(round(22 * s_scale)))
            frag_gap = max(6, int(round(28 * s_scale)))
            comma_gap = max(10, int(round(56 * s_scale)))
            frag_w = max(20, int(round(64 * s_scale)))
            merged = []
            for box in sorted(out):
                x0, y0, x1, y1 = box
                bw = x1 - x0
                for i, (a0, b0, a1, b1) in enumerate(merged):
                    overlap_y = min(y1, b1) - max(y0, b0)
                    min_bh = min(y1 - y0, b1 - b0)
                    gap_x = x0 - a1
                    is_frag = bw <= frag_w or (a1 - a0) <= frag_w
                    if (
                        (gap_x <= wide_gap and overlap_y >= 0.5 * min_bh)
                        or (gap_x <= same_line_gap and overlap_y >= 0.75 * min_bh)
                        or (is_frag and gap_x <= frag_gap and overlap_y >= 0.5 * min_bh)
                        or (
                            gap_x <= comma_gap and overlap_y >= 0.75 * min_bh
                            and (bw <= int(18 * s_scale) or _ends_with_low_punct(stable, merged[i], ymin, s_scale))
                        )
                    ):
                        merged[i] = (min(x0, a0), min(y0, b0), max(x1, a1), max(y1, b1))
                        break
                else:
                    merged.append(box)
            # Apply size and stroke-density limits after joining narrow punctuation to its sentence.
            min_dlg_w = max(16, int(28 * s_scale))
            min_dlg_h = max(12, int(22 * s_scale))
            min_px_after = max(20, int(120 * s_scale * s_scale))
            narrow_w = int(140 * s_scale)
            filtered = []
            for b in merged:
                bw, bh = b[2] - b[0], b[3] - b[1]
                if bw < max(min_dlg_w, int(0.8 * bh)) or bh < min_dlg_h:
                    continue
                patch = stable[max(0, b[1] - ymin):max(1, b[3] - ymin + 1), b[0]:b[2] + 1]
                if int(patch.sum()) < min_px_after:
                    continue
                if bw < narrow_w:
                    row_has = patch.any(axis=1)
                    if patch.shape[1] >= 2 and row_has.any():
                        row_trans = np.abs(np.diff(patch[row_has].astype(np.int8), axis=1)).sum(axis=1)
                        if float(np.median(row_trans)) <= 3.0:
                            continue
                filtered.append(b)
            out = filtered
        return out

    # Keep dialogue when animation obscures a minority of the sampled frames.
    stable = ms[0] if len(ms) == 1 else (np.mean(ms, axis=0) > (0.75 if is_yellow else 0.6))
    out = _from_mask(stable)
    if len(imgs) >= 2:
        # Recover sliding or shaking boxes present in >60% of sampled frames.
        tracks: list[list[tuple[int, int, int, int]]] = []
        max_shift = max(24, int(round(80 * s_scale)))
        for fg in ms:
            used = set()
            fb_list = _from_mask(fg)
            if is_yellow:
                fb_list = _merge_yellow_fragments(fb_list, s_scale)
            for fb in fb_list:
                fcx, fh = (fb[0] + fb[2]) / 2.0, fb[3] - fb[1]
                best_ti, best_d = None, 1e18
                for ti, tr in enumerate(tracks):
                    if ti in used:
                        continue
                    rx0, ry0, rx1, ry1 = tr[-1]
                    rcx, rh = (rx0 + rx1) / 2.0, ry1 - ry0
                    d = abs(fcx - rcx)
                    if d <= max_shift and min(fb[3], ry1) - max(fb[1], ry0) >= 0.5 * min(fh, rh) and d < best_d:
                        best_d, best_ti = d, ti
                if best_ti is not None:
                    tracks[best_ti].append(fb)
                    used.add(best_ti)
                else:
                    tracks.append([fb])
                    used.add(len(tracks) - 1)
        expand_thr = max(2, int(round(4 * s_scale)))
        for tr in tracks:
            if len(tr) > 0.6 * len(imgs):
                med = tuple(int(round(np.median([b[i] for b in tr]))) for i in range(4))
                hits = [oi for oi, ob in enumerate(out) if _overlap_ratio(med, ob) > 0.3 or _overlap_ratio(ob, med) > 0.3]
                if not hits:
                    out.append(med)
                elif any(
                    _overlap_ratio(out[oi], med) > 0.5 and (med[2] - med[0]) > (out[oi][2] - out[oi][0]) + expand_thr
                    for oi in hits
                ):
                    ux0 = min([med[0], *(out[oi][0] for oi in hits)])
                    uy0 = min([med[1], *(out[oi][1] for oi in hits)])
                    ux1 = max([med[2], *(out[oi][2] for oi in hits)])
                    uy1 = max([med[3], *(out[oi][3] for oi in hits)])
                    out = [b for oi, b in enumerate(out) if oi not in hits]
                    out.append((ux0, uy0, ux1, uy1))
    return sorted(out, key=lambda b: ((b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0))


def detect_title_box(frames_dir: str, H: int, W: int) -> tuple[int, int, int, int]:
    s_scale = H / 720.0
    im1 = read_frame(frames_dir, 1)
    # Scan down to 158*s so tall 2-line titles are captured without touching labels at y>=160*s.
    boxes = _extract_boxes([im1], 0, int(158 * s_scale), is_yellow=True, s_scale=s_scale, allow_red=True)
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
    pad_f = 0 if (e - s) < 4 else (1 if (e - s + 1) <= 10 else 2)
    lo, hi = s + pad_f, e - pad_f
    ids = np.linspace(lo, hi, min(7, hi - lo + 1)).astype(int)
    imgs = [read_frame(frames_dir, int(i)) for i in ids]
    dialogs = _extract_boxes(imgs, int(158 * s_scale), int(575 * s_scale), is_yellow=False, s_scale=s_scale)
    min_w = int(20 * s_scale)
    raw_labels = _merge_yellow_fragments(
        _extract_boxes(imgs, int(160 * s_scale), int(715 * s_scale), is_yellow=True, s_scale=s_scale, min_yellow_aspect=0.5),
        s_scale,
    )
    labels = [
        lb for lb in raw_labels
        if (lb[2] - lb[0]) >= max(min_w, int(0.8 * (lb[3] - lb[1])))
        and not any(_overlap_ratio(lb, wb) > 0.3 for wb in dialogs)
    ]
    if not labels:
        max_lbl_h = int(90 * s_scale)
        max_lbl_w = int(320 * s_scale)
        labels = [
            lb for lb in _extract_boxes(imgs, int(565 * s_scale), int(715 * s_scale), is_yellow=False, s_scale=s_scale)
            if (lb[3] - lb[1]) <= max_lbl_h and (lb[2] - lb[0]) <= max_lbl_w
            and not any(_overlap_ratio(lb, wb) > 0.3 for wb in dialogs)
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
    diag_unmatched: list[list[dict]] | None = None,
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
    s_scale = H / 720.0
    warned_loop_wrap = False
    role_records: list[tuple[int, int, float, float, str]] = []
    seg_states = []
    for seg_i, (s, e, orig_s, orig_e, si) in enumerate(work_subs):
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
        y_boxes = _merge_yellow_fragments(y_boxes, s_scale)
        speech_cues = [c for c in cues_here if c[3]]
        label_cues = [c for c in cues_here if not c[3] and c[2]]
        if diag is not None:
            diag.append((s, e, len(w_boxes), len(speech_cues), len(label_cues)))
        if diag_unmatched is not None:
            diag_unmatched.append([
                {"kind": "dialog", "role": c[2], "text": c[3]}
                for c in speech_cues[len(w_boxes):]
            ])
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
                    if abs(lx - dx) > 280 * s_scale:
                        continue
                    dist = abs(lx - dx) + (0 if ly > dy else 500) + abs(ly - dy) * 0.25
                    if dist < best_d:
                        best_d, best_i = dist, li
                if best_i is not None:
                    used_labels.add(best_i)
                    lb = y_boxes[best_i]
                    items.append(("label", lb, role, None))
                    role_records.append((seg_i, si, (lb[0] + lb[2]) / 2.0, (lb[1] + lb[3]) / 2.0, role))
        seg_states.append((s, e, si, w_boxes, y_boxes, speech_cues, label_cues, items, used_labels))

    # Match label-only cues using known scene positions first; defer ambiguous counts until 1-to-1 segments seed roles.
    pos_thr = 180 * s_scale
    done_1b: set[int] = set()
    for tier in (0, 1, 2):
        for seg_i, (s, e, si, w_boxes, y_boxes, speech_cues, label_cues, items, used_labels) in enumerate(seg_states):
            if seg_i in done_1b:
                continue
            unused = [(li, y_boxes[li]) for li in range(len(y_boxes)) if li not in used_labels]
            if not unused or not label_cues:
                done_1b.add(seg_i)
                continue
            known_by_role: dict[str, tuple[float, float]] = {}
            for _, _, role, _ in label_cues:
                if role in known_by_role:
                    continue
                cands = [r for r in role_records if r[1] == si and r[4] == role]
                if cands:
                    best_r = min(cands, key=lambda r: abs(r[0] - seg_i))
                    known_by_role[role] = (best_r[2], best_r[3])
            if tier == 0 and not ((len(unused) == 1 and len(label_cues) == 1) or all(c[2] in known_by_role for c in label_cues)):
                continue
            if tier == 1 and len(unused) != len(label_cues):
                continue
            done_1b.add(seg_i)
            matched_u, matched_c = set(), set()
            pairs = []
            for ui, (li, lb) in enumerate(unused):
                lx, ly = (lb[0] + lb[2]) / 2.0, (lb[1] + lb[3]) / 2.0
                for ci, (_, _, role, _) in enumerate(label_cues):
                    pos = known_by_role.get(role)
                    if pos is None:
                        continue
                    d = abs(pos[0] - lx) + abs(pos[1] - ly)
                    if d <= pos_thr:
                        pairs.append((d, ui, ci))
            for _, ui, ci in sorted(pairs):
                if ui in matched_u or ci in matched_c:
                    continue
                matched_u.add(ui)
                matched_c.add(ci)
                li, lb = unused[ui]
                role = label_cues[ci][2]
                used_labels.add(li)
                items.append(("label", lb, role, None))
                role_records.append((seg_i, si, (lb[0] + lb[2]) / 2.0, (lb[1] + lb[3]) / 2.0, role))
            rem_unused = [unused[ui] for ui in range(len(unused)) if ui not in matched_u]
            rem_cues = [label_cues[ci] for ci in range(len(label_cues)) if ci not in matched_c]
            for (li, lb), (_, _, role, _) in zip(rem_unused, rem_cues):
                used_labels.add(li)
                items.append(("label", lb, role, None))
                role_records.append((seg_i, si, (lb[0] + lb[2]) / 2.0, (lb[1] + lb[3]) / 2.0, role))

    # Second pass resolves leftover tags (including characters entering before their first spoken cue).
    y_adj_gap = max(10, int(round(22 * s_scale)))
    matched_segs = []
    active_roles_per_seg: list[list[str]] = []
    wboxes_per_seg: list[list[tuple[int, int, int, int]]] = []
    for seg_i, (s, e, si, w_boxes, y_boxes, speech_cues, label_cues, items, used_labels) in enumerate(seg_states):
        def _adj_to_used(lb: tuple[int, int, int, int]) -> bool:
            for ui in used_labels:
                ub = y_boxes[ui]
                ov_y = min(lb[3], ub[3]) - max(lb[1], ub[1])
                min_bh = min(lb[3] - lb[1], ub[3] - ub[1])
                gap_x = max(lb[0] - ub[2], ub[0] - lb[2])
                if gap_x <= y_adj_gap and ov_y >= 0.7 * min_bh:
                    return True
            return False
        still_unused = [(li, y_boxes[li]) for li in range(len(y_boxes)) if li not in used_labels and not _adj_to_used(y_boxes[li])]
        extra_idx = 0
        scene_recs = [r for r in role_records if r[1] == si] or role_records
        for li, lb in still_unused:
            lx, ly = (lb[0] + lb[2]) / 2.0, (lb[1] + lb[3]) / 2.0
            matched_prev = None
            if scene_recs:
                _, _, cx, cy, r_name = min(scene_recs, key=lambda p: (abs(p[2] - lx) + abs(p[3] - ly), abs(p[0] - seg_i)))
                if abs(cx - lx) + abs(cy - ly) <= 120 * s_scale or (abs(cy - ly) <= 30 * s_scale and abs(cx - lx) <= 160 * s_scale):
                    cur_roles = [c[2] for c in (*speech_cues, *label_cues) if c[2]]
                    placed_cnt = sum(1 for it in items if it[0] == "label" and it[2] == r_name)
                    if placed_cnt < max(1, cur_roles.count(r_name)):
                        matched_prev = r_name
            if matched_prev:
                items.append(("label", lb, matched_prev, None))
            elif extra_labels and extra_idx < len(extra_labels):
                r_name = extra_labels[extra_idx]
                extra_idx += 1
                items.append(("label", lb, r_name, None))
                role_records.append((seg_i, si, lx, ly, r_name))
        active_roles_per_seg.append([c[2] for c in (*speech_cues, *label_cues) if c[2]])
        wboxes_per_seg.append(w_boxes)
        matched_segs.append((s, e, si, items))

    # Backfill labels briefly occluded (e.g. rain/paw) using nearest match in the same scene.
    px, py = int(32 * s_scale), int(12 * s_scale)
    seen_by_scene: dict[tuple[int, str], list[tuple[int, list[tuple[int, int, int, int]]]]] = {}
    for seg_i, (_, _, si, items) in enumerate(matched_segs):
        by_role: dict[str, list[tuple[int, int, int, int]]] = {}
        for kind, box, text, _ in items:
            if kind == "label":
                by_role.setdefault(text, []).append(box)
        for r_name, r_boxes in by_role.items():
            seen_by_scene.setdefault((si, r_name), []).append((seg_i, r_boxes))

    for seg_i, (_, _, si, items) in enumerate(matched_segs):
        needed: dict[str, int] = {}
        for r_name in active_roles_per_seg[seg_i]:
            needed[r_name] = needed.get(r_name, 0) + 1
        if not needed:
            continue
        have: dict[str, int] = {}
        for kind, _, text, _ in items:
            if kind == "label":
                have[text] = have.get(text, 0) + 1
        occupied = [*wboxes_per_seg[seg_i], *(it[1] for it in items)]
        for r_name, req_n in needed.items():
            cur_n = have.get(r_name, 0)
            if cur_n >= req_n:
                continue
            candidates = seen_by_scene.get((si, r_name))
            if not candidates:
                continue
            _, src_boxes = min(candidates, key=lambda p: abs(p[0] - seg_i))
            for cand in src_boxes:
                if cur_n >= req_n:
                    break
                cx0, cy0, cx1, cy1 = cand[0] - px, cand[1] - py, cand[2] + px, cand[3] + py
                if not any(cx0 < b[2] and cx1 > b[0] and cy0 < b[3] and cy1 > b[1] for b in occupied):
                    items.append(("label", cand, r_name, None))
                    occupied.append(cand)
                    cur_n += 1
    return matched_segs


def _merge_yellow_fragments(
    boxes: list[tuple[int, int, int, int]],
    s_scale: float,
    gap_px: int | None = None,
) -> list[tuple[int, int, int, int]]:
    if len(boxes) <= 1:
        return boxes
    y_join_gap = gap_px if gap_px is not None else max(10, int(round(22 * s_scale)))
    merged: list[tuple[int, int, int, int]] = []
    for lb in sorted(boxes):
        for mi, mb in enumerate(merged):
            ov_y = min(lb[3], mb[3]) - max(lb[1], mb[1])
            min_bh = min(lb[3] - lb[1], mb[3] - mb[1])
            if lb[0] - mb[2] <= y_join_gap and ov_y >= 0.7 * min_bh:
                merged[mi] = (min(lb[0], mb[0]), min(lb[1], mb[1]), max(lb[2], mb[2]), max(lb[3], mb[3]))
                break
        else:
            merged.append(lb)
    return sorted(merged, key=lambda b: ((b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0))


def _detect_roi_boxes(
    im: np.ndarray,
    center_box: tuple[int, int, int, int],
    is_yellow: bool,
    W: int,
    s_scale: float,
    ymin_band: int,
    ymax_band: int,
) -> list[tuple[int, int, int, int]]:
    pad_x = max(48, int(round(160 * s_scale)))
    pad_y = max(24, int(round(60 * s_scale)))
    cx0 = max(0, center_box[0] - pad_x)
    cx1 = min(W, center_box[2] + pad_x)
    cy0 = max(ymin_band, center_box[1] - pad_y)
    cy1 = min(ymax_band, center_box[3] + pad_y)
    if cx1 - cx0 < 10 or cy1 - cy0 < 10:
        return []
    cands = _extract_boxes(
        [im[cy0:cy1, cx0:cx1]], 0, cy1 - cy0, is_yellow=is_yellow, s_scale=s_scale,
        min_yellow_aspect=0.5 if is_yellow else 0.8,
    )
    shifted = [(b[0] + cx0, b[1] + cy0, b[2] + cx0, b[3] + cy0) for b in cands]
    return _merge_yellow_fragments(shifted, s_scale, gap_px=max(18, int(round(38 * s_scale)))) if is_yellow else shifted


def _match_tracked_box(
    cands: list[tuple[int, int, int, int]],
    prev_box: tuple[int, int, int, int],
    orig_box: tuple[int, int, int, int],
    W: int,
    s_scale: float,
) -> tuple[int, int, int, int] | None:
    ow, oh = max(1, orig_box[2] - orig_box[0]), max(1, orig_box[3] - orig_box[1])
    pcx, pcy = (prev_box[0] + prev_box[2]) / 2.0, (prev_box[1] + prev_box[3]) / 2.0
    max_sx, max_sy = max(48.0, 150.0 * s_scale), max(24.0, 60.0 * s_scale)
    best, best_score = None, 1e18
    max_w = max(2.5 * ow, ow + 160.0 * s_scale)
    for x0, y0, x1, y1 in cands:
        cw, ch = x1 - x0, y1 - y0
        at_edge = x0 <= 3 or x1 >= W - 4
        if not ((0.65 * ow <= cw <= max_w or (at_edge and cw >= 0.25 * ow)) and 0.5 * oh <= ch <= 2.0 * oh):
            continue
        cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        if abs(cx - pcx) > max_sx or abs(cy - pcy) > max_sy:
            continue
        score = abs(cx - pcx) + 1.5 * abs(cy - pcy) + 0.25 * abs(cw - ow)
        if score < best_score:
            best_score, best = score, (x0, y0, x1, y1)
    return best


def _rigid_shift(d0: int, d1: int) -> int:
    """Return translation shared by both opposite edges; ignore one-sided background bleed."""
    if d0 > 0 and d1 > 0:
        return min(d0, d1)
    if d0 < 0 and d1 < 0:
        return max(d0, d1)
    return 0


def _fill_track_gaps(seq: list[tuple[int, int, int, int] | None], fallback: tuple[int, int, int, int], max_gap: int = 4) -> list[tuple[int, int, int, int]]:
    n = len(seq)
    out = list(seq)
    i = 0
    while i < n:
        if out[i] is not None:
            i += 1
            continue
        j = i
        while j < n and out[j] is None:
            j += 1
        gap_len = j - i
        left = out[i - 1] if i > 0 else None
        right = out[j] if j < n else None
        if gap_len <= max_gap and left is not None and right is not None:
            for k in range(i, j):
                t = (k - i + 1) / (gap_len + 1)
                out[k] = tuple(int(round(left[c] * (1.0 - t) + right[c] * t)) for c in range(4))
        elif gap_len <= max_gap and (left is not None or right is not None):
            fill = left if left is not None else right
            for k in range(i, j):
                out[k] = fill
        else:
            for k in range(i, j):
                out[k] = fallback
        i = j
    return out  # type: ignore[return-value]


def track_moving_bubbles(
    frames_dir: str,
    orig_frames: list[int],
    bubbles: list[tuple],
    H: int,
    W: int,
    title_box: tuple[int, int, int, int] | None = None,
    lyric_floor: int = 0,
) -> dict[int, dict[int, tuple[int, int]]]:
    """
    Track bubbles whose original text moves across frames in a segment.
    Returns `{bubble_idx: {orig_frame_idx: (dx, dy)}}` for moving bubbles only.
    """
    n = len(orig_frames)
    if n < 2 or not bubbles:
        return {}
    s_scale = H / 720.0
    move_thr = max(5, int(round(8 * s_scale)))
    req_pad = max(3, int(round(6 * s_scale)))
    fcache: dict[int, np.ndarray] = {}
    roi_cache: dict[tuple[int, bool, int, int, int, int], list[tuple[int, int, int, int]]] = {}
    pad_x = max(48, int(round(160 * s_scale)))
    pad_y = max(24, int(round(60 * s_scale)))

    def _get(fi: int) -> np.ndarray:
        im = fcache.get(fi)
        if im is None:
            if len(fcache) >= 32:
                fcache.pop(next(iter(fcache)))
            im = read_frame(frames_dir, fi)
            fcache[fi] = im
        return im

    def _roi_boxes(fi: int, center_box: tuple[int, int, int, int], is_yellow: bool, band: tuple[int, int]) -> list[tuple[int, int, int, int]]:
        cx0 = max(0, center_box[0] - pad_x)
        cx1 = min(W, center_box[2] + pad_x)
        cy0 = max(band[0], center_box[1] - pad_y)
        cy1 = min(band[1], center_box[3] + pad_y)
        key = (fi, is_yellow, cx0, cy0, cx1, cy1)
        cached = roi_cache.get(key)
        if cached is None:
            cached = _detect_roi_boxes(_get(fi), center_box, is_yellow, W, s_scale, band[0], band[1])
            roi_cache[key] = cached
        return cached

    probe_idx = sorted(
        set(range(min(n, 6)))
        | set(range(max(0, n - 6), n))
        | set(range(0, n, max(1, min(5, n // 8))))
    )

    tracks: dict[int, dict[int, tuple[int, int]]] = {}
    for bi, (kind, orig_box, b_box, _, _, _) in enumerate(bubbles):
        ox0, oy0, ox1, oy1 = orig_box
        ocx, ocy = (ox0 + ox1) / 2.0, (oy0 + oy1) / 2.0
        if kind == "dialog":
            is_yellow, band = False, (int(180 * s_scale), int(575 * s_scale))
        else:
            y_band = (int(160 * s_scale), int(715 * s_scale))
            is_yellow = any(
                _match_tracked_box(
                    _roi_boxes(orig_frames[k], orig_box, True, y_band),
                    orig_box, orig_box, W, s_scale,
                ) is not None
                for k in (n // 2, n // 4, (3 * n) // 4)
            )
            band = (int((160 if is_yellow else 565) * s_scale), int(715 * s_scale))

        # Probe edges + sparse interior to detect movement before scanning every frame.
        anchor_pos, anchor_box, best_anchor_d = n // 2, orig_box, 1e18
        moved = False
        for pi in probe_idx:
            cands = _roi_boxes(orig_frames[pi], orig_box, is_yellow, band)
            m = _match_tracked_box(cands, orig_box, orig_box, W, s_scale)
            if m is None:
                continue
            mcx, mcy = (m[0] + m[2]) / 2.0, (m[1] + m[3]) / 2.0
            d = abs(mcx - ocx) + abs(mcy - ocy)
            if d < best_anchor_d:
                best_anchor_d, anchor_pos, anchor_box = d, pi, m
            rdx = _rigid_shift(m[0] - ox0, m[2] - ox1)
            rdy = _rigid_shift(m[1] - oy0, m[3] - oy1)
            if abs(rdx) > move_thr or abs(rdy) > move_thr:
                moved = True
        if not moved:
            continue

        seq: list[tuple[int, int, int, int] | None] = [None] * n
        seq[anchor_pos] = anchor_box
        prev = anchor_box
        for i in range(anchor_pos + 1, n):
            cands = _roi_boxes(orig_frames[i], prev, is_yellow, band)
            m = _match_tracked_box(cands, prev, orig_box, W, s_scale)
            if m is not None:
                seq[i] = m
                prev = m
        prev = anchor_box
        for i in range(anchor_pos - 1, -1, -1):
            cands = _roi_boxes(orig_frames[i], prev, is_yellow, band)
            m = _match_tracked_box(cands, prev, orig_box, W, s_scale)
            if m is not None:
                seq[i] = m
                prev = m

        filled = _fill_track_gaps(seq, orig_box)
        raw_dx, raw_dy = [], []
        bw = b_box[2] - b_box[0]
        for fx0, fy0, fx1, fy1 in filled:
            dx = _rigid_shift(fx0 - ox0, fx1 - ox1)
            dy = _rigid_shift(fy0 - oy0, fy1 - oy1)
            if dx != 0 and (fx1 - fx0) + 2 * req_pad <= bw:
                if b_box[0] + dx > fx0 - req_pad:
                    dx = int(fx0 - req_pad - b_box[0])
                if b_box[2] + dx < fx1 + req_pad:
                    dx = int(fx1 + req_pad - b_box[2])
            raw_dx.append(dx)
            raw_dy.append(dy)

        min_y = (title_box[3] + 2) if title_box else 0
        if kind == "dialog" and lyric_floor > 0 and b_box[1] >= lyric_floor:
            min_y = max(min_y, lyric_floor)
        offsets: dict[int, tuple[int, int]] = {}
        max_disp = 0
        for i, fi in enumerate(orig_frames):
            lo, hi = max(0, i - 1), min(n, i + 2)
            sdx = sorted(raw_dx[lo:hi])[(hi - lo) // 2]
            sdy = sorted(raw_dy[lo:hi])[(hi - lo) // 2]
            sdx = max(-b_box[0], min((W - 1) - b_box[2], sdx))
            sdy = max(min_y - b_box[1], min((H - 1) - b_box[3], sdy))
            max_disp = max(max_disp, abs(sdx), abs(sdy))
            offsets[fi] = (sdx, sdy)
        if max_disp > move_thr:
            tracks[bi] = offsets
    return tracks