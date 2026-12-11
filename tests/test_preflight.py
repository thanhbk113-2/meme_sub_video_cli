import pytest

from meme_sub.web import preflight_inputs


def workspace(tmp_path):
    (tmp_path / 'videodich.mp4').write_bytes(b'video')
    (tmp_path / 'dich.srt').write_text('1\n00:00:00,000 --> 00:00:02,000\nTitle\n', encoding='utf-8')
    return {'dir': str(tmp_path)}


def test_preflight_defaults_and_no_output_creation(tmp_path):
    data = workspace(tmp_path)
    result = preflight_inputs({**data, 'out_dir': 'new-output'})
    assert result['ok']
    assert result['inputs']['video'] == str(tmp_path / 'videodich.mp4')
    assert result['inputs']['mp3'] is None
    assert result['out_dir'] == str(tmp_path / 'new-output')
    assert not (tmp_path / 'new-output').exists()


def test_preflight_reports_missing_and_invalid_files(tmp_path):
    data = workspace(tmp_path)
    (tmp_path / 'dich.srt').write_text('1\nbad time\nTitle', encoding='utf-8')
    result = preflight_inputs({**data, 'mp3': 'missing.mp3'})
    assert not result['ok']
    assert 'dich' in result['errors']
    assert 'mp3' in result['errors']


def test_preflight_ignored_inputs_and_relative_paths(tmp_path):
    data = workspace(tmp_path)
    result = preflight_inputs({**data, 'mode': 'only_a', 'video': 'videodich.mp4', 'loinhac': 'missing', 'mp3': 'missing'})
    assert result['ok']
    assert result['inputs']['loinhac'] is None
    assert result['inputs']['mp3'] is None
    result = preflight_inputs({**data, 'mode': 'skip_a', 'dich': 'missing', 'skip_mp3': True, 'mp3': 'missing'})
    assert result['ok']
    assert result['inputs']['dich'] is None


def test_preflight_rejects_managed_output_and_invalid_mode(tmp_path):
    data = workspace(tmp_path)
    result = preflight_inputs({**data, 'out_dir': '.meme_sub_files/results'})
    assert not result['ok']
    assert 'out_dir' in result['errors']
    assert not (tmp_path / '.meme_sub_files').exists()
    assert not preflight_inputs({**data, 'mode': 'skip_a', 'dry_run': True})['ok']


def test_preflight_missing_video_and_dialogue(tmp_path):
    result = preflight_inputs({'dir': str(tmp_path)})
    assert not result['ok']
    assert {'video', 'dich'} <= result['errors'].keys()


def test_preflight_api_and_invalid_run_create_no_files(tmp_path):
    import json
    import threading
    import urllib.request
    from meme_sub.web import create_server, _start_run

    data = workspace(tmp_path)
    server = create_server(port=0, default_dir=str(tmp_path))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        request = urllib.request.Request(
            f'http://127.0.0.1:{server.server_port}/api/preflight',
            data=json.dumps(data).encode(), headers={'Content-Type': 'application/json'},
        )
        with urllib.request.urlopen(request) as response:
            result = json.load(response)
        assert result['ok']
        assert result['inputs']['dich'] == str(tmp_path / 'dich.srt')
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    with pytest.raises(ValueError):
        _start_run({**data, 'mp3': 'missing.mp3', 'layout_overrides': {'bubbles': [{}]}})
    assert not (tmp_path / '.meme_sub_files').exists()
