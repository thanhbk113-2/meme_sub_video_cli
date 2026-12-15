"""Step A/B/D rendering: bubbles, neon wipe+fade lyrics, and 1:1 clean/full/black/crop canvas."""
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from .layout import measure_multiline

FONT_UI_BOLD = r"C:\Windows\Fonts\segoeuib.ttf"
FONT_LYRIC_VI = r"C:\Windows\Fonts\arialbd.ttf"
FONT_LYRIC_ZH = r"C:\Windows\Fonts\simhei.ttf"

VN_REQUIRED = "ÁÀẢÃẠĂẮẰẲẴẶÂẤẦẨẪẬĐÉÈẺẼẸÊẾỀỂỄỆÍÌỈĨỊÓÒỎÕỌÔỐỒỔỖỘƠỚỜỞỠỢÚÙỦŨỤƯỨỪỬỮỰÝỲỶỸỴ"

BLUR_PRESETS = {
    "light": (15.0, -0.04),
    "medium": (30.0, -0.08),
    "strong": (50.0, -0.10),
    "very_strong": (80.0, -0.12),
}


def validate_vn_font(font_path: str, size: int = 26) -> None:
    f = ImageFont.truetype(font_path, size)
    def _arr(ch: str) -> np.ndarray:
        im = Image.new("L", (40, 40), 0)
        ImageDraw.Draw(im).text((4, 4), ch, font=f, fill=255)
        return np.array(im)
    missing_ref = _arr("\uffff")
    bad = [ch for ch in VN_REQUIRED if np.array_equal(_arr(ch), missing_ref)]
    if bad:
        raise ValueError(f"Font {font_path} missing Vietnamese glyphs: {''.join(bad)}")


def draw_bubble(
    layer: Image.Image,
    box: tuple[int, int, int, int],
    text: str,
    font: ImageFont.FreeTypeFont,
    bg_rgba: tuple[int, int, int, int],
    text_rgba: tuple[int, int, int, int],
    s_scale: float,
    radius: int = 14,
) -> None:
    W, H = layer.size
    x0, y0, x1, y1 = box
    r = max(6, int(round(radius * s_scale)))
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh)
    off = max(1, int(round(2 * s_scale)))
    sd.rounded_rectangle([x0 + off, y0 + off + 1, x1 + off, y1 + off + 1], radius=r, fill=(0, 0, 0, 75))
    sh = sh.filter(ImageFilter.GaussianBlur(max(1.5, 3.0 * s_scale)))
    layer.alpha_composite(sh)

    d = ImageDraw.Draw(layer)
    d.rounded_rectangle([x0, y0, x1, y1], radius=r, fill=bg_rgba)
    gap = max(2, int(round(4 * s_scale)))
    _, th, lh, lines = measure_multiline(d, text, font, gap)
    cy = (y0 + y1 - th) / 2.0 - max(1, int(round(2 * s_scale)))
    cx = (x0 + x1) / 2.0
    for idx, ln in enumerate(lines):
        bb = d.textbbox((0, 0), ln, font=font)
        lw = bb[2] - bb[0]
        d.text((cx - lw / 2.0, cy + idx * (lh + gap)), ln, font=font, fill=text_rgba)


def _draw_bubble_item(layer: Image.Image, item: tuple, s_scale: float) -> None:
    kind, _, box, text, font, _ = item
    bg = (255, 255, 255, 255) if kind == "dialog" else (255, 214, 10, 255)
    rad = 14 if kind == "dialog" else 12
    draw_bubble(layer, box, text, font, bg, (15, 15, 15, 255), s_scale, radius=rad)


def render_static_overlay(
    W: int,
    H: int,
    title_box: tuple[int, int, int, int],
    title_text: str,
    title_font: ImageFont.FreeTypeFont,
    bubbles: list,
    s_scale: float,
) -> Image.Image:
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw_bubble(layer, title_box, title_text, title_font, (255, 214, 10, 255), (15, 15, 15, 255), s_scale, radius=14)
    for item in bubbles:
        _draw_bubble_item(layer, item, s_scale)
    return layer


def render_bubble_overlay(W: int, H: int, bubble: tuple, s_scale: float) -> Image.Image:
    """Render a single bubble into an RGBA layer for per-frame offset blending."""
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    _draw_bubble_item(layer, bubble, s_scale)
    return layer


def build_lyric_sprite(
    W: int,
    zh: str,
    vi: str,
    f_zh: ImageFont.FreeTypeFont,
    f_vi: ImageFont.FreeTypeFont,
    lyric_style: str,
    s_scale: float,
) -> tuple[Image.Image, int, int]:
    strip_h = max(60, int(round(110 * s_scale)))
    glow_img = Image.new("RGBA", (W, strip_h), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow_img)
    zh_txt = zh if (lyric_style == "zh_vi" and zh) else ""
    zh_w = 0
    if zh_txt:
        zbb = gd.textbbox((0, 0), zh_txt, font=f_zh)
        zh_w = zbb[2] - zbb[0]
    vbb = gd.textbbox((0, 0), vi, font=f_vi)
    vi_w = vbb[2] - vbb[0]

    zh_x, zh_y = (W - zh_w) / 2.0, int(round(6 * s_scale))
    vi_x, vi_y = (W - vi_w) / 2.0, int(round((34 if zh_txt else 16) * s_scale))

    if zh_txt:
        gd.text((zh_x, zh_y), zh_txt, font=f_zh, fill=(255, 45, 145, 220))
    gd.text((vi_x, vi_y), vi, font=f_vi, fill=(255, 25, 130, 255), stroke_width=max(2, int(round(4 * s_scale))), stroke_fill=(255, 30, 135, 230))
    glow_blur = glow_img.filter(ImageFilter.GaussianBlur(max(3.0, 7.0 * s_scale)))

    fg = Image.new("RGBA", (W, strip_h), (0, 0, 0, 0))
    fd = ImageDraw.Draw(fg)
    if zh_txt:
        fd.text((zh_x + 1, zh_y + 1), zh_txt, font=f_zh, fill=(20, 0, 15, 150))
    fd.text((vi_x + 2, vi_y + 2), vi, font=f_vi, fill=(20, 0, 15, 170))
    if zh_txt:
        fd.text((zh_x, zh_y), zh_txt, font=f_zh, fill=(255, 220, 235, 255), stroke_width=1, stroke_fill=(255, 120, 180, 220))
    fd.text((vi_x, vi_y), vi, font=f_vi, fill=(255, 245, 250, 255), stroke_width=max(1, int(round(2 * s_scale))), stroke_fill=(255, 65, 155, 255))

    comp = Image.alpha_composite(glow_blur, fg)
    xs = [vi_x, vi_x + vi_w] + ([zh_x, zh_x + zh_w] if zh_txt else [])
    return comp, max(0, int(min(xs)) - 20), min(W, int(max(xs)) + 20)


def apply_lyric_wipe_fade(sprite: Image.Image, x_min: int, x_max: int, W: int, t: float, t0: float, t1: float) -> Image.Image:
    dur = max(0.05, t1 - t0)
    fade = min(1.0, (t - t0) / 0.14, (t1 - t) / 0.14)
    wipe = min(1.0, (t - t0) / min(0.45, dur * 0.45))
    cut_x = x_min + (x_max - x_min) * wipe
    arr = np.array(sprite)
    xs = np.arange(W, dtype=np.float32)
    mask = np.clip((cut_x + 14.0 - xs) / 14.0, 0.0, 1.0) * max(0.0, fade)
    arr[:, :, 3] = (arr[:, :, 3].astype(np.float32) * mask[None, :]).astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


def rgba_to_layer(img: Image.Image) -> dict | None:
    """Crop an RGBA image to its visible bbox and precompute BGR + alpha for numpy blending."""
    arr = np.asarray(img).astype(np.float32)
    ys, xs = np.nonzero(arr[:, :, 3])
    if not len(ys):
        return None
    y0, y1, x0, x1 = int(ys.min()), int(ys.max()) + 1, int(xs.min()), int(xs.max()) + 1
    crop = arr[y0:y1, x0:x1]
    return {
        "rgb": crop[:, :, 2::-1].copy(),
        "alpha": crop[:, :, 3] / 255.0,
        "box": (x0, y0, x1, y1),
    }


def blend_layer(frame_bgr: np.ndarray, layer: dict, alpha: np.ndarray | None = None, dy: int = 0, dx: int = 0) -> None:
    """Alpha-blend a precomputed layer into a BGR frame in place, bbox only."""
    if layer is None:
        return
    x0, y0, x1, y1 = layer["box"]
    x0 += dx
    x1 += dx
    y0 += dy
    y1 += dy
    H, W = frame_bgr.shape[:2]
    x0, x1 = max(0, x0), min(W, x1)
    y0, y1 = max(0, y0), min(H, y1)
    if x0 >= x1 or y0 >= y1:
        return
    bx0, by0 = layer["box"][0], layer["box"][1]
    ry0, ry1, rx0, rx1 = y0 - by0 - dy, y1 - by0 - dy, x0 - bx0 - dx, x1 - bx0 - dx
    a = (layer["alpha"] if alpha is None else alpha)[ry0:ry1, rx0:rx1]
    a3 = a[:, :, None]
    roi = frame_bgr[y0:y1, x0:x1].astype(np.float32)
    roi *= 1.0 - a3
    roi += layer["rgb"][ry0:ry1, rx0:rx1] * a3
    frame_bgr[y0:y1, x0:x1] = np.clip(roi, 0, 255).astype(np.uint8)


def wipe_alpha(layer: dict, x_min: int, x_max: int, t: float, t0: float, t1: float) -> np.ndarray:
    """Vectorised wipe+fade alpha for one lyric layer at time t."""
    dur = max(0.05, t1 - t0)
    fade = min(1.0, (t - t0) / 0.14, (t1 - t) / 0.14)
    wipe = min(1.0, (t - t0) / min(0.45, dur * 0.45))
    cut_x = x_min + (x_max - x_min) * wipe
    x0 = layer["box"][0]
    xs = np.arange(x0, x0 + layer["alpha"].shape[1], dtype=np.float32)
    mask = np.clip((cut_x + 14.0 - xs) / 14.0, 0.0, 1.0)
    return layer["alpha"] * mask[None, :] * max(0.0, fade)


def apply_1x1_canvas(
    fg_bgr: np.ndarray,
    clean_bgr: np.ndarray,
    pad_mode: str,
    blur_level: str,
    target_size: int,
    s_scale: float,
) -> np.ndarray:
    H, W = fg_bgr.shape[:2]
    S = target_size + (target_size % 2)
    if pad_mode == "crop":
        side = min(W, H)
        x0, y0 = (W - side) // 2, (H - side) // 2
        cropped = fg_bgr[y0:y0 + side, x0:x0 + side]
        return cv2.resize(cropped, (S, S), interpolation=cv2.INTER_LANCZOS4) if side != S else cropped

    # Fit fg preserving aspect ratio inside SxS
    scale = min(S / W, S / H)
    fw = int(round(W * scale)) & ~1
    fh = int(round(H * scale)) & ~1
    fg_rs = fg_bgr if (fw == W and fh == H) else cv2.resize(fg_bgr, (fw, fh), interpolation=cv2.INTER_LANCZOS4)
    ox, oy = (S - fw) // 2, (S - fh) // 2

    if pad_mode == "black":
        canvas = np.zeros((S, S, 3), dtype=np.uint8)
        canvas[oy:oy + fh, ox:ox + fw] = fg_rs
        return canvas

    src = clean_bgr.copy() if pad_mode == "blur_clean" else fg_bgr
    if pad_mode == "blur_clean":
        # Strip original yellow title (including tall banners past 74*s) before blur so top pad has zero yellow bleed.
        tcut = min(H // 2, int(round(74 * s_scale)))
        top_lim = min(H // 2, int(round(160 * s_scale)))
        top = src[:top_lim]
        B, G, R = top[:, :, 0].astype(int), top[:, :, 1].astype(int), top[:, :, 2].astype(int)
        yel_rows = np.where(((R > 165) & (G > 130) & (B < 105) & (R - B > 50)).sum(axis=1) >= max(20, int(W * 0.15)))[0]
        if len(yel_rows):
            tcut = max(tcut, min(H // 2, int(yel_rows.max()) + max(3, int(round(6 * s_scale)))))
        if tcut > 0:
            src[0:tcut, :] = src[2 * tcut - 1:tcut - 1:-1, :]

    cov = max(S / W, S / H)
    sigma_960, bright = BLUR_PRESETS[blur_level]
    sigma = sigma_960 * (S / 960.0)
    bs = max(64, int(round(S / (sigma / 4.0)))) if sigma > 6.0 else S
    if sigma > 6.0 and bs < S:
        # Blur at reduced resolution (sigma_small >= ~4) instead of running a huge full-res kernel.
        crop_w = min(W, max(1, int(round(S / cov))))
        crop_h = min(H, max(1, int(round(S / cov))))
        sx0, sy0 = (W - crop_w) // 2, (H - crop_h) // 2
        src_crop = src[sy0:sy0 + crop_h, sx0:sx0 + crop_w]
        interp = cv2.INTER_AREA if bs < min(crop_w, crop_h) else cv2.INTER_LINEAR
        bg_small = cv2.resize(src_crop, (bs, bs), interpolation=interp)
        bg_small = cv2.GaussianBlur(bg_small, (0, 0), sigma * (bs / S))
        bg_blur = cv2.resize(bg_small, (S, S), interpolation=cv2.INTER_LINEAR)
    else:
        cw, ch = int(round(W * cov)), int(round(H * cov))
        scaled = cv2.resize(src, (cw, ch), interpolation=cv2.INTER_CUBIC)
        cx0, cy0 = (cw - S) // 2, (ch - S) // 2
        bg_blur = cv2.GaussianBlur(scaled[cy0:cy0 + S, cx0:cx0 + S], (0, 0), sigma)
    lut = np.clip(np.arange(256, dtype=np.float32) + bright * 255.0, 0, 255).astype(np.uint8)
    canvas = lut[bg_blur]
    canvas[oy:oy + fh, ox:ox + fw] = fg_rs
    return canvas
