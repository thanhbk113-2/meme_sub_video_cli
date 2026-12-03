# AGENTS.md — Tài liệu Kỹ thuật & Bảo trì `meme_sub`

Tài liệu kỹ thuật dành cho AI / lập trình viên bảo trì và mở rộng gói CLI Python `meme_sub` (100% local, không API ngoài). Hướng dẫn sử dụng cho người dùng cuối nằm ở [README.md](./README.md).

---

## 1. Cấu trúc Dự án Thực tế

```text
.
├── AGENTS.md                 # Tài liệu kỹ thuật bảo trì dự án
├── README.md                 # Hướng dẫn sử dụng cho người dùng cuối
├── requirements.txt          # opencv-contrib-python, numpy, pillow, pytest
├── meme_sub/
│   ├── __init__.py           # Version package
│   ├── probe.py              # ffprobe, tách khung (-fps_mode passthrough), cắt cảnh, nội cảnh, vòng lặp, CapCut endcard
│   ├── logo_clean.py         # Bước E: tự dò logo góc tĩnh đa cảnh + xóa bằng Telea+SHIFTMAP / top-hat+cột
│   ├── lyric_erase.py        # Bước C: xóa lời hồng cũ (Cách 1 ghép khung sạch + Cách 2 nội suy cột)
│   ├── detector.py           # Bước A0/A1: parser SRT, dò chữ viền đen, khớp cue dich.srt trái→phải
│   ├── layout.py             # Wrap tối đa 3 dòng, thu chữ 22→19pt chống đè, assert biên >=6px & lề 8px
│   ├── renderer.py           # Vẽ bong bóng (A), lời neon wipe+fade (B), nền 1:1 sạch/full/black/crop (D)
│   ├── audio_mux.py          # Bước B3: tính lịch khung lặp (extend/cut), dựng lệnh FFmpeg copy/aac/amix
│   └── cli.py                # Entrypoint CLI, kiểm tra đầu vào, pipe rawvideo (bgr24) một lượt sang FFmpeg
└── tests/
    └── test_meme_sub.py      # Unit tests pytest (SRT, font VN, layout, bước C, bước D, bước E, chống ghi đè SRT)
```

---

## 2. Stack & Ràng buộc Môi trường

- **Python 3.10+** (đã kiểm trên `3.12.10`).
- **FFmpeg & FFprobe (CLI)** trong `PATH`:
  - Tách khung dùng `-fps_mode passthrough` (không dùng `-vsync 0` vì FFmpeg bản mới đã bỏ).
  - Nén video một lượt từ pipe `bgr24` stdin: `-c:v libx264 -crf 18 -pix_fmt yuv420p -movflags +faststart`.
  - Khi giữ nguyên độ dài và không có MP3 (`-c:a copy`), **không thêm `-shortest`** vì stream âm thanh thực tế có thể ngắn hơn video vài khung (ví dụ `21.000s` vs `21.133s`) gây cắt cụt khung hình cuối.
- **OpenCV (`opencv-contrib-python`) + NumPy**:
  - Cần `opencv-contrib-python` cho `cv2.xphoto.inpaint(..., INPAINT_SHIFTMAP)`; nếu thiếu `cv2.xphoto`, `logo_clean.py` tự fallback sang `INPAINT_TELEA` kèm cảnh báo.
- **Pillow (`PIL`)** + Font Windows:
  - Dùng `segoeuib.ttf` (bong bóng/tiêu đề/nhãn), `arialbd.ttf` (lời Việt neon IN HOA), `simhei.ttf` (lời Trung).
  - `renderer.validate_vn_font` kiểm tra đủ toàn bộ ký tự hoa tiếng Việt trước khi chạy; **cấm `ARIALNB.TTF`** (thiếu glyph `Ừ, Ư, Ớ, Ố...`).

---

## 3. Pipeline & Thông số Cốt lõi (`E → C → A → B → B3 → D`)

Mọi tọa độ chuẩn trong code đo trên `960×720` và nhân theo `s_scale = H / 720.0` (kích thước xuất luôn làm chẵn cho `yuv420p`).

### `probe.py`
- `split_scenes`: thu nhỏ `160×90` xám, ngưỡng cắt cảnh `cut_thr = 25.0`.
- `split_subsegments`: dò đổi thoại nội cảnh tại dải `y = 200*s .. 580*s` với `spike_thr = 8.0` (khoảng tối thiểu 8 khung).
- `detect_loops` (`thr = 5.0`) & `has_capcut_endcard` (cảnh cuối `<= 4s`, độ sáng TB `< 35`, không lặp cảnh trước).

### Bước E (`logo_clean.py`)
- `detect_logo_box`: tính min của trung vị gradient 50 khung mỗi cảnh (`inter > 12.0`), lọc pixel trung tính sáng (`max-min < 40`, `top-hat 21×21 > 10` ở mọi cảnh để loại chữ tiêu đề vàng và mép bàn/sàn), gom cụm trong 4 góc và yêu cầu mật độ `>= 150` pixel cạnh mới nhận là logo (`None` → in `"không có logo Bilibili"`).
- `clean_logo_dir`: `grad_thr=12`, `tophat_thr=30`, `smooth_thr=8`; cảnh trơn dùng top-hat + vá cột, cảnh chi tiết dùng hybrid `Telea + SHIFTMAP`; nền động sau logo (`dev[ring].mean() > 4.0`) vá riêng từng khung bằng `Telea r=4`; thêm nhiễu `Gaussian sigma=1.2` theo seed khung.

### Bước C (`lyric_erase.py`)
- Dải lời: `y = 68*s .. 155*s`, giữa khung `28%..72% W`.
- `find_clean_refs`: chọn khung ít hồng & gradient thấp nhất mỗi cảnh; nếu vẫn còn bóng mờ cross-fade (`pink > 20` hoặc `grad > 4.0`), chạy `col_inpaint_box` làm sạch trước 1 lần lên khung tham chiếu.
- `erase_frame_lyrics`: mở rộng mặt nạ (`dilate 33*s` + `|frame - ref| > 8.0` trong `34%..66% W`). Khi `err < 2.5` dùng Cách 1 ghép khung sạch feather `sigma=3*s`; khi `err >= 2.5` fallback sang Cách 2 nội suy tuyến tính từng cột (`40% gốc + 60% blur(9*s, 1.5*s)` + nhiễu `1.2`, feather `sigma=5*s`).

### Bước A (`detector.py` + `layout.py`)
- `cli.py` yêu cầu bắt buộc `dich.srt` trừ khi truyền `--skip-a` (hoặc truyền `--only-a` để chỉ chạy Bước `A` + tùy chọn `D`, bỏ qua `E/C/B/B3`; hai cờ này loại trừ nhau). Đầu ra `<stem>_vietsub.srt` không bao giờ ghi đè `dich.srt` / `loinhac.srt`.
- `detector._extract_boxes`: chỉ giữ pixel trắng (`R,G,B > 220`) hoặc vàng (`R>175, G>140, B<95`) nằm sát viền đen (`B,G,R < 55` trong `9*s`) và ổn định `> 75%` khung trong sub-segment; sắp xếp trái→phải (`(cx, cy)`).
- `match_cues_to_subsegments`: khớp cue theo `overlap / dur > 0.5`; nếu video kéo dài vượt quá `dich.srt`, tự lặp lại cue vòng 1 theo `(t % main_dur)` kèm `[WARN]`. Lưu `role_by_x` để giữ nhãn vàng ở các đoạn hát không thoại (như cảnh chỉ có nhân vật hát).
- `layout.layout_segment` + `verify_layout`: wrap tối đa 3 dòng, tự thử `22 → 20 → 19pt` nếu chạm nhau; assert biên `>= 6*s` quanh hộp gốc, nằm trong lề `8*s`, `by0 >= 165*s`, không đè nhau.

### Bước B, B3 & D (`renderer.py` + `audio_mux.py`)
- **Lời neon (B)**: `simhei` `22*s` + `arialbd` `26*s` (hỗ trợ `zh_vi` / `vi_only`), fade `0.14s` + wipe mềm trái→phải ở `y = 74*s`.
- **Lịch lặp & MP3 (B3)**: cảnh báo nếu `|dur_mp3 - srt_end| > 1.0s`; `extend` lặp `main_n` khung đầu rồi gắn CapCut endcard về cuối; ghép MP3 với `aac 192k`, `apad=pad_dur=0.1`, `afade=t=out:d=0.5`, hoặc `amix` 18% âm gốc (`mix`).
- **Tỷ lệ `1:1` (D)**: `blur_clean` cắt/lật dải sạch `src[0:74*s]` đè lên vùng tiêu đề vàng gốc trước khi scale-to-cover và `GaussianBlur(sigma * S / 960)`. 4 mức mờ: `light (15, -0.04)`, `medium (30, -0.08)`, `strong (50, -0.10)`, `very_strong (80, -0.12)`.

---

## 4. Kiểm tra & Bảo trì

- Chạy toàn bộ unit tests:
  ```bash
  python -m pytest -v
  ```
- Chạy smoke test CLI ra thư mục tạm (tránh ghi đè file mẫu):
  ```bash
  python -m meme_sub.cli --dir . --dich videodich_vietsub.srt --ratio 1x1 --pad blur_clean --blur medium --out-dir _test_out
  ```
- Mọi thay đổi ở `cli.py` / `audio_mux.py` / `renderer.py` phải đảm bảo các post-check trong `cli.py`: `out_meta["nb_frames"] == len(schedule)`, sai lệch A/V `<= 0.05s` khi chạy B3 (hoặc `<= 0.25s` khi `-c:a copy`), và MD5 âm thanh gốc khớp 100% khi không ghép MP3 / không kéo dài.
