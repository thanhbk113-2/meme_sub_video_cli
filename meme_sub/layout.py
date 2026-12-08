"""Bubble wrapping, safe placement, overlap resolution, and pre-render checks."""
import os
from PIL import Image, ImageDraw, ImageFont


_FONTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts")


def _font_path(name: str) -> str:
    repo_p = os.path.join(_FONTS_DIR, name)
    if os.path.isfile(repo_p):
        return repo_p
    sys_p = os.path.join(r"C:\Windows\Fonts", name)
    usr_p = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts", name)
    return sys_p if os.path.isfile(sys_p) or not os.path.isfile(usr_p) else usr_p


FONT_TITLE = _font_path("Inter-ExtraBold.otf")
FONT_DIALOG = _font_path("Inter-Medium.otf")
FONT_UI_BOLD = _font_path("Inter-Bold.otf")


def wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_w: int, max_lines: int = 3) -> str:
    if "\n" in text:
        return text
    words = text.split()
    if len(words) <= 1:
        return text
    bb_full = draw.textbbox((0, 0), text, font=font)
    if (bb_full[2] - bb_full[0]) <= max_w:
        return text
    lines, cur = [], ""
    for w in words:
        cand = f"{cur} {w}".strip()
        bb = draw.textbbox((0, 0), cand, font=font)
        if (bb[2] - bb[0]) <= max_w or not cur:
            cur = cand
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines - 1] + [" ".join(lines[max_lines - 1:])]
    return "\n".join(lines)


def measure_multiline(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, line_gap: int = 4):
    lines = text.split("\n")
    ws, hs = [], []
    for ln in lines:
        bb = draw.textbbox((0, 0), ln, font=font)
        ws.append(bb[2] - bb[0])
        hs.append(bb[3] - bb[1])
    lh = max(hs) if hs else 20
    total_h = lh * len(lines) + line_gap * max(0, len(lines) - 1)
    return (max(ws) if ws else 0), total_h, lh, lines


def compute_bubble_box(
    draw: ImageDraw.ImageDraw,
    kind: str,
    orig: tuple[int, int, int, int],
    text: str,
    font: ImageFont.FreeTypeFont,
    W: int,
    H: int,
    s_scale: float,
) -> tuple[int, int, int, int]:
    ox0, oy0, ox1, oy1 = orig
    tw, th, _, _ = measure_multiline(draw, text, font, max(2, int(round(4 * s_scale))))
    pad_x = int(round((14 if kind in ("dialog", "title") else 12) * s_scale))
    pad_y = int(round((9 if kind in ("dialog", "title") else 6) * s_scale))
    min_margin = max(6, int(round(14 * s_scale)))  # >= 7px per side on orig at 720p
    req_w = max(tw + 2 * pad_x, (ox1 - ox0) + min_margin)
    req_h = max(th + 2 * pad_y, (oy1 - oy0) + min_margin)
    cx, cy = (ox0 + ox1) / 2.0, (oy0 + oy1) / 2.0
    bx0 = round(cx - req_w / 2.0)
    bx1 = bx0 + round(req_w)
    by0 = round(cy - req_h / 2.0)
    by1 = by0 + round(req_h)

    edge = max(2, int(round(4 * s_scale))) if kind == "title" else max(4, int(round(8 * s_scale)))
    req_pad = max(3, int(round(6 * s_scale)))
    bx0, by0, bx1, by1 = int(bx0), int(by0), int(bx1), int(by1)
    lim_l = min(edge, max(0, ox0 - req_pad))
    lim_r = max(W - edge, min(W - 1, ox1 + req_pad))
    lim_t = min(edge, max(0, oy0 - req_pad))
    lim_b = max(H - edge, min(H - 1, oy1 + req_pad))
    if kind == "dialog":
        pt = min(req_pad, oy0)
        lim_t = max(lim_t, min(int(165 * s_scale), max(0, oy0 - pt)))
    if bx0 < lim_l:
        shift = min(lim_l - bx0, max(0, (ox0 - req_pad) - bx0))
        bx0 += shift; bx1 += shift
    if bx1 > lim_r:
        shift = min(bx1 - lim_r, max(0, bx1 - (ox1 + req_pad)))
        bx0 -= shift; bx1 -= shift
    if by0 < lim_t:
        shift = min(lim_t - by0, max(0, (oy0 - req_pad) - by0), max(0, lim_b - by1))
        by0 += shift; by1 += shift
    if by1 > lim_b:
        shift = min(by1 - lim_b, max(0, by1 - (oy1 + req_pad)))
        by0 -= shift; by1 -= shift
    if kind == "title":
        # Expand both sides around the frame center without uncovering the original title.
        bx0 = max(0, min(bx0, (W - 1) - bx1))
        bx1 = (W - 1) - bx0
    return (max(0, bx0), max(0, by0), min(W - 1, bx1), min(H - 1, by1))


def _overlaps(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def _overlap_area(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> int:
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return ix * iy


def _core_box(box: tuple[int, int, int, int], s_scale: float) -> tuple[int, int, int, int]:
    """Shrink outer bubble padding so minor edge grazing does not flag as text collision."""
    ix = min(max(2, int(round(9 * s_scale))), max(0, (box[2] - box[0]) // 5))
    iy = min(max(2, int(round(6 * s_scale))), max(0, (box[3] - box[1]) // 5))
    return (box[0] + ix, box[1] + iy, box[2] - ix, box[3] - iy)


def _nudge_vertical_overlaps(
    built: list,
    W: int,
    H: int,
    s_scale: float,
    title_box: tuple[int, int, int, int] | None = None,
) -> None:
    req_pad = max(3, int(round(6 * s_scale)))
    edge = max(4, int(round(8 * s_scale)))
    lyric_floor = int(165 * s_scale)
    gap = max(2, int(round(2 * s_scale)))

    def _y_slack(item) -> tuple[int, int]:
        kind, (ox0, oy0, ox1, oy1), (bx0, by0, bx1, by1), _, _, _ = item
        pt, pb = min(req_pad, oy0), min(req_pad, (H - 1) - oy1)
        et = lyric_floor if kind == "dialog" else min(edge, max(0, oy0 - pt))
        eb = max(H - edge, min(H - 1, oy1 + pb))
        up = max(0, min(by1 - (oy1 + pb), by0 - et))
        dn = max(0, min((oy0 - pt) - by0, eb - by1))
        return up, dn

    if title_box is not None and (title_box[2] - title_box[0]) > 4 and (title_box[3] - title_box[1]) > 4:
        for i in range(len(built)):
            b = built[i][2]
            if _overlaps(title_box, b):
                need = (title_box[3] - b[1]) + gap
                _, dn = _y_slack(built[i])
                mv = min(need, dn)
                if mv > 0:
                    built[i] = (*built[i][:2], (b[0], b[1] + mv, b[2], b[3] + mv), *built[i][3:])

    for i in range(len(built)):
        for j in range(i + 1, len(built)):
            ba, bb = built[i][2], built[j][2]
            if not _overlaps(ba, bb):
                continue
            hi, lo = (i, j) if (ba[1] + ba[3]) <= (bb[1] + bb[3]) else (j, i)
            b_hi, b_lo = built[hi][2], built[lo][2]
            need = (b_hi[3] - b_lo[1]) + gap
            up_hi, _ = _y_slack(built[hi])
            _, dn_lo = _y_slack(built[lo])
            mv_hi = min(need, up_hi)
            mv_lo = min(need - mv_hi, dn_lo)
            if mv_hi > 0:
                built[hi] = (*built[hi][:2], (b_hi[0], b_hi[1] - mv_hi, b_hi[2], b_hi[3] - mv_hi), *built[hi][3:])
            if mv_lo > 0:
                built[lo] = (*built[lo][:2], (b_lo[0], b_lo[1] + mv_lo, b_lo[2], b_lo[3] + mv_lo), *built[lo][3:])
            if _overlaps(built[i][2], built[j][2]):
                left, right = (i, j) if built[i][1][0] <= built[j][1][0] else (j, i)
                lb, rb = built[left][2], built[right][2]
                lo_orig, ro_orig = built[left][1], built[right][1]
                need_x = lb[2] - rb[0] + gap
                move_l = min(need_x, max(0, min(lb[2] - lo_orig[2] - req_pad, lb[0] - edge)))
                move_r = min(need_x - move_l, max(0, min(ro_orig[0] - req_pad - rb[0], W - edge - rb[2])))
                built[left] = (*built[left][:2], (lb[0] - move_l, lb[1], lb[2] - move_l, lb[3]), *built[left][3:])
                built[right] = (*built[right][:2], (rb[0] + move_r, rb[1], rb[2] + move_r, rb[3]), *built[right][3:])


def layout_segment(
    draw: ImageDraw.ImageDraw,
    items: list[tuple[str, tuple[int, int, int, int], str, str | None]],
    W: int,
    H: int,
    s_scale: float,
    title_box: tuple[int, int, int, int] | None = None,
) -> list[tuple[str, tuple[int, int, int, int], tuple[int, int, int, int], str, ImageFont.FreeTypeFont, str | None]]:
    """Lay out all bubbles in one sub-segment, wrapping & shrinking 26->16px + nudging to minimize overlaps."""
    best_built = []
    best_score = None
    has_title = title_box is not None and (title_box[2] - title_box[0]) > 4 and (title_box[3] - title_box[1]) > 4
    for dlg_pt, lbl_pt in ((26, 24), (24, 22), (22, 20), (20, 18), (18, 16)):
        f_dlg = ImageFont.truetype(FONT_DIALOG, max(12, int(round(dlg_pt * s_scale))))
        f_lbl = ImageFont.truetype(FONT_UI_BOLD, max(12, int(round(lbl_pt * s_scale))))
        for w_factor in (1.0, 0.82, 0.68):
            built = []
            for kind, orig, text, role in items:
                font = f_dlg if kind == "dialog" else f_lbl
                base_w = max(orig[2] - orig[0], int(220 * s_scale))
                max_w = max(int(130 * s_scale), int(round(base_w * w_factor)))
                txt = wrap_text(draw, text, font, max_w=max_w, max_lines=3) if kind == "dialog" else text
                box = compute_bubble_box(draw, kind, orig, txt, font, W, H, s_scale)
                built.append((kind, orig, box, txt, font, role))
            _nudge_vertical_overlaps(built, W, H, s_scale, title_box=title_box if has_title else None)
            boxes = [b[2] for b in built]
            area = sum(
                _overlap_area(boxes[i], boxes[j])
                for i in range(len(boxes)) for j in range(i + 1, len(boxes))
            )
            if has_title:
                area += sum(_overlap_area(title_box, b) for b in boxes)
            if area == 0:
                return built
            core_area = sum(
                _overlap_area(_core_box(boxes[i], s_scale), _core_box(boxes[j], s_scale))
                for i in range(len(boxes)) for j in range(i + 1, len(boxes))
            )
            if has_title:
                t_core = _core_box(title_box, s_scale)
                core_area += sum(_overlap_area(t_core, _core_box(b, s_scale)) for b in boxes)
            score = (core_area, area, -dlg_pt, -w_factor)
            if best_score is None or score < best_score:
                best_score = score
                best_built = built
    return best_built


def _assert_box_bounds(
    box: tuple[int, int, int, int],
    orig: tuple[int, int, int, int],
    req_pad: int,
    edge: int,
    W: int,
    H: int,
    ctx: str,
    centered: bool = False,
) -> None:
    ox0, oy0, ox1, oy1 = orig
    bx0, by0, bx1, by1 = box
    pl, pt = min(req_pad, ox0), min(req_pad, oy0)
    pr, pb = min(req_pad, (W - 1) - ox1), min(req_pad, (H - 1) - oy1)
    assert bx0 <= ox0 - pl and by0 <= oy0 - pt and bx1 >= ox1 + pr and by1 >= oy1 + pb, (
        f"{ctx}: box {box} missing >= {req_pad}px margin around {orig}"
    )
    el, et = min(edge, max(0, ox0 - pl)), min(edge, max(0, oy0 - pt))
    er, eb = max(W - edge, min(W - 1, ox1 + pr)), max(H - edge, min(H - 1, oy1 + pb))
    if centered:
        el = min(el, (W - 1) - er)
        er = (W - 1) - el
    assert bx0 >= el and by0 >= et and bx1 <= er and by1 <= eb, (
        f"{ctx}: box {box} exceeds {edge}px safe frame margin"
    )


def fit_text_in_box(
    draw: ImageDraw.ImageDraw,
    text: str,
    box: tuple[int, int, int, int],
    font_path: str,
    start_pt: int,
    min_pt: int,
    pad_x: int,
    pad_y: int,
    s_scale: float,
    max_lines: int = 4,
    allow_wrap: bool = True,
) -> tuple[str, ImageFont.FreeTypeFont]:
    """Wrap and shrink font from start_pt down to min_pt so text fits inside user-adjusted box."""
    max_tw = max(16, (box[2] - box[0]) - 2 * pad_x)
    max_th = max(12, (box[3] - box[1]) - 2 * pad_y)
    gap = max(2, int(round(4 * s_scale)))
    sizes = [pt for pt in (start_pt, 34, 26, 24, 22, 20, 19, 18, 16, 14, min_pt) if min_pt <= pt <= start_pt]
    sizes = list(dict.fromkeys(sizes)) or [min_pt]
    best = (text, ImageFont.truetype(font_path, max(10, int(round(sizes[-1] * s_scale)))))
    for pt in sizes:
        font = ImageFont.truetype(font_path, max(10, int(round(pt * s_scale))))
        cand = wrap_text(draw, text, font, max_w=max_tw, max_lines=max_lines) if allow_wrap else text
        tw, th, _, _ = measure_multiline(draw, cand, font, gap)
        best = (cand, font)
        if tw <= max_tw and th <= max_th:
            return best
    return best


def verify_layout(
    title_orig: tuple[int, int, int, int],
    title_box: tuple[int, int, int, int],
    seg_layouts: list[tuple[int, int, int, list]],
    W: int,
    H: int,
    s_scale: float,
    skip_title: bool = False,
    skip_bubbles: set[tuple[int, int]] | None = None,
    check_lyric_band: bool = True,
    strict_overlap: bool = False,
) -> None:
    req_pad = max(3, int(round(6 * s_scale)))
    title_edge = max(2, int(round(4 * s_scale)))
    edge = max(4, int(round(8 * s_scale)))
    lyric_floor = int(165 * s_scale)
    if skip_title:
        assert 0 <= title_box[0] < title_box[2] < W and 0 <= title_box[1] < title_box[3] < H, (
            f"Title: box {title_box} out of frame {W}x{H}"
        )
    else:
        _assert_box_bounds(title_box, title_orig, req_pad, title_edge, W, H, "Title", centered=True)

    skipped = skip_bubbles or set()
    for seg_i, (s, e, _, bubbles) in enumerate(seg_layouts):
        boxes = [title_box] + [b[2] for b in bubbles]
        overridden = [skip_title] + [(seg_i, bi) in skipped for bi in range(len(bubbles))]
        for bi, (kind, orig, box, text, _, _) in enumerate(bubbles):
            bx0, by0, bx1, by1 = box
            if (seg_i, bi) in skipped:
                assert 0 <= bx0 < bx1 < W and 0 <= by0 < by1 < H, (
                    f"Frames {s}-{e} '{text}': box {box} out of frame {W}x{H}"
                )
                continue
            _assert_box_bounds(box, orig, req_pad, edge, W, H, f"Frames {s}-{e} '{text}'")
            if kind == "dialog":
                assert len(text.split("\n")) <= 3, f"Frames {s}-{e} '{text}' exceeds 3 lines"
                if check_lyric_band and by0 < lyric_floor:
                    msg = f"Frames {s}-{e} '{text}' encroaches lyric band y<{lyric_floor}"
                    if strict_overlap:
                        raise AssertionError(msg)
                    print(f"[WARN] {msg}", flush=True)
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                if overridden[i] or overridden[j]:
                    continue
                if _overlaps(_core_box(boxes[i], s_scale), _core_box(boxes[j], s_scale)):
                    msg = f"Frames {s}-{e} bubble overlap: {boxes[i]} vs {boxes[j]}"
                    if strict_overlap:
                        raise AssertionError(msg)
                    print(f"[WARN] {msg}", flush=True)  