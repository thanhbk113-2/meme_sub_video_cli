# AGENTS.md — Quy trình & Tech Spec: Meme Video Vietsub CLI (Local, Miễn phí)

Tài liệu hợp nhất quy trình v5 (`E → C → A → B → B3 → D`) và đặc tả kỹ thuật để AI đọc là hiểu cách làm ngay hoặc vibe-code thành **Python CLI** chạy 100% local (không API trả phí).

---

## 1. Stack Công nghệ (100% Local, Miễn phí)

- **Python 3.10+** — điều phối pipeline một lượt, đẩy khung `rawvideo` (`bgr24`) qua pipe vào `ffmpeg` (không xuất nhiều MP4 trung gian).
- **FFmpeg & FFprobe (CLI)** — bắt buộc cài đặt sẵn trong `PATH`:
  - Tách khung bản mới dùng `-fps_mode passthrough` (lưu ý: FFmpeg mới đã bỏ `-vsync 0`).
  - Xuất MP4: `-c:v libx264 -crf 18 -pix_fmt yuv420p -movflags +faststart`.
  - Âm thanh: `-c:a copy` nếu giữ nguyên độ dài và không ghép MP3; mã hóa `aac -b:a 192k` nếu kéo dài (lặp) hoặc ghép MP3.
  - Kiểm tra âm thanh gốc bằng `ffmpeg -i <file> -map 0:a -c:a copy -f md5 -`.
- **OpenCV (`cv2` / `opencv-contrib-python`) + NumPy**:
  - Dùng `opencv-contrib-python` nếu cần `cv2.xphoto.inpaint(..., INPAINT_SHIFTMAP)` cho công việc E (xóa logo Bilibili); nếu môi trường chỉ có `opencv-python` thường (`hasattr(cv2, "xphoto") == False`), fallback sang `cv2.inpaint(..., INPAINT_TELEA)` hoặc vá cột và in cảnh báo.
  - Tách cảnh, dò điểm đổi thoại nội cảnh, lọc màu chữ/glow, morphology (`connectedComponentsWithStats`), vá nền C, dựng nền mờ 1:1.
- **Pillow (`PIL`)** — vẽ bong bóng bo góc + bóng đổ, wrap text tự động, vẽ lời nhạc neon 2 lớp (glow mờ + viền sáng) + wipe trái→phải + fade.
  - **Font Windows bắt buộc đủ dấu tiếng Việt Unicode**: `segoeuib.ttf` / `segoeui.ttf` (bong bóng/tiêu đề/nhãn), `arialbd.ttf` (lời Việt neon IN HOA), `simhei.ttf` (lời Trung nhỏ).
  - **CẤM dùng `ARIALNB.TTF`** (thiếu glyph tiếng Việt `Ừ, Ư, Ớ, Ố, Ẩ...` gây lỗi ô vuông `□`).
- **RapidOCR (`rapidocr-onnxruntime`, tùy chọn)** — chỉ dùng nếu cần nhận dạng ký tự Trung khi tự sinh SRT; không bắt buộc khi đã có sẵn `srt dịch`.
- **Dependencies (`requirements.txt`)**: `opencv-contrib-python`, `numpy`, `pillow`, `pytest` (tùy chọn thêm `rapidocr-onnxruntime`).

---

## 2. Đầu vào & Đầu ra của CLI

### Đầu vào (cùng thư mục hoặc truyền qua cờ CLI)

1. `videodich.mp4` — video meme gốc.
2. `loinhac.srt` — SRT lời nhạc (`dòng 1: chữ Trung`, `dòng 2: lời Việt`), tùy chọn nếu làm B.
3. `nhac.mp3` — nhạc mới, tùy chọn (bỏ qua nếu dùng âm thanh gốc của MP4).
4. `dich.srt` — SRT thoại dịch sẵn (tùy chọn):
   - **Cue #1**: tiêu đề tiếng Việt (chạy suốt video `00:00:00 --> cuối`).
   - **Các cue tiếp theo**: định dạng `[Tên] lời thoại` (ví dụ `[Anh em] Mới vào bài đã thấy hơi lạnh gáy rồi`).
   - Nếu có nhiều nhân vật nói cùng mốc thời gian, sắp xếp trong SRT theo thứ tự **từ trái sang phải, từ trên xuống dưới** để khớp 1-1 với hộp chữ trắng dò được trên khung hình.
5. Cờ tùy chọn: `--ratio {keep,1x1}`, `--pad {blur_clean,blur_full,black,crop}`, `--blur {light,medium,strong,very_strong}`, `--loop-mode {extend,cut}`, `--lyric-style {zh_vi,vi_only}`, `--audio-mode {replace,mix}`, `--preview-only`.

### Đầu ra

- `<tên>_vietsub_lyrics_1x1.mp4` (hậu tố theo tác vụ thực tế: `_vietsub`, `_lyrics`, `_nhac`, `_xoa_loi`, `_xoa_logo`, `_1x1`).
- `<tên>_vietsub.srt` (UTF-8, `[Tên] lời thoại` khớp đúng từng vòng lặp và độ dài video cuối). **Không bao giờ ghi đè lên `dich.srt` / `loinhac.srt` đầu vào.**

---

## 3. Kiến trúc Module Đề xuất (Vibe-Code CLI)

```text
meme_sub/
├── cli.py          # Parse args, chạy kiểm tra đầu vào, gọi pipeline 1 lượt
├── probe.py        # ffprobe, tách khung/cảnh, dò chuyển động nội cảnh, check vòng lặp
├── logo_clean.py   # Bước E: dò hộp trắng mờ đứng im đa cảnh + xóa bằng Telea/SHIFTMAP/cột
├── lyric_erase.py  # Bước C: xóa lời hồng cũ (Cách 1 ghép khung sạch + Cách 2 nội suy cột)
├── detector.py     # Bước A0/A1: dò hộp chữ trắng viền đen (thoại) & vàng viền đen (nhãn/tiêu đề)
├── layout.py       # Tính tọa độ bong bóng, wrap 2-3 dòng, assert tự kiểm trước render
├── renderer.py     # Vẽ bong bóng (A), lời neon wipe+fade (B), nền 1:1 sạch (D)
└── audio_mux.py    # Bước B3: đối chiếu độ dài mp3/SRT/video, kéo dài/cắt & ghép âm thanh
```

---

## 4. Thuật toán & Quy tắc Cốt lõi Theo Thứ tự Bắt buộc (`E → C → A → B → B3 → D`)

### Bước 0: Kiểm tra đầu vào & Phân tích (`probe.py`)

1. **Kiểm tra file & lệch nguồn** (dừng ngay nếu thiếu file bắt buộc): kiểm tra `videodich.mp4`, `loinhac.srt`, `nhac.mp3` (bỏ qua nếu giữ âm gốc), `dich.srt` (nếu có). Báo lại các điểm lệch: lời hồng cũ trên video khác bài với `loinhac.srt`, `loinhac.srt` ngắn hơn/dài hơn video, đoạn lặp, có/không có logo Bilibili & logo CapCut.
2. **Hỏi thiết lập (khi AI chạy tương tác)**: dùng quiz chọn đáp án hỏi gọn các điểm chưa rõ trong 1 lượt (tiêu đề Việt, giọng bình phẩm, kiểu lời neon `zh_vi`/`vi_only`, tỷ lệ `keep`/`1:1` + kiểu đệm, `extend`/`cut` nếu SRT > video, `replace`/`mix` nếu có MP3).
3. Đọc `fps`, `W×H`, `nb_frames`, `duration` qua `ffprobe`, tách khung bằng `ffmpeg -fps_mode passthrough`.
4. **Quy chuẩn tỷ lệ tọa độ**: mọi tọa độ `y`, biên và cỡ chữ chuẩn trong spec (`y ≈ 68..155`, `y ≈ 200..580`, `by0 >= 165`, `src[0:74]`, chữ `22/26px`) được đo trên `960×720`; khi video khác kích thước phải nhân theo `s = H / 720` (đảm bảo kích thước đầu ra luôn là số chẵn cho `yuv420p`).
5. **Tách cảnh**: thu nhỏ `160×90` xám; độ lệch trung bình tuyệt đối giữa 2 khung liên tiếp `> 25` là điểm cắt cảnh.
6. **Dò đổi thoại nội cảnh**: trong mỗi cảnh, đo độ lệch khung liên tiếp tại vùng thoại (`y ≈ 200*s..580*s`); đỉnh đột ngột (`> 8` hoặc `> 60` tại vùng chữ) chia cảnh thành các sub-segment thoại riêng.
7. **Dò vòng lặp**: so sánh khung đầu mỗi cảnh với các khung trước để phát hiện cảnh lặp (dùng cho viết/gán thoại khác nhau giữa các vòng).

### Bước E: Dò & Xóa Logo Bilibili / Lớp phủ Tĩnh (`logo_clean.py`)

- Luôn chạy đầu tiên trên khung gốc (vì nằm ngoài bong bóng tiêu đề, làm bẩn nền mờ 1:1 và nhân bản khi lặp).
- Tính trung vị gradient (`|dx| + |dy|`) trên ~50 khung mỗi cảnh → lấy `min` giữa các cảnh khác nhau.
- Quét 4 góc: chỉ coi là lớp phủ khi là nét trắng/xám bán trong suốt đứng im, hộp trùng nhau (`≤ 1px`) ở mọi cảnh. Không có → bỏ qua E, ghi `"không có logo Bilibili"`.
- Nếu có: chốt `--box` rộng hơn lớp phủ `8–15px` mỗi phía (tránh chạm vật sáng như mặt trăng). Ngưỡng chuẩn: `grad_thr=12`, `tophat_thr=30`, `smooth_thr=8` (cảnh nhiều chi tiết dùng hybrid `Telea + SHIFTMAP` hoặc fallback `Telea` nếu thiếu `cv2.xphoto`; cảnh trơn/tối dùng `top-hat 21×21 + vá cột`; nền động sau logo `dev[ring].mean() > 4` vá riêng bằng `Telea r=4`), feather `sigma=3`, thêm nhiễu Gaussian `sigma=1.2` (seed theo khung), giữ nguyên logo CapCut cuối video.

### Bước C: Xóa Lời Nhạc Cũ (`lyric_erase.py`)

- Dò pixel hồng cũ trong dải lời (`y ≈ 68..155`): `(R - G > 10) & (R > 95) & (B - G > 1)` kèm chữ trắng trong vòng `9px`, nở mặt nạ rộng (`ellipse 33×33` hoặc `41×41`) để nuốt trọn quầng sáng.
- **Cách 1 (ưu tiên)**: tìm khung sạch cùng nền (ít pixel hồng & gradient thấp nhất trong cảnh).
  - **Bẫy thực tế cần xử lý**: video gốc thường cross-fade mờ giữa các câu nên khung "sạch nhất" vẫn còn bóng chữ ~5–8% và khung đang fade-out có `R-G` thấp. Phải: (1) chạy Cách 2 nội suy cột làm sạch 1 lần lên chính khung tham chiếu ở vùng chữ nếu vẫn còn vệt mờ; (2) mở rộng mặt nạ bằng `|frame - ref| > 8` trong dải lời khi `err < 2.5`.
- **Cách 2 (fallback khi nền dịch chuyển, `err >= 2.5`)**: nội suy tuyến tính từng cột từ điểm neo trên/dưới mép mặt nạ (`3–9px`), trộn `40% gốc + 60% blur(sigmaX=9, sigmaY=1.5)`, feather `sigma=5`.
- **Cấm**: phủ khung mờ chữ nhật bo tròn (lộ vệt xám/hồng).

### Bước A: Bong bóng Vietsub (`detector.py` + `layout.py`)

- **Lọc chữ chính xác**: chỉ giữ pixel trắng (`R,G,B > 220`) hoặc vàng (`R>180, G>140, B<95`) nằm cạnh viền đen (`min(B,G,R)<55` trong bán kính `5px`) và ổn định `>75%` số khung của sub-segment → loại bỏ cửa sổ/nền trắng sáng ở hành lang. Nở ngang ~22px, dọc ~12px để gộp thành hộp chữ gốc, cộng thêm `3px` viền đen.
- **Quy tắc viết thoại (khi KHÔNG có `dich.srt`)**:
  - Nhân vật **nghe và bình phẩm lời nhạc đang hát** ở đúng mốc thời gian đó (KHÔNG dịch máy móc chữ Trung gốc).
  - Đoạn cuối không còn lời nhạc: thoại là lời kết/khen.
  - **Vòng lặp (`A4`)**: vòng 2+ viết thoại mới liền mạch với vòng trước (không lặp nguyên câu), giữ nguyên vai/vị trí/nhãn tên.
- **Khớp `dich.srt` tự động (khi CÓ sẵn `dich.srt`, không API ngoài)**:
  1. Theo từng sub-segment `[s, e]`, lọc các cue trong `dich.srt` có thời gian giao nhau mạnh nhất (`overlap / duration > 0.5`).
  2. Sắp xếp hộp chữ trắng dò được theo `(x_center, y_center)` (hoặc `y` theo hàng, `x` trái→phải), gán 1-1 với danh sách thoại cùng mốc.
  3. Lấy nhãn tên `[Tên]` trong cue gán cho hộp nhãn vàng gần nhất phía dưới hộp thoại đó (hoặc giữ nhãn `"Bạn"` cho `"你"`).
- **Bố cục & Tự kiểm (`assert` bắt buộc trước render)**:
  - Mỗi bong bóng chứa trọn hộp chữ gốc với biên `>= 6px` cả 4 phía.
  - Ép trong biên khung `8px` (`[8, W-8] × [8, H-8]`), tối đa 2–3 dòng, không lấn vùng lời neon (`by0 >= 165 * s`).
  - **Không có 2 bong bóng nào cùng thời điểm đè lên nhau** (nếu chạm nhau, tự tăng số dòng wrap hoặc thu nhỏ cỡ chữ từ `22px → 19px`), thoại ở các vòng lặp phải khác nhau.

### Bước B & B3: Lời Nhạc Neon & Ghép Âm thanh (`renderer.py` + `audio_mux.py`)

- **Lời neon**: dòng Trung nhỏ hồng nhạt phía trên (`simhei.ttf` ~22px) + dòng Việt IN HOA đậm phía dưới (`arialbd.ttf` ~26px, viền hồng + glow `GaussianBlur(7)` + bóng đen), đặt tại `y ≈ 74..180` ngay dưới bong bóng tiêu đề. Hiệu ứng fade `0.14s` + wipe mềm trái→phải theo tiến độ câu SRT.
- **Kéo dài (`extend`, mặc định)**: nếu lời nhạc hoặc MP3 dài hơn phần chính video, lấy khung sạch theo chỉ số `(t mod N_main)` để lặp (không lặp logo CapCut cuối video nếu có), nối logo CapCut về cuối, giữ thoại từng vòng khớp SRT.
- **Cắt (`cut`)**: giữ nguyên độ dài gốc, bỏ câu sau mốc kết thúc, `afade` audio `1s` ở cuối.
- **Ghép MP3 (B3)**: chỉ khi có `nhac.mp3`.
  - Đối chiếu `dur_mp3` với mốc cuối `loinhac.srt`: chênh `> 1.0s` phải cảnh báo người dùng trước khi ghép; với `extend`, chốt độ dài video theo `dur_mp3` làm tròn lên tới khung gần nhất.
  - Lệnh mẫu: `ffmpeg -i video.mp4 -i nhac.mp3 -map 0:v -map 1:a -c:v copy -c:a aac -b:a 192k -af "apad=pad_dur=0.1,afade=t=out:st=<dài-0.5>:d=0.5" -t <dài> -movflags +faststart out.mp4` (`replace` bỏ âm gốc; `mix` dùng `amix` giữ âm gốc `15–20%`). Chênh lệch độ dài 2 stream phải `<= 0.05s`.

### Bước D: Đổi Tỷ lệ `1:1` (`renderer.py`)

- Chỉ áp dụng ở bước cuối cùng của mỗi khung trong pipe (tạo canvas `960×960`, dán khung đã dựng C+A+B vào giữa `y=120..840`).
- **Kiểu `blur_clean` (mặc định)**: lấy **khung sạch sau E+C (trước A+B)**.
  - **Bẫy thực tế**: khung gốc vẫn còn tiêu đề vàng Trung ở `y=0..74`, nếu phóng to làm mờ ngay sẽ khiến dải đệm trên bị ngả vàng. **Bắt buộc** lấp vùng `y=0..74` trên bản sao làm nền bằng dải nền sạch ngay bên dưới (`src[0:74] = src[147:73:-1]`) trước khi scale-to-cover `1280×960` → crop `960×960` → `GaussianBlur(sigma)` → giảm sáng.
  - 4 mức Blur (chuẩn 960): `light (sigma=15, -0.04)`, `medium (30, -0.08)`, `strong (50, -0.10)`, `very_strong (80, -0.12)`.
- **Kiểu `blur_full`**: lấy từ khung đã có bong bóng/tiêu đề (giống CapCut).
- **Kiểu `black`**: đệm đen. **Kiểu `crop`**: cắt giữa `720×720` (bắt buộc assert chữ không bị cắt mép).

---

## 5. Kiểm tra Bắt buộc Trước khi Giao

1. **Kiểm bằng code & `pytest`**:
   - Bộ unit test tối thiểu (`pytest`) cho: parser SRT (`loinhac.srt` & `dich.srt`), `layout.py` (mọi bong bóng chứa trọn hộp chữ gốc biên `>= 6px`, không đè nhau, không lấn vùng lời, vòng lặp khác câu), kiểm tra font tiếng Việt (`glyph != .notdef`).
   - Sau bước C: số khung còn >20 pixel hồng trong dải lời = `0`.
   - Với `1:1`, `width == height` và chẵn (`sigma` nhân theo `đích / 960`); với E, nét đứng im trong box giảm về mức nền lân cận.
2. **Kiểm bằng `ffprobe` & hash**:
   - Đủ 2 stream (`h264` + `aac`), đúng `nb_frames` và `duration`. Nếu giữ âm gốc, MD5 stream âm thanh phải khớp 100%.
3. **Kiểm bằng mắt (xuất PNG phóng to)**:
   - Soi ít nhất 1 khung mỗi cảnh/sub-segment và mỗi vòng lặp: không sót chữ gốc/vệt mờ/bóng chữ cũ, không vệt vàng trên dải blur 1:1.
4. **Báo cáo trung thực khi giao**: nêu rõ âm thanh chưa nghe bằng tai (chỉ khớp theo mốc SRT), các đoạn dùng nội suy cột (Cách 2) có thể còn vệt làm mịn nhẹ, và đoạn cuối không có lời nhạc.
