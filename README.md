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

3. TRƯỚC KHI VIẾT SRT, hãy rà video theo bước 0.25–0.5 giây và lập timeline nội bộ:
   - Mỗi lần SỐ LƯỢNG hoặc VỊ TRÍ hoặc NỘI DUNG các hộp chữ trắng viền đen thay đổi là một TRẠNG THÁI MỚI.
   - Ghi lại cho từng trạng thái: `t0`, `t1`, số hộp trắng, thứ tự trái → phải (nếu ngang nhau thì trên → dưới), và các nhãn vàng đang hiện.
   - Chỉ tính là hộp thoại: cụm CHỮ TRẮNG VIỀN ĐEN nằm trong vùng thân nhân vật / vùng thoại.
   - KHÔNG tính: tiêu đề vàng trên đỉnh, nhãn tên vàng, chữ hồng neon, chữ trắng viền xanh dương (lời nhạc).
   - Nếu một cụm chữ trắng viền đen là phụ đề trắng nằm trong vùng thoại thì vẫn tính là hộp thoại.

4. Từ Cue #2 trở đi dùng đúng cú pháp:
   - Nhân vật CÓ hộp thoại trắng: `[Tên vai] Lời thoại`
   - Nhân vật KHÔNG nói (chỉ có nhãn vàng, không có hộp trắng trong đúng khoảng thời gian đó): cue không thoại chỉ gồm đúng `[Tên vai]`.
   - Dịch nhãn `你` thành `Bạn`.
   - Mỗi nhân vật giữ MỘT tên vai ngắn, cố định từ đầu đến cuối (vd: `Anh em`, `Bạn`, `Bạn thân`, `Chủ nhiệm`, `Kẻ thù`).

5. SỐ CUE PHẢI KHỚP SỐ HỘP TRẮNG THỰC TẾ:
   - Trạng thái có 1 hộp trắng → đúng 1 cue thoại.
   - Có 2 hộp → đúng 2 cue thoại.
   - Có 3 hộp → đúng 3 cue thoại.
   - Có 0 hộp → KHÔNG tạo cue thoại, chỉ có thể có cue `[Tên vai]` cho nhãn vàng không nói.
   - TUYỆT ĐỐI KHÔNG ghi 3 người nói cùng lúc nếu hình chỉ có 2 hộp trắng.
   - KHÔNG thêm cue thoại cho đủ số nhân vật. Cue dư sẽ bị code bỏ, cue thiếu sẽ ghép sai nhân vật.
   - Nếu không chắc có 1 hay 2 hộp, chọn đúng số hộp nhìn thấy; không suy đoán thêm người nói.

6. THỜI GIAN CUE PHẢI BÁM HỘP TRẮNG:
   - `t0` = lúc hộp trắng bắt đầu xuất hiện.
   - `t1` = lúc hộp trắng biến mất hoặc đổi nội dung/vị trí.
   - KHÔNG làm tròn máy móc về 1s, 2s, 3s nếu video đổi chữ ở mốc khác.
   - KHÔNG kéo một cue xuyên qua lúc số hộp trắng thay đổi, vì code sẽ ghép lời cũ sang trạng thái mới.
   - Các cue cùng một trạng thái phải dùng CÙNG `t0 --> t1`.
   - Nếu chữ đứng yên lâu thì kéo dài đúng thời gian chữ còn hiển thị;   nếu chữ đổi nhanh thì cue ngắn theo đúng nhịp đổi.
   KIỂM TRA THỜI GIAN THEO TỪNG HỘP CHỮ:
   - Mỗi cụm chữ trắng viền đen riêng biệt trong vùng thoại là một hộp,
  kể cả chữ độc thoại, suy nghĩ hoặc chữ không có nền trắng.
   - Ghi thời gian xuất hiện và biến mất của từng hộp theo hình ảnh.
  Không tự giả định mọi hộp xuất hiện hoặc biến mất cùng lúc.
   - Khi một hộp xuất hiện, biến mất, đổi nội dung hoặc đổi vị trí,
  tách trạng thái và tạo lại các cue đang hiển thị trong trạng thái đó.
   - Kiểm tra lại từng mốc thay đổi bằng cách xem các khung liền trước và sau.
  Không đoán thời gian nếu không thể quan sát khung hình.
   - Kiểm tra riêng từng lần lặp cảnh. Không mặc định thời gian lặp
  hoặc nội dung chữ giống lần trước.
   - Với mỗi trạng thái, sắp xếp cue thoại theo vị trí tâm hộp từ trái
  sang phải; nếu tâm ngang nhau thì từ trên xuống dưới.
   - Trước khi xuất, đối chiếu lại từng trạng thái với video:
  thời gian, số hộp, thứ tự, tên vai và nội dung.
   - Nếu không xem được video theo khung hình hoặc không xác định được
  thời gian, nói rõ giới hạn; không bịa ra SRT có vẻ chính xác.

7. THỨ TỰ TRÁI → PHẢI, TRÊN → DƯỚI:
   - Cue thoại trong cùng trạng thái phải viết đúng thứ tự hộp trắng từ TRÁI sang PHẢI; nếu ngang nhau thì từ TRÊN xuống DƯỚI.
   - Cue `[Tên vai]` không thoại phải viết đúng thứ tự các nhãn vàng CÒN DƯ (không gắn với hộp thoại trắng) từ TRÁI sang PHẢI, trên → dưới.
   - KHÔNG tạo cue `[Tên vai]` riêng cho nhân vật đã có cue thoại trong cùng khoảng thời gian; code tự ghép nhãn vàng từ tên vai của thoại.
   - Nếu nhãn vàng đứng yên suốt video và nhân vật không nói: đặt một cue `[Tên vai]` từ `00:00:00,000` đến hết video.
   - Nếu nhãn vàng chỉ xuất hiện ở một số cảnh: đặt đúng `t0 --> t1` của cảnh/trạng thái đó.

8. ĐỘ DÀI THOẠI: Viết tự nhiên, hài hước, ngắn gọn (khoảng 5–12 từ/câu, tối đa 2–3 dòng ngắn) để bong bóng không phình to đè nhau hoặc tràn lên vùng lời nhạc phía trên.

9. NỘI DUNG:
   - Nếu có `loinhac.srt` bài hát mới: viết thoại như nhân vật đang NGHE và BÌNH PHẨM đúng câu hát tại mốc thời gian đó (không dịch máy chữ thoại cũ).
   - Nếu chỉ dịch video gốc: dịch sát nghĩa, tự nhiên đúng biểu cảm nhân vật.
   - CHỐNG TRÙNG CẢNH LẶP LẠI: nếu video có đoạn hình bị cắt ghép lặp, TUYỆT ĐỐI KHÔNG dùng lại lời thoại cũ. Phải viết thoại mới, khớp mạch cảm xúc và mốc thời gian tại đoạn lặp.

10. KIỂM TRA LẠI trước khi trả kết quả:
   - Với từng trạng thái: số cue thoại PHẢI bằng đúng số hộp trắng.
   - Mỗi cue thoại phải kết thúc trước khi bộ hộp trắng đổi sang trạng thái kế tiếp.
   - Các cue cùng `t0 --> t1` phải đúng thứ tự trái → phải, trên → dưới.
   - Cue `[Tên vai]` chỉ dành cho nhãn vàng không nói trong đúng khoảng thời gian đó.
   - Không bỏ sót mốc đổi hộp trắng; không lặp y hệt câu thoại ở cảnh trùng hình.
   - Nếu phát hiện lệch số hộp trắng và số cue, sửa lại SRT trước khi xuất.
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
- **Tải MP3 từ link**: chỉ nhận link TikTok (qua tikwm), lưu `.mp3` vào `<dir>/.meme_sub_files/downloads/`.
- **Cắt MP3**: cắt/hủy cắt file MP3 theo giây (giữ bản gốc `.bak`), nghe thử ngay trong trình duyệt; tích `--sync` để cắt đầu video cho khớp độ dài MP3.
- **Xem trước đồng bộ**: khi đã chọn MP3 và tích `--sync`, bấm **Dựng preview** để xem trước đoạn đã cắt/lặp (480p, mặc định 60 giây đầu; tích **Toàn bộ độ dài** để dựng hết, chậm hơn). Preview lưu tại `<dir>/.meme_sub_preview/sync_preview.mp4`.
- **Sửa SRT**: đọc/sửa/lưu `dich.srt` và `loinhac.srt` (tự tạo `.bak` trong `.meme_sub_files/backups/` cạnh file nguồn, mở được bằng Notepad).
- **Chạy thử (`--dry-run`)**: in số hộp thoại trắng (`boxes`), cue thoại SRT (`cues`) và cue chỉ có nhãn (`labels`) theo từng đoạn, rồi dừng trước tạo ảnh/MP4. `LỆCH` nghĩa là số hộp và cue khác nhau; `ok` chỉ xác nhận số lượng, không xác nhận nội dung hay nhân vật. Chỉ dò hộp thoại trên khung gốc, bỏ qua dò/xóa logo, dò/xóa lời cũ và kiểm tra font; vẫn cần tách khung và đủ dung lượng ổ đĩa. Giữ lịch cắt/lặp theo MP3, lời nhạc và `--sync` để đối chiếu đúng thời gian xuất. Chỉ dùng khi bật Bước A, CLI từ chối kết hợp `--skip-a`; nếu tích cả `--preview-only`, dry-run dừng trước khi xuất PNG.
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
| `--dry-run`                               | flag                                       | tắt            | In số hộp trắng/cue từng đoạn rồi dừng trước render (cần Bước A)                |
| `--keep-old-outputs`                      | flag                                       | tắt            | Giữ các bản xuất cũ của cùng video (mặc định tự xóa, chỉ giữ bản mới nhất)      |

---

## 5. Lỗi thường gặp

- **`Không đủ dung lượng` / `No space left on device`**: rawvideo tách khung lớn hơn MP4 nén nhiều lần. Ước tính `số_khung × rộng × cao × 3` byte; video 1440×1080, 839 khung cần khoảng 3,65 GiB chưa kể dự phòng và các bước sau. Công cụ kiểm tra chỗ trống trước giải mã, báo dung lượng cần/còn và xóa rawvideo dở nếu FFmpeg thất bại. Giải phóng ổ đĩa hoặc đặt `TEMP`/`TMP` sang ổ còn trống rồi khởi động lại ứng dụng khi dữ liệu tạm dùng thư mục hệ thống.
- **`Missing required dich.srt`**: thiếu `dich.srt` trong thư mục; bổ sung file hoặc thêm `--skip-a`.
- **`Font ... missing Vietnamese glyphs`**: font thiếu dấu tiếng Việt; kiểm tra lại `segoeuib.ttf` và `arialbd.ttf` trong `C:\Windows\Fonts\`.
- **`[WARN] cv2.xphoto missing`**: máy đang cài `opencv-python` thường thay vì `opencv-contrib-python`; chạy `pip uninstall -y opencv-python && pip install opencv-contrib-python` để dùng `SHIFTMAP` khi xóa logo Bilibili trên nền nhiều chi tiết.
- **`[WARN] Seg ... white boxes vs SRT cues`**: bộ khớp chia đoạn tại mốc cue SRT để tránh mất thoại ngắn trong cảnh dài; vẫn cần mốc SRT bám đúng lúc chữ xuất hiện/thay đổi, không làm tròn giây máy móc. Cảnh có chữ thay đổi bên trong một cue cũng có thể bị dò thiếu hộp. Cụ thể, số câu thoại trong `dich.srt` tại mốc đó khác số hộp chữ trắng dò được trên khung; kiểm tra lại mốc thời gian hoặc thứ tự trái→phải trong `dich.srt`.
- **Chạy kiểm tra tự động**: `python -m pytest`

### Dọn file tải và bản sao lưu

File tải mới từ Bilibili/TikTok nằm trong `.meme_sub_files/downloads/` của thư mục làm việc. Bản sao lưu mới khi sửa SRT hoặc cắt MP3 nằm trong `.meme_sub_files/backups/`. Video và SRT kết quả mặc định vẫn xuất ra thư mục làm việc, không nằm trong thư mục dọn rác.

Nút **Xóa file tải & sao lưu** yêu cầu xác nhận rồi xóa riêng `.meme_sub_files/`; bị chặn khi CLI đang chạy. Xóa là vĩnh viễn: mất file tải và khả năng khôi phục từ bản sao lưu. File cũ ở ngoài thư mục này giữ nguyên; bản sao lưu MP3 cũ vẫn dùng được để hủy cắt.

### Dung lượng cache và dữ liệu tạm

- Cache khung ở `<thư_mục_video>/.meme_sub_cache/`, mặc định chỉ bật khi rawvideo ước tính không quá 2048 MiB. Biến môi trường `MEME_SUB_FRAME_CACHE_MB=0` tắt cache lâu dài nhưng không loại bỏ nhu cầu tách khung tạm.
- Dữ liệu xử lý tạm dùng thư mục `meme_sub_*` trong thư mục TEMP hệ thống và được dọn khi CLI thoát bình thường hoặc qua xử lý lỗi; tiến trình bị ngắt cưỡng bức có thể để lại dữ liệu. Chỉ dọn các thư mục này sau khi dừng xử lý video.
- Nút **Xóa file tải & sao lưu** không dọn TEMP hoặc cache ngoài `.meme_sub_files/`. Không xóa toàn bộ thư mục TEMP khi ứng dụng khác đang chạy.
