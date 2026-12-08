import json
import threading
import urllib.request

import pytest

from meme_sub.web import build_cli_args, create_server, scan_workspace


def test_build_cli_args_all_six_presets():
    assert build_cli_args({"mode": "full", "ratio": "keep"}) == []
    assert build_cli_args({
        "lyric_size": "38", "lyric_zh_size": "22", "lyric_gap": "8", "lyric_dy": "0",
    }) == []
    assert build_cli_args({
        "mode": "full", "ratio": "1x1", "pad": "blur_clean", "blur": "medium", "explicit_pad_blur": True,
    }) == ["--ratio", "1x1", "--pad", "blur_clean", "--blur", "medium"]
    assert build_cli_args({
        "mode": "full", "ratio": "1x1",
        "video": "input.mp4", "ai_json": "dich.json", "loinhac": "song.srt", "mp3": "bgm.mp3", "out_dir": "out",
    }) == ["--video", "input.mp4", "--ai-json", "dich.json", "--loinhac", "song.srt", "--mp3", "bgm.mp3", "--out-dir", "out", "--ratio", "1x1"]
    assert build_cli_args({"mode": "full", "ratio": "1x1", "preview_only": True}) == ["--ratio", "1x1", "--preview-only"]
    assert build_cli_args({
        "mode": "full", "preview_only": True,
        "lyric_size": "34", "lyric_zh_size": "20", "lyric_gap": "12", "lyric_dy": "-10",
    }) == [
        "--lyric-size", "34", "--lyric-zh-size", "20", "--lyric-gap", "12", "--lyric-dy", "-10",
        "--preview-only",
    ]
    assert build_cli_args({
        "mode": "only_a", "loinhac": "song.srt", "mp3": "ignored.mp3", "preview_lyric_only": True,
    }) == ["--loinhac", "song.srt", "--skip-mp3", "--preview-lyric-only"]
    assert build_cli_args({"mode": "skip_a", "ratio": "1x1", "ai_json": "ignored.json"}) == ["--skip-a", "--ratio", "1x1"]
    assert build_cli_args({"mode": "only_a", "ratio": "keep", "loinhac": "x.srt", "mp3": "y.mp3", "skip_mp3": True}) == ["--only-a"]
    assert build_cli_args({"mode": "full", "ratio": "keep", "mp3": "y.mp3", "skip_mp3": True}) == ["--skip-mp3"]


def test_build_cli_args_validation():
    with pytest.raises(ValueError):
        build_cli_args({"mode": "bad"})
    with pytest.raises(ValueError):
        build_cli_args({"box": "1 2 3"})
    with pytest.raises(ValueError):
        build_cli_args({"lyric_box": "1 2"})
    assert build_cli_args({"box": "10, 20, 100, 50", "lyric_box": "340 95 620 155"}) == [
        "--box", "10", "20", "100", "50", "--lyric-box", "340", "95", "620", "155"
    ]
    assert build_cli_args({"mode": "skip_a"}) == ["--skip-a"]
    assert build_cli_args({"audio_filter": "sweet"}) == ["--audio-filter", "sweet"]
    with pytest.raises(ValueError):
        build_cli_args({"audio_filter": "robot"})
    with pytest.raises(ValueError):
        build_cli_args({"lyric_size": "0"})
    with pytest.raises(ValueError):
        build_cli_args({"lyric_gap": "-1"})
    with pytest.raises(ValueError):
        build_cli_args({"lyric_dy": "1.5"})
    with pytest.raises(ValueError):
        build_cli_args({"preview_only": True, "preview_lyric_only": True})
    with pytest.raises(ValueError):
        build_cli_args({"lyric_size": 34.5})


def test_build_cli_args_sync_flag():
    assert build_cli_args({"mode": "full", "sync": True}) == ["--sync"]
    assert build_cli_args({"mode": "only_a", "sync": True}) == ["--only-a"]
    assert build_cli_args({"mode": "full", "sync": True, "mp3": "a.mp3", "skip_mp3": True}) == ["--skip-mp3"]


def test_srt_read_and_save_roundtrip(tmp_path):
    from meme_sub.web import read_srt_text, save_srt_text

    path = tmp_path / "loinhac.srt"
    path.write_text("1\n00:00:00,000 --> 00:00:02,000\nXin chào\n\n", encoding="utf-8")
    data = read_srt_text(str(path))
    assert "Xin chào" in data["text"]
    save_srt_text(str(path), "1\n00:00:00,000 --> 00:00:02,000\nTạm biệt\n\n")
    assert "Tạm biệt" in path.read_text(encoding="utf-8")
    from meme_sub.managed_files import backup_path
    from pathlib import Path
    assert Path(backup_path(str(path))).is_file()
    with pytest.raises((ValueError, FileNotFoundError)):
        save_srt_text(str(tmp_path / "x.txt"), "x")


def test_mp3_cut_and_uncut(tmp_path):
    import subprocess

    from meme_sub.audio_mux import cut_mp3_file, mp3_cut_state, uncut_mp3_file

    mp3 = tmp_path / "bgm.mp3"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=3", str(mp3)],
        check=True,
    )
    res = cut_mp3_file(str(mp3), 1.0, 2.0)
    assert res["cut"] and 0.8 <= res["duration"] <= 1.4
    assert mp3_cut_state(str(mp3))["cut"]
    assert uncut_mp3_file(str(mp3))["cut"] is False
    assert 2.8 <= mp3_cut_state(str(mp3))["duration"] <= 3.3
    with pytest.raises(FileNotFoundError):
        uncut_mp3_file(str(mp3))


def test_sync_plan_and_preview(tmp_path):
    import subprocess

    from meme_sub.web import build_sync_preview, sync_plan

    vid = tmp_path / "clip.mp4"
    mp3 = tmp_path / "bgm.mp3"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi",
         "-i", "testsrc=size=320x240:rate=10:duration=6", "-c:v", "libx264",
         "-pix_fmt", "yuv420p", str(vid)],
        check=True,
    )
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=2", str(mp3)],
        check=True,
    )
    plan = sync_plan(str(vid), str(mp3))
    assert plan["mode"] == "trim"
    assert 3.5 <= plan["trim_sec"] <= 4.5

    res = build_sync_preview(str(vid), str(mp3), str(tmp_path), max_seconds=1.5)
    assert res["mode"] == "trim" and res["truncated"] is True
    assert res["path"].endswith("sync_preview.mp4")
    from meme_sub.probe import probe_duration

    assert 1.0 <= probe_duration(res["path"]) <= 2.2

    with pytest.raises(FileNotFoundError):
        build_sync_preview(str(vid), str(tmp_path / "missing.mp3"), str(tmp_path))


def test_download_kind_routing(tmp_path):
    from meme_sub.fetch_audio import download_from_link, download_video_from_bilibili

    with pytest.raises(ValueError, match="TikTok"):
        download_from_link("https://www.bilibili.com/video/BV1xx411c7mD", str(tmp_path))
    with pytest.raises(ValueError, match="Bilibili"):
        download_video_from_bilibili("https://www.tiktok.com/@a/video/1", str(tmp_path))
    with pytest.raises(ValueError, match="Thiếu link"):
        download_video_from_bilibili("", str(tmp_path))


def test_bili_cookie_state_roundtrip(tmp_path, monkeypatch):
    from meme_sub import fetch_audio as fa

    cookie_file = tmp_path / "bili_cookie.txt"
    monkeypatch.setattr(fa, "_COOKIE_FILE", str(cookie_file))
    monkeypatch.setattr(fa, "_guest_cookie", "buvid3=guest; buvid4=guest4")
    monkeypatch.delenv("BILI_COOKIE", raising=False)
    assert fa.bili_account_state()["logged_in"] is False
    assert "SESSDATA=" in fa._normalize_cookie("abc123")
    fa.set_bili_cookie("abc123")
    assert fa.bili_account_state()["logged_in"] is True
    assert cookie_file.read_text(encoding="utf-8") == "abc123"
    fa.set_bili_cookie("")
    assert fa.bili_account_state()["logged_in"] is False
    assert not cookie_file.exists()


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


def test_managed_files_cleanup_and_scan(tmp_path):
    from pathlib import Path
    from meme_sub.managed_files import backup_path, clear_managed_files, download_dir

    source = tmp_path / "dich.srt"
    source.write_text("original", encoding="utf-8")
    output = tmp_path / "clip_vietsub.mp4"
    output.write_bytes(b"output")
    legacy = tmp_path / "old.mp3.bak"
    legacy.write_bytes(b"legacy")
    downloads = Path(download_dir(str(tmp_path)))
    song = downloads / "song.mp3"
    song.write_bytes(b"song")
    backup = Path(backup_path(str(song)))
    backup.write_bytes(b"original song")
    assert backup.parent == tmp_path / ".meme_sub_files" / "backups"
    assert scan_workspace(str(tmp_path))["files"]["mp3"] == [str(song.relative_to(tmp_path))]
    clear_managed_files(str(tmp_path))
    assert not (tmp_path / ".meme_sub_files").exists()
    assert source.exists() and output.exists() and legacy.exists()
    clear_managed_files(str(tmp_path))


def test_managed_output_paths(tmp_path):
    from pathlib import Path
    from meme_sub.cli import build_output_paths
    from meme_sub.managed_files import download_dir

    video = str(Path(download_dir(str(tmp_path))) / "clip.mp4")
    inp = {"video": video, "dich": None, "loinhac": None}
    mp4, srt = build_output_paths(inp, False, False, True, False, False, "original", None)
    assert Path(mp4).parent == tmp_path and Path(srt).parent == tmp_path
    with pytest.raises(ValueError):
        build_output_paths(inp, False, False, True, False, False, "original", str(tmp_path / ".meme_sub_files"))


def test_cleanup_api_requires_confirmation_and_idle(tmp_path):
    import urllib.error
    import meme_sub.web as web
    from meme_sub.managed_files import download_dir
    from pathlib import Path

    song = Path(download_dir(str(tmp_path))) / "song.mp3"
    song.write_bytes(b"song")
    srv = create_server("127.0.0.1", 0, str(tmp_path))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/api/cleanup"
    def post(payload):
        return urllib.request.urlopen(urllib.request.Request(url, json.dumps(payload).encode(), {"Content-Type": "application/json"}))
    try:
        with pytest.raises(urllib.error.HTTPError) as exc:
            post({})
        assert exc.value.code == 400 and song.exists()
        with web._STATE_LOCK:
            web._STATE["running"] = True
        with pytest.raises(urllib.error.HTTPError) as exc:
            post({"confirmed": True})
        assert exc.value.code == 409 and song.exists()
        with web._STATE_LOCK:
            web._STATE["running"] = False
        with post({"confirmed": True}) as response:
            assert json.load(response)["deleted"]
        assert not song.exists()
    finally:
        with web._STATE_LOCK:
            web._STATE["running"] = False
        srv.shutdown()
        srv.server_close()


def test_build_cli_args_layout_json():
    assert build_cli_args({"mode": "full", "layout_json": "ov.json"}) == ["--layout-json", "ov.json"]
    assert build_cli_args({"mode": "skip_a", "layout_json": "ov.json"}) == ["--skip-a"]


def test_analyze_bubbles_api_returns_title_and_segments(tmp_path, monkeypatch):
    import subprocess
    import cv2
    import numpy as np

    monkeypatch.setenv("MEME_SUB_FRAME_CACHE_MB", "0")
    vid = tmp_path / "videodich.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi",
         "-i", "color=c=gray:s=480x360:r=10:d=1.2", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(vid)],
        check=True,
    )
    (tmp_path / "dich.json").write_text(json.dumps({
        "coord_space": "norm1000",
        "title": {"src": "A", "vi": "Tiêu đề thử", "box": [150, 30, 850, 130]},
        "items": [
            {"t0": 0.0, "t1": 1.2, "kind": "dialog", "role": "Bạn", "vi": "Câu thoại mẫu", "box": [250, 380, 650, 480]},
        ],
    }, ensure_ascii=False), encoding="utf-8")

    srv = create_server("127.0.0.1", 0, str(tmp_path))
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/analyze-bubbles",
            json.dumps({"dir": str(tmp_path), "mode": "full"}).encode("utf-8"),
            {"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req) as r:
            data = json.loads(r.read().decode("utf-8"))
        assert data["width"] == 480 and data["height"] == 360
        assert data["title"]["text"] == "Tiêu đề thử"
        assert len(data["title"]["box"]) == 4
        assert len(data["segments"]) >= 1
        seg0 = data["segments"][0]
        assert seg0["mismatch"] is False
        assert seg0["bubbles"][0]["text"] == "Câu thoại mẫu"
    finally:
        srv.shutdown()
        srv.server_close()


def test_build_cli_args_ai_json():
    assert build_cli_args({"mode": "full", "ai_json": "dich.json"}) == ["--ai-json", "dich.json"]
    assert build_cli_args({"mode": "skip_a", "ai_json": "dich.json"}) == ["--skip-a"]


def test_ai_json_web_roundtrip_and_analyze(tmp_path, monkeypatch):
    from pathlib import Path
    import subprocess
    import urllib.error
    from meme_sub.managed_files import backup_path
    from meme_sub.web import read_ai_json_text, save_ai_json_text

    monkeypatch.setenv("MEME_SUB_FRAME_CACHE_MB", "0")
    vid = tmp_path / "videodich.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi",
         "-i", "color=c=gray:s=480x360:r=10:d=1.2", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(vid)],
        check=True,
    )
    ai_path = tmp_path / "dich.json"
    init = read_ai_json_text(str(ai_path))
    assert init["exists"] is False

    with pytest.raises(ValueError):
        save_ai_json_text(str(ai_path), json.dumps({"items": "bad"}))
    assert not ai_path.exists()

    payload_obj = {
        "coord_space": "norm1000",
        "logo_box": [10, 10, 140, 80],
        "lyric_box": None,
        "title": {"src": "A", "vi": "Tiêu đề AI", "box": [150, 30, 850, 130]},
        "items": [
            {"t0": 0.0, "t1": 1.2, "kind": "dialog", "role": "Bạn", "vi": "Thoại AI", "box": [250, 380, 650, 480]},
        ],
    }
    res = save_ai_json_text(str(ai_path), json.dumps(payload_obj, ensure_ascii=False))
    assert res["saved"] and res["items_count"] == 1
    # Saving again creates a .bak without failing
    save_ai_json_text(str(ai_path), json.dumps(payload_obj, ensure_ascii=False))
    assert backup_path(str(ai_path))

    scanned = scan_workspace(str(tmp_path))
    assert scanned["ai_json_files"] == ["dich.json"]

    srv = create_server("127.0.0.1", 0, str(tmp_path))
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/analyze-bubbles",
            json.dumps({"dir": str(tmp_path), "mode": "full", "ai_json": "dich.json"}).encode("utf-8"),
            {"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req) as r:
            data = json.loads(r.read().decode("utf-8"))
        assert data["title"]["text"] == "Tiêu đề AI"
        assert data["ai_logo_box"] == [5, 4, 67, 29]
        assert len(data["segments"]) == 1
        assert data["segments"][0]["mismatch"] is False
        assert data["segments"][0]["bubbles"][0]["text"] == "Thoại AI"

        req_grid = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/export-grid",
            json.dumps({"dir": str(tmp_path), "video": "videodich.mp4", "step_sec": 0.5}).encode("utf-8"),
            {"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req_grid) as rg:
            gdata = json.loads(rg.read().decode("utf-8"))
        assert gdata["pages"] == 1 and gdata["frames"] >= 3
        assert Path(gdata["files"][0]).is_file()
    finally:
        srv.shutdown()
        srv.server_close()
