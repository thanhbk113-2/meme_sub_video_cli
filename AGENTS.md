# AGENTS.md — Tài liệu Kỹ thuật & Bảo trì `meme_sub`

Tài liệu kỹ thuật dành cho AI / lập trình viên bảo trì và mở rộng gói CLI Python `meme_sub` (100% local, không API ngoài). Hướng dẫn sử dụng cho người dùng cuối nằm ở [README.md](./README.md).

---

## 1. Cấu trúc Dự án Thực tế

```text
.
├── .gitignore                # Bỏ qua __pycache__, .pytest_cache, .codegraph, _test_out, media
├── AGENTS.md                 # Tài liệu kỹ thuật bảo trì dự án
├── README.md                 # Hướng dẫn sử dụng cho người dùng cuối
├── requirements.txt          # opencv-contrib-python, numpy, pillow, pytest
├── meme_sub/
│   ├── __init__.py           # Version package (__version__ = "1.0.0")
│   ├── probe.py              # ffprobe, tách khung (-fps_mode passthrough), cắt cảnh, nội cảnh, vòng lặp, CapCut endcard
│   ├── logo_clean.py         # Bước E: tự dò logo góc tĩnh đa cảnh + xóa bằng Telea+SHIFTMAP / top-hat+cột
│   ├── lyric_erase.py        # Bước C: xóa lời cũ (hồng / trắng+glow xanh) bằng khung sạch hoặc INPAINT_TELEA
│   ├── detector.py           # Bước A0/A1: parser SRT, dò chữ viền đen (tiêu đề vàng+đỏ), khớp cue dich.srt trái→phải
│   ├── layout.py             # Wrap tối đa 3 dòng, thu chữ 22→18pt + nhích tách dọc chống đè, assert biên an toàn
│   ├── renderer.py           # Vẽ bong bóng (A), lời neon wipe+fade (B), nền 1:1 sạch/full/black/crop (D)
│   ├── audio_mux.py          # Bước B3: tính lịch khung lặp (extend/cut), cắt/hủy cắt MP3, dựng FFmpeg copy/aac/amix & bộ lọc AUDIO_FILTERS
│   ├── fetch_audio.py        # Tải MP3 TikTok (tikwm) & MP4 Bilibili (DASH video+audio, tải ranged bằng urllib rồi ghép ffmpeg), port từ com-bi-tik API
│   ├── managed_files.py      # Thư mục tải/sao lưu riêng, tương thích .bak cũ, dọn có kiểm tra liên kết
│   ├── cli.py                # Entrypoint CLI, kiểm tra đầu vào, pipe rawvideo (bgr24) một lượt sang FFmpeg
│   ├── web.py                # Web server local stdlib (ThreadingHTTPServer) điều khiển CLI & stream media Range 206
│   └── web_ui/               # Giao diện HTML/CSS/JS thuần (index.html, style.css, app.js) + kéo thả 4 góc trên video
└── tests/
    ├── test_meme_sub.py      # Unit tests pytest (SRT, font VN, layout, bước C/D/E, nhãn không thoại, sweet filter, dò hộp thoại/rèm cửa)
    └── test_web.py           # Unit tests web.py (build_cli_args presets/validation, static/scan/frame/file Range 206)
```

---

## 2. Stack & Ràng buộc Môi trường

- **Python 3.10+** (đã kiểm trên `3.12.10`).
- **FFmpeg & FFprobe (CLI)** trong `PATH`:
  - Tách khung dùng `-fps_mode passthrough` (không dùng `-vsync 0` vì FFmpeg bản mới đã bỏ).
  - Nén video một lượt từ pipe `bgr24` stdin: `-c:v libx264 -preset faster -crf 18 -pix_fmt yuv420p -movflags +faststart`.
  - Khi giữ nguyên độ dài và không có MP3 (`-c:a copy`), **không thêm `-shortest`** vì stream âm thanh thực tế có thể ngắn hơn video vài khung (ví dụ `21.000s` vs `21.133s`) gây cắt cụt khung hình cuối.
- **OpenCV (`opencv-contrib-python`) + NumPy**:
  - Cần `opencv-contrib-python` cho `cv2.xphoto.inpaint(..., INPAINT_SHIFTMAP)`; nếu thiếu `cv2.xphoto`, `logo_clean.py` tự fallback sang `INPAINT_TELEA` kèm cảnh báo.
- **Pillow (`PIL`)** + Font Windows:
  - Dùng `segoeuib.ttf` (bong bóng/tiêu đề/nhãn), `arialbd.ttf` (lời Việt neon IN HOA), `simhei.ttf` (lời Trung).
  - `renderer.validate_vn_font` kiểm tra đủ toàn bộ ký tự hoa tiếng Việt trước khi chạy; **cấm `ARIALNB.TTF`** (thiếu glyph `Ừ, Ư, Ớ, Ố...`).

---

## 3. Pipeline & Thông số Cốt lõi

Mọi tọa độ chuẩn trong code đo trên `960×720` và nhân theo `s_scale = H / 720.0` (kích thước xuất luôn làm chẵn cho `yuv420p`).

### Luồng gọi hàm thực tế trong `cli.main`

```mermaid
flowchart TD
    S0["resolve_inputs + validate_vn_font + probe_media"] --> S1["1/5 probe.py: extract_frames, split_scenes, detect_loops, has_capcut_endcard"]
    S1 -->|"not --only-a"| S2["2/5 logo_clean.py: detect_logo_box + clean_logo_dir"]
    S1 -->|"--only-a"| S3_skip["Bỏ qua E & C, giữ raw_dir"]
    S2 --> S3["3/5 lyric_erase.py: count_lyric_pixels -> find_clean_refs"]
    S3 --> B3_sched["audio_mux.py: parse_lyric_srt + compute_schedule"]
    S3_skip --> B3_sched
    B3_sched -->|"not --skip-a"| S4A["4/5 detector.py + layout.py: split_subsegments, match_cues_to_subsegments, layout_segment, verify_layout"]
    B3_sched -->|"--skip-a"| S4B["renderer.py: build_lyric_sprite"]
    S4A --> S4B
    S4B -->|"--preview-only"| Prev["Lưu tối đa 5 PNG vào preview/"]
    S4B -->|"Encode MP4"| S5["5/5 render_out_frame: erase_frame_lyrics + overlay A + wipe B + 1x1 D -> FFmpeg B3 + post-checks"]
```

### `probe.py`
- `run_cmd`: đọc stdout/stderr của subprocess bằng UTF-8 với `errors="replace"`, tránh lỗi giải mã theo code page Windows; lệnh thất bại vẫn báo `RuntimeError` kèm stderr.
- `probe_media`: chịu được `r_frame_rate = "0/0"` và `duration = "N/A"` (fallback 30fps / 0.0 thay vì crash); đọc rotation từ `side_data_list` và **hoán đổi width/height khi |rotation| % 180 == 90** để khớp kích thước decode tự xoay của FFmpeg (video quay dọc điện thoại). `fps_str` giữ nguyên phân số gốc (ví dụ `30000/1001`) để `-r` không trôi timing.
- `extract_frames`: lấy w/h/fps/frame_count từ `probe_media` (ffprobe, khớp decode tự xoay) thay vì `cv2.VideoCapture`; FFmpeg giải mã một lượt ra `frames.bgr` (rawvideo bgr24) + `frames.json` (n/w/h/start/mtime/size); `read_frame` đọc qua `np.memmap` và cache metadata `frames.json` trong RAM theo `(size, mtime_ns)` (fallback PNG cũ). `invalidate_frame_cache` dọn cache metadata + memmap handle trước khi ghi lại hoặc xóa `work`. Nhanh hơn đọc từng PNG.
- Kiểm tra dung lượng trước FFmpeg: `remaining = max(0, frame_count - int(max(0, start_sec) * fps))`, rawvideo cần `remaining * W * H * 3` byte; dự phòng `min(256 MiB, max(16 MiB, raw_bytes // 10))`. Thiếu chỗ báo `Không đủ dung lượng` kèm đường dẫn, dung lượng cần/còn. Xóa metadata cũ trước giải mã và xóa rawvideo dở nếu FFmpeg thất bại. Đây chỉ là ước tính cho bước tách khung, chưa gồm làm sạch và encode.
- Cache khung: `frame_cache_dir` (khóa `size`+`mtime`+`start`, dưới `<video_dir>/.meme_sub_cache/`), `frames_ready` kiểm tra cache, `prune_frame_cache` giữ 2 bản mới nhất. Bật khi dung lượng ước tính `<= MEME_SUB_FRAME_CACHE_MB` (mặc định 2048, đặt `0` để tắt).
- `cli.py` cache thêm `analysis.json` (scenes/loops/capcut/logo_box và `subsegments`/`subsegments_h` khi `src_dir == raw_dir`) và `clean_refs_<hash>.npz` trong cùng thư mục cache, nên lần chạy sau bỏ qua dò cảnh/logo/subsegment/khung sạch.
- `split_scenes`: dùng `_frame_view` (lát memmap không copy), thu nhỏ `160×90` xám, ngưỡng cắt cảnh `cut_thr = 25.0`.
- `split_subsegments`: dùng `_frame_view` + `cv2.absdiff` (`uint8`) tại dải `y = 200*s .. 580*s`; mặc định `spike_thr = max(1.5, 8.0 * min(1.0, H / 720.0))` (360p: 4.0, từ 720p: 8.0), khoảng tối thiểu 8 khung. Giá trị `spike_thr` truyền trực tiếp vẫn được giữ nguyên.
- `detect_loops` (`thr = 5.0`) & `has_capcut_endcard` (cảnh cuối `<= 4s`, độ sáng TB `< 35`, không lặp cảnh trước).

### Bước E (`logo_clean.py`)
- `detect_logo_box`: yêu cầu `>= 2` cảnh; tính min của trung vị gradient tối đa 50 khung mỗi cảnh (`inter > 12.0`), lọc pixel trung tính sáng (`max-min < 40`, `top-hat 21×21 > 10` ở mọi cảnh để loại chữ tiêu đề vàng và mép bàn/sàn), gom cụm trong 4 góc (`30% W × 14% H`) và yêu cầu `>= 150` pixel cạnh (`w >= 25, h >= 10`, pad `max(10, 12*H/720)`) mới nhận là logo (`None` → in `"không có logo Bilibili"`).
- `clean_logo_dir`: `grad_thr=12.0`, `tophat_thr=30.0`, `smooth_thr=8.0`; cảnh trơn (hoặc chỉ có 1 cảnh khi dùng `--box`) dùng top-hat + vá cột từ mép trên + blur `1.5`, cảnh chi tiết dùng hybrid `Telea + SHIFTMAP` trên crop `[max(0, x0-100):W, 0:min(H, y1+60)]`; nền động sau logo (`dev[ring].mean() > 4.0`, tính theo bbox `ring`) vá riêng từng khung bằng `Telea r=4` trong vùng logo + thêm nhiễu `Gaussian sigma=1.2` và feather `_lp(m, 3)` theo bbox `soft > 0`. Khi cảnh liên tiếp `1..total_frames`, ghi thẳng `frames.bgr`/`frames.json` (fallback PNG nếu rời rạc), tái dùng `stats` từ `detect_logo_box` (`stats_out`/`stats`) và chỉ tính `edges_after` trên vùng `box`.

### Bước C (`lyric_erase.py`)
- Dải lời mặc định `_resolve_roi`: `y = 68*s .. 172*s`, giữa khung `28%..72% W` (hoặc vùng chỉ định `--lyric-box X0 Y0 X1 Y1`). `cli.py` lấy mẫu tối đa ~40 khung (`step = max(1, n_frames // 40)`) kiểm tra `count_lyric_pixels > 20` để bật Bước C.
- `lyric_mask`: cắt lát `[x0-pad : x1+pad]` (`pad = k15//2 + k25//2`, dùng `np.int16`), bắt hồng neon (`R-G > 55, R > 150, B-G > 25`), chữ trắng kề glow hồng/xanh dương (`k15`), và glow quanh chữ (`k25`) để tránh nhận nhầm hoa đào nhạt hoặc mây trắng. `count_pink_pixels` được giữ tương thích riêng cho kiểm tra hồng.
- `find_clean_refs`: chọn khung ít chữ & gradient thấp nhất mỗi cảnh (bỏ qua 2 khung đầu/cuối nếu cảnh `>= 10` khung để tránh nhòe chuyển cảnh); nếu khung tốt nhất vẫn còn `mask.sum() > 20`, vá bằng `_inpaint_lyrics_ctx` (`cv2.inpaint(..., INPAINT_TELEA)` trên ngữ cảnh mở rộng từ `y=0` đến `y1 + 44*s`, bán kính `max(7, 12*s)`, phát hiện và tách dải tiêu đề vàng phía trên qua `_yellow_banner_masks` để không kéo màu vàng/chữ đen xuống nền); nếu chỉ `best_score > 4.0` thì chạy `col_inpaint_box` bên dưới dải vàng.
- `erase_frame_lyrics`: mở rộng mặt nạ (`_lyric_core_mask` gồm `mask | white | pink_soft`, `dilate 33*s` + `|frame - ref| > 8.0` trong `34%..66% W` hoặc `lyric_box`). Khi `err < 2.5` dùng Cách 1 ghép khung sạch feather `sigma=3*s`; khi `err >= 2.5` fallback sang Cách 2 qua `_inpaint_lyrics_ctx` (`dilate 27*s` trong ngữ cảnh đầy đủ, cô lập tiêu đề vàng khi `lyric_box is None`).

### Bước A (`detector.py` + `layout.py`)
- `cli.py` yêu cầu bắt buộc `dich.srt` trừ khi truyền `--skip-a` (hoặc truyền `--only-a` để chỉ chạy Bước `A` + tùy chọn `D`, bỏ qua `E/C/loinhac.srt/nhac.mp3`; hai cờ này loại trừ nhau). Cờ `--skip-mp3` bỏ qua riêng `nhac.mp3`/`--mp3` nhưng giữ `loinhac.srt`. Cờ `--skip-lyric` bỏ cả Bước `B` (không thêm lời neon) lẫn Bước `C` (không xóa lời cũ) và bỏ qua `loinhac.srt`/`--loinhac`, nhưng vẫn ghép MP3 (B3) như thường — dùng khi tự edit lời ở phần mềm khác. Đầu ra `<stem>_vietsub.srt` không bao giờ ghi đè `dich.srt` / `loinhac.srt` (trùng path tự đổi thành `<stem>_vietsub_out.srt`).
- `detector._split_srt_blocks`: chịu được SRT thiếu dòng trống giữa các cue; `parse_dialog_srt` & `parse_lyric_srt` đọc `utf-8-sig`, đồng thời `parse_dialog_srt` nhận cả cue chỉ ghi `[Role]` (`text == ""`) cho nhân vật không nói.
- **Kiểm tra SRT**: `_iter_validated_srt_blocks` báo `ValueError` kèm tên file và cue/block khi thiếu số thứ tự trước dòng thời gian, cue lẻ dòng hoặc thiếu nội dung. `_parse_time_range` yêu cầu đúng `-->`, đủ hai mốc và kết thúc lớn hơn bắt đầu. `_ts_to_sec` yêu cầu ba cụm giờ/phút/giây, phút/giây `< 60`, phần mili-giây từ 1 đến 3 chữ số (chia trực tiếp cho 1000), chấp nhận dấu `,` hoặc `.`; `_suggest_ts_fix` chỉ gợi ý, không tự sửa file. Parser thoại báo lỗi khi thiếu `]` hoặc dùng `【...】` thay cho ngoặc vuông ASCII.
- `detector._extract_boxes` & `detect_subsegment_boxes`: giữ pixel trắng (`R,G,B > 220`) hoặc vàng (`R>175, G>140, B<95, R-G<45`; loại viền trang phục cam-vàng gây hộp nhãn giả lồng nhau) — riêng `detect_title_box` bật `allow_red=True` trên `y = 0..105*s` để bắt thêm chữ đỏ (`R>165, G<95, B<95`) — nằm sát viền tối (`B,G,R < 65` trong kernel `max(5, round(9*s) | 1)`). Pixel phải ổn định `> 75%` khung với nhãn vàng, `> 60%` với thoại trắng để chịu được che khuất một phần. Lọc mật độ khung chặt: nhãn vàng `fill >= 0.08`, thoại trắng `>= 0.09` nếu `tw >= 1.5*th`, còn lại `>= 0.11`; `allow_red` bỏ lọc mật độ. Quét thoại `y = 180*s..575*s`, nhãn vàng `y = 160*s..715*s`; loại nhãn bị hộp thoại phủ hơn 30% diện tích. `detect_subsegment_boxes` lấy tối đa 7 khung duy nhất (không lặp chỉ số khung; bỏ 1 khung biên khi `<= 10f`, 2 khung khi `> 10f`, 0 khi `< 5f`), truyền `min_yellow_aspect=0.5` để giữ ký tự Hán hẹp trước `_merge_yellow_fragments`, rồi mới lọc rộng `>= max(20*s, 0.8*h)`. Gom mảnh trắng sau lọc mật độ: nối khi khoảng ngang `<= max(2, round(8*s))` và giao dọc ít nhất 50% chiều cao nhỏ hơn; mảnh hẹp (`bw <= max(20, round(44*s))`) cho phép `<= max(6, round(22*s))`; dấu câu dùng `<= max(10, round(35*s))` khi giao dọc ít nhất 75% (kể cả dấu phẩy toàn chiều rộng). Sau nối vẫn loại hộp thoại quá mỏng pixel (`stable.sum() < max(20, round(120*s*s))`) và hộp hẹp (`bw < round(140*s)`) có median chuyển dòng `<= 3.0` (nét đặc). Trước khi nối, loại dải cửa sổ/vách sáng ở mép: hộp thoại trắng dạng băng cao (`bh > max(26, round(52*s))`) hoặc băng sát mép (`x0 <= 3` hoặc `x1 >= W-4`, `bw > max(40, round(80*s))`) có median chuyển dòng theo hàng `< 8.0` (băng cao) / `< 6.0` (băng mép). Dilate nối cũng siết lại: vàng `max(4, round(16*s))`, trắng `max(8, round(14*s))` để hai người thoại kề nhau không dính. Sau gộp vẫn yêu cầu thoại cao `>= max(12, int(22*s))`, rộng `>= max(16, int(28*s), int(0.8*h))`; nhãn vàng mặc định `_extract_boxes` yêu cầu rộng `>= max(int(20*s), int(0.8*h))`, trừ tiêu đề `allow_red` chỉ yêu cầu `>= int(20*s)`. Sắp xếp trái→phải (`(cx, cy)`).
- **Khôi phục hộp trượt / rung**: khi có ít nhất 3 khung mẫu, `_extract_boxes` tái dùng mặt nạ `ms` đã tách từng khung qua `_from_mask` cho cả thoại trắng lẫn nhãn vàng (gộp mảnh vàng từng khung). Ghép track theo khoảng cách tâm ngang gần nhất `<= max(24, round(80*s))` và giao dọc ít nhất 50% chiều cao nhỏ hơn; mỗi track nhận tối đa một hộp mỗi khung. Track xuất hiện `> 60%` số khung lấy trung vị từng tọa độ: thêm vào kết quả nếu chưa trùng, hoặc mở rộng hộp tĩnh bị cắt cụt do rung nếu trung vị phủ `> 50%` và rộng hơn `> max(2, round(4*s))`.
- **Nhãn trắng dự phòng**: `detect_subsegment_boxes` chỉ dò nhãn trắng viền tối tại `y = 565*s..715*s` khi không còn nhãn vàng hợp lệ; giới hạn cao `<= int(90*s)`, rộng `<= int(320*s)`, loại nhãn bị thoại phủ hơn 30% diện tích.
- `match_cues_to_subsegments`: tách `speech_cues` (`text != ""`) khỏi `label_cues` (`text == ""`); chia subsegment tại mốc bắt đầu/kết thúc cue (đổi sang frame), ánh xạ lại đoạn nguồn cho vòng lặp và dò hộp riêng từng khoảng; cache theo đúng `(orig_s, orig_e)` thay vì dùng kết quả đoạn cha dài; khớp `speech_cues` theo `overlap / dur > 0.5` (tự lặp vòng 1 nếu vượt `main_dur`). Khớp theo hai lượt: lượt 1 khớp `speech_cues` và lưu vị trí vai theo cảnh `role_records`, sau đó khớp `label_cues` ưu tiên theo vị trí đã biết trong cảnh (`<= 180*s`) rồi mới `zip` trái→phải phần còn lại để tránh đảo tên khi thiếu 1 nhãn; lượt 2 gán nhãn vàng dư `still_unused` theo vị trí vai toàn cảnh (`<= 120*s` hoặc `|dy| <= 30*s` & `|dx| <= 160*s`, phủ cả nhân vật xuất hiện trước câu thoại đầu tiên) hoặc `--labels` (`extra_labels`).
- **Giới hạn gán lại tên theo vị trí**: nhãn dư chỉ nhận tên cũ từ `role_records` khi số nhãn tên đó đã đặt còn nhỏ hơn `max(1, số cue đang hoạt động mang tên đó)`, tránh lặp tên vượt nhu cầu khi dùng fallback vị trí.
- **Bù nhãn bị che**: sau khớp cue, `match_cues_to_subsegments` đếm số lần từng tên vai xuất hiện trong cue thoại/nhãn đang hoạt động. Nếu thiếu nhãn, lấy các hộp của cùng tên vai từ đoạn gần nhất theo chỉ số đoạn trong cùng cảnh `si` (có thể ở trước hoặc sau). Chỉ thêm hộp khi vùng kiểm tra mở rộng ngang `int(32*s)`, dọc `int(12*s)` không giao hộp thoại hoặc item đã có; hộp được thêm giữ nguyên kích thước. Không có mẫu cùng cảnh thì không bù; tên chỉ từ `--labels` không tạo nhu cầu bù. Bước này không đổi thống kê `boxes/cues/labels` của dry-run.
- **Theo dõi hộp di chuyển (`track_moving_bubbles`)**: sau `verify_layout`, `cli.py` gọi `track_moving_bubbles` (dò mẫu các khung biên + giữa đoạn; `_detect_roi_boxes` dùng `min_yellow_aspect=0.5` trước khi gộp mảnh vàng với `gap = max(18, round(38*s))`; `_rigid_shift` chỉ tính dịch chuyển khi cả hai mép đối diện cùng dời để tránh loang nền một phía, khớp `cw >= 0.65*ow`; nếu độ lệch vượt `max(5, round(8*s))` thì theo dõi tiến/lùi từng khung trong ROI `±160*s × ±60*s`, nội suy khoảng mờ/mất `<= 4` khung, lọc trung vị 3 khung và kẹp trong biên khung, dưới `title_box` và `lyric_floor` khi bật lời nhạc; dùng `fcache` giới hạn 32 khung + `roi_cache` tránh dò trùng ROI). Hộp đứng yên giữ nguyên trong lớp tĩnh.
- `layout.layout_segment` + `verify_layout`: wrap tối đa 3 dòng, tự thử `22 → 20 → 19 → 18pt` đồng bộ cho thoại + nhãn và `_nudge_vertical_overlaps` nhích tách dọc, rồi ngang trong phần biên dư nếu cần; wrap theo bề rộng hộp gốc (tối thiểu `220*s`), biên phủ tối thiểu `max(3, 6*s)` để hỗ trợ 360p; `_assert_box_bounds` & `compute_bubble_box` co biên an toàn quanh `orig` khi hộp gốc sát mép khung, `by0 >= 165*s`, không đè nhau.
- `cli.py` `--preview-only`: ghi PNG bằng `cv2.imencode(".png", fr)[1].tofile(...)` (tránh lỗi `cv2.imwrite` trên đường dẫn Unicode Windows).

- `--dry-run`: truyền `diag` vào `match_cues_to_subsegments`, ghi `(start_frame, end_frame, white_boxes, speech_cues, label_cues)`; log `boxes/cues/labels`, `ok` hoặc `LỆCH`, tổng đoạn lệch rồi dừng trước layout/encode. Dò hộp trên `raw_dir`, bỏ qua kiểm tra font và toàn bộ Bước E/C; vẫn tách khung, dò cảnh và tính lịch cắt/lặp theo MP3/lời nhạc/`--sync` để giữ thời gian như render. `ok` không bảo đảm nội dung đúng. CLI từ chối `--dry-run` cùng `--skip-a`; khi đi cùng `--preview-only`, dry-run dừng trước tạo PNG.

- **Gợi ý dry-run**: gom các đoạn `LỆCH` liên tiếp; so sánh số hộp/cue và hai đoạn đúng kề bên để gợi ý dời mốc SRT, bổ sung cue hoặc kiểm tra detector (kèm khoảng giây/frame). Đây là heuristic, không tự sửa SRT và không chứng minh số hộp dò được đúng. Cảnh báo nếu tiêu đề bắt đầu bằng `[`. Nếu lời nhạc không nằm trong đầu vào đã resolve, thử đọc `--dir/loinhac.srt` nếu có, kể cả `--only-a`, rồi báo số câu hoặc `ValueError`.
- **Gợi ý lỗi layout**: CLI bắt `AssertionError` từ `verify_layout`, in gợi ý rút gọn thoại/tiêu đề/tên vai theo loại lỗi và thời gian nếu thông báo có `Frames s-e`, sau đó ném lại lỗi; không bỏ qua kiểm tra. Hiện các chuỗi gợi ý layout trong mã bị lỗi dấu tiếng Việt (`?`), cần phân biệt với lỗi font render.
- **Căn giữa tiêu đề**: `compute_bubble_box(kind="title")` mở rộng ngang đối xứng quanh tâm khung, không thu hẹp vùng che tiêu đề gốc; giữ nguyên vị trí và kích thước dọc. Chữ tự căn giữa theo bong bóng trong `draw_bubble`. Khi tiêu đề gốc sát mép, cho phép mở rộng đến mép đối diện; `_assert_box_bounds(..., centered=True)` chỉ áp dụng cho tiêu đề, vẫn kiểm tra phủ chữ gốc và biên dọc. `cli._layout_step_a` thử giảm cỡ font tiêu đề `25 → 22 → 20 → 19 → 18 → 16 → 14pt` (thấp nhất `max(12, round(pt*s))`) đến khi bong bóng nằm gọn trong biên ngang cách mép `req_pad = max(3, round(6*s))` (`title_edge = max(2, round(4*s))`) trước khi giữ cỡ khởi điểm `max(14, round(25*s))`. Test lệch trái/phải, sát mép ở 360p/720p/1080p.

### Bước B, B3 & D (`renderer.py` + `audio_mux.py`)
- **Lịch lặp & MP3 (B3 — tính trước Bước A trong `cli.py`)**: `compute_schedule` cảnh báo nếu `|dur_mp3 - srt_end| > 1.0s`; `extend` lặp `main_n` khung đầu (`(t % main_n) + 1`) rồi gắn CapCut endcard về cuối (khi `extended=True`, `cli.py` cũng nhân bản `subsegments` tương ứng thành `ext_subs` trước khi khớp cue); `build_ffmpeg_cmd` ghép MP3 với `aac 192k`, `apad=pad_dur=0.1`, `afade=t=out:d=0.5`, hoặc `amix` 18% âm gốc (`mix`), hoặc `-stream_loop -1` cho âm gốc khi kéo dài không có MP3, và chèn chuỗi bộ lọc `AUDIO_FILTERS` (`--audio-filter sweet`: highpass 80Hz, warm EQ 220Hz/2.8kHz, treble/lowpass 15kHz, compressor 2.2:1) trước `afade` (tắt kiểm tra MD5 âm gốc khi bật filter).
- **Đồng bộ `--sync`**: `cli.py` đo `probe_duration(mp3)`; nếu video dài hơn MP3 quá 1 khung thì `trim_sec = dur_video - dur_mp3`, tách khung bằng `extract_frames(..., start_sec=trim_sec)` và truyền `trim_sec` vào `build_ffmpeg_cmd` (`-ss` trước input gốc khi map âm thanh gốc). `shift_cues` / `shift_srt_file` dời cue `dich.srt` và `loinhac.srt` sớm đúng `trim_sec`. Video ngắn hơn MP3 vẫn dùng `extend` như cũ. Khi `trim_sec > 0`, post-check MD5 âm gốc bị bỏ (âm thanh đã bị cắt đầu).
- **Cắt MP3 (`audio_mux.py`)**: `cut_mp3_file(path, start, end)` giữ bản gốc theo `managed_files.backup_path(path)` rồi ghi đè bằng FFmpeg (`libmp3lame 192k`); `uncut_mp3_file(path)` khôi phục từ `.bak`; `mp3_cut_state(path)` trả `{exists, cut, duration}`. Không cắt lần hai từ file đã cắt (luôn cắt từ `.bak`).
- **Dọn file xuất cũ (`cli.py`)**: sau khi encode + post-check thành công, `cleanup_stale_outputs(target_dir, stem, keep_paths, protected_paths)` xóa các bản `<stem>_*.mp4` / `<stem>_*.srt` do công cụ tạo (chỉ khi mọi token đều thuộc `_OUTPUT_TAGS` = tag hiện tại + khóa `AUDIO_FILTERS`), luôn giữ `out_mp4`/`out_srt` mới và bảo vệ file nguồn (`video`/`dich`/`loinhac`/`mp3`). Cờ `--keep-old-outputs` tắt dọn. `--preview-only` không dọn.
- **Tải về ghi đè (`fetch_audio.py`)**: `_fresh_target(work_dir, stem, ext)` xóa bản cùng tên cũ và các bản `_2`, `_3`… (kèm `.bak`) trước khi tải, nên tải lại cùng link/tên không sinh file dư.
- **Lời neon (B)**: `simhei` `22*s` + `arialbd` `26*s` (hỗ trợ `zh_vi` / `vi_only`, pre-render bằng `build_lyric_sprite`), fade `0.14s` + wipe mềm trái→phải (`apply_lyric_wipe_fade`) đặt tại `lyric_y = max(74*s, title_info[0][3] + 3*s)` khi bật Bước A để không bị hộp tiêu đề vàng đè lên dòng chữ Trung.
- **Ghép overlay (`renderer.py` + `cli.py`)**: `rgba_to_layer` cắt sprite về bbox + precompute BGR/alpha; `blend_layer(..., dy=0, dx=0)` alpha-blend bằng numpy chỉ trong bbox (không chuyển cả khung sang PIL RGBA nữa); bong bóng di chuyển được tách bằng `render_bubble_overlay` vào `moving_layers` và dịch theo `(dx, dy)` từng khung. `wipe_alpha` vector hóa wipe+fade (thay vòng 14 cột). `cli.py` render song song bằng `ThreadPoolExecutor` (`min(8, cpu_count)`, cửa sổ `workers*4` giữ thứ tự), ghi frame theo thứ tự vào pipe FFmpeg qua `np.ascontiguousarray` (tránh copy `tobytes` khi frame liền kề). stderr của FFmpeg encode ghi ra file trong `work/` (stderr=PIPE chưa đọc có thể deadlock với stdin), exception giữa vòng render vẫn kill FFmpeg mồ côi rồi ném lại.
- **Tỷ lệ `1:1` (D)**: `apply_1x1_canvas` làm chẵn kích thước đích `S`; `blur_clean` cắt/lật dải sạch phía dưới dải tiêu đề vàng (`max(74*s, yel_bottom + pad)` trên `0..160*s`) đè lên vùng tiêu đề vàng gốc trước khi tạo nền mờ (khi `sigma > 6.0` và `bs = max(64, round(S / (sigma / 4))) < S` thì crop + thu nhỏ về `bs×bs` rồi blur và phóng lại `S×S` thay vì blur kernel lớn ở độ phân giải đầy đủ). 4 mức mờ: `light (15, -0.04)`, `medium (30, -0.08)`, `strong (50, -0.10)`, `very_strong (80, -0.12)`.

### Quản lý file (`managed_files.py`)
- `MANAGED_DIR = ".meme_sub_files"`; `download_dir(work_dir)` tạo `<work_dir>/.meme_sub_files/downloads/`. Hai hàm tải trong `fetch_audio.py` dùng thư mục này; `/api/scan` liệt kê cả media tải về bằng đường dẫn tương đối.
- `backup_path(path)` tạo `<parent>/.meme_sub_files/backups/<sha256-16>_<basename>.bak`; nếu nguồn ở `.meme_sub_files/downloads/`, bản sao lưu nằm cùng thư mục quản lý của workspace. SRT ngoài workspace có thư mục sao lưu cạnh chính SRT đó. `existing_backup` ưu tiên bản mới, fallback `<path>.bak` cũ; không di chuyển/xóa file cũ ngoài thư mục quản lý.
- `clear_managed_files(work_dir)` chỉ xóa `.meme_sub_files/`, từ chối đường dẫn liên kết/junction. `POST /api/cleanup` yêu cầu `confirmed: true`, trả HTTP 400 nếu thiếu xác nhận và HTTP 409 khi CLI đang chạy. `_FILES_LOCK` tuần tự hóa các POST để tránh đua với tải file, sửa SRT, cắt MP3; `_STATE_LOCK` bảo vệ kiểm tra job.
- Nút `#btn-cleanup` xác nhận bằng `confirm()`, dừng/gỡ nguồn các player đầu vào và preview đồng bộ trước khi gửi yêu cầu. Xóa vĩnh viễn file tải và bản sao lưu; không tự xóa sau render, không dọn `%TEMP%` hoặc cache ngoài thư mục quản lý.
- `build_output_paths` đưa đầu ra mặc định của video trong `.meme_sub_files/downloads/` về workspace; từ chối thư mục xuất có thành phần `.meme_sub_files` để tránh xóa nhầm kết quả.

### Web UI local (`web.py` + `web_ui/`)
- Nhãn nút chạy cập nhật trong `syncUi`: mặc định “Xuất video”, `--preview-only` là “Xuất ảnh xem trước”, `--dry-run` là “Kiểm tra phụ đề” (ưu tiên khi bật cả hai). `setBadge` cập nhật cả badge đầu trang và nhãn rút gọn `#bar-status` trên thanh mobile. Kiểm thử: `node --test tests/test_run_label.cjs`.
- Các công cụ Tải video, Tải MP3, Cắt MP3 và Xem trước đồng bộ dùng `details/summary`, mặc định đóng; cookie nằm trong mục “Tài khoản Bilibili” riêng, mặc định đóng. Các ô chọn video/SRT/MP3/thư mục xuất nằm ngoài vùng thu gọn; giữ nguyên quy tắc vô hiệu hóa theo chế độ xử lý. Dùng điều khiển HTML native hỗ trợ bàn phím, không thêm JavaScript hoặc dependency.
- `POST /api/preflight` kiểm tra file đã lưu, trả `{ok, inputs, out_dir, steps, errors}`; dùng `resolve_inputs` và parser SRT của CLI, không giải mã media hoặc tạo thư mục xuất. Đường dẫn tương đối tính theo thư mục job; bỏ qua đầu vào không dùng theo mode/skip MP3. UI có nút “Kiểm tra đầu vào”, tóm tắt file thực tế/thư mục xuất/bước xử lý và lỗi cạnh ô nhập; chặn chạy khi SRT đang sửa chưa lưu. `_start_run` kiểm tra lại trước ghi override/chạy subprocess và dùng đường dẫn tuyệt đối đã resolve. Log/preview cũ chỉ xóa sau khi khởi chạy thành công. Kiểm tra này không bảo đảm media hợp lệ, font, bố cục hoặc đồng bộ A/V. Test: `python -m pytest tests/test_preflight.py -v` và `node --test tests/test_preflight_ui.cjs tests/test_srt_editor.cjs`.
- Trình sửa SRT hiện “Chưa lưu” khi nội dung khác bản đã nạp/lưu; xác nhận trước mở file khác hoặc đọc lại, cảnh báo trình duyệt khi đóng/tải lại trang (`beforeunload`, tùy chính sách trình duyệt). Lưu lỗi giữ trạng thái chưa lưu; sửa tiếp trong lúc lưu không bị đánh dấu đã lưu nhầm. Tuần tự hóa mở/đọc lại/lưu; nếu gõ trong lúc nạp file thì xác nhận lại trước thay nội dung. Kiểm thử handler thực bằng `node --test tests/test_srt_editor.cjs` (Node.js, không thêm dependency).
- Vùng log: `#btn-copy-log` nằm góc phải trong `.log-wrap`, hiện khi hover hoặc focus bàn phím; luôn hiện trên thiết bị không hỗ trợ hover. Bấm để copy toàn bộ `#log-box.textContent` qua Clipboard API, báo thành công/thất bại rồi khôi phục nút sau 1,2 giây; không thay đổi nội dung log. Clipboard phụ thuộc quyền trình duyệt và secure context (localhost được hỗ trợ).
- `create_server` (`ThreadingHTTPServer`, mặc định `127.0.0.1:8765`, static `Cache-Control: no-store`): chỉ định `--dir`, `--host`, `--port`, `--no-open`.
- API: `/api/scan` liệt kê `.mp4/.srt/.mp3`; `/api/pick` mở hộp thoại `tkinter.filedialog` trong subprocess riêng để tránh lỗi luồng Tcl; `/api/run` chạy `python -u -m meme_sub.cli` với `PYTHONUTF8=1` (chặn chạy song song 2 job bằng HTTP `409`); `/api/status` & `/api/stop` theo dõi/dừng log realtime; `/api/file` phát `.mp4/.png/.jpg/.srt/.mp3` (`ALLOWED_MEDIA_EXTS`) hỗ trợ `Range 206` qua `path` hoặc `dir`+`video`; `/api/frame` giải mã khung PNG; `/api/open-dir` mở Explorer tại thư mục/file xuất.
- API mới cho UX MP3/SRT: `GET /api/srt` (đọc SRT, tự dò `utf-8-sig`/`cp1258`/`cp1252`), `POST /api/srt-save` (ghi UTF-8, tự tạo bản sao lưu trong `.meme_sub_files/backups/` cạnh SRT nguồn), `POST /api/notepad` mở `notepad.exe`; `GET /api/mp3-state`, `POST /api/mp3-cut`, `POST /api/mp3-uncut`; `POST /api/download` nhận `kind` (`mp3` → chỉ TikTok, trả `.mp3`; `video` → chỉ Bilibili, trả `.mp4` có tiếng), `GET /api/bili-account` & `POST /api/bili-cookie` (kiểm tra cookie qua `x/web-interface/nav` rồi lưu/xóa `SESSDATA` vào `~/.meme_sub/bili_cookie.txt`, tự ghép thêm buvid khách), `POST /api/sync-preview` (`sync_plan` + `build_sync_preview` dựng MP4 480px trong `<dir>/.meme_sub_preview/sync_preview.mp4`; `max_seconds` mặc định 60, gửi `0` để dựng toàn bộ; `trim` dùng `-ss`, `extend` dùng `-stream_loop -1`, trả `{mode, video_duration, mp3_duration, trim_sec, target_duration, fps, path, preview_seconds, truncated}`), `GET /api/duration` (`probe_duration` chạy được cả MP3 không có video stream).
- `web_ui/` (`index.html`, `style.css`, `app.js`): 6 nút preset, tích `--skip-mp3`, tích `--skip-lyric` (Bỏ ghép & xóa lời nhạc — làm mờ ô `loinhac` và vô hiệu radio `--lyric-box`, ghi cờ `--skip-lyric`), chọn `--audio-filter`, ô `--labels`, trình phát `<video>` chạy/tua dưới khung kéo 4 góc `#drag-box` để chỉnh `--lyric-box` / `--box`, xem preview PNG và MP4 kết quả; khối "Tải video từ link" ngay dưới ô `--video` (dán link Bilibili → MP4 có tiếng, tự điền ô video), khối "Tải MP3 từ link" (chỉ TikTok), khối cắt/hủy cắt MP3 kèm `<audio>` nghe thử, tích `--sync` kèm nút "Dựng preview" (`#sync-player` phát MP4 đồng bộ thử, tùy chọn toàn bộ độ dài), và card `3.2` sửa SRT (textarea + `Mở dich.srt` / `Mở loinhac.srt` / `Đọc lại` / `Mở Notepad` / `Lưu`). Trên màn hình `<= 840px`: preset cuộn ngang, thanh `Xuất video` / `Dừng` cố định đáy (`#bar-status` hiện trạng thái rút gọn), lệnh CLI thu trong `details.cmd-details`; mục `4. Kiểm tra & chạy` gom nút kiểm tra đầu vào và các công cụ phụ, mục kết quả đánh số `5`. Thanh `cmd-bar` đặt cuối DOM và `position: sticky; bottom: 0` nên cố định đáy cả desktop lẫn mobile; `#bar-status` (chấm tròn + nhãn `Sẵn sàng`/`Đang chạy…`/`Hoàn tất`/`Lỗi`) hiển thị cả desktop lẫn mobile. Job xong hoặc lỗi khi tab không focus sẽ đổi tiêu đề tab thành `[Hoàn tất]`/`[Lỗi]` (`markJobAttention`), khôi phục tiêu đề gốc khi cửa sổ nhận focus. Kéo thả file MP4/MP3/SRT vào trang hiện overlay `#drop-overlay` và tự điền ô `--video`/`--mp3`/`--dich`/`--loinhac` (tên file tính từ `--dir`; SRT vào ô còn trống trước, file không hỗ trợ báo ở dòng `error-dir`). Các nút phụ có loading state đổi nhãn + disabled khi chạy: Tải MP4/Tải MP3 (`Đang tải…`), Cắt MP3 (`Đang cắt…`), Hủy cắt (`Đang khôi phục…`, nút chỉ bật lại khi trạng thái cắt cho phép), Tải độ dài (`Đang đọc…`), Dựng preview (`Đang dựng…`). Preset `3` bật `--out-dir` và `1:1` (mô tả ghi đủ `--video --dich --out-dir · 1:1`). `#drag-box` và `.bubble-box` có `tabindex` + `aria-label` (tọa độ + hướng dẫn) và điều chỉnh bằng bàn phím: mũi tên di chuyển 1px, `Shift` 10px, `Ctrl` kéo mép; focus hiện outline qua `:focus-visible`.
- Thanh tiến độ trong mục kết quả và vạch trên thanh mobile đọc mốc `[n/5]` từ log (`setProgress` / `updateProgressFromLog`). Card `3.1` ẩn đến khi `#frame-video` nạp được metadata; `loadVideoFrame` bật/tắt card, ghi lỗi vào `#error-video` và bật/tắt nút Preview bong bóng. `.file-select` rộng tối đa `200px`; ảnh preview có `aspect-ratio: 1/1`. Kiểm thử: `node --test tests/test_progress.cjs`.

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


### Cập nhật AGENTS.md & đồng bộ CodeGraph

- Sau mỗi lần thay đổi code, luôn rà soát và cập nhật `AGENTS.md` để phản ánh chức năng, luồng xử lý, ràng buộc và cách kiểm thử bị ảnh hưởng; không ghi thêm nếu nội dung hiện tại vẫn chính xác và đầy đủ.
- Chạy `codegraph sync` sau khi sửa mã và cập nhật tài liệu, rồi `codegraph status`; trạng thái phải không còn thay đổi chờ lập chỉ mục.
- `.codegraph/` là chỉ mục local; không ghi dữ liệu quét ổ đĩa cá nhân vào tài liệu dự án.
- Kiểm thử bổ sung: dung lượng thấp không khởi chạy FFmpeg, dọn rawvideo dở, gom file tải/sao lưu, scan thư mục tải, bảo vệ đầu ra, API dọn yêu cầu xác nhận và chặn khi CLI đang chạy. Chạy thêm `node --check meme_sub/web_ui/app.js` khi sửa UI.
