"""Bubble wrapping, safe placement, overlap resolution, and mandatory pre-render asserts."""
from PIL import Image, ImageDraw, ImageFont

FONT_UI_BOLD = r"C:\Windows\Fonts\segoeuib.ttf"


def wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_w: int, max_lines: int = 3) -> str:
    if "\n" in text:
        return text
    words = text.split()
    if len(words) <= 1:
        return text
    # Try 1, 2, ... up to max_lines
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
        # Merge tail onto last allowed line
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
    min_margin = max(12, int(round(14 * s_scale)))  # >= 7px per side on orig
    req_w = max(tw + 2 * pad_x, (ox1 - ox0) + min_margin)
    req_h = max(th + 2 * pad_y, (oy1 - oy0) + min_margin)
    cx, cy = (ox0 + ox1) / 2.0, (oy0 + oy1) / 2.0
    bx0 = round(cx - req_w / 2.0)
    bx1 = bx0 + round(req_w)
    by0 = round(cy - req_h / 2.0)
    by1 = by0 + round(req_h)

    edge = max(2, int(round((4 if kind == "title" else 8) * s_scale)))
    req_pad = max(6, int(round(6 * s_scale)))
    if bx0 < edge:
        shift = min(edge - bx0, (ox0 - req_pad) - bx0)
        if shift > 0:
            bx0 += shift; bx1 += shift
    if bx1 > W - edge:
        shift = min(bx1 - (W - edge), bx1 - (ox1 + req_pad))
        if shift > 0:
            bx0 -= shift; bx1 -= shift
    if by0 < edge:
        shift = min(edge - by0, (oy0 - req_pad) - by0)
        if shift > 0:
            by0 += shift; by1 += shift
    if by1 > H - edge:
        shift = min(by1 - (H - edge), by1 - (oy1 + req_pad))
        if shift > 0:
            by0 -= shift; by1 -= shift
    return (int(bx0), int(by0), int(bx1), int(by1))


def _overlaps(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def layout_segment(
    draw: ImageDraw.ImageDraw,
    items: list[tuple[str, tuple[int, int, int, int], str, str | None]],
    W: int,
    H: int,
    s_scale: float,
) -> list[tuple[str, tuple[int, int, int, int], tuple[int, int, int, int], str, ImageFont.FreeTypeFont, str | None]]:
    """Lay out all bubbles in one sub-segment, wrapping & shrinking 22->19px if needed to avoid overlaps."""
    for font_pt in (22, 20, 19):
        f_dlg = ImageFont.truetype(FONT_UI_BOLD, max(12, int(round(font_pt * s_scale))))
        f_lbl = ImageFont.truetype(FONT_UI_BOLD, max(12, int(round(22 * s_scale))))
        built = []
        for kind, orig, text, role in items:
            font = f_dlg if kind == "dialog" else f_lbl
            max_w = max(orig[2] - orig[0] + int(30 * s_scale), int(220 * s_scale))
            txt = wrap_text(draw, text, font, max_w=max_w, max_lines=3) if kind == "dialog" else text
            box = compute_bubble_box(draw, kind, orig, txt, font, W, H, s_scale)
            built.append((kind, orig, box, txt, font, role))
        boxes = [b[2] for b in built]
        if not any(_overlaps(boxes[i], boxes[j]) for i in range(len(boxes)) for j in range(i + 1, len(boxes))):
            return built
    return built


def verify_layout(
    title_orig: tuple[int, int, int, int],
    title_box: tuple[int, int, int, int],
    seg_layouts: list[tuple[int, int, int, list]],
    W: int,
    H: int,
    s_scale: float,
) -> None:
    req_pad = max(6, int(round(6 * s_scale)))
    edge = max(4, int(round(8 * s_scale)))
    lyric_floor = int(165 * s_scale)
    assert title_box[0] <= title_orig[0] - req_pad and title_box[1] <= title_orig[1] - req_pad
    assert title_box[2] >= title_orig[2] + req_pad and title_box[3] >= title_orig[3] + req_pad

    for s, e, _, bubbles in seg_layouts:
        boxes = [title_box] + [b[2] for b in bubbles]
        for kind, orig, box, text, _, _ in bubbles:
            ox0, oy0, ox1, oy1 = orig
            bx0, by0, bx1, by1 = box
            assert bx0 <= ox0 - req_pad and by0 <= oy0 - req_pad and bx1 >= ox1 + req_pad and by1 >= oy1 + req_pad, (
                f"Frames {s}-{e} '{text}': box {box} missing >= {req_pad}px margin around {orig}"
            )
            assert bx0 >= edge and by0 >= edge and bx1 <= W - edge and by1 <= H - edge, (
                f"Frames {s}-{e} '{text}': box {box} exceeds {edge}px safe frame margin"
            )
            if kind == "dialog":
                assert len(text.split("\n")) <= 3, f"Frames {s}-{e} '{text}' exceeds 3 lines"
                assert by0 >= lyric_floor, f"Frames {s}-{e} '{text}' encroaches lyric band y<{lyric_floor}"
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                assert not _overlaps(boxes[i], boxes[j]), f"Frames {s}-{e} bubble overlap: {boxes[i]} vs {boxes[j]}"
