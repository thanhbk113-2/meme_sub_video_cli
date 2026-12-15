"""Step E: Detect and remove static semi-transparent corner overlays (Bilibili logo/channel)."""
import json
import os
import cv2
import numpy as np
from .probe import FRAME_BIN, FRAME_META, invalidate_frame_cache, read_frame, show_progress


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


def detect_logo_box(
    frames_dir: str,
    scenes: list[tuple[int, int]],
    grad_thr: float = 12.0,
    stats_out: list | None = None,
) -> tuple[int, int, int, int] | None:
    """Scan 4 corners for a static semi-transparent white/gray overlay matching across scenes."""
    if len(scenes) < 2:
        return None
    stats = [_scene_stats(frames_dir, s, e) for s, e in scenes]
    if stats_out is not None:
        stats_out.extend(stats)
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
    stats: list[tuple[np.ndarray, np.ndarray]] | None = None,
) -> dict:
    """Clean static logo inside box across all frames and write cleaned frames.bgr (or PNGs) to dst_dir."""
    os.makedirs(dst_dir, exist_ok=True)
    x0, y0, x1, y1 = box
    if stats is None:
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
            mys, mxs = np.where(m > 0)
            my0, my1 = int(mys.min()), int(mys.max()) + 1
            mx0, mx1 = int(mxs.min()), int(mxs.max()) + 1
            by0, by1 = max(0, my0 - 8), min(H, my1 + 8)
            bx0, bx1 = max(0, mx0 - 8), min(W, mx1 + 8)
            T_sub = M[by0:by1, bx0:bx1].astype(np.float32)
            for x in range(mx0, mx1):
                ys = np.where(m[my0:my1, x] > 0)[0]
                if len(ys) == 0:
                    continue
                yt, yb = my0 + int(ys.min()), my0 + int(ys.max())
                T_sub[yt - by0:yb + 1 - by0, x - bx0] = M[max(0, yt - 7):max(1, yt - 1), x].mean(0)
            fill_blur = cv2.GaussianBlur(T_sub, (0, 0), 1.5)
            fill = M.astype(np.float32)
            fill[my0:my1, mx0:mx1] = np.where(
                m[my0:my1, mx0:mx1, None] > 0,
                fill_blur[my0 - by0:my1 - by0, mx0 - bx0:mx1 - bx0],
                fill[my0:my1, mx0:mx1],
            )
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
    is_seq = bool(scenes) and scenes[0][0] == 1 and all(scenes[j][0] == scenes[j - 1][1] + 1 for j in range(1, len(scenes)))
    raw_path = os.path.join(dst_dir, FRAME_BIN)
    meta_path = os.path.join(dst_dir, FRAME_META)
    if is_seq:
        invalidate_frame_cache(dst_dir)
        if os.path.isfile(meta_path):
            os.remove(meta_path)
    raw_f = open(raw_path, "wb") if is_seq else None
    try:
        for k, (s, e) in enumerate(scenes):
            m = masks[k]
            has_m = bool(m.any())
            ring = (cv2.dilate(m, ring_k) & (1 - m)) > 0 if has_m else None
            if ring is not None and ring.any():
                rys, rxs = np.where(ring)
                ry0, ry1 = int(rys.min()), int(rys.max()) + 1
                rx0, rx1 = int(rxs.min()), int(rxs.max()) + 1
                ring_sub = ring[ry0:ry1, rx0:rx1]
                ref_ring = stats[k][1][ry0:ry1, rx0:rx1].astype(np.float32)
            else:
                ring_sub = None
            if has_m:
                soft = np.clip(_lp(m, 3), 0, 1)
                sys_, sxs = np.where(soft > 0)
                sy0, sy1 = int(sys_.min()), int(sys_.max()) + 1
                sx0, sx1 = int(sxs.min()), int(sxs.max()) + 1
                soft_sub = soft[sy0:sy1, sx0:sx1, None]
                fill_sub = fills[k][sy0:sy1, sx0:sx1]
                iy0, iy1 = max(0, sy0 - 24), min(H, sy1 + 24)
                ix0, ix1 = max(0, sx0 - 24), min(W, sx1 + 24)
                m_inp = m[iy0:iy1, ix0:ix1] * 255
            for i in range(s, e + 1):
                fr = read_frame(src_dir, i)
                if not has_m:
                    out = fr
                else:
                    if ring_sub is not None and float(np.abs(fr[ry0:ry1, rx0:rx1].astype(np.float32) - ref_ring).mean(2)[ring_sub].mean()) > 4.0:
                        inp = cv2.inpaint(fr[iy0:iy1, ix0:ix1], m_inp, 4, cv2.INPAINT_TELEA)
                        f_sub = inp[sy0 - iy0:sy1 - iy0, sx0 - ix0:sx1 - ix0].astype(np.float32)
                        dyn_frames += 1
                    else:
                        f_sub = fill_sub
                    f_sub = f_sub + np.random.default_rng(i).normal(0, 1.2, f_sub.shape).astype(np.float32)
                    out = fr.copy()
                    fr_sub = fr[sy0:sy1, sx0:sx1].astype(np.float32)
                    out[sy0:sy1, sx0:sx1] = np.clip(fr_sub * (1.0 - soft_sub) + f_sub * soft_sub, 0, 255).astype(np.uint8)
                if raw_f is not None:
                    raw_f.write(np.ascontiguousarray(out).data)
                else:
                    cv2.imwrite(os.path.join(dst_dir, f"{i:06d}.png"), out)
                done_frames += 1
                show_progress("  Step E", done_frames, total_frames)
    except Exception:
        if raw_f is not None:
            raw_f.close()
            raw_f = None
            if os.path.isfile(raw_path):
                os.remove(raw_path)
        raise
    finally:
        if raw_f is not None:
            raw_f.close()
    if is_seq:
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump({"n": total_frames, "w": W, "h": H}, f)

    before_edges = int(((inter > grad_thr) & box_mask).sum()) if inter is not None else 0
    after_edges = 0
    if inter is not None and y1 > y0 and x1 > x0:
        gy1, gx1 = min(H, y1 + 1), min(W, x1 + 1)
        bh, bw = y1 - y0, x1 - x0
        outs = []
        for s, e in scenes:
            ids = np.linspace(s, e, min(50, e - s + 1)).astype(int)
            gs = [
                _grad(cv2.cvtColor(read_frame(dst_dir, int(i))[y0:gy1, x0:gx1], cv2.COLOR_BGR2GRAY).astype(np.float32))[:bh, :bw]
                for i in ids
            ]
            outs.append(np.median(gs, 0))
        after_edges = int((np.min(outs, 0) > grad_thr).sum())
    return {"dynamic_frames": dyn_frames, "edges_before": before_edges, "edges_after": after_edges}
