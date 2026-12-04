# Meme Sub CLI (`meme_sub`)

Công cụ CLI chạy 100% trên máy (miễn phí, không dùng API ngoài) để Việt hóa video meme mèo theo luồng một lượt `E → C → A → B → B3 → D`:
xóa logo Bilibili tĩnh (nếu có) → xóa lời nhạc cũ → chèn bong bóng thoại & nhãn tên → ghép lời nhạc neon → ghép nhạc MP3 (nếu có) → đổi tỷ lệ `1:1`.

### Luồng hoạt động thực tế

```text
Đầu vào (videodich.mp4, dich.srt, [loinhac.srt], [nhac.mp3])
  │
  ├─► [1/5] Tách khung gốc (FFmpeg passthrough) + dò cắt cảnh, lặp cảnh, CapCut endcard
  ├─► [2/5] Bước E: Tự dò & xóa logo góc tĩnh (bỏ qua nếu --only-a)
  ├─► [3/5] Bước C: Quét lời cũ (hồng / trắng viền xanh dương) & chọn khung tham chiếu sạch từng cảnh (bỏ qua nếu --only-a)
  ├─► Tính lịch khung B3: giữ nguyên, cắt (--loop-mode cut), hoặc lặp phần chính + giữ endcard (--loop-mode extend)
  ├─► [4/5] Bước A & B: Khớp dich.srt (trái→phải) + dàn bong bóng không đè + tạo sprite lời neon
  │
  └─► [5/5] Render một lượt từng khung:
        Xóa lời khung (C) → Ghép bong bóng & nhãn (A) → Ghép lời neon wipe+fade (B) → Đệm/cắt 1:1 (D)
          ├── Nếu --preview-only: lưu tối đa 5 ảnh PNG vào <out_dir>/preview/ rồi dừng
          └── Mặc định: ghi <stem>_vietsub.srt (nếu chạy A) + pipe sang FFmpeg ghép âm thanh (B3) & hậu kiểm A/V
```

---

## 1. Yêu cầu & Cài đặt

1. **Python 3.10+** và **FFmpeg / FFprobe** có sẵn trong `PATH`.
2. Cài thư viện Python:

```bash
pip install -r requirements.txt
```

> Lưu ý Windows: font dùng mặc định là `segoeuib.ttf`, `arialbd.ttf`, `simhei.ttf` trong `C:\Windows\Fonts\`. Không dùng `ARIALNB.TTF` vì thiếu dấu tiếng Việt.

---

## 2. Chuẩn bị file đầu vào

Đặt các file vào cùng thư mục (hoặc truyền đường dẫn qua cờ `--video`, `--dich`, `--loinhac`, `--mp3`):

| File            | Bắt buộc            | Mô tả                                  |
| :-------------- | :------------------ | :------------------------------------- |
| `videodich.mp4` | Có                  | Video meme gốc                         |
| `dich.srt`      | Có (trừ `--skip-a`) | SRT tiêu đề & thoại Việt               |
| `loinhac.srt`   | Tùy chọn            | SRT lời nhạc (Trung + Việt)            |
| `nhac.mp3`      | Tùy chọn            | Nhạc mới thay thế hoặc trộn với âm gốc |

### Định dạng `dich.srt`

- **Cue #1**: Tiêu đề tiếng Việt (chạy suốt video).
- **Từ Cue #2 trở đi**: `[Tên vai] lời thoại`. Với nhân vật chỉ hiện nhãn vàng mà **không có thoại**, có thể ghi cue chỉ có `[Tên vai]` (hoặc truyền cờ `--labels "Bạn thân, Bạn"`).
- Nếu nhiều nhân vật nói **cùng thời điểm**, viết các cue theo thứ tự nhân vật **từ trái sang phải** trên khung hình để khớp đúng bong bóng.

```srt
1
00:00:00,000 --> 00:00:21,000
Khi kẻ thù hát bài "Xin đừng mang tôi đi" trong giờ nhạc

2
00:00:03,167 --> 00:00:05,333
[Anh em] Mới vào bài đã thấy hơi lạnh gáy rồi

3
00:00:03,167 --> 00:00:05,333
[Bạn] Hắn hát nghiêm túc thật à?
```

### Định dạng `loinhac.srt`

Mỗi cue gồm **dòng 1 là chữ Trung**, **dòng 2 là lời Việt** (nếu cue chỉ có 1 dòng tiếng Việt, CLI tự hiểu là lời Việt; thêm `--lyric-style vi_only` để chỉ hiện lời Việt IN HOA):

```srt
1
00:00:00,000 --> 00:00:03,500
请不要带我走
Xin đừng mang tôi đi
```

### Prompt cho AI đọc `videodich.mp4` và tạo `dich.srt`

Copy prompt dưới đây gửi kèm `videodich.mp4` (và `loinhac.srt` nếu ghép bài nhạc mới), rồi lưu phần SRT AI trả về thành `dich.srt`:

```text
Hãy xem kỹ video đính kèm (`videodich.mp4`) theo từng cảnh và mốc giây, sau đó tạo file `dich.srt` chuẩn UTF-8 tương thích với CLI `meme_sub`.

QUY TẮC BẮT BUỘC ĐỂ KHỚP ĐÚNG CODE `meme_sub`:
1. Định dạng SRT chuẩn (`HH:MM:SS,mmm --> HH:MM:SS,mmm`), chỉ xuất nội dung SRT thuần, không thêm giải thích thừa bên trong khối SRT.
2. Cue #1 là TIÊU ĐỀ tiếng Việt (không dùng `[Tên vai]`), thời gian chạy hết video (`00:00:00,000 --> <tổng_thời_lượng>`). Nếu có `loinhac.srt`, đặt tiêu đề hợp với bài hát mới; không thì dịch/Việt hóa tiêu đề vàng trên cùng.
3. Từ Cue #2 trở đi dùng đúng cú pháp:
   - Nhân vật CÓ thoại chữ trắng: `[Tên vai] Lời thoại`
   - Nhân vật KHÔNG nói (chỉ có nhãn vàng dưới chân/trên người, hoàn toàn không có thoại chữ trắng trong cảnh hoặc suốt video): Tạo cue không thoại chỉ gồm đúng `[Tên vai]` (không viết thêm chữ nào phía sau). Nếu nhãn vàng đứng yên suốt video, đặt luôn `00:00:00,000 --> <tổng_thời_lượng>` ngay sau Cue #1; nếu chỉ xuất hiện ở một số cảnh, đặt đúng mốc thời gian `t0 --> t1` của cảnh đó.
   - Dịch nhãn `你` thành `Bạn`.
   - Mỗi nhân vật giữ MỘT tên vai ngắn, cố định từ đầu đến cuối (vd: `Anh em`, `Bạn`, `Bạn thân`, `Chủ nhiệm`, `Kẻ thù`) để CLI tự nhận diện lại vai ở các cảnh chỉ có nhãn vàng mà không có thoại.
4. CHỈ tạo cue `[Tên vai] Lời thoại` cho các hộp CHỮ TRẮNG VIỀN ĐEN ở vùng thân nhân vật, và cue không thoại `[Tên vai]` cho các nhân vật có nhãn vàng nhưng không có hộp chữ trắng. TUYỆT ĐỐI KHÔNG tạo cue cho:
   - Tiêu đề vàng trên đỉnh khung hình (đã nằm ở Cue #1).
   - Nhãn tên màu vàng của nhân vật ĐÃ có thoại chữ trắng ở cùng video (CLI tự ghép từ `[Tên vai]` của thoại).
   - Dòng lời nhạc màu hồng hoặc trắng viền xanh dương ở phía trên (thuộc `loinhac.srt`).
5. THỨ TỰ TRÁI → PHẢI, TRÊN → DƯỚI (rất quan trọng):
   - Với các cue CÓ thoại trong cùng một đoạn thời gian: các cue cùng mốc `t0 --> t1` PHẢI viết đúng theo thứ tự vị trí hộp chữ trắng gốc từ TRÁI sang PHẢI trên khung hình (nếu ngang nhau thì từ TRÊN xuống DƯỚI). Số cue có thoại tại mỗi đoạn phải khớp đúng số cụm chữ trắng xuất hiện.
   - Với các cue KHÔNG thoại `[Tên vai]` trong cùng một đoạn thời gian: PHẢI viết đúng theo thứ tự vị trí các nhãn vàng còn dư (không gắn thoại trắng) từ TRÁI sang PHẢI, nếu ngang nhau thì từ TRÊN xuống DƯỚI.
6. ĐỘ DÀI THOẠI: Viết tự nhiên, hài hước, ngắn gọn (khoảng 5–12 từ/câu, tối đa 2–3 dòng ngắn) để bong bóng không phình to đè nhau hoặc tràn lên vùng lời nhạc phía trên.
7. NỘI DUNG:
   - Nếu tôi gửi kèm `loinhac.srt` bài hát mới: viết thoại như các nhân vật đang NGHE và BÌNH PHẨM đúng câu hát tại mốc thời gian đó (không dịch máy chữ thoại của bài cũ).
   - Nếu chỉ dịch video gốc: dịch sát nghĩa, tự nhiên đúng biểu cảm nhân vật trong từng cảnh.
   - CHỐNG TRÙNG CẢNH LẶP LẠI: Nếu video có đoạn hình ảnh bị cắt ghép lặp lại (ví dụ cắt phần đầu ghép nối thêm cho dài video), TUYỆT ĐỐI KHÔNG dùng lại lời thoại đã viết ở đoạn trước. Phải viết thoại mới hoàn toàn, diễn biến tiếp nối mạch cảm xúc và khớp với câu hát/mốc thời gian tại đoạn lặp đó.
8. KIỂM TRA LẠI trước khi trả kết quả: đối chiếu từng cảnh xem (a) tổng số cue có thoại có khớp số bong bóng trắng không, (b) các nhãn vàng không nói đã có cue `[Tên vai]` riêng và đúng thứ tự trái → phải, trên → dưới chưa, (c) thứ tự trái → phải ở cảnh nhiều người nói có đúng không, (d) không bỏ sót mốc đổi thoại nào trong video, (e) không có câu thoại nào bị lặp lại y hệt nhau ở các cảnh cắt ghép trùng hình.
```

---

## 3. Lệnh chạy phổ biến

Mặc định CLI tự đọc file trong thư mục hiện tại (`--dir .`):

```bash
# 1. Chạy đầy đủ (giữ tỷ lệ gốc)
python -m meme_sub.cli

# 2. Xuất 1:1 đệm mờ nền sạch (mức Vừa, giống CapCut nhưng không ngả vàng)
python -m meme_sub.cli --ratio 1x1 --pad blur_clean --blur medium

# 3. Chạy trên thư mục / file chỉ định và lưu ra thư mục khác
python -m meme_sub.cli --video input.mp4 --dich sub.srt --loinhac song.srt --mp3 bgm.mp3 --ratio 1x1 --out-dir out

# 4. Chỉ xuất ảnh xem trước 5 mốc khung (chưa nén MP4)
python -m meme_sub.cli --ratio 1x1 --preview-only

# 5. Chỉ xóa logo/lời cũ và ghép lời nhạc (bỏ qua bong bóng thoại A)
python -m meme_sub.cli --skip-a --ratio 1x1

# 6. Chỉ ghép bong bóng thoại A (bỏ qua E, C, lời neon B, ghép MP3 B3)
python -m meme_sub.cli --only-a
```

### Giao diện Web local (`meme_sub.web`)

Mở giao diện HTML/CSS/JS local (chỉ dùng Python chuẩn, không cài thêm thư viện) để chọn preset, tua/phát video kéo thả 4 góc chọn vùng xóa lời/logo và xem trước kết quả:

```bash
python -m meme_sub.web
# Tùy chọn: python -m meme_sub.web --dir . --port 8765 --no-open
```

Trong giao diện có sẵn:

- **Tải video từ link** (dưới ô `--video`): dán link Bilibili (`BV…`, `b23.tv`, có `?p=` cho video nhiều phần) → tải MP4 có tiếng và tự điền vào ô video. Tải lại cùng video sẽ ghi đè file cũ (không tạo `_2`, `_3`). Nếu video cần tài khoản (chất lượng cao / video giới hạn), dán `SESSDATA` hoặc cả chuỗi cookie Bilibili vào ô cookie rồi bấm **Lưu cookie** (lưu tại `~/.meme_sub/bili_cookie.txt`); bấm **Xóa** để quay lại cookie khách.
- **Tải MP3 từ link**: chỉ nhận link TikTok (qua tikwm), lưu `.mp3` vào thư mục làm việc.
- **Cắt MP3**: cắt/hủy cắt file MP3 theo giây (giữ bản gốc `.bak`), nghe thử ngay trong trình duyệt; tích `--sync` để cắt đầu video cho khớp độ dài MP3.
- **Xem trước đồng bộ**: khi đã chọn MP3 và tích `--sync`, bấm **Dựng preview** để xem trước đoạn đã cắt/lặp (480p, mặc định 60 giây đầu; tích **Toàn bộ độ dài** để dựng hết, chậm hơn). Preview lưu tại `<dir>/.meme_sub_preview/sync_preview.mp4`.
- **Sửa SRT**: đọc/sửa/lưu `dich.srt` và `loinhac.srt` (tự tạo `.bak`, mở được bằng Notepad).

> Lưu ý: máy cần `ffmpeg` trong `PATH` để tải/ghép MP4 và MP3.

### Đầu ra

- Video: `<tên_video>[_vietsub][_lyrics][_nhac][_sweet][_1x1].mp4` (hoặc `_xoa_loi` / `_xoa_logo` khi chỉ chạy làm sạch; `_out` nếu mọi bước làm sạch/chữ/lọc/tỷ lệ đều tắt).
- SRT thoại khớp video cuối (chỉ xuất khi chạy bước A và không bật `--preview-only`): `<tên_video>_vietsub.srt` (tự đổi thành `<tên_video>_vietsub_out.srt` nếu trùng đường dẫn với file đầu vào, không bao giờ ghi đè SRT nguồn).
- Xem trước (`--preview-only`): lưu tối đa 5 ảnh `preview_XXXXXX.png` vào `<thư_mục_xuất>/preview/` (không tạo SRT hay MP4).
- **Tự dọn file cũ**: sau khi xuất thành công, CLI xóa các bản xuất trước đó của cùng video (`<tên>_*.mp4` / `<tên>_*.srt` do công cụ tạo) và chỉ giữ bản mới nhất; dùng `--keep-old-outputs` nếu muốn giữ lại. File tải về trùng tên cũng được ghi đè thay vì tạo `_2`, `_3`. Riêng `.bak` (MP3 đã cắt, SRT đã sửa) vẫn được giữ để có thể khôi phục.

---

## 4. Bảng cờ CLI chính

| Cờ                                        | Giá trị                                    | Mặc định       | Ý nghĩa                                                                         |
| :---------------------------------------- | :----------------------------------------- | :------------- | :------------------------------------------------------------------------------ |
| `--dir`                                   | đường dẫn                                  | `.`            | Thư mục chứa file nguồn                                                         |
| `--video`, `--dich`, `--loinhac`, `--mp3` | đường dẫn                                  | tự dò          | Chỉ định từng file nguồn riêng                                                  |
| `--skip-mp3`                              | flag                                       | tắt            | Bỏ qua ghép `nhac.mp3` / nhạc nền B3                                            |
| `--sync`                                  | flag                                       | tắt            | Cắt đầu video cho khớp độ dài MP3; video ngắn hơn MP3 thì tự lặp (extend)       |
| `--out-dir`                               | đường dẫn                                  | cùng video     | Thư mục lưu file xuất                                                           |
| `--skip-a`                                | flag                                       | tắt            | Bỏ qua bước A (không cần `dich.srt`; xung đột với `--only-a`)                   |
| `--only-a`                                | flag                                       | tắt            | Chỉ chạy bước A (bỏ E, C, `loinhac.srt` và `nhac.mp3`; xung đột với `--skip-a`) |
| `--ratio`                                 | `keep`, `1x1`                              | `keep`         | Giữ nguyên tỷ lệ hoặc xuất vuông `1:1`                                          |
| `--pad`                                   | `blur_clean`, `blur_full`, `black`, `crop` | `blur_clean`   | Kiểu nền `1:1`                                                                  |
| `--blur`                                  | `light`, `medium`, `strong`, `very_strong` | `medium`       | Mức mờ nền `1:1`                                                                |
| `--size-1x1`                              | số nguyên (tự làm chẵn)                    | chiều rộng gốc | Kích thước cạnh vuông `1:1` (vd `1080`)                                         |
| `--loop-mode`                             | `extend`, `cut`                            | `extend`       | Xử lý khi lời nhạc / MP3 dài hơn video                                          |
| `--lyric-style`                           | `zh_vi`, `vi_only`                         | `zh_vi`        | Hiện Trung + Việt hoặc chỉ Việt IN HOA                                          |
| `--audio-mode`                            | `replace`, `mix`                           | `replace`      | Thay hẳn âm gốc hay trộn (18% âm gốc)                                           |
| `--audio-filter`                          | `none`, `sweet`                            | `none`         | Lọc âm thanh xuất (`sweet`: êm, ngọt tự nhiên)                                  |
| `--box`                                   | `X0 Y0 X1 Y1`                              | tự dò          | Chỉ định tay vùng logo Bilibili cần xóa                                         |
| `--lyric-box`                             | `X0 Y0 X1 Y1`                              | tự dò          | Chỉ định tay vùng lời nhạc cũ cần xóa                                           |
| `--labels`                                | `"Tên1, Tên2"`                             | tắt            | Gán tên trái→phải cho nhãn vàng không thoại                                     |
| `--preview-only`                          | flag                                       | tắt            | Xuất ảnh PNG kiểm tra nhanh                                                     |
| `--keep-old-outputs`                      | flag                                       | tắt            | Giữ các bản xuất cũ của cùng video (mặc định tự xóa, chỉ giữ bản mới nhất)      |

---

## 5. Lỗi thường gặp

- **`Missing required dich.srt`**: thiếu `dich.srt` trong thư mục; bổ sung file hoặc thêm `--skip-a`.
- **`Font ... missing Vietnamese glyphs`**: font thiếu dấu tiếng Việt; kiểm tra lại `segoeuib.ttf` và `arialbd.ttf` trong `C:\Windows\Fonts\`.
- **`[WARN] cv2.xphoto missing`**: máy đang cài `opencv-python` thường thay vì `opencv-contrib-python`; chạy `pip uninstall -y opencv-python && pip install opencv-contrib-python` để dùng `SHIFTMAP` khi xóa logo Bilibili trên nền nhiều chi tiết.
- **`[WARN] Seg ... white boxes vs SRT cues`**: số câu thoại trong `dich.srt` tại mốc đó khác số hộp chữ trắng dò được trên khung; kiểm tra lại mốc thời gian hoặc thứ tự trái→phải trong `dich.srt`.
- **Chạy kiểm tra tự động**: `python -m pytest`
