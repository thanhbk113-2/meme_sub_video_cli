"""Download MP3 (TikTok) and MP4 (Bilibili) links (stdlib only, ports com-bi-tik API)."""
import json
import os
import re
import subprocess
import urllib.parse
import urllib.request

from .managed_files import backup_path, download_dir

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"
_BILI_HEADERS = {"User-Agent": UA, "Referer": "https://www.bilibili.com/"}
_BVID_RE = re.compile(r"BV[0-9A-Za-z]{10}")
_TIKTOK_RE = re.compile(r"^https?://([\w-]+\.)*tiktok\.com/")
_BAD_NAME_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')

_guest_cookie = ""
_COOKIE_FILE = os.path.join(os.path.expanduser("~"), ".meme_sub", "bili_cookie.txt")


def _load_saved_cookie() -> None:
    if os.environ.get("BILI_COOKIE"):
        return
    try:
        if os.path.isfile(_COOKIE_FILE):
            ck = open(_COOKIE_FILE, "r", encoding="utf-8").read().strip()
            if ck:
                os.environ["BILI_COOKIE"] = ck
    except OSError:
        pass


_load_saved_cookie()


def sanitize_name(text: str, fallback: str = "audio", limit: int = 80) -> str:
    """Strip Windows-invalid filename characters and clamp the length."""
    name = _BAD_NAME_RE.sub(" ", str(text or "")).strip()
    name = re.sub(r"\s+", " ", name)
    return name[:limit].rstrip(" .") or fallback


def parse_bvid(link: str) -> str | None:
    hit = _BVID_RE.search(str(link or ""))
    return hit.group(0) if hit else None


def _http_json(url: str, headers: dict | None = None, data: bytes | None = None) -> dict:
    req = urllib.request.Request(url, data=data, headers=headers or {"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def _guest_cookie_value() -> str:
    global _guest_cookie
    if _guest_cookie:
        return _guest_cookie
    try:
        j = _http_json("https://api.bilibili.com/x/frontend/finger/spi", _BILI_HEADERS)
        d = j.get("data") or {}
        _guest_cookie = f"buvid3={d.get('b_3', '')}; buvid4={d.get('b_4', '')}"
    except Exception:
        pass
    return _guest_cookie


def _normalize_cookie(raw: str) -> str:
    """Accept a full cookie header or a bare SESSDATA value; always add guest buvid."""
    raw = str(raw or "").strip()
    if not raw:
        return _guest_cookie_value()
    pairs = raw if "=" in raw else f"SESSDATA={raw}"
    lowered = pairs.lower()
    guest = _guest_cookie_value()
    for part in guest.split(";"):
        key = part.split("=", 1)[0].strip().lower()
        if key and key not in lowered:
            pairs += "; " + part.strip()
    return pairs


def _bili_cookie(explicit: str | None = None) -> str:
    raw = explicit if (explicit and str(explicit).strip()) else os.environ.get("BILI_COOKIE")
    return _normalize_cookie(raw or "")


def _bili_headers(cookie: str | None = None) -> dict:
    headers = dict(_BILI_HEADERS)
    ck = _bili_cookie(cookie)
    if ck:
        headers["Cookie"] = ck
    return headers


def _bili_json(url: str, cookie: str | None = None) -> dict:
    headers = _bili_headers(cookie)
    try:
        return _http_json(url, headers)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"bilibili trả dữ liệu không phải JSON (nghi chặn IP): {exc}") from exc


def _follow_short_link(link: str) -> str:
    """Resolve b23.tv redirects so the BV id becomes visible."""
    if parse_bvid(link) or "b23.tv" not in link:
        return link
    req = urllib.request.Request(link, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.geturl()


def _bili_view(link: str, cookie: str | None = None) -> tuple[str, dict, int, str]:
    """Return (bvid, view data, cid of the requested page, page title)."""
    link = _follow_short_link(str(link or ""))
    bvid = parse_bvid(link)
    if not bvid:
        raise ValueError("Link Bilibili sai (cần BV...)")
    info = _bili_json(f"https://api.bilibili.com/x/web-interface/view?bvid={bvid}", cookie)
    if info.get("code") != 0:
        code = info.get("code")
        msg = info.get("message") or "không lấy được thông tin"
        hint = ""
        if code in (-400, -403, -404):
            hint = " (video có thể cần đăng nhập/không tồn tại — thử lưu cookie SESSDATA)"
        raise RuntimeError(f"bilibili: {msg}{hint}")
    data = info.get("data") or {}
    pages = data.get("pages") or []
    title = data.get("title") or f"bilibili_{bvid}"
    hit = re.search(r"[?&]p=(\d+)", link)
    page_no = max(1, int(hit.group(1))) if hit else 1
    if pages:
        entry = pages[min(page_no, len(pages)) - 1]
        cid = entry.get("cid")
        if title and entry.get("part"):
            title = f"{title} - {entry['part']}"
    else:
        cid = data.get("cid")
    if not cid:
        raise RuntimeError("bilibili: không tìm thấy cid")
    return bvid, data, int(cid), title


def _dash_pick(dash: dict) -> tuple[str | None, str | None]:
    videos = [v for v in (dash.get("video") or []) if v.get("baseUrl") or v.get("base_url")]
    audios = [a for a in (dash.get("audio") or []) if a.get("baseUrl") or a.get("base_url")]
    if not videos:
        return None, None
    avc = [v for v in videos if int(v.get("codecid") or 0) == 7] or videos
    best_v = max(avc, key=lambda v: (int(v.get("height") or 0), int(v.get("bandwidth") or 0)))
    best_a = max(audios, key=lambda a: int(a.get("bandwidth") or 0)) if audios else None
    return (
        best_v.get("baseUrl") or best_v.get("base_url"),
        (best_a.get("baseUrl") or best_a.get("base_url")) if best_a else None,
    )


def resolve_bilibili_dash(link: str, cookie: str | None = None) -> dict:
    """Resolve a Bilibili link into a muxed MP4 (DASH video+audio, progressive fallback)."""
    bvid, data, cid, title = _bili_view(link, cookie)
    play = _bili_json(
        f"https://api.bilibili.com/x/player/playurl?bvid={bvid}&cid={cid}"
        "&qn=80&fnval=4048&fnver=0&fourk=1&platform=pc&high_quality=1",
        cookie,
    )
    if play.get("code") != 0:
        raise RuntimeError(f"bilibili: {play.get('message') or 'không lấy được video'}")
    body = play.get("data") or {}
    video_url, audio_url = _dash_pick(body.get("dash") or {})
    if not video_url:
        durl = body.get("durl") or []
        video_url = durl[0].get("url") if durl else None
        audio_url = None
    if not video_url:
        raise RuntimeError("bilibili: không tìm thấy luồng video")
    return {
        "title": title,
        "duration": float(data.get("duration") or 0),
        "video_url": video_url,
        "audio_url": audio_url,
        "logged_in": _has_login_cookie(cookie),
        "headers": {"User-Agent": UA, "Referer": "https://www.bilibili.com/"},
    }


def _has_login_cookie(cookie: str | None = None) -> bool:
    ck = _bili_cookie(cookie)
    return "SESSDATA=" in (ck or "")


def set_bili_cookie(cookie: str | None) -> None:
    """Persist a user cookie (SESSDATA) for higher-quality streams; empty clears it."""
    ck = str(cookie or "").strip()
    if ck:
        os.environ["BILI_COOKIE"] = ck
    else:
        os.environ.pop("BILI_COOKIE", None)
    try:
        folder = os.path.dirname(_COOKIE_FILE)
        if ck:
            os.makedirs(folder, exist_ok=True)
            with open(_COOKIE_FILE, "w", encoding="utf-8") as f:
                f.write(ck)
        elif os.path.isfile(_COOKIE_FILE):
            os.remove(_COOKIE_FILE)
    except OSError:
        pass


def verify_bili_cookie(cookie: str | None) -> dict:
    """Check a cookie against the nav endpoint without persisting it."""
    ck = _bili_cookie(cookie)
    if "SESSDATA=" not in (ck or ""):
        return {"logged_in": False, "source": "guest", "uname": None, "verified": False}
    try:
        nav = _bili_json("https://api.bilibili.com/x/web-interface/nav", cookie)
    except Exception:
        return {"logged_in": False, "source": "guest", "uname": None, "verified": False}
    d = nav.get("data") or {}
    ok = bool(d.get("isLogin"))
    return {
        "logged_in": ok,
        "source": "account" if ok else "guest",
        "uname": d.get("uname"),
        "verified": ok,
    }


def bili_account_state(verify: bool = False) -> dict:
    """Report whether an account cookie (SESSDATA) is configured, optionally verifying it."""
    raw = (os.environ.get("BILI_COOKIE") or "").strip()
    logged = bool(raw) and "SESSDATA=" in (raw if "=" in raw else f"SESSDATA={raw}")
    state = {"logged_in": logged, "source": "account" if logged else "guest"}
    if verify:
        if not logged:
            state["uname"] = None
            state["verified"] = False
            return state
        try:
            nav = _bili_json("https://api.bilibili.com/x/web-interface/nav")
            d = nav.get("data") or {}
            state["uname"] = d.get("uname")
            state["verified"] = bool(d.get("isLogin"))
            if not state["verified"]:
                state["logged_in"] = False
                state["source"] = "guest"
        except Exception:
            state["verified"] = False
    return state


def _cdn_read(url: str, headers: dict, start: int, end: int) -> tuple[bytes, int]:
    """Read one ranged chunk, retrying on transient CDN failures."""
    last: Exception | None = None
    for _attempt in range(3):
        h = dict(headers)
        h["Range"] = f"bytes={start}-{end}"
        try:
            req = urllib.request.Request(url, headers=h)
            with urllib.request.urlopen(req, timeout=120) as resp:
                cr = resp.headers.get("Content-Range") or ""
                total = int(cr.rsplit("/", 1)[-1]) if "/" in cr else 0
                return resp.read(), total
        except Exception as exc:
            last = exc
    raise RuntimeError(
        "bilibili CDN từ chối tải (403) — link stream có thể đã hết hạn hoặc cần cookie tài khoản: "
        + str(last)
    )


def _cdn_download(url: str, dest: str, headers: dict, chunk: int = 4 << 20) -> int:
    """Fetch a CDN stream with Range requests (CDN 403s plain GET / ffmpeg requests)."""
    written = 0
    pos = 0
    total = 0
    with open(dest, "wb") as f:
        while True:
            end = pos + chunk - 1
            data, total = _cdn_read(url, headers, pos, end)
            if not data:
                break
            f.write(data)
            written += len(data)
            pos += len(data)
            if total and pos >= total:
                break
    return written


def resolve_tiktok(link: str) -> dict:
    link = str(link or "").strip()
    if not _TIKTOK_RE.match(link):
        raise ValueError("Link TikTok sai")
    body = urllib.parse.urlencode({"url": link, "hd": "0"}).encode()
    j = _http_json(
        "https://www.tikwm.com/api/",
        {"Content-Type": "application/x-www-form-urlencoded", "User-Agent": UA},
        body,
    )
    if j.get("code") != 0:
        raise RuntimeError("tikwm: " + str(j.get("msg") or "lỗi"))
    data = j.get("data") or {}
    music = (data.get("music_info") or {})
    audio = data.get("music") or music.get("play")
    if not audio:
        raise RuntimeError("Không tìm thấy nhạc")
    if audio.startswith("/"):
        audio = "https://www.tikwm.com" + audio
    return {
        "title": music.get("title") or data.get("title") or "tiktok_audio",
        "duration": float(music.get("duration") or 0),
        "media_url": audio,
        "headers": {"User-Agent": UA, "Referer": "https://www.tikwm.com/"},
    }


def _download(url: str, dest: str, headers: dict | None, timeout: int = 60) -> None:
    req = urllib.request.Request(url, headers=headers or {"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp, open(dest, "wb") as f:
        while True:
            chunk = resp.read(1 << 16)
            if not chunk:
                break
            f.write(chunk)


def _fresh_target(work_dir: str, stem: str, ext: str) -> str:
    """Reuse the canonical download name, removing stale _2/_3 copies from earlier runs."""
    out = os.path.join(work_dir, stem + ext)
    stale = re.compile(r"^" + re.escape(stem) + r"_\d+" + re.escape(ext) + r"$", re.IGNORECASE)
    try:
        names = os.listdir(work_dir)
    except OSError:
        names = []
    junk = [out + ".bak", backup_path(out)]
    dups = [os.path.join(work_dir, name) for name in names if stale.match(name)]
    junk += dups + [p + ".bak" for p in dups]
    for path in junk:
        if os.path.isfile(path):
            try:
                os.remove(path)
            except OSError:
                pass
    return out


def download_from_link(link: str, work_dir: str, dest_name: str | None = None) -> dict:
    """Download the soundtrack of a TikTok link and encode MP3 into work_dir."""
    link = (link or "").strip()
    if not link:
        raise ValueError("Thiếu link tải MP3")
    if not _TIKTOK_RE.match(link):
        raise ValueError("Mục tải MP3 chỉ nhận link TikTok")
    info = resolve_tiktok(link)
    work_dir = download_dir(work_dir or ".")
    os.makedirs(work_dir, exist_ok=True)

    stem = sanitize_name(dest_name) if dest_name else sanitize_name(info["title"])
    out = _fresh_target(work_dir, stem, ".mp3")

    tmp = os.path.join(work_dir, f".download_{os.getpid()}.bin")
    try:
        _download(info["media_url"], tmp, info.get("headers"))
        r = subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-i", tmp, "-vn", "-c:a", "libmp3lame", "-b:a", "192k", out],
            capture_output=True, text=True,
        )
        if r.returncode != 0:
            raise RuntimeError("ffmpeg không chuyển được MP3: " + (r.stderr.strip()[-400:] or "lỗi"))
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)

    return {"path": out, "title": info["title"], "source": link}


def download_video_from_bilibili(
    link: str, work_dir: str, dest_name: str | None = None, cookie: str | None = None
) -> dict:
    """Download a Bilibili video (video+audio) as MP4 into work_dir."""
    link = (link or "").strip()
    if not link:
        raise ValueError("Thiếu link Bilibili")
    if _TIKTOK_RE.match(link):
        raise ValueError("Mục tải video chỉ nhận link Bilibili")
    info = resolve_bilibili_dash(link, cookie)
    work_dir = download_dir(work_dir or ".")
    os.makedirs(work_dir, exist_ok=True)

    stem = sanitize_name(dest_name or info["title"], fallback="bilibili_video")
    out = _fresh_target(work_dir, stem, ".mp4")

    headers = info.get("headers") or {}
    tmp_v = os.path.join(work_dir, f".bili_v_{os.getpid()}.m4s")
    tmp_a = os.path.join(work_dir, f".bili_a_{os.getpid()}.m4s")
    try:
        _cdn_download(info["video_url"], tmp_v, headers)
        if not os.path.getsize(tmp_v):
            raise RuntimeError("bilibili: tải luồng video rỗng")
        if info.get("audio_url"):
            _cdn_download(info["audio_url"], tmp_a, headers)
            cmd = [
                "ffmpeg", "-v", "error", "-y",
                "-i", tmp_v, "-i", tmp_a,
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart", out,
            ]
        else:
            cmd = ["ffmpeg", "-v", "error", "-y", "-i", tmp_v, "-c", "copy", "-movflags", "+faststart", out]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError("ffmpeg không ghép được MP4: " + (r.stderr.strip()[-400:] or "lỗi"))
    finally:
        for tmp in (tmp_v, tmp_a):
            if os.path.exists(tmp):
                os.remove(tmp)

    return {
        "path": out,
        "title": info["title"],
        "source": link,
        "logged_in": bool(info.get("logged_in")),
    }
