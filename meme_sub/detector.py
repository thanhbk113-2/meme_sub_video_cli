"""SRT parsing, validation, timestamp formatting/shifting, and output SRT writer."""
from pathlib import Path


def _suggest_ts_fix(raw: str) -> str:
    parts = raw.split(":")
    if not raw:
        return "Mốc thời gian bị trống -> đúng chuẩn: HH:MM:SS,mmm (ví dụ 00:00:03,850)"
    if len(parts) == 2:
        if "," in parts[1] or "." in parts[1]:
            return f"Thiếu cụm giờ '00:' ở đầu -> sửa '{raw}' thành '00:{raw.replace('.', ',')}'"
        if parts[0].isdigit() and parts[1].isdigit() and len(parts[1]) == 3:
            return f"Thiếu '00:' ở đầu và nhầm ',' thành ':' -> sửa '{raw}' thành '00:00:{parts[0].zfill(2)},{parts[1]}'"
        return "Thiếu cụm giờ '00:' -> đúng chuẩn phải đủ 3 cụm HH:MM:SS,mmm (ví dụ 00:00:03,850)"
    if len(parts) == 4 and all(x.isdigit() for x in parts):
        return f"Nhầm dấu ':' thành ',' trước mili-giây -> sửa '{raw}' thành '{parts[0]}:{parts[1]}:{parts[2]},{parts[3]}'"
    if len(parts) == 3 and "," not in parts[2] and "." not in parts[2]:
        if parts[0] == "00" and parts[1].isdigit() and parts[2].isdigit() and len(parts[2]) == 3:
            return f"Thiếu '00:' ở đầu và nhầm ',' thành ':' -> sửa '{raw}' thành '00:00:{parts[1].zfill(2)},{parts[2]}'"
        if all(x.isdigit() for x in parts):
            return f"Thiếu phần mili-giây ',mmm' -> sửa '{raw}' thành '{raw},000'"
    return f"Sai định dạng '{raw}' -> đúng chuẩn: HH:MM:SS,mmm (ví dụ 00:00:03,850)"


def _ts_to_sec(ts: str) -> float:
    raw = ts.strip()
    parts = raw.split(":")
    if len(parts) != 3:
        raise ValueError(_suggest_ts_fix(raw))
    h_s, m_s, rest = parts
    norm = rest.replace(".", ",")
    if "," not in norm:
        raise ValueError(_suggest_ts_fix(raw))
    s_s, ms_s = norm.split(",", 1)
    if not (h_s.isdigit() and m_s.isdigit() and s_s.isdigit() and ms_s.isdigit()):
        raise ValueError(_suggest_ts_fix(raw))
    h, m, s, ms = int(h_s), int(m_s), int(s_s), int(ms_s)
    if m >= 60 or s >= 60:
        raise ValueError(f"Phút/giây phải < 60 ở '{raw}' -> sửa lại mốc phút:giây hợp lệ")
    if len(ms_s) > 3:
        raise ValueError(f"Mili-giây chỉ dùng 3 chữ số ở '{raw}' -> sửa thành '{h_s}:{m_s}:{s_s},{ms_s[:3]}'")
    return h * 3600 + m * 60 + s + ms / 1000.0


def _parse_time_range(line: str, fname: str, cue_label: str) -> tuple[float, float]:
    if "-->" not in line:
        raise ValueError(
            f"[{fname} | {cue_label}] Sai mũi tên thời gian ở '{line}' -> "
            "Gợi ý: dùng đúng '-->' (ví dụ: 00:00:01,000 --> 00:00:03,500)"
        )
    halves = line.split("-->")
    if len(halves) != 2 or not halves[0].strip() or not halves[1].strip():
        raise ValueError(
            f"[{fname} | {cue_label}] Dòng thời gian thiếu mốc đầu hoặc cuối: '{line}' -> "
            "Gợi ý: HH:MM:SS,mmm --> HH:MM:SS,mmm"
        )
    try:
        t0 = _ts_to_sec(halves[0])
        t1 = _ts_to_sec(halves[1])
    except ValueError as exc:
        raise ValueError(f"[{fname} | {cue_label}] Lỗi mốc '{line}': {exc}") from exc
    if t1 <= t0:
        raise ValueError(
            f"[{fname} | {cue_label}] Thời gian kết thúc phải lớn hơn bắt đầu ở '{line}' -> "
            "Gợi ý: tăng mốc sau '-->' lớn hơn mốc trước"
        )
    return t0, t1


def fmt_srt_time(sec: float) -> str:
    ms = max(0, round(sec * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _split_srt_blocks(text: str) -> list[list[str]]:
    """Split SRT into cue line-lists, tolerating missing blank lines between cues."""
    blocks, cur = [], []
    lines = [ln.strip() for ln in text.splitlines()]
    for i, ln in enumerate(lines):
        if not ln:
            if cur:
                blocks.append(cur)
                cur = []
            continue
        if cur and ln.isdigit() and i + 1 < len(lines) and "-->" in lines[i + 1]:
            blocks.append(cur)
            cur = []
        cur.append(ln)
    if cur:
        blocks.append(cur)
    return blocks


def _iter_validated_srt_blocks(path: str) -> list[tuple[str, list[str]]]:
    fname = Path(path).name
    with open(path, "r", encoding="utf-8-sig") as f:
        blocks = _split_srt_blocks(f.read())
    validated = []
    for bi, lines in enumerate(blocks, 1):
        cue_label = f"Cue #{lines[0]}" if lines and lines[0].isdigit() else f"Block #{bi}"
        if lines and ("-->" in lines[0] or "->" in lines[0]):
            raise ValueError(
                f"[{fname} | {cue_label}] Thiếu dòng số thứ tự cue trước '{lines[0]}' -> "
                f"Gợi ý: thêm số {bi} ở dòng phía trên"
            )
        if len(lines) == 1:
            raise ValueError(
                f"[{fname} | {cue_label}] Cue bị lẻ dòng '{lines[0]}' -> "
                "Gợi ý: xóa dòng trống thừa giữa số cue, mốc thời gian và nội dung"
            )
        if len(lines) == 2:
            raise ValueError(
                f"[{fname} | {cue_label}] Cue thiếu dòng chữ sau '{lines[1]}' -> "
                "Gợi ý: thêm nội dung thoại/lời nhạc ngay dưới mốc thời gian"
            )
        validated.append((cue_label, lines))
    return validated


def parse_lyric_srt(path: str) -> list[tuple[float, float, str, str]]:
    fname = Path(path).name
    out = []
    for cue_label, lines in _iter_validated_srt_blocks(path):
        t0, t1 = _parse_time_range(lines[1], fname, cue_label)
        zh = lines[2] if len(lines) >= 4 else ""
        vi = lines[3] if len(lines) >= 4 else lines[2]
        out.append((t0, t1, zh, vi))
    return out


def write_dialog_srt(path: str, entries: list[tuple[float, float, str]]) -> None:
    with open(path, "w", encoding="utf-8") as f:
        for idx, (t0, t1, txt) in enumerate(entries, 1):
            f.write(f"{idx}\n{fmt_srt_time(t0)} --> {fmt_srt_time(t1)}\n{txt}\n\n")


def shift_cues(cues: list[tuple], offset: float, clamp_first: bool = False) -> list[tuple]:
    """Shift cue tuples earlier by `offset` seconds, dropping cues that end <= 0."""
    if offset <= 0:
        return list(cues)
    out = []
    for i, cue in enumerate(cues):
        t0, t1 = cue[0] - offset, cue[1] - offset
        if i == 0 and clamp_first:
            t0, t1 = 0.0, max(0.5, t1)
        elif t1 <= 0:
            continue
        elif t0 < 0:
            t0 = 0.0
        if t1 <= t0:
            t1 = t0 + 0.5
        out.append((t0, t1, *cue[2:]))
    return out


def shift_srt_file(src: str, dst: str, offset: float) -> int:
    """Write dst with every cue shifted earlier by `offset` seconds."""
    if offset <= 0:
        raise ValueError("offset must be > 0")
    with open(src, "r", encoding="utf-8-sig") as f:
        blocks = _split_srt_blocks(f.read())
    kept = []
    for bi, lines in enumerate(blocks):
        if len(lines) >= 3 and "-->" in lines[1]:
            t0s, t1s = lines[1].split("-->", 1)
            t0 = _ts_to_sec(t0s) - offset
            t1 = _ts_to_sec(t1s) - offset
            if t1 <= 0 and bi != 0:
                continue
            if t1 <= 0:
                t0, t1 = 0.0, 0.5
            t0 = max(0.0, t0)
            if t1 <= t0:
                t1 = t0 + 0.5
            kept.append([lines[0], f"{fmt_srt_time(t0)} --> {fmt_srt_time(t1)}", *lines[2:]])
        elif lines:
            kept.append(lines)
    with open(dst, "w", encoding="utf-8") as f:
        for lines in kept:
            f.write("\n".join(lines) + "\n\n")
    return len(kept)
