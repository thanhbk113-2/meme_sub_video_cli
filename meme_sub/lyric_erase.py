"""Step C: Erase old pink/blue-glow/white lyrics cleanly via clean-frame replacement or column interpolation."""
import cv2
import numpy as np
from .probe import read_frame


def _odd(v: float) -> int:
    k = max(3, int(round(v)))
    return k if k % 2 == 1 else k + 1


def _resolve_roi(W: int, H: int, s_scale: float, lyric_box: tuple[int, int, int, int] | None) -> tuple[int, int, int, int]:
    if lyric_box is not None:
        lx0, ly0, lx1, ly1 = lyric_box
        x0, y0 = max(0, min(W - 2, lx0)), max(0, min(H - 2, ly0))
        x1, y1 = max(x0 + 2, min(W, lx1)), max(y0 + 2, min(H, ly1))
        return x0, y0, x1, y1
    return int(W * 0.28), int(68 * s_scale), int(W * 0.72), min(H, int(172 * s_scale))


def lyric_mask(
    frame: np.ndarray,
    s_scale: float,
    lyric_box: tuple[int, int, int, int] | None = None,
) -> tuple[np.ndarray, int, int, int, int]:
    """Detect pink-glow and blue/cyan-glow + white-core lyrics inside ROI."""
    H, W = frame.shape[:2]
    x0, y0, x1, y1 = _resolve_roi(W, H, s_scale, lyric_box)
    k15 = _odd(15 * s_scale)
    k25 = _odd(25 * s_scale)
    pad = (k15 // 2) + (k25 // 2)
    sx0, sx1 = max(0, x0 - pad), min(W, x1 + pad)
    roi = frame[y0:y1, sx0:sx1]
    B, G, R = roi[:, :, 0].astype(np.int16), roi[:, :, 1].astype(np.int16), roi[:, :, 2].astype(np.int16)
    pink_soft = (R - G > 14) & (R > 95) & (B - G > 2)
    pink_neon = (R - G > 55) & (R > 150) & (B - G > 25)
    blue = (B - R > 25) & (B > 130) & (B - G > 5)
    white = (R > 215) & (G > 215) & (B > 215)

    near_glow = cv2.dilate((pink_soft | blue).astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k15, k15))) > 0
    txt_white = white & near_glow
    near_txt = cv2.dilate(txt_white.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k25, k25))) > 0
    txt_glow = (blue | pink_soft) & near_txt

    sub_mask = pink_neon | txt_white | txt_glow
    mask = np.zeros((y1 - y0, W), dtype=bool)
    mask[:, x0:x1] = sub_mask[:, x0 - sx0:x1 - sx0]
    return mask, x0, y0, x1, y1


def pink_mask(
    frame: np.ndarray,
    s_scale: float,
    lyric_box: tuple[int, int, int, int] | None = None,
) -> tuple[np.ndarray, int, int]:
    mask, _, y0, _, y1 = lyric_mask(frame, s_scale, lyric_box)
    return mask, y0, y1


def count_pink_pixels(
    frame: np.ndarray,
    s_scale: float,
    lyric_box: tuple[int, int, int, int] | None = None,
) -> int:
    H, W = frame.shape[:2]
    x0, y0, x1, y1 = _resolve_roi(W, H, s_scale, lyric_box)
    roi = frame[y0:y1, x0:x1]
    B, G, R = roi[:, :, 0].astype(np.int16), roi[:, :, 1].astype(np.int16), roi[:, :, 2].astype(np.int16)
    return int(((R - G > 16) & (R > 100) & (B - G > 3)).sum())


def count_lyric_pixels(
    frame: np.ndarray,
    s_scale: float,
    lyric_box: tuple[int, int, int, int] | None = None,
) -> int:
    mask, _, _, _, _ = lyric_mask(frame, s_scale, lyric_box)
    return int(mask.sum())


def _yellow_banner_masks(ctx: np.ndarray, s_scale: float) -> tuple[np.ndarray, np.ndarray]:
    """Detect top yellow title banner and a padded mask covering its dark/AA border."""
    h, w = ctx.shape[:2]
    B, G, R = ctx[:, :, 0].astype(np.int16), ctx[:, :, 1].astype(np.int16), ctx[:, :, 2].astype(np.int16)
    yel = (R > 155) & (G > 120) & (B < 115) & (R - B > 45)
    yel[min(h, int(155 * s_scale)):, :] = False
    yel_rows = yel.sum(axis=1) >= max(20, int(w * 0.12))
    yel[~yel_rows, :] = False
    if not yel.any():
        empty = np.zeros((h, w), dtype=bool)
        return empty, empty
    # Fill dark text holes inside the yellow banner so text strokes cannot bleed during inpaint.
    yel_solid = cv2.morphologyEx(
        yel.astype(np.uint8) * 255,
        cv2.MORPH_CLOSE,
        cv2.getStructuringElement(cv2.MORPH_RECT, (_odd(40 * s_scale), _odd(25 * s_scale))),
    ) > 0
    yel_pad = cv2.dilate(
        yel_solid.astype(np.uint8) * 255,
        cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (_odd(7 * s_scale), _odd(7 * s_scale))),
    ) > 0
    return yel_solid, yel_pad


def _inpaint_lyrics_ctx(
    frame: np.ndarray,
    mask_roi: np.ndarray,
    y0: int,
    y1: int,
    s_scale: float,
    seed: int = 1,
    protect_yellow: bool = True,
) -> np.ndarray:
    """Inpaint lyrics using expanded top/bottom scenery context while isolating any yellow banner."""
    H, W = frame.shape[:2]
    y_ctx1 = min(H, y1 + int(round(44 * s_scale)))
    ctx = frame[0:y_ctx1, :]
    m_base = np.zeros((y_ctx1, W), dtype=np.uint8)
    m_base[y0:y1, :] = mask_roi.astype(np.uint8) * 255
    k_dil = _odd(27 * s_scale)
    m_dil = cv2.dilate(m_base, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_dil, k_dil))) > 0

    if protect_yellow:
        yel_solid, yel_pad = _yellow_banner_masks(ctx, s_scale)
        m_tgt = m_dil & (~yel_solid)
        m_inp = (m_tgt | yel_pad).astype(np.uint8) * 255
    else:
        yel_solid = None
        m_tgt = m_dil
        m_inp = m_tgt.astype(np.uint8) * 255

    if not m_tgt.any():
        return frame.copy()

    inp = cv2.inpaint(ctx, m_inp, max(7, int(round(12 * s_scale))), cv2.INPAINT_TELEA).astype(np.float32)
    inp += np.random.default_rng(seed).normal(0, 1.0, inp.shape).astype(np.float32)
    soft = cv2.GaussianBlur(m_tgt.astype(np.float32), (0, 0), 2.5 * s_scale)[..., None]
    if yel_solid is not None:
        soft[yel_solid] = 0.0
    res = frame.copy()
    res[0:y_ctx1, :] = np.clip(ctx.astype(np.float32) * (1.0 - soft) + inp * soft, 0, 255).astype(np.uint8)
    return res


def _lyric_core_mask(roi: np.ndarray, mask: np.ndarray, s_scale: float) -> np.ndarray:
    k19 = _odd(19 * s_scale)
    dil_w = cv2.dilate(mask.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k19, k19))) > 0
    B, G, R = roi[:, :, 0].astype(np.int16), roi[:, :, 1].astype(np.int16), roi[:, :, 2].astype(np.int16)
    white = (np.minimum(np.minimum(B, G), R) > 215) & dil_w
    pink_soft = (R - G > 14) & (R > 95) & (B - G > 2) & dil_w
    return mask | white | pink_soft


def col_inpaint_box(img: np.ndarray, x0: int, y0: int, x1: int, y1: int) -> np.ndarray:
    H, _ = img.shape[:2]
    out = img.astype(np.float32).copy()
    T = out.copy()
    for x in range(x0, x1):
        top_c = out[max(0, y0 - 9):max(1, y0 - 3), x].mean(0)
        bot_c = out[min(H - 1, y1 + 3):min(H, y1 + 9), x].mean(0)
        for y in range(y0, y1):
            a = (y - y0) / max(1, y1 - y0 - 1)
            T[y, x] = top_c * (1.0 - a) + bot_c * a
    T_blur = cv2.GaussianBlur(T, (0, 0), sigmaX=9, sigmaY=1.5)
    patch = 0.4 * T + 0.6 * T_blur
    m = np.zeros(img.shape[:2], np.float32)
    m[y0:y1, x0:x1] = 1.0
    soft = cv2.GaussianBlur(m, (0, 0), 5.0)[..., None]
    return np.clip(out * (1.0 - soft) + patch * soft, 0, 255).astype(np.uint8)


def find_clean_refs(
    frames_dir: str,
    scenes: list[tuple[int, int]],
    s_scale: float,
    lyric_box: tuple[int, int, int, int] | None = None,
) -> dict[int, np.ndarray]:
    """Select cleanest frame per scene and remove residual lyrics if present."""
    refs = {}
    for si, (s, e) in enumerate(scenes):
        best_score, best_im = 1e18, None
        scan = range(s + 2, e - 1) if (e - s >= 10) else range(s, e + 1)
        for i in scan:
            im = read_frame(frames_dir, i)
            H, W = im.shape[:2]
            rx0, ry0, rx1, ry1 = _resolve_roi(W, H, s_scale, lyric_box)
            cx0 = rx0 if lyric_box is not None else int(W * 0.36)
            cx1 = rx1 if lyric_box is not None else int(W * 0.64)
            cy0 = ry0 if lyric_box is not None else int(85 * s_scale)
            cy1 = ry1 if lyric_box is not None else min(H, int(155 * s_scale))
            l_cnt = count_lyric_pixels(im, s_scale, lyric_box)
            g = cv2.cvtColor(im[cy0:cy1, cx0:cx1], cv2.COLOR_BGR2GRAY).astype(np.float32)
            grad = float(np.abs(np.diff(g, axis=1)).mean() + np.abs(np.diff(g, axis=0)).mean())
            score = l_cnt * 100.0 + grad
            if score < best_score:
                best_score, best_im = score, im

        mask, x0, y0, x1, y1 = lyric_mask(best_im, s_scale, lyric_box)
        if mask.sum() > 20:
            core = _lyric_core_mask(best_im[y0:y1, :], mask, s_scale)
            best_im = _inpaint_lyrics_ctx(
                best_im, core, y0, y1, s_scale, seed=s, protect_yellow=(lyric_box is None),
            )
        elif best_score > 4.0:
            H, W = best_im.shape[:2]
            if lyric_box is not None:
                best_im = col_inpaint_box(best_im, x0, y0, x1, y1)
            else:
                yel_solid, _ = _yellow_banner_masks(best_im[:min(H, int(140 * s_scale))], s_scale)
                yel_bot = int(np.where(yel_solid)[0].max()) + 10 if yel_solid.any() else 0
                by0 = max(int(84 * s_scale), yel_bot)
                by1 = min(H, int(155 * s_scale))
                if by1 > by0 + 4:
                    best_im = col_inpaint_box(best_im, int(W * 0.36), by0, int(W * 0.64), by1)
        refs[si] = best_im
    return refs


def erase_frame_lyrics(
    frame: np.ndarray,
    clean_ref: np.ndarray,
    s_scale: float,
    frame_idx: int = 1,
    lyric_box: tuple[int, int, int, int] | None = None,
) -> tuple[np.ndarray, bool]:
    """Erase old lyrics on a single frame. Returns (cleaned_bgr, used_col_fallback)."""
    mask, x0, y0, x1, y1 = lyric_mask(frame, s_scale, lyric_box)
    roi = frame[y0:y1, :]
    ref = clean_ref[y0:y1, :]
    H, W = frame.shape[:2]
    dx0 = max(0, x0 if lyric_box is not None else int(W * 0.34))
    dx1 = min(W, x1 if lyric_box is not None else int(W * 0.66))
    diff_ref = np.zeros(roi.shape[:2], dtype=bool)
    if dx1 > dx0:
        diff_ref[:, dx0:dx1] = np.abs(roi[:, dx0:dx1].astype(np.float32) - ref[:, dx0:dx1].astype(np.float32)).mean(2) > 8.0
    if mask.sum() <= 20 and diff_ref.sum() <= 20:
        return frame, False

    m = _lyric_core_mask(roi, mask, s_scale).astype(np.uint8) * 255
    num, lbl, st, _ = cv2.connectedComponentsWithStats(m)
    cm = np.zeros_like(m)
    for k in range(1, num):
        if st[k, cv2.CC_STAT_AREA] >= int(20 * s_scale):
            cm[lbl == k] = 255
    k15 = _odd(15 * s_scale)
    k19 = _odd(19 * s_scale)
    k33 = _odd(33 * s_scale)
    cm = cv2.morphologyEx(cm, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k15, k15)))
    cm_dil = cv2.dilate(cm, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k33, k33))) > 0

    cm_c1 = cm_dil | diff_ref
    ring = (cv2.dilate(cm_c1.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k19, k19))) > 0) & (~cm_c1)
    err = float(np.abs(roi[ring].astype(np.float32) - ref[ring].astype(np.float32)).mean()) if ring.any() else 0.0

    if err < 2.5:
        out_roi = roi.astype(np.float32)
        soft = cv2.GaussianBlur(cm_c1.astype(np.float32), (0, 0), 3.0 * s_scale)[..., None]
        out_roi = np.clip(out_roi * (1.0 - soft) + ref.astype(np.float32) * soft, 0, 255).astype(np.uint8)
        res = frame.copy()
        res[y0:y1, :] = out_roi
        return res, False

    res = _inpaint_lyrics_ctx(
        frame, cm > 0, y0, y1, s_scale, seed=frame_idx, protect_yellow=(lyric_box is None),
    )
    return res, True
