"""Step E: Detect and remove static semi-transparent corner overlays (Bilibili logo/channel)."""
import os
import cv2
import numpy as np
from .probe import read_frame, show_progress


def _grad(g: np.ndarray) -> np.ndarray:
    o = np.zeros_like(g)
    o[:, :-1] += np.abs(np.diff(g, axis=1))
    o[:-1, :] += np.abs(np.diff(g, axis=0))
    return o


def _lp(x: np.ndarray, s: float) -> np.ndarray:
    return cv2.GaussianBlur(x.astype(np.float32), (0, 0), s)


def _scene_stats(frames_dir: str, a: int, b: int, k: int = 50) -> tuple[np.ndarray, np.ndarray]:
    ids = np.linspace(a, b, min(k, b - a + 1)).astype(int)
    frames = [read_frame(frames_dir, int(i)) for i in ids]
    G = [_grad(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).astype(np.float32)) for f in frames]
    return np.median(G, 0), np.median(frames, 0).astype(np.uint8)


def detect_logo_box(frames_dir: str, scenes: list[tuple[int, int]], grad_thr: float = 12.0) -> tuple[int, int, int, int] | None:
    """Scan 4 corners for a static semi-transparent white/gray overlay matching across scenes."""
    if len(scenes) < 2:
        return None
    stats = [_scene_stats(frames_dir, s, e) for s, e in scenes]
    inter = np.min([g for g, _ in stats], 0)
    H, W = inter.shape

    # Semi-transparent white/gray overlay sits above local bg (top-hat > 10 in every scene) and is neutral-colored;
    # exclude halos of static yellow-with-black-outline titles that extend into top corners.
    cand = inter > grad_thr
    yellow_title = np.ones((H, W), bool)
    k_dark = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
    for _, m_im in stats:
        B, G, R = m_im[:, :, 0].astype(int), m_im[:, :, 1].astype(int), m_im[:, :, 2].astype(int)
        neutral = (np.maximum(np.maximum(B, G), R) - np.minimum(np.minimum(B, G), R)) < 40
        gray = cv2.cvtColor(m_im, cv2.COLOR_BGR2GRAY)
        th = cv2.morphologyEx(gray, cv2.MORPH_TOPHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (21, 21)))
        cand &= neutral & (th > 10)
        near_dark = cv2.dilate(((B < 55) & (G < 55) & (R < 55)).astype(np.uint8), k_dark) > 0
        yellow_title &= (R > 175) & (G > 140) & (B < 95) & near_dark
    if yellow_title[:int(H * 0.14), :].any():
        ys, xs = np.where(yellow_title[:int(H * 0.14), :])
        if (xs.max() - xs.min()) > W * 0.35:
            pad_t = max(12, int(round(15 * H / 720.0)))
            cand[max(0, int(ys.min()) - pad_t):min(H, int(ys.max()) + pad_t),
                 max(0, int(xs.min()) - pad_t):min(W, int(xs.max()) + pad_t)] = False

    corners = [
        (0, 0, int(W * 0.30), int(H * 0.14)),
        (int(W * 0.70), 0, W, int(H * 0.14)),
        (0, int(H * 0.86), int(W * 0.30), H),
        (int(W * 0.70), int(H * 0.86), W, H),
    ]
    kx = max(9, int(round(15 * W / 960.0)) | 1)
    ky = max(5, int(round(7 * H / 720.0)) | 1)
    k_grp = cv2.getStructuringElement(cv2.MORPH_RECT, (kx, ky))
    for cx0, cy0, cx1, cy1 in corners:
        sub = cand[cy0:cy1, cx0:cx1]
        if int(sub.sum()) < 150:
            continue
        dil = cv2.dilate(sub.astype(np.uint8) * 255, k_grp)
        num, _, st, _ = cv2.connectedComponentsWithStats(dil)
        best = None
        for lbl in range(1, num):
            x, y, w, h, _ = st[lbl]
            px_cnt = int(sub[y:y + h, x:x + w].sum())
            if px_cnt >= 150 and w >= 25 and h >= 10:
                best = (cx0 + x, cy0 + y, cx0 + x + w, cy0 + y + h)
                break
        if best is not None:
            x0, y0, x1, y1 = best
            pad = max(10, int(12 * H / 720.0))
            return max(0, x0 - pad), max(0, y0 - pad), min(W, x1 + pad), min(H, y1 + pad)
    return None


def clean_logo_dir(
    src_dir: str,
    dst_dir: str,
    scenes: list[tuple[int, int]],
    box: tuple[int, int, int, int],
    grad_thr: float = 12.0,
    tophat_thr: float = 30.0,
    smooth_thr: float = 8.0,
) -> dict:
    """Clean static logo inside box across all frames and write cleaned PNGs to dst_dir."""
    os.makedirs(dst_dir, exist_ok=True)
    x0, y0, x1, y1 = box
    stats = [_scene_stats(src_dir, s, e) for s, e in scenes]
    H, W = stats[0][0].shape
    box_mask = np.zeros((H, W), bool)
    box_mask[y0:y1, x0:x1] = True
    inter = np.min([g for g, _ in stats], 0) if len(stats) > 1 else None
    has_xphoto = hasattr(cv2, "xphoto")
    if not has_xphoto:
        print("[WARN] cv2.xphoto missing; falling back to INPAINT_TELEA for detail scenes.")

    cx0, cx1, cy0, cy1 = max(0, x0 - 100), W, 0, min(H, y1 + 60)
    fills, masks = [], []
    for k, ((s, e), (G, M)) in enumerate(zip(scenes, stats)):
        smooth = float(np.median(G[box_mask])) < smooth_thr
        gray = cv2.cvtColor(M, cv2.COLOR_BGR2GRAY)
        if smooth or inter is None:
            th = cv2.morphologyEx(gray, cv2.MORPH_TOPHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (21, 21)))
            inner = np.zeros_like(box_mask)
            inner[y0 + 4:max(y0 + 5, y1 - 4), x0 + 4:max(x0 + 5, x1 - 4)] = True
            core = (th > tophat_thr) & inner
            m = cv2.dilate(core.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
            m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)))
            m = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)))
        else:
            core = (inter > grad_thr) & box_mask
            m = cv2.dilate(core.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)))
            m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15)))

        if m.sum() == 0:
            fills.append(M.astype(np.float32))
            masks.append(m)
            continue

        if smooth or inter is None:
            Mf = M.astype(np.float32)
            T = Mf.copy()
            for x in range(W):
                ys = np.where(m[:, x] > 0)[0]
                if len(ys) == 0:
                    continue
                yt, yb = int(ys.min()), int(ys.max())
                T[yt:yb + 1, x] = Mf[max(0, yt - 7):max(1, yt - 1), x].mean(0)
            fill = np.where(m[..., None] > 0, cv2.GaussianBlur(T, (0, 0), 1.5), Mf)
        else:
            crop = M[cy0:cy1, cx0:cx1].copy()
            mc = m[cy0:cy1, cx0:cx1]
            Tl = cv2.inpaint(crop, mc * 255, 4, cv2.INPAINT_TELEA)
            if has_xphoto:
                S = np.zeros_like(crop)
                cv2.xphoto.inpaint(crop, ((1 - mc) * 255).astype(np.uint8), S, cv2.xphoto.INPAINT_SHIFTMAP)
                comp = crop.copy()
                comp[mc > 0] = Tl[mc > 0]
                fillc = np.clip(_lp(comp, 5) + (S.astype(np.float32) - _lp(S, 5)), 0, 255)
            else:
                fillc = Tl.astype(np.float32)
            fill = M.astype(np.float32).copy()
            fill[cy0:cy1, cx0:cx1] = fillc
        fills.append(fill)
        masks.append(m)

    ring_k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (25, 25))
    dyn_frames = 0
    total_frames = sum(e - s + 1 for s, e in scenes)
    done_frames = 0
    for k, (s, e) in enumerate(scenes):
        m = masks[k]
        ring = (cv2.dilate(m, ring_k) & (1 - m)) > 0
        soft = np.clip(_lp(m, 3), 0, 1)[..., None]
        for i in range(s, e + 1):
            fr = read_frame(src_dir, i)
            if m.sum() == 0:
                cv2.imwrite(os.path.join(dst_dir, f"{i:06d}.png"), fr)
                done_frames += 1
                show_progress("  Step E", done_frames, total_frames)
                continue
            dev = np.abs(fr.astype(np.float32) - stats[k][1].astype(np.float32)).mean(2)
            if ring.any() and float(dev[ring].mean()) > 4.0:
                f = cv2.inpaint(fr, m * 255, 4, cv2.INPAINT_TELEA).astype(np.float32)
                dyn_frames += 1
            else:
                f = fills[k]
            f = f + np.random.default_rng(i).normal(0, 1.2, f.shape).astype(np.float32)
            out = fr.astype(np.float32) * (1 - soft) + f * soft
            cv2.imwrite(os.path.join(dst_dir, f"{i:06d}.png"), np.clip(out, 0, 255).astype(np.uint8))
            done_frames += 1
            show_progress("  Step E", done_frames, total_frames)

    before_edges = int(((inter > grad_thr) & box_mask).sum()) if inter is not None else 0
    after_edges = 0
    if inter is not None:
        outs = [_scene_stats(dst_dir, s, e)[0] for s, e in scenes]
        after_edges = int(((np.min(outs, 0) > grad_thr) & box_mask).sum())
    return {"dynamic_frames": dyn_frames, "edges_before": before_edges, "edges_after": after_edges}
