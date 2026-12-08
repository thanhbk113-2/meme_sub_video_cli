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


@pytest.mark.parametrize("speech, expected", [(True, "LỆCH"), (False, "ok")])
def test_dry_run_checks_raw_frames_without_cleaning_or_rendering(tmp_path, monkeypatch, capsys, speech, expected):
    import cv2
    from meme_sub import cli

    (tmp_path / "videodich.mp4").write_bytes(b"video")
    srt = "1\n00:00:00,000 --> 00:00:01,000\nTiêu đề\n\n"
    if speech:
        srt += "2\n00:00:00,000 --> 00:00:01,000\n[Người nói] Xin chào\n"
    (tmp_path / "dich.srt").write_text(srt, encoding="utf-8")
    monkeypatch.setenv("MEME_SUB_FRAME_CACHE_MB", "0")
    monkeypatch.setattr(cli, "probe_media", lambda path: {
        "width": 960, "height": 720, "fps": 4.0, "fps_str": "4/1",
        "nb_frames": 4, "duration": 1.0, "has_audio": False, "audio_duration": 0.0,
    })

    def extract(video, raw_dir, start):
        import os
        os.makedirs(raw_dir)
        frame = np.full((720, 960, 3), 140, dtype=np.uint8)
        for i in range(1, 5):
            cv2.imencode(".png", frame)[1].tofile(os.path.join(raw_dir, f"{i:06d}.png"))
        return 4

    def forbidden(*args, **kwargs):
        pytest.fail("dry-run must not clean frames, require fonts, or render output")

    monkeypatch.setattr(cli, "extract_frames", extract)
    for name in ("validate_vn_font", "detect_logo_box", "clean_logo_dir", "count_lyric_pixels",
                 "find_clean_refs", "detect_title_box", "layout_segment", "build_ffmpeg_cmd",
                 "build_output_paths"):
        monkeypatch.setattr(cli, name, forbidden)
    cli.main(["--dir", str(tmp_path), "--dry-run", "--preview-only"])
    output = capsys.readouterr().out
    assert f"boxes=0 cues={int(speech)} labels=0 {expected}" in output
    assert f"lệch boxes/cues: {int(speech)}/1 subsegment" in output
    assert sorted(p.name for p in tmp_path.iterdir()) == ["dich.srt", "videodich.mp4"]


def test_dry_run_rejects_skip_a(tmp_path, capsys):
    from meme_sub.cli import main

    with pytest.raises(SystemExit) as exc:
        main(["--dir", str(tmp_path), "--dry-run", "--skip-a"])
    assert exc.value.code == 2
    assert "--dry-run" in capsys.readouterr().err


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


def test_layout_wraps_staggered_dialogs_at_360p():
    draw = ImageDraw.Draw(Image.new("RGBA", (480, 360)))
    items = [
        ("dialog", (19, 111, 116, 131), "Dám cướp hết spotlight của mình…", "Gia Hào"),
        ("dialog", (128, 198, 249, 218), "Chắc chắn là quên lời rồi.", "Con nuôi"),
        ("dialog", (258, 219, 449, 239), "Không báo trước mà dám hát kiểu này à?", "Bạn cùng bàn"),
    ]
    built = layout_segment(draw, items, 480, 360, 0.5)
    verify_layout((20, 10, 450, 30), (14, 4, 456, 36), [(417, 510, 0, built)], 480, 360, 0.5)


def test_white_dialog_keeps_leading_glyph_with_compressed_gray_outline():
    import cv2
    from meme_sub.detector import _extract_boxes

    frame = np.full((360, 480, 3), 140, dtype=np.uint8)
    # Compression lifts the leading glyph's black outline above 55.
    for x0, x1, outline in ((290, 305, 60), (315, 455, 0)):
        cv2.rectangle(frame, (x0 - 2, 260), (x1 + 2, 281), (outline,) * 3, -1)
        cv2.rectangle(frame, (x0, 263), (x1, 278), (255,) * 3, -1)
    boxes = _extract_boxes([frame] * 7, 90, 287, False, 0.5)
    assert len(boxes) == 1
    assert boxes[0][0] <= 290 and boxes[0][2] >= 455


def test_dialog_survives_two_unreadable_samples():
    import cv2
    from meme_sub.detector import _extract_boxes

    blank = np.full((360, 480, 3), 140, dtype=np.uint8)
    text = blank.copy()
    cv2.putText(text, "DIALOG", (160, 175), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 4)
    cv2.putText(text, "DIALOG", (160, 175), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)
    boxes = _extract_boxes([text] * 5 + [blank] * 2, 90, 287, False, 0.5)
    assert len(boxes) == 1


def test_yellow_label_with_compressed_gray_outline():
    import cv2
    from meme_sub.detector import _extract_boxes

    frame = np.full((360, 480, 3), 140, dtype=np.uint8)
    cv2.rectangle(frame, (170, 247), (193, 270), (60,) * 3, -1)
    cv2.rectangle(frame, (173, 250), (190, 267), (0, 240, 240), -1)
    assert len(_extract_boxes([frame], 80, 357, True, 0.5)) == 1


def test_yellow_label_rejects_orange_costume_trim():
    import cv2
    from meme_sub.detector import _extract_boxes

    frame = np.full((720, 960, 3), 140, dtype=np.uint8)
    for x, color in ((100, (25, 195, 250)), (500, (15, 220, 250))):
        cv2.rectangle(frame, (x - 3, 370), (x + 43, 403), (0, 0, 0), -1)
        cv2.rectangle(frame, (x, 373), (x + 40, 400), color, -1)
    boxes = _extract_boxes([frame] * 7, 160, 715, True, 1.0)
    assert len(boxes) == 1
    assert boxes[0][0] >= 495


def test_yellow_label_does_not_absorb_nearby_stage_detail():
    import cv2
    from meme_sub.detector import _extract_boxes

    frame = np.full((360, 480, 3), 140, dtype=np.uint8)
    cv2.rectangle(frame, (168, 246), (194, 270), (60,) * 3, -1)
    cv2.rectangle(frame, (171, 249), (191, 267), (0, 240, 240), -1)
    cv2.rectangle(frame, (148, 250), (162, 265), (60,) * 3, -1)
    cv2.rectangle(frame, (150, 252), (160, 263), (0, 240, 240), -1)
    boxes = _extract_boxes([frame], 80, 357, True, 0.5)
    label = next(box for box in boxes if box[2] >= 191)
    assert label[0] >= 168


def test_narrow_punctuation_joins_dialog_before_size_filter():
    import cv2
    from meme_sub.detector import _extract_boxes

    frame = np.full((360, 480, 3), 140, dtype=np.uint8)
    for x0, x1 in ((164, 263), (278, 281)):
        cv2.rectangle(frame, (x0 - 2, 154), (x1 + 2, 176), (0,) * 3, -1)
        cv2.rectangle(frame, (x0, 157), (x1, 173), (255,) * 3, -1)
    boxes = _extract_boxes([frame], 90, 287, False, 0.5)
    assert len(boxes) == 1
    assert boxes[0][2] >= 278


def test_white_dialog_fragments_join_without_merging_distant_speakers():
    import cv2
    from meme_sub.detector import _extract_boxes

    frame = np.full((360, 480, 3), 140, dtype=np.uint8)
    for x in (50, 71, 91):
        cv2.putText(frame, "?", (x, 278), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 0, 0), 4)
        cv2.putText(frame, "?", (x, 278), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (255, 255, 255), 1)
    for x, y, w in ((120, 160, 190), (300, 262, 150)):
        cv2.rectangle(frame, (x - 2, y - 2), (x + w + 2, y + 18), (0, 0, 0), -1)
        cv2.rectangle(frame, (x, y), (x + w, y + 16), (255, 255, 255), -1)
    boxes = _extract_boxes([frame], 90, 287, False, 0.5)
    assert len(boxes) == 3
    assert boxes[0][0] < 55 and boxes[0][2] > 95
    assert boxes[1][1] < 170
    assert boxes[2][0] > 290


def test_extended_truncated_subsegment_and_sparse_white_blob_filter(tmp_path):
    import cv2
    from meme_sub.detector import _extract_boxes, match_cues_to_subsegments

    fdir = tmp_path / "fr2"
    fdir.mkdir()
    im = np.full((720, 960, 3), 80, dtype=np.uint8)
    # Sparse white silhouette blob (low fill ratio like mic stand/cat face)
    cv2.line(im, (445, 205), (495, 355), (0, 0, 0), 8)
    cv2.line(im, (445, 205), (495, 355), (255, 255, 255), 3)
    # Dense white text box with dark shadow outline
    cv2.putText(im, "DIALOGUE", (102, 422), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 7)
    cv2.putText(im, "DIALOGUE", (100, 420), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)
    for i in range(1, 11):
        cv2.imwrite(str(fdir / f"{i:06d}.png"), im)

    boxes = _extract_boxes([im], 180, 575, False, 1.0)
    assert len(boxes) == 1 and boxes[0][0] < 120

    # Truncated extended tail slice (1, 4) vs base subsegment (1, 10) must not KeyError
    ext_subs = [(1, 10, 1, 10, 0), (11, 14, 1, 4, 0)]
    matched = match_cues_to_subsegments(
        [(1, 10, 0)], str(fdir), 720, 30.0, [(0.0, 0.5, "A", "Cau 1")], 10 / 30.0, total_subsegments=ext_subs
    )
    assert len(matched) == 2 and matched[1][3][0][0] == "dialog"


def test_label_only_srt_cues_extra_labels_and_nudge(tmp_path):
    import cv2
    from PIL import Image, ImageDraw
    from meme_sub.detector import match_cues_to_subsegments, parse_dialog_srt
    from meme_sub.layout import layout_segment, verify_layout

    srt = tmp_path / "d.srt"
    srt.write_text(
        "1\n00:00:00,000 --> 00:00:05,000\nTieu de\n\n"
        "2\n00:00:00,000 --> 00:00:05,000\n[Bạn thân]\n\n"
        "3\n00:00:00,000 --> 00:00:05,000\n[Giám khảo] Câu thoại ngắn ở dưới\n\n"
        "4\n00:00:00,000 --> 00:00:05,000\n[Bạn]\n",
        encoding="utf-8",
    )
    _, cues = parse_dialog_srt(str(srt))
    assert [(r, t) for _, _, r, t in cues] == [("Bạn thân", ""), ("Giám khảo", "Câu thoại ngắn ở dưới"), ("Bạn", "")]

    fdir = tmp_path / "fr3"
    fdir.mkdir()
    im = np.full((720, 960, 3), 80, dtype=np.uint8)
    # Upper yellow labels near y=343..374 + lower yellow label near y=680..710 + white dialog near y=395..435
    for x, y in ((230, 368), (690, 368), (170, 704)):
        cv2.putText(im, "LBL", (x + 2, y + 2), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 0), 7)
        cv2.putText(im, "LBL", (x, y), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (15, 220, 250), 3)
    cv2.putText(im, "SPEECH", (142, 427), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 7)
    cv2.putText(im, "SPEECH", (140, 425), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)
    for i in range(1, 11):
        cv2.imwrite(str(fdir / f"{i:06d}.png"), im)

    # Label-only cues attach left->right to leftover yellow tags without matching white speech boxes
    m1 = match_cues_to_subsegments([(1, 10, 0)], str(fdir), 720, 30.0, cues, 0.33)
    lbls1 = sorted(((b[2], b[1][0]) for b in m1[0][3] if b[0] == "label"), key=lambda p: p[1])
    assert [name for name, _ in lbls1] == ["Giám khảo", "Bạn thân", "Bạn"]

    # CLI extra_labels fallback works cleanly when SRT omits label-only cues
    speech_only = [c for c in cues if c[3]]
    m2 = match_cues_to_subsegments([(1, 10, 0)], str(fdir), 720, 30.0, speech_only, 0.33, extra_labels=["Bạn thân", "Bạn"])
    lbls2 = sorted(((b[2], b[1][0]) for b in m2[0][3] if b[0] == "label"), key=lambda p: p[1])
    assert [name for name, _ in lbls2] == ["Giám khảo", "Bạn thân", "Bạn"]

    # Closely stacked label + dialog nudges cleanly without overlap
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


def test_track_moving_bubbles_follows_sliding_yellow_label(tmp_path):
    import cv2
    from meme_sub.detector import detect_subsegment_boxes, track_moving_bubbles
    from meme_sub.renderer import blend_layer, render_bubble_overlay, rgba_to_layer

    fdir = tmp_path / "mv"
    fdir.mkdir()
    H, W = 720, 960
    # Yellow label slides from x=600 on frame 1 -> settles at x=500 on frames 4..12; frame 2 blurred out
    xs = [600, None, 550, *([500] * 9)]
    for idx, x in enumerate(xs, 1):
        im = np.full((H, W, 3), 120, dtype=np.uint8)
        if x is not None:
            cv2.putText(im, "ROLE", (x + 2, 622), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 7)
            cv2.putText(im, "ROLE", (x, 620), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (15, 220, 250), 3)
        cv2.imwrite(str(fdir / f"{idx:06d}.png"), im)

    _, y_boxes = detect_subsegment_boxes(str(fdir), 1, len(xs), H)
    assert len(y_boxes) == 1
    orig = y_boxes[0]
    draw = ImageDraw.Draw(Image.new("RGBA", (W, H)))
    font = ImageFont.truetype(FONT_UI_BOLD, 22)
    b_box = compute_bubble_box(draw, "label", orig, "Nhân vật", font, W, H, 1.0)
    bubbles = [("label", orig, b_box, "Nhân vật", font, None)]

    tracks = track_moving_bubbles(str(fdir), list(range(1, len(xs) + 1)), bubbles, H, W, title_box=(50, 10, 910, 66))
    assert 0 in tracks
    assert tracks[0][1][0] > tracks[0][3][0] > tracks[0][len(xs)][0] == 0
    assert tracks[0][2][0] > tracks[0][3][0]  # missing frame 2 interpolated between frame 1 and frame 3

    layer = rgba_to_layer(render_bubble_overlay(W, H, bubbles[0], 1.0))
    for fi, x0_exp, x1_exp in ((1, 599, 676), (3, 549, 626), (len(xs), 499, 576)):
        dx, dy = tracks[0][fi]
        assert b_box[0] + dx <= x0_exp and b_box[2] + dx >= x1_exp
        fr = cv2.imread(str(fdir / f"{fi:06d}.png"))
        blend_layer(fr, layer, dx=dx, dy=dy)
        # No original yellow/outline pixels remain uncovered around the bubble
        outside_l = fr[595:625, x0_exp - 20:b_box[0] + dx - 4]
        outside_r = fr[595:625, b_box[2] + dx + 4:x1_exp + 20]
        assert (outside_l.size == 0 or np.all(outside_l[:, :, 2] < 160))
        assert (outside_r.size == 0 or np.all(outside_r[:, :, 2] < 160))


def test_track_moving_bubbles_skips_static(tmp_path):
    import cv2
    from meme_sub.detector import detect_subsegment_boxes, track_moving_bubbles

    fdir = tmp_path / "st"
    fdir.mkdir()
    H, W = 720, 960
    im = np.full((H, W, 3), 120, dtype=np.uint8)
    cv2.putText(im, "ROLE", (402, 622), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 7)
    cv2.putText(im, "ROLE", (400, 620), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (15, 220, 250), 3)
    for idx in range(1, 11):
        cv2.imwrite(str(fdir / f"{idx:06d}.png"), im)

    _, y_boxes = detect_subsegment_boxes(str(fdir), 1, 10, H)
    draw = ImageDraw.Draw(Image.new("RGBA", (W, H)))
    font = ImageFont.truetype(FONT_UI_BOLD, 22)
    b_box = compute_bubble_box(draw, "label", y_boxes[0], "Nhân vật", font, W, H, 1.0)
    bubbles = [("label", y_boxes[0], b_box, "Nhân vật", font, None)]
    assert track_moving_bubbles(str(fdir), list(range(1, 11)), bubbles, H, W) == {}

    # One-sided yellow background bleed touching left edge must NOT trigger jitter
    for idx in (4, 5):
        bleed = im.copy()
        cv2.rectangle(bleed, (365, 598), (402, 622), (15, 220, 250), -1)
        cv2.imwrite(str(fdir / f"{idx:06d}.png"), bleed)
    assert track_moving_bubbles(str(fdir), list(range(1, 11)), bubbles, H, W) == {}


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


def test_matching_splits_long_segments_at_cue_boundaries(monkeypatch):
    import meme_sub.detector as detector
    calls = []
    def boxes(directory, start, end, height):
        calls.append((start, end))
        count = 3 if end <= 20 else 2
        return [(10 + i * 100, 200, 70 + i * 100, 230) for i in range(count)], []
    monkeypatch.setattr(detector, "detect_subsegment_boxes", boxes)
    cues = [(0, 2, str(i), "first") for i in range(3)]
    cues += [(2, 4, str(i), "second") for i in range(2)]
    diag = []
    result = detector.match_cues_to_subsegments([(1, 40, 0)], "unused", 720, 10, cues, 4, diag=diag)
    assert [(s, e) for s, e, _, _ in result] == [(1, 20), (21, 40)]
    assert [(nb, nc) for _, _, nb, nc, _ in diag] == [(3, 3), (2, 2)]
    assert (1, 20) in calls and (21, 40) in calls


def test_matching_splits_extended_tail_at_output_cue_boundaries(monkeypatch):
    import meme_sub.detector as detector
    monkeypatch.setattr(detector, "detect_subsegment_boxes", lambda *args: ([(10, 200, 70, 230)], []))
    cues = [(0, 2, "A", "first"), (2, 4, "A", "second"), (4, 5, "A", "third")]
    result = detector.match_cues_to_subsegments(
        [(1, 40, 0)], "unused", 720, 10, cues, 4,
        total_subsegments=[(1, 40, 1, 40, 0), (41, 50, 1, 10, 0)])
    assert [(s, e) for s, e, _, _ in result] == [(1, 20), (21, 40), (41, 50)]
    assert result[-1][3][0][2] == "third"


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


def test_shaking_yellow_label_recovers_full_width_without_track_jump(tmp_path):
    import cv2
    from meme_sub.detector import detect_subsegment_boxes, track_moving_bubbles

    fdir = tmp_path / "shake_lbl"
    fdir.mkdir()
    H, W = 360, 480
    # Two-glyph yellow label (wide left + narrow right) shaking +/-2px so pixel mean < 0.75 drops right glyph
    shifts = [0, 2, -2, 2, 0, -2, 2, -2, 0]
    for idx, dx in enumerate(shifts, 1):
        im = np.full((H, W, 3), 90, dtype=np.uint8)
        lx0, rx0 = 70 + dx, 94 + dx
        cv2.rectangle(im, (lx0 - 1, 336), (lx0 + 18, 353), (10, 10, 10), -1)
        cv2.rectangle(im, (lx0 + 1, 338), (lx0 + 16, 351), (15, 220, 250), -1)
        cv2.rectangle(im, (rx0 - 1, 336), (rx0 + 9, 353), (10, 10, 10), -1)
        cv2.rectangle(im, (rx0 + 1, 338), (rx0 + 7, 351), (15, 220, 250), -1)
        cv2.imwrite(str(fdir / f"{idx:06d}.png"), im)

    _, y_boxes = detect_subsegment_boxes(str(fdir), 1, len(shifts), H)
    assert len(y_boxes) == 1
    orig = y_boxes[0]
    assert orig[0] <= 73 and orig[2] >= 101

    draw = ImageDraw.Draw(Image.new("RGBA", (W, H)))
    font = ImageFont.truetype(FONT_UI_BOLD, 12)
    b_box = compute_bubble_box(draw, "label", orig, "Cương thi", font, W, H, 0.5)
    assert track_moving_bubbles(str(fdir), list(range(1, len(shifts) + 1)), [("label", orig, b_box, "Cương thi", font, None)], H, W) == {}


def test_match_cues_silent_entry_and_no_role_swap(monkeypatch):
    import meme_sub.detector as detector

    left_box = (60, 335, 105, 355)
    right_box = (245, 280, 285, 300)
    dlg_box = (20, 175, 165, 212)

    def fake_boxes(directory, start, end, height):
        if end <= 30:
            return [], [left_box, right_box]
        if end <= 60:
            return [], [right_box]  # left label temporarily occluded/sliding
        return [dlg_box], [left_box, right_box]

    monkeypatch.setattr(detector, "detect_subsegment_boxes", fake_boxes)
    cues = [
        (0.0, 2.0, "Right", ""),
        (2.0, 4.0, "Left", ""),
        (2.0, 4.0, "Right", ""),
        (4.0, 6.0, "Left", "Xin chào"),
        (4.0, 6.0, "Right", ""),
    ]
    subs = [(1, 30, 0), (31, 60, 0), (61, 90, 0)]
    matched = detector.match_cues_to_subsegments(subs, "unused", 360, 15.0, cues, 6.0)

    seg0_lbls = {it[2]: it[1] for it in matched[0][3] if it[0] == "label"}
    assert seg0_lbls == {"Left": left_box, "Right": right_box}
    seg1_lbls = {it[2]: it[1] for it in matched[1][3] if it[0] == "label"}
    assert seg1_lbls == {"Right": right_box, "Left": left_box}


def test_detect_title_box_captures_tall_two_line_title(tmp_path):
    import cv2
    from meme_sub.detector import detect_title_box

    fdir = tmp_path / "tall_title"
    fdir.mkdir()
    pil = Image.new("RGB", (960, 720), (110, 110, 110))
    d = ImageDraw.Draw(pil)
    font = ImageFont.truetype(FONT_UI_BOLD, 44)
    # Line 1 near top, Line 2 extending past y=105 down to ~138
    d.text((140, 18), "LINE ONE TITLE", font=font, fill=(250, 220, 15), stroke_width=4, stroke_fill=(0, 0, 0))
    d.text((280, 78), "LINE TWO", font=font, fill=(250, 220, 15), stroke_width=4, stroke_fill=(0, 0, 0))
    im = cv2.cvtColor(np.array(pil), cv2.COLOR_RGB2BGR)
    cv2.imwrite(str(fdir / "000001.png"), im)

    tx0, ty0, tx1, ty1 = detect_title_box(str(fdir), 720, 960)
    assert tx0 <= 145 and ty0 <= 36 and tx1 >= 440 and ty1 >= 120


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
