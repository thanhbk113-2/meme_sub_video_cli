import json
import threading
import urllib.request

import pytest

from meme_sub.web import build_cli_args, create_server, scan_workspace


def test_build_cli_args_all_six_presets():
    assert build_cli_args({"mode": "full", "ratio": "keep"}) == []
    assert build_cli_args({
        "mode": "full", "ratio": "1x1", "pad": "blur_clean", "blur": "medium", "explicit_pad_blur": True,
    }) == ["--ratio", "1x1", "--pad", "blur_clean", "--blur", "medium"]
    assert build_cli_args({
        "mode": "full", "ratio": "1x1",
        "video": "input.mp4", "dich": "sub.srt", "loinhac": "song.srt", "mp3": "bgm.mp3", "out_dir": "out",
    }) == ["--video", "input.mp4", "--dich", "sub.srt", "--loinhac", "song.srt", "--mp3", "bgm.mp3", "--out-dir", "out", "--ratio", "1x1"]
    assert build_cli_args({"mode": "full", "ratio": "1x1", "preview_only": True}) == ["--ratio", "1x1", "--preview-only"]
    assert build_cli_args({"mode": "skip_a", "ratio": "1x1", "dich": "ignored.srt"}) == ["--skip-a", "--ratio", "1x1"]
    assert build_cli_args({"mode": "only_a", "ratio": "keep", "loinhac": "x.srt", "mp3": "y.mp3", "skip_mp3": True}) == ["--only-a"]
    assert build_cli_args({"mode": "full", "ratio": "keep", "mp3": "y.mp3", "skip_mp3": True}) == ["--skip-mp3"]


def test_build_cli_args_validation():
    with pytest.raises(ValueError):
        build_cli_args({"mode": "bad"})
    with pytest.raises(ValueError):
        build_cli_args({"box": "1 2 3"})
    with pytest.raises(ValueError):
        build_cli_args({"lyric_box": "1 2"})
    assert build_cli_args({"box": "10, 20, 100, 50", "lyric_box": "340 95 620 155", "labels": "Bạn thân, Bạn"}) == [
        "--labels", "Bạn thân, Bạn", "--box", "10", "20", "100", "50", "--lyric-box", "340", "95", "620", "155"
    ]
    assert build_cli_args({"mode": "skip_a", "labels": "Bạn thân"}) == ["--skip-a"]
    assert build_cli_args({"audio_filter": "sweet"}) == ["--audio-filter", "sweet"]
    with pytest.raises(ValueError):
        build_cli_args({"audio_filter": "robot"})


def test_web_server_static_scan_and_media(tmp_path):
    import cv2
    import numpy as np

    (tmp_path / "clip.mp4").write_bytes(b"0123456789")
    vw = cv2.VideoWriter(str(tmp_path / "vid.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (160, 120))
    for _ in range(5):
        vw.write(np.full((120, 160, 3), 90, dtype=np.uint8))
    vw.release()
    (tmp_path / "dich.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nhi\n", encoding="utf-8")
    (tmp_path / "secret.py").write_text("x=1", encoding="utf-8")

    scanned = scan_workspace(str(tmp_path))
    assert scanned["files"] == {"mp4": ["clip.mp4", "vid.mp4"], "srt": ["dich.srt"], "mp3": []}

    srv = create_server("127.0.0.1", 0, str(tmp_path))
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/") as r:
            assert r.status == 200
            assert b"Meme Sub CLI" in r.read()
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/scan") as r:
            data = json.loads(r.read().decode("utf-8"))
            assert data["files"]["mp4"] == ["clip.mp4", "vid.mp4"]
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/frame?video=vid.mp4&t=0") as r:
            fdata = json.loads(r.read().decode("utf-8"))
            assert fdata["width"] == 160 and fdata["height"] == 120
            assert fdata["image"].startswith("data:image/png;base64,")
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/file?path={urllib.request.quote(str(tmp_path / 'clip.mp4'))}",
            headers={"Range": "bytes=2-5"},
        )
        with urllib.request.urlopen(req) as r:
            assert r.status == 206
            assert r.read() == b"2345"
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/file?video=clip.mp4") as r:
            assert r.status == 200
            assert r.read() == b"0123456789"
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(
                f"http://127.0.0.1:{port}/api/file?path={urllib.request.quote(str(tmp_path / 'secret.py'))}"
            )
        assert exc.value.code == 404
    finally:
        srv.shutdown()
        srv.server_close()
