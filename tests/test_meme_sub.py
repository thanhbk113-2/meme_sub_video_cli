"""Unit tests for meme_sub CLI modules."""
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from meme_sub.cli import build_output_paths
from meme_sub.detector import parse_dialog_srt, parse_lyric_srt
from meme_sub.layout import compute_bubble_box, layout_segment, verify_layout
from meme_sub.logo_clean import detect_logo_box
from meme_sub.lyric_erase import count_pink_pixels, erase_frame_lyrics
from meme_sub.renderer import FONT_LYRIC_VI, FONT_UI_BOLD, apply_1x1_canvas, validate_vn_font


def test_parse_lyric_srt(tmp_path):
    p = tmp_path / "loinhac.srt"
    p.write_text("1\n00:00:00,000 --> 00:00:03,500\n请不要带我走\nXin đừng mang tôi đi\n\n", encoding="utf-8-sig")
    res = parse_lyric_srt(str(p))
    assert len(res) == 1
    assert res[0] == (0.0, 3.5, "请不要带我走", "Xin đừng mang tôi đi")


def test_parse_dialog_srt(tmp_path):
    p = tmp_path / "dich.srt"
    p.write_text(
        "1\n00:00:00,000 --> 00:00:21,000\nTiêu đề mẫu\n\n"
        "2\n00:00:03,000 --> 00:00:05,000\n[Anh em] Mới vào bài đã thấy lạnh gáy\n",
        encoding="utf-8",
    )
    title, cues = parse_dialog_srt(str(p))
    assert title[2] == "Tiêu đề mẫu"
    assert cues == [(3.0, 5.0, "Anh em", "Mới vào bài đã thấy lạnh gáy")]

    # Compact SRT with no blank lines between cues
    p2 = tmp_path / "compact.srt"
    p2.write_text(
        "\n1\n00:00:00,000 --> 00:00:21,000\nTiêu đề\n"
        "2\n00:00:00,000 --> 00:00:02,600\n[Kẻ thù] Thoại 1\n"
        "3\n00:00:02,600 --> 00:00:04,800\n[Bạn] Thoại 2\n",
        encoding="utf-8",
    )
    t2, c2 = parse_dialog_srt(str(p2))
    assert t2[2] == "Tiêu đề"
    assert c2 == [(0.0, 2.6, "Kẻ thù", "Thoại 1"), (2.6, 4.8, "Bạn", "Thoại 2")]


def test_vn_fonts_support_all_diacritics():
    validate_vn_font(FONT_UI_BOLD, 24)
    validate_vn_font(FONT_LYRIC_VI, 26)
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
    ]
    built = layout_segment(draw, items, W, H, s)
    verify_layout(title_orig, title_box, [(1, 60, 0, built)], W, H, s)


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


def test_output_srt_never_overwrites_input_dich(tmp_path):
    v = tmp_path / "videodich.mp4"
    d = tmp_path / "videodich_vietsub.srt"
    v.write_bytes(b"")
    d.write_text("", encoding="utf-8")
    _, out_srt = build_output_paths({"video": str(v), "dich": str(d), "loinhac": None, "mp3": None}, False, False, True, False, False, "keep", None)
    assert out_srt != str(d)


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

    for name in ("videodich.mp4", "dich.srt", "loinhac.srt", "nhac.mp3"):
        (tmp_path / name).write_bytes(b"x")
    args = SimpleNamespace(
        dir=str(tmp_path), video=None, dich=None, loinhac=None, mp3=None, skip_a=False, only_a=True
    )
    inp = resolve_inputs(args)
    assert inp["dich"] is not None
    assert inp["loinhac"] is None and inp["mp3"] is None

    with pytest.raises(SystemExit):
        main(["--skip-a", "--only-a"])

    args_skip_mp3 = SimpleNamespace(
        dir=str(tmp_path), video=None, dich=None, loinhac=None, mp3="nhac.mp3", skip_a=False, only_a=False, skip_mp3=True
    )
    inp2 = resolve_inputs(args_skip_mp3)
    assert inp2["loinhac"] is not None
    assert inp2["mp3"] is None


def test_detect_title_box_includes_red_suffix_and_erases_blue_glow(tmp_path):
    import cv2
    from meme_sub.detector import detect_title_box
    from meme_sub.lyric_erase import count_lyric_pixels

    fdir = tmp_path / "fr"
    fdir.mkdir()
    im = np.full((720, 960, 3), 140, dtype=np.uint8)
    # Yellow title part + Red suffix part, both with dark outline
    cv2.putText(im, "TITLE ", (180, 75), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 0, 0), 7)
    cv2.putText(im, "TITLE ", (180, 75), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (15, 220, 250), 3)
    cv2.putText(im, "RED", (560, 75), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 0, 0), 7)
    cv2.putText(im, "RED", (560, 75), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (15, 20, 240), 3)
    # Blue-glow + white-core lyrics inside custom box (380, 100, 580, 155)
    cv2.putText(im, "LYRIC", (420, 140), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 160, 80), 8)
    cv2.putText(im, "LYRIC", (420, 140), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)
    cv2.imwrite(str(fdir / "000001.png"), im)

    tx0, ty0, tx1, ty1 = detect_title_box(str(fdir), 720, 960)
    assert tx0 <= 185 and tx1 >= 630

    clean = np.full((720, 960, 3), 140, dtype=np.uint8)
    lbox = (380, 100, 580, 155)
    assert count_lyric_pixels(im, 1.0, lbox) > 50
    erased, _ = erase_frame_lyrics(im, clean, 1.0, frame_idx=1, lyric_box=lbox)
    assert count_lyric_pixels(erased, 1.0, lbox) == 0
