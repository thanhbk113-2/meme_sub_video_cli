# Meme Sub CLI (`meme_sub`)

Công cụ CLI chạy 100% trên máy (miễn phí, không dùng API ngoài) để Việt hóa video meme mèo theo luồng một lượt `E → C → A → B → B3 → D`:
xóa logo Bilibili tĩnh (nếu có) → xóa lời nhạc cũ → chèn bong bóng thoại & nhãn tên → ghép lời nhạc neon → ghép nhạc MP3 (nếu có) → đổi tỷ lệ `1:1`.

### Luồng hoạt động thực tế

```text
Đầu vào (videodich.mp4, dich.json, [loinhac.srt], [nhac.mp3])
  │
  ├─► [1/5] Tách khung gốc (FFmpeg passthrough) + dò cắt cảnh (cắt cứng & fade đen), lặp cảnh, CapCut endcard
  ├─► [2/5] Bước E: Tự dò & xóa logo góc tĩnh (bỏ qua nếu --only-a)
  ├─► [3/5] Bước C: Quét lời cũ (hồng / trắng viền xanh dương) & chọn khung tham chiếu sạch từng cảnh (bỏ qua nếu --only-a)
  ├─► Tính lịch khung B3: giữ nguyên, cắt (--loop-mode cut), hoặc lặp phần chính + giữ endcard (--loop-mode extend)
  ├─► [4/5] Bước A & B: Đọc dich.json (--ai-json) + dàn bong bóng không đè + tạo sprite lời neon
  │
  └─► [5/5] Render một lượt từng khung:
        Xóa lời khung (C) → Ghép bong bóng & nhãn (A) → Ghép lời neon wipe+fade (B) → Đệm/cắt 1:1 (D)
          ├── Nếu --preview-lyric-only: làm sạch logo/lời cũ, bỏ bước A, lưu một PNG có lời nhạc rồi dừng
          ├── Nếu --preview-only: lưu tối đa 5 ảnh PNG (một ảnh ưu tiên có lời nhạc) rồi dừng
          └── Mặc định: ghi <stem>_vietsub.srt (nếu chạy A) + pipe sang FFmpeg ghép âm thanh (B3) & hậu kiểm A/V
```

---

## 1. Yêu cầu & Cài đặt

1. **Python 3.10+** và **FFmpeg / FFprobe** có sẵn trong `PATH`.
2. Cài thư viện Python:

```bash
pip install -r requirements.txt
```

> Font mặc định đã đóng gói sẵn trong thư mục `fonts/` (`Inter-ExtraBold.otf` tiêu đề `34px`, `Inter-Medium.otf` thoại `26px`, `Inter-Bold.otf` nhãn `24px`, `Anton-Regular.ttf` lời nhạc Việt `46px`); riêng chữ Trung lời nhạc vẫn dùng `simhei.ttf` của Windows (`C:\Windows\Fonts\`). Lời nhạc có lõi chữ neon hồng, viền hồng và viền tối mảnh bên ngoài để dễ đọc trên nền video. Không dùng `ARIALNB.TTF` vì thiếu dấu tiếng Việt.

---

## 2. Chuẩn bị file đầu vào

Đặt các file vào cùng thư mục (hoặc truyền đường dẫn qua cờ `--video`, `--ai-json`, `--loinhac`, `--mp3`):

| File            | Bắt buộc            | Mô tả                                  |
| :-------------- | :------------------ | :------------------------------------- |
| `videodich.mp4` | Có                  | Video meme gốc                         |
| `dich.json`     | Có (trừ `--skip-a`) | JSON tọa độ & thoại Việt từ AI         |
| `loinhac.srt`   | Tùy chọn            | SRT lời nhạc (Trung + Việt)            |
| `nhac.mp3`      | Tùy chọn            | Nhạc mới thay thế hoặc trộn với âm gốc |

### Định dạng `loinhac.srt`

Mỗi cue gồm **dòng 1 là chữ Trung**, **dòng 2 là lời Việt** (nếu cue chỉ có 1 dòng tiếng Việt, CLI tự hiểu là lời Việt; thêm `--lyric-style vi_only` để chỉ hiện lời Việt IN HOA):

```srt
1
00:00:00,000 --> 00:00:03,500
请不要带我走
Xin đừng mang tôi đi
```

### Prompt cho AI tạo `dich.json` từ `videodich.mp4`

Xuất trước ảnh lưới có thước tọa độ `0..1000` và mốc giây chính xác bằng `python -m meme_sub.cli --export-grid` (hoặc bấm **Xuất lưới AI (0..1000)** trong Web UI), gửi các ảnh `ai_grid/grid_*.png` (kèm `loinhac.srt` nếu có) cùng prompt sau cho AI rồi lưu kết quả thành `dich.json`:

````text
Bạn là trợ lý phân tích video meme để xuất dữ liệu nhận diện chữ + tọa độ JSON chuẩn cho module `ai_detect` của công cụ `meme_sub`.
Nhiệm vụ của bạn: khi tôi gửi video `videodich.mp4` (hoặc ảnh lưới khung hình `ai_grid/grid_*.png`) và `loinhac.srt` (nếu có), hãy phát hiện TẤT CẢ chữ/logo trên khung hình bất kể màu sắc hay kiểu font, dịch/viết thoại tiếng Việt tự nhiên, và xuất DUY NHẤT 1 block JSON hợp lệ (UTF-8, không comment, không trailing comma).

=== HỆ TỌA ĐỘ & QUY TẮC BẮT BUỘC ===

1. HỆ TỌA ĐỘ CHUẨN HÓA `norm1000` & CÁCH ĐỌC LƯỚI:
   - Mọi tọa độ `box` viết dạng `[x0, y0, x1, y1]` theo thang số nguyên `0..1000`:
     `x0, y0` là góc trên-trái; `x1, y1` là góc dưới-phải (`0 <= x0 < x1 <= 1000`, `0 <= y0 < y1 <= 1000`).
   - KHÔNG xuất tọa độ pixel thô.
   - Khi đọc từ ảnh lưới (vạch vàng cách nhau `100`, vạch xanh cyan là `500`):
     + So từng mép chữ ngoài cùng (CHÚ Ý các ký tự dễ sót như dấu `*`, dấu `?`, chữ đầu/cuối dòng 2) với vạch gần nhất; KHÔNG copy lại `box` của câu khác nếu độ dài hoặc vị trí chữ gốc khác nhau.
     + `box` phải bọc gọn toàn bộ phần chữ CỘNG THÊM viền đen / bóng đổ / glow bên ngoài; **nới rộng đều cả 4 phía** khoảng `10–15` đơn vị theo chiều ngang (`x0 - 15`, `x1 + 15`) và `8–15` đơn vị theo chiều dọc (`y0 - 10`, `y1 + 15`) so với nét chữ nhìn thấy để không bao giờ bị hở chân chữ, dấu `*` hay mép phải.

2. PHÂN LOẠI ĐỐI TƯỢNG CẦN DETECT:
   - `logo_box`: `[x0, y0, x1, y1]` cho logo/watermark tĩnh ở góc (ví dụ logo Bilibili/tên kênh), hoặc `null` nếu không có. Không nhầm với tiêu đề ở đỉnh giữa.
   - `lyric_box`: `[x0, y0, x1, y1]` là **vùng hợp (union) lớn nhất** bao trùm toàn bộ mọi câu lời bài hát gốc xuất hiện ở **tất cả các cảnh** trong video bất kể lời gốc nằm ở đỉnh, giữa hay đáy khung hình (ví dụ cảnh đầu lời nằm thấp, cảnh sau lời nằm cao thì lấy từ `y0` cao nhất tới `y1` thấp nhất + glow, vẫn không kéo vào vùng thoại hay nhãn nhân vật nếu không cần), hoặc `null` nếu không có lời bài hát cũ trên video.
   - `title`: tiêu đề lớn trên đỉnh video `{"src": "<chữ gốc>", "vi": "<tiêu đề Việt>", "box": [x0, y0, x1, y1]}`, hoặc `null` nếu không có. Đặt `vi` **ngắn gọn (≤ 45 ký tự)** để vừa 1–2 dòng; nếu có `loinhac.srt`, đặt `vi` hợp với bài hát mới.
   - `items`: danh sách các đoạn chữ xuất hiện trong video, sắp xếp tăng dần theo `t0`, trong cùng mốc thời gian sắp xếp từ TRÁI SANG PHẢI (`x0` nhỏ trước):
     + Loại `"dialog"` (lời thoại / suy nghĩ của nhân vật, bất kể màu chữ hay màu bong bóng):
       ```json
       {
         "t0": 3.17,
         "t1": 5.33,
         "kind": "dialog",
         "role_src": "你",
         "role": "Bạn",
         "src": "他来真的？",
         "vi": "Hắn hát nghiêm túc thật à?",
         "box": [520, 410, 780, 490]
       }
       ```
     + Loại `"label"` (nhãn tên nhân vật, bất kể màu chữ/nền — xuất cho MỌI nhãn tên nhìn thấy trên khung hình, kể cả khi nhân vật đó đang nói hoặc chỉ đứng nhìn):
       ```json
       {
         "t0": 3.17,
         "t1": 5.33,
         "kind": "label",
         "role_src": "你",
         "role": "Bạn",
         "box": [590, 620, 680, 675]
       }
       ```

3. XỬ LÝ CHỮ ĐỨNG YÊN VS DI CHUYỂN TỪNG KHUNG:
   - Nếu chữ đứng yên trong suốt `[t0, t1]`: dùng `"box": [x0, y0, x1, y1]`.
   - Nếu chữ trượt / rung / đi theo nhân vật di chuyển trong `[t0, t1]`: KHÔNG dùng `"box"` tĩnh mà dùng `"keyframes"` liệt kê các mốc đổi vị trí (tối thiểu mốc đầu `t0` và mốc cuối `t1`, thêm mốc giữa nếu đổi hướng/tốc độ). Nếu chữ **đứng yên một đoạn rồi mới di chuyển**, phải thêm **1 keyframe neo** giữ nguyên tọa độ cũ ngay sát thời điểm sắp bắt đầu chạy để nội suy tuyến tính không làm hộp trôi sớm:
     ```json
     "keyframes": [
       {"t": 6.00, "box": [180, 390, 360, 460]},
       {"t": 6.80, "box": [180, 390, 360, 460]},
       {"t": 7.10, "box": [310, 405, 490, 475]},
       {"t": 8.20, "box": [420, 410, 600, 480]}
     ]
     ```

4. QUY TẮC DỊCH & MỐC THỜI GIAN:
   - `src` luôn chép ĐẦY ĐỦ chữ gốc trên hình; tuyệt đối KHÔNG tự viết tắt bằng `...` nếu trên hình không có `...`.
   - Dịch `你` thành `Bạn`; giữ tên `role` ngắn gọn, thống nhất từ đầu đến cuối (nếu nhiều nhân vật có cùng nhãn tên gốc trên hình, giữ chung 1 `role` khớp nhãn đó).
   - `vi` tự nhiên, hài hước, **súc tích (~4–9 từ/câu, ≤ 38 ký tự)** nhất là khi nhiều nhân vật nói song song để bong bóng gọn, không đè nhau.
   - Nếu video lặp lại cảnh cũ ở đoạn sau: viết lời `vi` MỚI nối tiếp mạch truyện/cảm xúc, không lặp nguyên câu `vi` của đoạn trước.
   - Nếu có `loinhac.srt`: giữ `src` theo chữ gốc trên hình, còn `vi` ưu tiên viết lại/biến tấu tự nhiên để nhân vật phản ứng khớp nội dung câu hát mới tại mốc `t0..t1`.
   - Thời gian `t0, t1` tính bằng giây (số thập phân, làm tròn 2 chữ số), tách đoạn ngay tại điểm chữ xuất hiện, biến mất hoặc đổi nội dung.
   - Khi gặp chuyển cảnh fade-to/from-black hoặc cắt cảnh, **khép liền `t1` cảnh trước với `t0` cảnh sau ngay tại khung đen / điểm đổi cảnh** (không chừa khoảng trống làm lộ chữ gốc khi mờ dần).
  - Với chữ còn tồn tại ở **khung cuối cùng** của video/lưới (ví dụ nhãn lưới `t=40.10s`), **cộng thêm `+0.05s` vào `t1`** (ví dụ `40.15`) để phủ trọn khung hình cuối mà không vượt ngưỡng lặp `wrap_loops`.
   - Nếu chỉ xem được ảnh lưới khung hình và mốc chuyển cảnh có thể lệch ±0.25–0.5s, vẫn xuất block JSON chuẩn trước, sau đó ghi chú ngắn bên ngoài block JSON những mốc cần kiểm tra lại.

5. CẤU TRÚC JSON ĐẦU RA BẮT BUỘC:
```json
{
  "coord_space": "norm1000",
  "logo_box": null,
  "lyric_box": null,
  "title": {
    "src": "...",
    "vi": "...",
    "box": [0, 0, 0, 0]
  },
  "items": []
}

Hãy xác nhận ngắn gọn bạn đã hiểu quy tắc, và chờ tôi gửi video (hoặc ảnh lưới) cùng `loinhac.srt` nếu có.
````

---

## 3. Lệnh chạy phổ biến

Mặc định CLI tự đọc file trong thư mục hiện tại (`--dir .`):

```bash
# 1. Chạy đầy đủ (giữ tỷ lệ gốc)
python -m meme_sub.cli

# 2. Xuất 1:1 đệm mờ nền sạch (mức Vừa, giống CapCut nhưng không ngả vàng)
python -m meme_sub.cli --ratio 1x1 --pad blur_clean --blur medium

# 3. Chạy trên thư mục / file chỉ định và lưu ra thư mục khác
python -m meme_sub.cli --video input.mp4 --ai-json dich.json --loinhac song.srt --mp3 bgm.mp3 --ratio 1x1 --out-dir out

# 4. Chỉ xuất 5 ảnh xem trước; một ảnh ưu tiên thời điểm lời nhạc đang hiện
python -m meme_sub.cli --ratio 1x1 --preview-only

# 5. Tùy chỉnh và xem trước lời nhạc (cỡ chữ/khoảng cách/vị trí tính tại 720p)
python -m meme_sub.cli --lyric-size 34 --lyric-zh-size 20 --lyric-gap 12 --lyric-dy -10 --preview-only

# 6. Chỉ xuất một ảnh có lời nhạc, làm sạch logo/lời cũ và bỏ bong bóng thoại
python -m meme_sub.cli --preview-lyric-only

# 7. Chỉ xóa logo/lời cũ và ghép lời nhạc (bỏ qua bong bóng thoại A)
python -m meme_sub.cli --skip-a --ratio 1x1

# 8. Chỉ ghép bong bóng thoại A (bỏ qua E, C, lời neon B, ghép MP3 B3)
python -m meme_sub.cli --only-a
```

### Giao diện Web local (`meme_sub.web`)

Mở giao diện HTML/CSS/JS local (chỉ dùng Python chuẩn, không cài thêm thư viện) để chọn preset, tua/phát video kéo thả 4 góc chọn vùng xóa lời/logo và xem trước kết quả:

```bash
python -m meme_sub.web
# Tùy chọn: python -m meme_sub.web --dir . --port 8765 --no-open
```

Trong giao diện có sẵn:

- **Xem trước lời nhạc**: trong mục Nâng cao chỉnh cỡ Việt/Trung, khoảng cách và vị trí; tích **Chỉ xuất 5 ảnh xem trước, có lời nhạc** rồi bấm Chạy. Một ảnh sẽ ưu tiên đúng thời điểm có lời để kiểm tra trước khi xuất MP4.
- **Preview 1 ảnh lời nhạc**: bấm nút riêng trong mục Nâng cao để xem ngay một khung tại cue lời nhạc; bước này vẫn làm sạch logo/lời cũ, bỏ bong bóng thoại và không encode video.
- **Tải video từ link** (dưới ô `--video`): dán link Bilibili (`BV…`, `b23.tv`, có `?p=` cho video nhiều phần) → tải MP4 có tiếng và tự điền vào ô video. Tải lại cùng video sẽ ghi đè file cũ (không tạo `_2`, `_3`). Nếu video cần tài khoản (chất lượng cao / video giới hạn), dán `SESSDATA` hoặc cả chuỗi cookie Bilibili vào ô cookie rồi bấm **Lưu cookie** (lưu tại `~/.meme_sub/bili_cookie.txt`); bấm **Xóa** để quay lại cookie khách.
- **Tải MP3 từ link**: chỉ nhận link TikTok (qua tikwm), lưu `.mp3` vào `<dir>/.meme_sub_files/downloads/`.
- **Cắt MP3**: cắt/hủy cắt file MP3 theo giây (giữ bản gốc `.bak`), nghe thử ngay trong trình duyệt; tích `--sync` để cắt đầu video cho khớp độ dài MP3.
- **Xem trước đồng bộ**: khi đã chọn MP3 và tích `--sync`, bấm **Dựng preview** để xem trước đoạn đã cắt/lặp (480p, mặc định 60 giây đầu; tích **Toàn bộ độ dài** để dựng hết, chậm hơn). Preview lưu tại `<dir>/.meme_sub_preview/sync_preview.mp4`.
- **Sửa nhanh `loinhac.srt` & JSON AI**: đọc/sửa/lưu `loinhac.srt` và `dich.json` (kiểm tra cấu trúc trước khi ghi, tự tạo `.bak` trong `.meme_sub_files/backups/` cạnh file nguồn, mở được bằng Notepad).
- **Copy log**: nút ở góc phải vùng log hiện khi rê chuột hoặc focus bàn phím; thiết bị không hỗ trợ hover luôn hiện nút. Bấm để sao chép toàn bộ log; trình duyệt cần cho phép truy cập clipboard.
- **Xóa file tải & sao lưu**: chỉ xóa `.meme_sub_files/` sau xác nhận; không cho xóa khi CLI đang chạy.

> Lưu ý: máy cần `ffmpeg` trong `PATH` để tải/ghép MP4 và MP3.

### Đầu ra

Mặc định xuất cạnh video nguồn; riêng video tải trong `.meme_sub_files/downloads/` xuất về thư mục làm việc. Không đặt `--out-dir` bên trong `.meme_sub_files/` vì đây là thư mục dành cho nút dọn rác.

- Video: `<tên_video>[_vietsub][_lyrics][_nhac][_sweet][_1x1].mp4` (hoặc `_xoa_loi` / `_xoa_logo` khi chỉ chạy làm sạch; `_out` nếu mọi bước làm sạch/chữ/lọc/tỷ lệ đều tắt).
- SRT thoại khớp video cuối (chỉ xuất khi chạy bước A và không bật `--preview-only`): `<tên_video>_vietsub.srt` (tự đổi thành `<tên_video>_vietsub_out.srt` nếu trùng đường dẫn với file đầu vào, không bao giờ ghi đè SRT nguồn).
- Xem trước (`--preview-only`): lưu tối đa 5 ảnh `preview_XXXXXX.png` vào `<thư_mục_xuất>/preview/` (không tạo SRT hay MP4).
- **Tự dọn file cũ**: sau khi xuất thành công, CLI xóa các bản xuất trước đó của cùng video (`<tên>_*.mp4` / `<tên>_*.srt` do công cụ tạo) và chỉ giữ bản mới nhất; dùng `--keep-old-outputs` nếu muốn giữ lại. File tải về trùng tên cũng được ghi đè thay vì tạo `_2`, `_3`. Riêng `.bak` (MP3 đã cắt, SRT đã sửa) vẫn được giữ để có thể khôi phục.

---

## 4. Bảng cờ CLI chính

| Cờ                              | Giá trị                                    | Mặc định          | Ý nghĩa                                                                         |
| :------------------------------ | :----------------------------------------- | :---------------- | :------------------------------------------------------------------------------ |
| `--dir`                         | đường dẫn                                  | `.`               | Thư mục chứa file nguồn                                                         |
| `--video`, `--loinhac`, `--mp3` | đường dẫn                                  | tự dò             | Chỉ định từng file nguồn riêng                                                  |
| `--ai-json`                     | đường dẫn                                  | tự dò `dich.json` | File JSON tọa độ từ AI (`norm1000` / `pixel`)                                   |
| `--export-grid`                 | flag                                       | tắt               | Xuất ảnh lưới `ai_grid/grid_*.png` kèm thước `0..1000` & mốc giây cho AI đọc    |
| `--grid-step`                   | số giây                                    | `0.5`             | Khoảng cách giây giữa các khung trong `--export-grid`                           |
| `--skip-mp3`                    | flag                                       | tắt               | Bỏ qua ghép `nhac.mp3` / nhạc nền B3                                            |
| `--sync`                        | flag                                       | tắt               | Cắt đầu video cho khớp độ dài MP3; video ngắn hơn MP3 thì tự lặp (extend)       |
| `--out-dir`                     | đường dẫn                                  | cùng video        | Thư mục lưu file xuất                                                           |
| `--skip-a`                      | flag                                       | tắt               | Bỏ qua bước A (không cần `dich.json`; xung đột với `--only-a`)                  |
| `--only-a`                      | flag                                       | tắt               | Chỉ chạy bước A (bỏ E, C, `loinhac.srt` và `nhac.mp3`; xung đột với `--skip-a`) |
| `--ratio`                       | `keep`, `1x1`                              | `keep`            | Giữ nguyên tỷ lệ hoặc xuất vuông `1:1`                                          |
| `--pad`                         | `blur_clean`, `blur_full`, `black`, `crop` | `blur_clean`      | Kiểu nền `1:1`                                                                  |
| `--blur`                        | `light`, `medium`, `strong`, `very_strong` | `medium`          | Mức mờ nền `1:1`                                                                |
| `--size-1x1`                    | số nguyên (tự làm chẵn)                    | chiều rộng gốc    | Kích thước cạnh vuông `1:1` (vd `1080`)                                         |
| `--loop-mode`                   | `extend`, `cut`                            | `extend`          | Xử lý khi lời nhạc / MP3 dài hơn video                                          |
| `--lyric-style`                 | `zh_vi`, `vi_only`                         | `zh_vi`           | Hiện Trung + Việt hoặc chỉ Việt IN HOA                                          |
| `--lyric-size`                  | số nguyên dương                            | `38`               | Cỡ chữ lời Việt tại 720p (tự co giãn theo độ phân giải)                         |
| `--lyric-zh-size`               | số nguyên dương                            | `22`               | Cỡ chữ lời Trung tại 720p (tự co giãn theo độ phân giải)                        |
| `--lyric-gap`                   | số nguyên không âm                         | `8`                | Khoảng cách giữa hai dòng tại 720p                                               |
| `--lyric-dy`                    | số nguyên                                  | `0`                | Dời lời nhạc xuống (+) / lên (-), px tại 720p                                   |
| `--audio-mode`                  | `replace`, `mix`                           | `replace`         | Thay hẳn âm gốc hay trộn (18% âm gốc)                                           |
| `--audio-filter`                | `none`, `sweet`                            | `none`            | Lọc âm thanh xuất (`sweet`: êm, ngọt tự nhiên)                                  |
| `--box`                         | `X0 Y0 X1 Y1`                              | tự dò / JSON      | Chỉ định tay vùng logo Bilibili cần xóa                                         |
| `--lyric-box`                   | `X0 Y0 X1 Y1`                              | tự dò / JSON      | Chỉ định tay vùng lời nhạc cũ cần xóa                                           |
| `--layout-json`                 | đường dẫn                                  | tắt               | Ghi đè tọa độ tiêu đề/bong bóng từ Web UI                                       |
| `--preview-only`                | flag                                       | tắt               | Xuất 5 PNG, ưu tiên một khung có lời nhạc, không encode MP4                     |
| `--preview-lyric-only`          | flag                                       | tắt               | Làm sạch logo/lời cũ, bỏ thoại và chỉ xuất 1 PNG có lời nhạc                    |
| `--keep-old-outputs`            | flag                                       | tắt               | Giữ các bản xuất cũ của cùng video (mặc định tự xóa, chỉ giữ bản mới nhất)      |

---

## 5. Lỗi thường gặp

- **`Không đủ dung lượng` / `No space left on device`**: rawvideo tách khung lớn hơn MP4 nén nhiều lần. Ước tính `số_khung × rộng × cao × 3` byte; video 1440×1080, 839 khung cần khoảng 3,65 GiB chưa kể dự phòng và các bước sau. Công cụ kiểm tra chỗ trống trước giải mã, báo dung lượng cần/còn và xóa rawvideo dở nếu FFmpeg thất bại. Giải phóng ổ đĩa hoặc đặt `TEMP`/`TMP` sang ổ còn trống rồi khởi động lại ứng dụng khi dữ liệu tạm dùng thư mục hệ thống.
- **`Missing required dich.json`**: thiếu `dich.json` trong thư mục; bổ sung file hoặc truyền `--ai-json` / `--skip-a`.
- **`Font ... missing Vietnamese glyphs`**: font thiếu dấu tiếng Việt; kiểm tra đủ 4 font trong thư mục `fonts/` của dự án (`Inter-ExtraBold.otf`, `Inter-Medium.otf`, `Inter-Bold.otf`, `Anton-Regular.ttf`).
- **`[WARN] cv2.xphoto missing`**: máy đang cài `opencv-python` thường thay vì `opencv-contrib-python`; chạy `pip uninstall -y opencv-python && pip install opencv-contrib-python` để dùng `SHIFTMAP` khi xóa logo Bilibili trên nền nhiều chi tiết.
- **Lỗi layout**: CLI in gợi ý rút gọn câu hoặc tên vai khi chữ quá 3 dòng, tràn vùng lời nhạc, vượt biên hoặc đè nhau, rồi vẫn dừng bằng lỗi gốc.
- **Chạy kiểm tra tự động**: `python -m pytest`

### Kiểm tra tự động (`python -m pytest`)

Lệnh `python -m pytest` chạy suite unit tests cho cả CLI và Web UI bằng dữ liệu giả lập, giúp kiểm tra nhanh sau mỗi lần sửa code mà không cần render video thật:

- **Đọc & kiểm tra SRT (`loinhac.srt`)**: kiểm tra đọc `loinhac.srt`, dịch mốc thời gian và báo `ValueError` khi SRT rỗng/sai cú pháp.
- **AI Detect & Layout (`ai_detect.py`, `layout.py`)**: kiểm tra chuẩn `norm1000`, `keyframes`, xuất lưới `ai_grid`, wrap/nudge và `verify_layout`.
- **Dọn logo, xóa lời cũ & 1:1 (`logo_clean.py`, `lyric_erase.py`, `renderer.py`)**: kiểm tra tách cảnh fade đen, xóa lời hồng sáng/mờ lúc fade và glow xanh, cache khung hình, kiểm tra dung lượng trống trước khi tách khung.
- **Âm thanh & quản lý file**: kiểm tra lệnh lọc âm thanh `sweet` của FFmpeg, ghi đè file tải trùng tên và tự xóa bản xuất cũ để chỉ giữ bản mới nhất.
- **Giao diện Web (`tests/test_web.py`)**: kiểm tra `build_cli_args`, JSON AI roundtrip, `--export-grid`, cắt MP3, preview `--sync`, tải Bilibili/TikTok và stream Range 206.

### Dọn file tải và bản sao lưu

File tải mới từ Bilibili/TikTok nằm trong `.meme_sub_files/downloads/` của thư mục làm việc. Bản sao lưu mới khi sửa SRT hoặc cắt MP3 nằm trong `.meme_sub_files/backups/`. Video và SRT kết quả mặc định vẫn xuất ra thư mục làm việc, không nằm trong thư mục dọn rác.

Nút **Xóa file tải & sao lưu** yêu cầu xác nhận rồi xóa riêng `.meme_sub_files/`; bị chặn khi CLI đang chạy. Xóa là vĩnh viễn: mất file tải và khả năng khôi phục từ bản sao lưu. File cũ ở ngoài thư mục này giữ nguyên; bản sao lưu MP3 cũ vẫn dùng được để hủy cắt.

### Dung lượng cache và dữ liệu tạm

- Cache khung ở `<thư_mục_video>/.meme_sub_cache/`, mặc định chỉ bật khi rawvideo ước tính không quá 2048 MiB. Biến môi trường `MEME_SUB_FRAME_CACHE_MB=0` tắt cache lâu dài nhưng không loại bỏ nhu cầu tách khung tạm.
- Dữ liệu xử lý tạm dùng thư mục `meme_sub_*` trong thư mục TEMP hệ thống và được dọn khi CLI thoát bình thường hoặc qua xử lý lỗi; tiến trình bị ngắt cưỡng bức có thể để lại dữ liệu. Chỉ dọn các thư mục này sau khi dừng xử lý video.
- Nút **Xóa file tải & sao lưu** không dọn TEMP hoặc cache ngoài `.meme_sub_files/`. Không xóa toàn bộ thư mục TEMP khi ứng dụng khác đang chạy.
