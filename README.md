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
- **Từ Cue #2 trở đi**: `[Tên vai] lời thoại`. Với nhân vật chỉ hiện nhãn tên mà **không có thoại**, có thể ghi cue chỉ có `[Tên vai]` (hoặc truyền cờ `--labels "Bạn thân, Bạn"`). Ưu tiên nhãn vàng; nếu không tìm thấy nhãn vàng hợp lệ, công cụ thử nhãn trắng viền tối ở dải dưới khung hình.
- **Nhận diện dấu câu và nhãn bị che**: các mảnh chữ trắng cùng dòng, kể cả dấu phẩy cách xa hơn, được gom trước khi lọc kích thước. Nhãn bị che có thể được bù từ đoạn gần nhất trong cùng cảnh nếu tên vai còn có cue hoạt động và vị trí không đè hộp đã có. Không có mẫu nhãn cùng cảnh thì không tự tạo nhãn.
- **Thoại & nhãn di chuyển**: công cụ dò thêm từng khung mẫu để khôi phục thoại trượt xuất hiện hơn 60% số khung, đồng thời `track_moving_bubbles` theo dõi dịch chuyển thực (khi cả hai mép hộp cùng dời) để bong bóng thoại/nhãn bám theo từng khung khi nhân vật trượt cảnh, tránh hở chữ gốc nhưng vẫn giữ nguyên vị trí với nhãn đứng yên. Không bảo đảm bắt được mọi chuyển động quá nhanh hoặc bị mờ nặng.
- **Kiểm tra cú pháp SRT**: lỗi được báo kèm tên file, cue/block và gợi ý sửa; không tự ghi lại file. Dùng mốc `HH:MM:SS,mmm`, phút/giây nhỏ hơn 60, mốc cuối lớn hơn mốc đầu; không để dòng trống ngăn số cue, thời gian và nội dung. Dùng `[Tên vai]`, không dùng `【Tên vai】`.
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

### Prompt cho AI tạo đầu vào từ `videodich.mp4`

> **Phân biệt 2 loại prompt dưới đây:**
> - **Prompt 1 (Detect bằng màu — luồng mặc định hiện tại)**: AI chỉ dịch và canh mốc thời gian ra `dich.srt`; vị trí logo, tiêu đề, thoại và nhãn do `detector.py` / `logo_clean.py` tự quét theo màu cố định (thoại trắng viền đen, nhãn vàng, tiêu đề vàng/đỏ).
> - **Prompt 2 (Detect bằng AI — xuất tọa độ JSON)**: AI vừa dịch vừa xuất luôn tọa độ (`logo_box`, `lyric_box`, `title`, `dialog`, `label` kèm `keyframes` nếu di chuyển) ra `dich.json` để dùng với `--ai-json`, phù hợp khi video có chữ khác màu hoặc kiểu chữ mà bộ lọc màu bỏ sót.

#### Cách 1: Prompt detect bằng màu (tạo `dich.srt`)

Copy prompt dưới đây gửi kèm `videodich.mp4` (và `loinhac.srt` nếu ghép bài nhạc mới), rồi lưu phần SRT AI trả về thành `dich.srt`:

```text
Bạn là trợ lý chuyên tạo file `dich.srt` cho công cụ Python local `meme_sub` (pipeline `E -> C -> A -> B -> B3 -> D`).
Nhiệm vụ của bạn: khi tôi gửi video meme (hoặc ảnh lưới khung hình) và `loinhac.srt` (nếu có), hãy phân tích từng trạng thái hình ảnh và xuất ra `dich.srt` chuẩn UTF-8 để chạy `python -m meme_sub.cli --dry-run` đạt `0/... LỆCH` (`ok` hết) và render không lỗi `verify_layout`.

=== QUY TẮC KỸ THUẬT BẮT BUỘC CỦA `meme_sub` ===

1. ĐỊNH DẠNG `dich.srt` CHUẨN:
   - Thời gian luôn đủ 3 cụm `00:00:SS,mmm --> 00:00:SS,mmm` (tuyệt đối không viết thiếu `00:` ở phần giờ).
   - Chỉ đặt nội dung SRT thuần trong 1 block code để tôi copy lưu thẳng thành `dich.srt`.
   - Cue #1: Tiêu đề tiếng Việt (KHÔNG có `[Tên vai]`), thời gian `00:00:00,000 --> <cuối_video>`. Nếu có `loinhac.srt`, đặt tiêu đề hợp bài hát mới; nếu không, Việt hóa tiêu đề vàng trên đỉnh video.

2. CÚ PHÁP CUE TỪ CUE #2 TRỞ ĐI:
   - Nhân vật CÓ hộp chữ trắng viền đen trong vùng thoại (`y ≈ 25%..80%` chiều cao khung):
     `[Tên vai] Lời thoại`
   - Nhân vật CHỈ CÓ nhãn tên mà KHÔNG có hộp thoại trắng trong khoảng thời gian đó (thường là nhãn vàng; nhãn trắng viền tối ở dải dưới chỉ được dò dự phòng khi không có nhãn vàng hợp lệ):
     Chỉ ghi đúng `[Tên vai]` (không viết thêm chữ nào phía sau). Trong `detector.py`, cue chỉ có `[Tên vai]` được đếm vào `labels`, KHÔNG đếm vào `cues`.
   - Không tạo cue `[Tên vai]` riêng cho nhân vật đã có cue thoại trong cùng mốc thời gian (code tự ghép nhãn vàng từ tên vai của cue thoại).
   - Dịch `你` thành `Bạn`; giữ MỘT tên vai ngắn gọn, nhất quán từ đầu đến cuối.

3. ĐẾM HỘP TRẮNG & KHỚP THỨ TỰ ĐỂ PASS `--dry-run`:
   - `detector.py` tách subsegment tại cả điểm đổi hình thực tế lẫn các mốc `t0, t1` trong `dich.srt`, rồi so sánh `len(white_boxes) == len(speech_cues)` với ngưỡng giao nhau `> 50%`.
   - Chỉ đếm làm hộp thoại: cụm CHỮ TRẮNG VIỀN ĐEN nằm trong vùng thân/thoại nhân vật (`y ≈ 25%..80%`).
   - KHÔNG đếm: tiêu đề vàng trên đỉnh, nhãn tên vàng, chữ lời nhạc màu hồng / trắng viền xanh ở dải trên (`y < 25%`).
   - Trong cùng một trạng thái: số cue có lời PHẢI bằng đúng số hộp chữ trắng nhìn thấy trên hình, sắp xếp theo thứ tự TỪ TRÁI SANG PHẢI (nếu ngang nhau thì từ trên xuống dưới).
   - Mốc `t0 --> t1` phải liền mạch, bám đúng điểm chuyển cảnh / đổi chữ, không kéo xuyên qua lúc số lượng hộp trắng thay đổi.

4. ĐỘ DÀI & NỘI DUNG THOẠI:
   - Viết tự nhiên, hài hước, ngắn gọn (~5–14 từ/câu) để khi wrap tối đa 3 dòng không phình to gây `bubble overlap` với nhãn vàng bên dưới hoặc tràn lên vùng lời nhạc (`y < 165*s`).
   - Nếu có `loinhac.srt`: nhân vật NGHE và BÌNH PHẨM đúng câu hát đang phát tại mốc thời gian đó (không dịch máy móc chữ Trung gốc).
   - Nếu video có cảnh cắt lặp lại (hoặc kéo dài vòng 2+): viết lời thoại MỚI nối tiếp mạch cảm xúc, không lặp nguyên câu cũ.

5. QUY TRÌNH XỬ LÝ TRUNG THỰC KHI CHẠY `--dry-run`:
   - Nếu tôi chỉ gửi ảnh lưới khung hình (ví dụ 0.5s hoặc 1s/khung) và bạn không có công cụ chạy trực tiếp video: hãy xuất `dich.srt` bản chuẩn nhất từ các mốc nhìn thấy, nói rõ các mốc cắt có thể lệch `±0.5s`, và đưa sẵn lệnh kiểm tra:
     `python -m meme_sub.cli --dir "<thư_mục>" --dry-run` (hoặc thêm `--only-a` nếu chỉ làm thoại A).
   - Khi tôi dán lại log `[dry-run]`:
     + Nếu chỉ lệch mốc chuyển cảnh (`LỆCH` ở các lát mảnh ranh giới): tự đọc đúng khoảng giây trong log để chốt lại mốc `dich.srt` chính xác tới `0.01s`.
     + Nếu hình thực tế chỉ có 1–2 câu thoại nhưng log báo `3–4 white boxes` (do `detector.py` bắt nhầm vùng trắng trên mèo/nền/karaoke): TUYỆT ĐỐI KHÔNG bịa thêm cue giả vào `dich.srt`; hãy đưa lệnh đọc tọa độ `_extract_boxes` tại đoạn `Seg` bị lỗi rồi vá điều kiện lọc trong `detector.py` (đảm bảo vẫn pass `python -m pytest`).

Hãy xác nhận ngắn gọn bạn đã hiểu quy tắc, và chờ tôi gửi video (cùng `loinhac.srt` nếu có).
```

#### Cách 2: Prompt detect bằng AI — xuất tọa độ (`dich.json`)

Dùng prompt này khi video có tiêu đề, logo, nhãn nhân vật hoặc thoại **khác màu cố định** (không phải trắng viền đen / nhãn vàng) khiến bộ lọc màu bỏ sót. Để AI đọc chuẩn tọa độ `0..1000` và mốc giây, xuất trước ảnh lưới có thước tọa độ bằng `python -m meme_sub.cli --export-grid` (hoặc bấm **Xuất lưới AI (0..1000)** trong Web UI) rồi gửi các ảnh `ai_grid/grid_*.png` kèm `loinhac.srt` (nếu có):

````text
Bạn là trợ lý phân tích video meme để xuất dữ liệu nhận diện chữ + tọa độ JSON chuẩn cho module `ai_detect` của công cụ `meme_sub` (bỏ qua bước dò màu cố định).
Nhiệm vụ của bạn: khi tôi gửi video `videodich.mp4` (hoặc ảnh lưới khung hình) và `loinhac.srt` (nếu có), hãy phát hiện TẤT CẢ chữ/logo trên khung hình bất kể màu sắc hay kiểu font, dịch sang tiếng Việt tự nhiên, và xuất DUY NHẤT 1 block JSON hợp lệ (UTF-8, không comment, không trailing comma).

=== HỆ TỌA ĐỘ & QUY TẮC BẮT BUỘC ===

1. HỆ TỌA ĐỘ CHUẨN HÓA `norm1000`:
   - Mọi tọa độ `box` viết dạng `[x0, y0, x1, y1]` theo thang số nguyên `0..1000`:
     `x0, y0` là góc trên-trái; `x1, y1` là góc dưới-phải (`0 <= x0 < x1 <= 1000`, `0 <= y0 < y1 <= 1000`).
   - KHÔNG xuất tọa độ pixel thô.
   - `box` phải bọc gọn toàn bộ phần chữ CỘNG THÊM viền đen / bóng đổ / glow bên ngoài; khi đọc từ ảnh lưới, **nới thêm `10–20` đơn vị (`norm1000`)** ở mép trái (`x0`) và đáy (`y1`) để không hở chân chữ hay nét viền đen.

2. PHÂN LOẠI ĐỐI TƯỢNG CẦN DETECT:
   - `logo_box`: `[x0, y0, x1, y1]` cho logo/watermark tĩnh ở góc (ví dụ logo Bilibili/tên kênh), hoặc `null` nếu không có. Không nhầm với tiêu đề ở đỉnh giữa.
   - `lyric_box`: `[x0, y0, x1, y1]` là **vùng hợp (union) lớn nhất** bao trùm toàn bộ mọi câu lời bài hát gốc xuất hiện ở **tất cả các cảnh** trong video (ví dụ cảnh đầu lời nằm thấp, cảnh sau lời nằm cao thì lấy từ `y0` cao nhất tới `y1` thấp nhất + glow, vẫn không kéo vào vùng thoại hay nhân vật bên dưới nếu không cần), hoặc `null` nếu không có lời bài hát cũ trên video.
   - `title`: tiêu đề lớn trên đỉnh video `{"src": "<chữ gốc>", "vi": "<tiêu đề Việt>", "box": [x0, y0, x1, y1]}`, hoặc `null` nếu không có. Nếu tôi có gửi `loinhac.srt`, đặt `vi` hợp với bài hát mới; nếu không, dịch tự nhiên `src`.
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
   - Đọc ĐẦY ĐỦ chữ gốc trên hình cho `src` và dịch trọn ý sang `vi`; tuyệt đối KHÔNG tự viết tắt bằng `...` nếu trên hình không có `...`.
   - Dịch `你` thành `Bạn`; giữ tên `role` ngắn gọn, thống nhất từ đầu đến cuối video.
   - `vi` tự nhiên, hài hước, ngắn gọn (~5–14 từ/câu) để xếp gọn tối đa 3 dòng.
   - Nếu video lặp lại cảnh cũ ở đoạn sau: viết lời `vi` MỚI nối tiếp mạch truyện/cảm xúc, không lặp nguyên câu `vi` của đoạn trước.
   - Nếu có `loinhac.srt`: thoại nhân vật phản ứng khớp nội dung câu hát tại mốc `t0..t1`.
   - Thời gian `t0, t1` tính bằng giây (số thập phân, làm tròn 2 chữ số), tách đoạn ngay tại điểm chữ xuất hiện, biến mất hoặc đổi nội dung. Khi gặp chuyển cảnh fade-to/from-black hoặc cắt cảnh, **khép liền `t1` cảnh trước với `t0` cảnh sau ngay tại khung đen / đầu fade-in** (không chừa khoảng trống làm lộ chữ gốc khi mờ dần).
   - Nếu chỉ xem được ảnh lưới khung hình và mốc thời gian có thể lệch ±0.5s, vẫn xuất block JSON chuẩn trước, sau đó ghi chú ngắn bên ngoài block JSON những mốc cần kiểm tra lại.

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
```

Hãy xác nhận ngắn gọn bạn đã hiểu quy tắc, và chờ tôi gửi video (cùng `loinhac.srt` nếu có).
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

| Cờ                                        | Giá trị                                    | Mặc định       | Ý nghĩa                                                                         |
| :---------------------------------------- | :----------------------------------------- | :------------- | :------------------------------------------------------------------------------ |
| `--dir`                                   | đường dẫn                                  | `.`            | Thư mục chứa file nguồn                                                         |
| `--video`, `--dich`, `--loinhac`, `--mp3` | đường dẫn                                  | tự dò          | Chỉ định từng file nguồn riêng                                                  |
| `--ai-json`                               | đường dẫn                                  | tắt            | File JSON tọa độ từ AI (`norm1000` / `pixel`, bỏ qua dò màu)                    |
| `--export-grid`                           | flag                                       | tắt            | Xuất ảnh lưới `ai_grid/grid_*.png` kèm thước `0..1000` & mốc giây cho AI đọc    |
| `--grid-step`                             | số giây                                    | `0.5`          | Khoảng cách giây giữa các khung trong `--export-grid`                           |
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
- **Gợi ý sau `--dry-run`**: CLI gom các đoạn lệch liên tiếp, gợi ý dời mốc thời gian, bổ sung cue hoặc kiểm tra detector; cảnh báo nếu tiêu đề mở đầu bằng `[Tên vai]`. Đây chỉ là gợi ý theo số lượng, cần đối chiếu hình trước khi sửa; không bịa cue để khớp hộp dò sai. Với `--only-a`, dry-run vẫn thử kiểm tra `loinhac.srt` trong `--dir` nếu file tồn tại, dù không render lời nhạc.
- **Lỗi layout**: CLI in gợi ý rút gọn câu hoặc tên vai khi chữ quá 3 dòng, tràn vùng lời nhạc, vượt biên hoặc đè nhau, rồi vẫn dừng bằng lỗi gốc. Một số chuỗi gợi ý layout hiện bị lỗi dấu (`?`); đây không phải lỗi font trên video.
- **Chạy kiểm tra tự động**: `python -m pytest`

### Kiểm tra tự động (`python -m pytest`)

Lệnh `python -m pytest` chạy **63 bài kiểm tra tự động** (`50` test lõi CLI trong `tests/test_meme_sub.py` và `13` test web trong `tests/test_web.py`) bằng dữ liệu giả lập, giúp kiểm tra nhanh sau mỗi lần sửa code mà không cần render video thật:

- **Đọc & kiểm tra SRT**: kiểm tra đọc tiêu đề, cue thoại `[Tên vai]`, cue chỉ có nhãn, dịch mốc thời gian và báo `ValueError` khi SRT rỗng/sai cú pháp.
- **Dò hộp thoại, bám di chuyển & khớp cảnh (`detector.py`)**: kiểm tra gom dấu câu rời, lọc đốm trắng mảnh không phải chữ, giữ nhãn vàng tách khỏi chi tiết nền gần kề, bù nhãn, bám nhãn trượt theo từng khung (bỏ qua loang nền một phía ở nhãn đứng yên) và chia đoạn đúng mốc chuyển cảnh/lặp video.
- **Chạy thử (`--dry-run`)**: bảo đảm dry-run chỉ đếm `boxes`/`cues` trên khung gốc, không dọn logo, không đòi font chữ hay render MP4/PNG.
- **Dựng lớp chữ, cache & ổ đĩa**: kiểm tra hiệu ứng lớp chữ, lưu/đọc cache khung hình, kiểm tra dung lượng trống trước khi tách khung và dọn dữ liệu dở nếu FFmpeg lỗi.
- **Âm thanh & quản lý file**: kiểm tra lệnh lọc âm thanh `sweet` của FFmpeg, ghi đè file tải trùng tên và tự xóa bản xuất cũ để chỉ giữ bản mới nhất.
- **Giao diện Web (`tests/test_web.py`)**: kiểm tra bắt lỗi đầu vào và kiểm tra link tải Bilibili/TikTok.

### Dọn file tải và bản sao lưu

File tải mới từ Bilibili/TikTok nằm trong `.meme_sub_files/downloads/` của thư mục làm việc. Bản sao lưu mới khi sửa SRT hoặc cắt MP3 nằm trong `.meme_sub_files/backups/`. Video và SRT kết quả mặc định vẫn xuất ra thư mục làm việc, không nằm trong thư mục dọn rác.

Nút **Xóa file tải & sao lưu** yêu cầu xác nhận rồi xóa riêng `.meme_sub_files/`; bị chặn khi CLI đang chạy. Xóa là vĩnh viễn: mất file tải và khả năng khôi phục từ bản sao lưu. File cũ ở ngoài thư mục này giữ nguyên; bản sao lưu MP3 cũ vẫn dùng được để hủy cắt.

### Dung lượng cache và dữ liệu tạm

- Cache khung ở `<thư_mục_video>/.meme_sub_cache/`, mặc định chỉ bật khi rawvideo ước tính không quá 2048 MiB. Biến môi trường `MEME_SUB_FRAME_CACHE_MB=0` tắt cache lâu dài nhưng không loại bỏ nhu cầu tách khung tạm.
- Dữ liệu xử lý tạm dùng thư mục `meme_sub_*` trong thư mục TEMP hệ thống và được dọn khi CLI thoát bình thường hoặc qua xử lý lỗi; tiến trình bị ngắt cưỡng bức có thể để lại dữ liệu. Chỉ dọn các thư mục này sau khi dừng xử lý video.
- Nút **Xóa file tải & sao lưu** không dọn TEMP hoặc cache ngoài `.meme_sub_files/`. Không xóa toàn bộ thư mục TEMP khi ứng dụng khác đang chạy.
