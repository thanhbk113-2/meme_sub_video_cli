"""Step C: Erase old pink/white lyrics cleanly via clean-frame replacement or column interpolation."""
import cv2
import numpy as np
from .probe import read_frame


def _odd(v: float) -> int:
    k = max(3, int(round(v)))
    return k if k % 2 == 1 else k + 1


def pink_mask(frame: np.ndarray, s_scale: float) -> tuple[np.ndarray, int, int]:
    H, W = frame.shape[:2]
    y0, y1 = int(68 * s_scale), min(H, int(155 * s_scale))
    roi = frame[y0:y1, :]
    B, G, R = roi[:, :, 0].astype(int), roi[:, :, 1].astype(int), roi[:, :, 2].astype(int)
    p = (R - G > 10) & (R > 95) & (B - G > 1)
    p[:, :int(W * 0.28)] = False
    p[:, int(W * 0.72):] = False
    return p, y0, y1


def count_pink_pixels(frame: np.ndarray, s_scale: float) -> int:
    H, W = frame.shape[:2]
    y0, y1 = int(68 * s_scale), min(H, int(155 * s_scale))
    roi = frame[y0:y1, int(W * 0.28):int(W * 0.72)]
    B, G, R = roi[:, :, 0].astype(int), roi[:, :, 1].astype(int), roi[:, :, 2].astype(int)
    return int(((R - G > 16) & (R > 100) & (B - G > 3)).sum())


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


def find_clean_refs(frames_dir: str, scenes: list[tuple[int, int]], s_scale: float) -> dict[int, np.ndarray]:
    """Select cleanest frame per scene and remove residual <=8% cross-fade ghosting if detected."""
    refs = {}
    for si, (s, e) in enumerate(scenes):
        best_score, best_im = 1e18, None
        y0, y1 = int(85 * s_scale), int(140 * s_scale)
        for i in range(s, e + 1):
            im = read_frame(frames_dir, i)
            W = im.shape[1]
            p_cnt = count_pink_pixels(im, s_scale)
            g = cv2.cvtColor(im[y0:y1, int(W * 0.36):int(W * 0.64)], cv2.COLOR_BGR2GRAY).astype(np.float32)
            grad = float(np.abs(np.diff(g, axis=1)).mean() + np.abs(np.diff(g, axis=0)).mean())
            score = p_cnt * 100.0 + grad
            if score < best_score:
                best_score, best_im = score, im
        # If even cleanest frame in scene still had lyrics or cross-fade ghosting, clean center lyric box once
        if count_pink_pixels(best_im, s_scale) > 20 or best_score > 4.0:
            H, W = best_im.shape[:2]
            best_im = col_inpaint_box(best_im, int(W * 0.36), int(84 * s_scale), int(W * 0.64), int(140 * s_scale))
        refs[si] = best_im
    return refs


def erase_frame_lyrics(frame: np.ndarray, clean_ref: np.ndarray, s_scale: float, frame_idx: int = 1) -> tuple[np.ndarray, bool]:
    """Erase old lyrics on a single frame. Returns (cleaned_bgr, used_col_fallback)."""
    H, W = frame.shape[:2]
    pink, y0, y1 = pink_mask(frame, s_scale)
    roi = frame[y0:y1, :]
    ref = clean_ref[y0:y1, :]
    diff_ref = np.abs(roi.astype(np.float32) - ref.astype(np.float32)).mean(2) > 8.0
    diff_ref[:, :int(W * 0.34)] = False
    diff_ref[:, int(W * 0.66):] = False
    if pink.sum() <= 20 and diff_ref.sum() <= 20:
        return frame, False

    k19 = _odd(19 * s_scale)
    dil_w = cv2.dilate(pink.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k19, k19))) > 0
    B, G, R = roi[:, :, 0].astype(int), roi[:, :, 1].astype(int), roi[:, :, 2].astype(int)
    white = (np.minimum(np.minimum(B, G), R) > 215) & dil_w
    m = (pink | white).astype(np.uint8) * 255
    num, lbl, st, _ = cv2.connectedComponentsWithStats(m)
    cm = np.zeros_like(m)
    for k in range(1, num):
        if st[k, cv2.CC_STAT_AREA] >= int(20 * s_scale):
            cm[lbl == k] = 255
    k15 = _odd(15 * s_scale)
    k33 = _odd(33 * s_scale)
    cm = cv2.morphologyEx(cm, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k15, k15)))
    cm_dil = cv2.dilate(cm, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k33, k33))) > 0

    cm_c1 = cm_dil | diff_ref
    ring = (cv2.dilate(cm_c1.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k19, k19))) > 0) & (~cm_c1)
    err = float(np.abs(roi[ring].astype(np.float32) - ref[ring].astype(np.float32)).mean()) if ring.any() else 0.0

    out_roi = roi.astype(np.float32).copy()
    if err < 2.5:
        soft = cv2.GaussianBlur(cm_c1.astype(np.float32), (0, 0), 3.0 * s_scale)[..., None]
        out_roi = out_roi * (1.0 - soft) + ref.astype(np.float32) * soft
        used_c2 = False
    else:
        k41 = _odd(41 * s_scale)
        cm_c2 = cv2.dilate(cm, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k41, k41))) > 0
        T = out_roi.copy()
        rh = y1 - y0
        for x in range(int(W * 0.28), int(W * 0.72)):
            ys = np.where(cm_c2[:, x])[0]
            if len(ys) == 0:
                continue
            yt, yb = int(ys.min()), int(ys.max())
            top_c = out_roi[max(0, yt - 9):max(1, yt - 3), x].mean(0)
            bot_c = out_roi[min(rh - 1, yb + 3):min(rh, yb + 9), x].mean(0)
            for y in range(yt, yb + 1):
                a = (y - yt) / max(1, yb - yt)
                T[y, x] = top_c * (1.0 - a) + bot_c * a
        T_blur = cv2.GaussianBlur(T, (0, 0), sigmaX=9.0 * s_scale, sigmaY=1.5 * s_scale)
        patch = 0.4 * T + 0.6 * T_blur + np.random.default_rng(frame_idx).normal(0, 1.2, T.shape).astype(np.float32)
        soft = cv2.GaussianBlur(cm_c2.astype(np.float32), (0, 0), 5.0 * s_scale)[..., None]
        out_roi = out_roi * (1.0 - soft) + patch * soft
        used_c2 = True

    res = frame.copy()
    res[y0:y1, :] = np.clip(out_roi, 0, 255).astype(np.uint8)
    return res, used_c2
