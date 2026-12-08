"""Unit tests for meme_sub CLI modules."""
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from meme_sub.cli import build_output_paths
from meme_sub.detector import parse_lyric_srt
from meme_sub.layout import compute_bubble_box, layout_segment, verify_layout
from meme_sub.logo_clean import detect_logo_box
from meme_sub.lyric_erase import count_pink_pixels, erase_frame_lyrics
from meme_sub.renderer import (
    FONT_DIALOG,
    FONT_LYRIC_VI,
    FONT_TITLE,
    FONT_UI_BOLD,
    apply_1x1_canvas,
    build_lyric_sprite,
    validate_vn_font,
)


def test_parse_lyric_srt(tmp_path):
    p = tmp_path / "loinhac.srt"
    p.write_text("1\n00:00:00,000 --> 00:00:03,500\n请不要带我走\nXin đừng mang tôi đi\n\n", encoding="utf-8-sig")
    res = parse_lyric_srt(str(p))
    assert len(res) == 1
    assert res[0] == (0.0, 3.5, "请不要带我走", "Xin đừng mang tôi đi")


def test_lyric_sprite_has_neon_pink_and_dark_outline():
    f_vi = ImageFont.truetype(FONT_LYRIC_VI, 46)
    f_zh = ImageFont.truetype(FONT_LYRIC_VI, 22)
    sprite, _, _ = build_lyric_sprite(960, "ZH", "ĐỌC RÕ", f_zh, f_vi, "zh_vi", 1.0)
    pixels = np.asarray(sprite)
    pink = (pixels[:, :, 0] > 80) & (pixels[:, :, 1] < 80) & (pixels[:, :, 2] > 40) & (pixels[:, :, 3] > 0)
    dark = (pixels[:, :, 0] < 30) & (pixels[:, :, 1] < 30) & (pixels[:, :, 2] < 40) & (pixels[:, :, 3] > 0)
    assert np.count_nonzero(pink) > 0
    assert np.count_nonzero(dark) > 0


def test_lyric_sprite_custom_gap_and_font_sizes_change_height():
    f_zh = ImageFont.truetype(FONT_LYRIC_VI, 20)
    f_vi = ImageFont.truetype(FONT_LYRIC_VI, 34)
    compact, _, _ = build_lyric_sprite(960, "ZH", "ĐỌC RÕ", f_zh, f_vi, "zh_vi", 1.0, lyric_gap=8)
    spaced, _, _ = build_lyric_sprite(960, "ZH", "ĐỌC RÕ", f_zh, f_vi, "zh_vi", 1.0, lyric_gap=12)
    larger, _, _ = build_lyric_sprite(
        960,
        "ZH",
        "ĐỌC RÕ",
        ImageFont.truetype(FONT_LYRIC_VI, 28),
        ImageFont.truetype(FONT_LYRIC_VI, 48),
        "zh_vi",
        1.0,
        lyric_gap=8,
    )
    assert spaced.height > compact.height
    assert larger.height > compact.height


def test_preview_samples_include_an_active_lyric():
    from meme_sub.cli import _preview_lyric_frame, _preview_sample_frames

    fps = 30.0
    lyrics = [(10.8, 14.3, "ZH", "Vietnamese line"), (25.0, 27.0, "ZH2", "Second line")]
    samples = _preview_sample_frames(1200, fps, lyrics)
    lyric_frame = samples[2]
    lyric_time = (lyric_frame - 1) / fps
    assert len(samples) <= 5
    assert 10.8 <= lyric_time <= 14.3 or 25.0 <= lyric_time <= 27.0
    assert _preview_lyric_frame(1200, fps, lyrics) == lyric_frame


def test_vn_fonts_support_all_diacritics():
    validate_vn_font(FONT_TITLE, 34)
    validate_vn_font(FONT_DIALOG, 26)
    validate_vn_font(FONT_UI_BOLD, 24)
    validate_vn_font(FONT_LYRIC_VI, 46)
    with pytest.raises(ValueError):
        validate_vn_font(r"C:\Windows\Fonts\ARIALNB.TTF", 26)


def test_layout_containment_and_no_overlap():
    W, H, s = 960, 720, 1.0
    draw = ImageDraw.Draw(Image.new("RGBA", (W, H)))
    title_orig = (52, 11, 912, 66)
    f_title = ImageFont.truetype(FONT_UI_BOLD, 25)
    title_box = compute_bubble_box(draw, "title", title_orig, "Tiêu đề ngắn gọn thử nghiệm", f_title, W, H, s)
    items = [
        ("dialog", (193, 277, 467, 329), "Đang giờ nhạc mà hát gì quỳ lạy ghê vậy?", "Chủ nhiệm"),
        ("dialog", (498, 280, 768, 332), "Hình như cậu nhóc kia đang nhập vai sâu lắm", "GV âm nhạc"),
        ("label", (275, 602, 376, 642), "Chủ nhiệm", None),
        ("label", (542, 603, 678, 643), "GV âm nhạc", None),
        ("label", (161, 679, 221, 711), "Giám khảo", None),
    ]
    built = layout_segment(draw, items, W, H, s)
    verify_layout(title_orig, title_box, [(1, 60, 0, built)], W, H, s)


@pytest.mark.parametrize("s", [0.5, 1.0, 1.5])
@pytest.mark.parametrize("left,right", [(0, 700), (30, 700), (260, 930), (260, 959), (52, 912)])
def test_title_bubble_centers_off_axis_source(s, left, right):
    W, H = int(960 * s), int(720 * s)
    draw = ImageDraw.Draw(Image.new("RGBA", (W, H)))
    orig = tuple(int(v * s) for v in (left, 11, right, 66))
    font = ImageFont.truetype(FONT_UI_BOLD, int(25 * s))
    box = compute_bubble_box(draw, "title", orig, "Tiêu đề ở giữa", font, W, H, s)
    assert abs((box[0] + box[2]) / 2 - W / 2) <= 1
    assert 0 <= box[0] < box[2] <= W - 1
    verify_layout(orig, box, [], W, H, s)


def test_step_c_erases_pink_lyrics_to_zero():
    clean = np.full((720, 960, 3), 180, dtype=np.uint8)
    dirty = clean.copy()
    # BGR pink bar inside lyric band y=90..125, x=380..580
    dirty[90:125, 380:580] = (180, 80, 245)
    assert count_pink_pixels(dirty, 1.0) > 100
    erased, _ = erase_frame_lyrics(dirty, clean, 1.0, frame_idx=1)
    assert count_pink_pixels(erased, 1.0) == 0


def test_step_d_1x1_even_and_clean_top_band():
    fg = np.full((720, 960, 3), 100, dtype=np.uint8)
    clean = np.full((720, 960, 3), 100, dtype=np.uint8)
    # Paint bright yellow in original title strip y=10..65 of clean
    clean[10:65, 60:900] = (0, 220, 255)
    out = apply_1x1_canvas(fg, clean, "blur_clean", "medium", 960, 1.0)
    assert out.shape == (960, 960, 3)
    # Top 120px band must NOT inherit yellow (R-B should stay near 0)
    top_band = out[0:100, :, :]
    assert abs(int(top_band[:, :, 2].mean()) - int(top_band[:, :, 0].mean())) < 5


def test_output_srt_never_overwrites_input_loinhac(tmp_path):
    v = tmp_path / "videodich.mp4"
    ln = tmp_path / "videodich_vietsub.srt"
    v.write_bytes(b"")
    ln.write_text("", encoding="utf-8")
    _, out_srt = build_output_paths({"video": str(v), "loinhac": str(ln), "mp3": None}, False, False, True, False, False, "keep", None)
    assert out_srt != str(ln)


def test_step_e_detect_logo_box_synthetic(tmp_path):
    import cv2
    fdir = tmp_path / "fr"
    fdir.mkdir()
    # Two distinct scenes (dark vs mid-gray) with static white corner text in top-right
    for i in range(1, 11):
        bg = np.full((720, 960, 3), 30 if i <= 5 else 90, dtype=np.uint8)
        cv2.putText(bg, "bilibili", (790, 50), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (220, 220, 220), 2)
        cv2.imwrite(str(fdir / f"{i:06d}.png"), bg)
    box = detect_logo_box(str(fdir), [(1, 5), (6, 10)])
    assert box is not None
    assert box[0] >= 750 and box[1] <= 30 and box[2] <= 960

    # Without corner overlay -> None
    fdir2 = tmp_path / "fr_clean"
    fdir2.mkdir()
    for i in range(1, 11):
        bg = np.full((720, 960, 3), 30 if i <= 5 else 90, dtype=np.uint8)
        cv2.imwrite(str(fdir2 / f"{i:06d}.png"), bg)
    assert detect_logo_box(str(fdir2), [(1, 5), (6, 10)]) is None


    # Static yellow-with-black-outline title spanning top corner must NOT trigger Step E
    fdir3 = tmp_path / "fr_title"
    fdir3.mkdir()
    for i in range(1, 11):
        bg = np.full((720, 960, 3), 40 if i <= 5 else 110, dtype=np.uint8)
        cv2.putText(bg, "STATIC YELLOW TITLE TEXT", (50, 50), cv2.FONT_HERSHEY_SIMPLEX, 1.3, (0, 0, 0), 6)
        cv2.putText(bg, "STATIC YELLOW TITLE TEXT", (50, 50), cv2.FONT_HERSHEY_SIMPLEX, 1.3, (15, 220, 250), 2)
        cv2.imwrite(str(fdir3 / f"{i:06d}.png"), bg)
    assert detect_logo_box(str(fdir3), [(1, 5), (6, 10)]) is None


def test_show_progress_milestones(capsys):
    from meme_sub.probe import show_progress
    for i in range(1, 5):
        show_progress("Test", i, 4)
    out = capsys.readouterr().out
    assert "25% (1/4)" in out
    assert "100% (4/4)" in out


def test_only_a_ignores_lyrics_mp3_and_conflicts_skip_a(tmp_path):
    from types import SimpleNamespace
    from meme_sub.cli import main, resolve_inputs

    for name in ("videodich.mp4", "dich.json", "loinhac.srt", "nhac.mp3"):
        (tmp_path / name).write_bytes(b"x")
    args = SimpleNamespace(
        dir=str(tmp_path), video=None, ai_json=None, loinhac=None, mp3=None, skip_a=False, only_a=True
    )
    inp = resolve_inputs(args)
    assert inp["ai_json"] is not None
    assert inp["loinhac"] is None and inp["mp3"] is None

    with pytest.raises(SystemExit):
        main(["--skip-a", "--only-a"])


def test_step_c_erases_blue_glow_lyrics():
    import cv2
    from meme_sub.lyric_erase import count_lyric_pixels

    im = np.full((720, 960, 3), 140, dtype=np.uint8)
    cv2.putText(im, "LYRIC", (420, 140), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 160, 80), 8)
    cv2.putText(im, "LYRIC", (420, 140), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)

    clean = np.full((720, 960, 3), 140, dtype=np.uint8)
    lbox = (380, 100, 580, 155)
    assert count_lyric_pixels(im, 1.0, lbox) > 50
    erased, _ = erase_frame_lyrics(im, clean, 1.0, frame_idx=1, lyric_box=lbox)
    assert count_lyric_pixels(erased, 1.0, lbox) == 0


def test_layout_wraps_staggered_dialogs_at_360p():
    draw = ImageDraw.Draw(Image.new("RGBA", (480, 360)))
    items = [
        ("dialog", (19, 111, 116, 131), "Dám cướp hết spotlight của mình…", "Gia Hào"),
        ("dialog", (128, 198, 249, 218), "Chắc chắn là quên lời rồi.", "Con nuôi"),
        ("dialog", (258, 219, 449, 239), "Không báo trước mà dám hát kiểu này à?", "Bạn cùng bàn"),
    ]
    built = layout_segment(draw, items, 480, 360, 0.5)
    verify_layout((20, 10, 450, 30), (14, 4, 456, 36), [(417, 510, 0, built)], 480, 360, 0.5)


def test_layout_nudges_stacked_label_and_dialog():
    draw = ImageDraw.Draw(Image.new("RGBA", (960, 720)))
    items = [
        ("label", (226, 343, 300, 374), "Bạn thân", None),
        ("dialog", (95, 395, 366, 435), "Hai người này hát khác kiểu nhau thật sự luôn à", "Giám khảo"),
        ("label", (161, 679, 221, 711), "Giám khảo", None),
    ]
    built = layout_segment(draw, items, 960, 720, 1.0)
    verify_layout((180, 10, 780, 70), (170, 4, 790, 80), [(1, 10, 0, built)], 960, 720, 1.0)


def test_audio_sweet_filter_commands_and_ffmpeg_exec(tmp_path):
    import subprocess
    from meme_sub.audio_mux import AUDIO_FILTERS, build_ffmpeg_cmd
    from meme_sub.cli import build_output_paths

    cmd_copy = build_ffmpeg_cmd(960, 720, "30/1", "in.mp4", "out.mp4", None, "replace", 10.0, False, True, "none")
    assert "copy" in cmd_copy and "-af" not in cmd_copy

    cmd_sweet = build_ffmpeg_cmd(960, 720, "30/1", "in.mp4", "out.mp4", None, "replace", 10.0, False, True, "sweet")
    assert "aac" in cmd_sweet and AUDIO_FILTERS["sweet"] in cmd_sweet

    cmd_mix = build_ffmpeg_cmd(960, 720, "30/1", "in.mp4", "out.mp4", "bgm.mp3", "mix", 10.0, True, True, "sweet")
    fc = cmd_mix[cmd_mix.index("-filter_complex") + 1]
    assert AUDIO_FILTERS["sweet"] in fc and "afade=" in fc

    mp4_p, _ = build_output_paths({"video": str(tmp_path / "v.mp4"), "dich": None, "loinhac": None}, False, False, True, False, False, "1x1", None, "sweet")
    assert mp4_p.endswith("v_vietsub_sweet_1x1.mp4")

    # Verify FFmpeg parses and executes the exact sweet filter chain
    r = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=800:duration=0.3", "-af", AUDIO_FILTERS["sweet"], "-f", "null", "-"],
        capture_output=True, text=True,
    )
    assert r.returncode == 0, r.stderr


def test_cleanup_stale_outputs_keeps_newest(tmp_path):
    from meme_sub.cli import cleanup_stale_outputs

    keep = tmp_path / "clip_vietsub_lyrics_1x1.mp4"
    old = [tmp_path / "clip_vietsub_1x1.mp4", tmp_path / "clip_vietsub_lyrics_sweet_1x1.mp4"]
    srt = tmp_path / "clip_vietsub.srt"
    user_srt = tmp_path / "clip_notes.srt"
    src = tmp_path / "clip.mp4"
    for p in [keep, *old, srt, user_srt, src]:
        p.write_bytes(b"x")

    removed = cleanup_stale_outputs(str(tmp_path), "clip", (str(keep), str(srt)), (str(src),))

    assert keep.exists() and srt.exists() and src.exists()
    assert user_srt.exists()
    assert not any(p.exists() for p in old)
    assert len(removed) == 2


def test_fresh_target_overwrites_downloads(tmp_path):
    from meme_sub.fetch_audio import _fresh_target

    canonical = tmp_path / "song.mp3"
    dup = tmp_path / "song_2.mp3"
    dup_bak = tmp_path / "song_2.mp3.bak"
    for p in (canonical, dup, dup_bak):
        p.write_bytes(b"x")

    assert _fresh_target(str(tmp_path), "song", ".mp3") == str(canonical)
    assert canonical.exists() and not dup.exists() and not dup_bak.exists()


def test_raw_frame_cache_roundtrip(tmp_path):
    import subprocess
    from meme_sub.probe import extract_frames, frame_cache_dir, frames_ready, read_frame

    vid = tmp_path / "clip.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=64x48:rate=10:duration=1",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", str(vid)],
        check=True,
    )
    fdir = tmp_path / "raw"
    n = extract_frames(str(vid), str(fdir))
    assert n == 10
    frame = read_frame(str(fdir), 1)
    assert frame.shape == (48, 64, 3)
    assert frames_ready(str(fdir), str(vid)) == n
    assert frame_cache_dir(str(vid)).endswith(".meme_sub_cache\\" + frame_cache_dir(str(vid)).split("\\")[-1])


def test_blend_layer_bbox_and_wipe():
    from PIL import Image, ImageDraw
    from meme_sub.renderer import blend_layer, rgba_to_layer, wipe_alpha

    img = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
    ImageDraw.Draw(img).rectangle([4, 4, 5, 5], fill=(255, 0, 0, 255))
    layer = rgba_to_layer(img)
    assert layer["box"] == (4, 4, 6, 6)

    frame = np.zeros((10, 10, 3), dtype=np.uint8)
    blend_layer(frame, layer)
    assert frame[4, 4].tolist() == [0, 0, 255]
    assert frame[5, 5].tolist() == [0, 0, 255]
    assert frame[0, 0].tolist() == [0, 0, 0]

    a = wipe_alpha(layer, 4, 6, t=0.5, t0=0.0, t1=2.0)
    assert a.shape == (2, 2)
    assert a.min() >= 0.0 and a.max() <= 1.0

    # Horizontal + vertical offset blending with edge clipping
    frame_dx = np.zeros((10, 10, 3), dtype=np.uint8)
    blend_layer(frame_dx, layer, dy=2, dx=-5)
    assert frame_dx[6, 0].tolist() == [0, 0, 255]
    assert frame_dx[6, 1].tolist() == [0, 0, 0]
    blend_layer(frame_dx, layer, dy=0, dx=5)
    assert frame_dx[4, 9].tolist() == [0, 0, 255]


def test_extract_frames_checks_free_space(tmp_path, monkeypatch):
    import meme_sub.probe as probe
    from collections import namedtuple

    class Capture:
        def get(self, prop):
            return {probe.cv2.CAP_PROP_FRAME_WIDTH: 1440,
                    probe.cv2.CAP_PROP_FRAME_HEIGHT: 1080,
                    probe.cv2.CAP_PROP_FRAME_COUNT: 839,
                    probe.cv2.CAP_PROP_FPS: 30}.get(prop, 0)
        def release(self):
            pass

    monkeypatch.setattr(probe.cv2, "VideoCapture", lambda _: Capture())
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(probe.shutil, "disk_usage", lambda _: usage(10**10, 10**10 - 100, 100))
    monkeypatch.setattr(probe, "run_cmd", lambda _: pytest.fail("FFmpeg must not start when disk is full"))
    with pytest.raises(RuntimeError, match="Không đủ dung lượng"):
        probe.extract_frames("video.mp4", str(tmp_path / "raw"))


def test_extract_frames_removes_partial_data(tmp_path, monkeypatch):
    import meme_sub.probe as probe
    from collections import namedtuple

    class Capture:
        def get(self, prop):
            return {probe.cv2.CAP_PROP_FRAME_WIDTH: 64,
                    probe.cv2.CAP_PROP_FRAME_HEIGHT: 48,
                    probe.cv2.CAP_PROP_FRAME_COUNT: 10,
                    probe.cv2.CAP_PROP_FPS: 10}.get(prop, 0)
        def release(self):
            pass

    monkeypatch.setattr(probe.cv2, "VideoCapture", lambda _: Capture())
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(probe.shutil, "disk_usage", lambda _: usage(10**10, 0, 10**10))
    raw_dir = tmp_path / "raw"
    def fail(cmd):
        (raw_dir / "frames.bgr").write_bytes(b"partial")
        raise RuntimeError("FFmpeg failed")
    monkeypatch.setattr(probe, "run_cmd", fail)
    with pytest.raises(RuntimeError, match="FFmpeg failed"):
        probe.extract_frames("video.mp4", str(raw_dir))
    assert not (raw_dir / "frames.bgr").exists()
    assert not (raw_dir / "frames.json").exists()


def test_step_c_inpaint_does_not_bleed_tall_yellow_title():
    import cv2

    # 360p frame with tall yellow banner (y=6..54) containing dark text, pink lyrics right below (y=56..82)
    dirty = np.full((360, 480, 3), (220, 180, 120), dtype=np.uint8)
    cv2.rectangle(dirty, (60, 6), (420, 54), (10, 220, 250), -1)
    cv2.putText(dirty, "TITLE", (150, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (15, 15, 15), 3)
    cv2.putText(dirty, "LYRIC", (180, 76), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (180, 80, 245), 4)
    cv2.putText(dirty, "LYRIC", (180, 76), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 1)
    # Different clean_ref so erase_frame_lyrics triggers fallback inpainting
    mismatched_ref = np.full((360, 480, 3), (120, 140, 100), dtype=np.uint8)

    erased, used_c2 = erase_frame_lyrics(dirty, mismatched_ref, 0.5, frame_idx=1)
    assert used_c2 is True
    assert count_pink_pixels(erased, 0.5) == 0
    patch = erased[56:86, 150:330].astype(int)
    assert (patch[:, :, 2] - patch[:, :, 0]).max() < 25


def test_step_d_1x1_tall_yellow_title_clean_top_band():
    fg = np.full((360, 480, 3), 120, dtype=np.uint8)
    clean = np.full((360, 480, 3), 120, dtype=np.uint8)
    # Tall yellow banner reaches y=54 (> 74 * 0.5 = 37)
    clean[6:54, 60:420] = (10, 220, 250)
    out = apply_1x1_canvas(fg, clean, "blur_clean", "medium", 480, 0.5)
    top_band = out[0:55, :, :]
    assert abs(int(top_band[:, :, 2].mean()) - int(top_band[:, :, 0].mean())) < 5


def test_apply_layout_overrides_and_verify(tmp_path):
    import json
    from meme_sub.cli import _apply_layout_overrides

    W, H, s = 960, 720, 1.0
    draw = ImageDraw.Draw(Image.new("RGBA", (W, H)))
    f_title = ImageFont.truetype(FONT_UI_BOLD, 25)
    f_dlg = ImageFont.truetype(FONT_UI_BOLD, 22)
    title_orig = (60, 14, 900, 130)
    title_box = compute_bubble_box(draw, "title", title_orig, "Tiêu đề mẫu", f_title, W, H, s)
    dlg_orig = (100, 260, 380, 310)
    dlg_box = compute_bubble_box(draw, "dialog", dlg_orig, "Xin chào bạn rất nhiều nhé", f_dlg, W, H, s)
    seg_layouts = [(1, 30, 0, [("dialog", dlg_orig, dlg_box, "Xin chào bạn rất nhiều nhé", f_dlg, "Bạn")])]

    ov = tmp_path / "ov.json"
    ov.write_text(json.dumps({
        "title_box": [120, 10, 840, 150],
        "bubbles": {"0:0": [80, 150, 280, 240]},
        "added_bubbles": {"0": [{"kind": "dialog", "role": "Kẻ thù", "text": "Câu thêm tay", "box": [320, 260, 540, 340]}]},
    }), encoding="utf-8")
    new_t, new_tbox, new_ft, skip_t, skip_b = _apply_layout_overrides(
        str(ov), "Tiêu đề mẫu rất dài cần xuống dòng gọn", title_box, f_title, seg_layouts, draw, W, H, s
    )
    assert skip_t and new_tbox == (120, 10, 840, 150)
    assert (0, 0) in skip_b and seg_layouts[0][3][0][2] == (80, 150, 280, 240)
    assert (0, 1) in skip_b and seg_layouts[0][3][1][2] == (320, 260, 540, 340)
    # Overridden dialog moved into y=150 (<165) must pass verify_layout without AssertionError
    verify_layout(title_orig, new_tbox, seg_layouts, W, H, s, skip_title=skip_t, skip_bubbles=skip_b)
    assert new_ft is not None and new_t


def test_ai_detect_load_step_a_and_keyframes(tmp_path):
    import json
    from meme_sub.ai_detect import build_ai_step_a, load_ai_detect, track_ai_bubbles
    from meme_sub.layout import compute_bubble_box, layout_segment

    W, H, fps = 960, 720, 10.0
    p = tmp_path / "ai.json"
    p.write_text(json.dumps({
        "coord_space": "norm1000",
        "logo_box": [10, 10, 150, 80],
        "lyric_box": [350, 150, 650, 220],
        "title": {"src": "标题", "vi": "Tiêu đề AI", "box": [200, 30, 800, 120]},
        "items": [
            {"t0": 0.0, "t1": 2.0, "kind": "dialog", "role": "Bạn", "src": "hi", "vi": "Câu đầu tiên", "box": [360, 360, 620, 430]},
            {"t0": 0.0, "t1": 4.0, "kind": "label", "role": "Bạn", "keyframes": [
                {"t": 0.0, "box": [450, 620, 540, 680]},
                {"t": 4.0, "box": [650, 620, 740, 680]},
            ]},
            {"t0": 2.0, "t1": 4.0, "kind": "dialog", "role": "Bạn", "src": "yo", "vi": "Câu thứ hai", "box": [360, 360, 620, 430]},
        ],
    }), encoding="utf-8")

    ai = load_ai_detect(str(p), W, H)
    assert ai["logo_box"] == (10, 7, 144, 58)
    assert ai["lyric_box"] == (336, 108, 624, 158)

    schedule = list(range(1, 41))
    diag = []
    title_cue, title_orig, matched, seg_ai, main_dur, wrap = build_ai_step_a(
        ai, W, H, fps, 40, [(1, 40)], False, schedule, False, diag=diag,
    )
    assert title_cue[2] == "Tiêu đề AI" and len(matched) == 2 and not wrap
    assert diag == [(1, 20, 1, 1, 1), (21, 40, 1, 1, 1)]
    # Midpoint of seg 0 (t=1.0s) interpolates label x0=(450+50)=500 norm1000 -> 480px
    assert matched[0][3][1][1][0] == 480

    draw = ImageDraw.Draw(Image.new("RGBA", (W, H)))
    f_title = ImageFont.truetype(FONT_UI_BOLD, 25)
    title_box = compute_bubble_box(draw, "title", title_orig, title_cue[2], f_title, W, H, 1.0)
    seg_layouts = [(s, e, si, layout_segment(draw, items, W, H, 1.0)) for s, e, si, items in matched]
    verify_layout(title_orig, title_box, seg_layouts, W, H, 1.0)

    tracks = track_ai_bubbles(
        list(range(1, 21)), 1, seg_layouts[0][3], seg_ai[0], fps, H, W,
        title_box=title_box, lyric_floor=0, main_dur=main_dur, wrap_loops=wrap,
    )
    # Bubble 1 is the moving label; frame 1 shifts left vs midpoint, frame 20 shifts right
    assert 1 in tracks and 0 not in tracks
    assert tracks[1][1][0] < 0 < tracks[1][20][0]


def test_layout_low_res_edge_and_lyric_floor_slack():
    W, H, s = 480, 270, 270 / 720.0
    draw = ImageDraw.Draw(Image.new("RGBA", (W, H)))
    title_orig = (103, 15, 379, 46)
    f_title = ImageFont.truetype(FONT_UI_BOLD, 14)
    title_box = compute_bubble_box(draw, "title", title_orig, "Tiêu đề mẫu", f_title, W, H, s)

    # Dialog at oy0=78 (>= lyric_floor=61) shifts down so by0 >= 61; label near left edge clamps to edge=4
    built = layout_segment(
        draw,
        [
            ("dialog", (29, 78, 127, 94), "Non nước nơi này quả thực tuyệt sắc", "Vương An Thạch"),
            ("label", (26, 204, 72, 221), "Vương An Thạch", None),
        ],
        W, H, s,
    )
    assert built[0][2][1] >= int(165 * s)
    assert built[1][2][0] >= 4
    verify_layout(title_orig, title_box, [(1, 30, 0, built)], W, H, s)

    # check_lyric_band=False allows dialog intentionally placed above 165*s (e.g. --only-a)
    high_dlg = layout_segment(draw, [("dialog", (120, 48, 300, 62), "Thoại cao", "Bạn")], W, H, s)
    verify_layout((100, 10, 380, 24), (94, 4, 386, 30), [(1, 30, 0, high_dlg)], W, H, s, check_lyric_band=False)


def test_export_ai_grid_and_cli(tmp_path):
    from pathlib import Path
    import subprocess
    from meme_sub.ai_detect import export_ai_grid
    from meme_sub.cli import main as cli_main

    vid = tmp_path / "videodich.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi",
         "-i", "color=c=gray:s=320x240:r=10:d=1.2", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(vid)],
        check=True,
    )
    out = tmp_path / "custom_grid"
    (out / "grid_999.png").parent.mkdir(parents=True, exist_ok=True)
    (out / "grid_999.png").write_bytes(b"stale")
    res = export_ai_grid(str(vid), str(out), step_sec=0.5, cols=2, rows=2, cell_w=240)
    assert res["frames"] == 4  # f0, f5, f10, last f11
    assert res["pages"] == 1
    assert not (out / "grid_999.png").exists()
    assert Path(res["files"][0]).is_file()

    cli_main(["--dir", str(tmp_path), "--export-grid", "--grid-step", "0.5"])
    assert (tmp_path / "ai_grid" / "grid_001.png").is_file()


def test_split_scenes_splits_fade_to_black_only(tmp_path):
    import cv2
    from meme_sub.probe import has_capcut_endcard, split_scenes

    fdir = tmp_path / "fade"
    fdir.mkdir()
    # Step <= 18 per frame (< cut_thr=25) through black valley, then dim dark outro (mean < 35).
    lum = [120] * 6 + [102, 84, 66, 48, 30, 12, 0, 15, 33, 51, 69, 87, 105] + [120] * 7 + [20] * 5
    for idx, v in enumerate(lum, 1):
        cv2.imwrite(str(fdir / f"{idx:06d}.png"), np.full((90, 160, 3), v, dtype=np.uint8))
    scenes = split_scenes(str(fdir), len(lum))
    assert len(scenes) == 3
    assert scenes[0][1] < 13 <= scenes[1][0]
    assert scenes[2][0] == len(lum) - 4
    assert has_capcut_endcard(str(fdir), scenes, 10.0) is True


def test_step_c_erases_dim_fade_lyrics_and_prefers_clean_first_frame(tmp_path):
    import cv2
    from meme_sub.lyric_erase import count_lyric_pixels, find_clean_refs

    fdir = tmp_path / "c"
    fdir.mkdir()
    clean = np.full((270, 480, 3), 120, dtype=np.uint8)
    dirty = clean.copy()
    dirty[90:110, 215:265] = (135, 84, 237)
    dim = np.full((270, 480, 3), 50, dtype=np.uint8)
    dim[90:110, 215:265] = (51, 34, 75)

    # Frame 1 is bright and clean; frames 2..10 all have lyrics (frame 2 is dark fade).
    cv2.imwrite(str(fdir / "000001.png"), clean)
    cv2.imwrite(str(fdir / "000002.png"), dim)
    for idx in range(3, 11):
        cv2.imwrite(str(fdir / f"{idx:06d}.png"), dirty)

    refs = find_clean_refs(str(fdir), [(1, 10)], 270 / 720.0, (210, 80, 270, 120))
    assert np.array_equal(refs[0], clean)
    assert count_lyric_pixels(dim, 270 / 720.0, (210, 80, 270, 120)) > 20
    erased, _ = erase_frame_lyrics(dim, refs[0], 270 / 720.0, frame_idx=2, lyric_box=(210, 80, 270, 120))
    assert count_lyric_pixels(erased, 270 / 720.0, (210, 80, 270, 120)) == 0
