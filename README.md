# 🎬 NovaCut AI Studio (All-in-One Creator Suite)

Tổ hợp sản xuất, tải, phiên dịch lồng tiếng, đọc kịch bản gắn Sub căn khớp, biên tập khung viền & màu sắc chuyên sâu, tạo phim AI và tiếp sóng Livestream đa nick chạy trực tiếp tốc độ cao trên macOS / Linux.

---

> **Phiên bản hiện tại: `v11.0.0` — DramaHub Pro** (9 phòng chức năng, phím tắt `Alt+1..9`).

## 🌟 9 Phòng Chức Năng Tích Hợp

### 1. ⬇️ Tải Video & Nhạc Chất Lượng Cao Đa Nền Tảng (`4K / 2K / 1080p60`)
- Tải video **YouTube (`4K 2160p / 2K / 1080p60`)**, **TikTok & Douyin Full HD không logo**, **Bilibili**, **Facebook, Instagram, X/Twitter** và tự bắt luồng `.m3u8` / `.mp4` trên mọi trang Web.
- Tự động chuẩn hoá sang định dạng quốc dân **`H.264 (avc1) + AAC + faststart`** xem mượt trên mọi thiết bị, hỗ trợ cắt đoạn nhanh theo giây, xuất riêng `.MP3 320kbps` / `.WAV Lossless` và mượn Cookie trình duyệt.

### 2. 🌐 Phiên Dịch Ngữ Cảnh Điện Ảnh, Bắt Chữ Sub Gốc Trên Hình & Giọng Đọc Cảm Xúc Nhấn Nhá (`27 → 26 Ngôn Ngữ`)
- **Chống Sai Chính Tả 4 Lớp Cho Cả Video Không Có Chữ Lẫn Video Có Sub Cứng (`transcriber.py` + `hardsub_ocr.py`)**:
  1. **Tách Giọng Nói/Hát Sạch + Nhận Diện Chuẩn 100% Đa Ngữ Không Bỏ Sót Câu (`prepare_clean_asr_audio_16k` + `Large-v3 Turbo`)**: Với các video nước ngoài (*Trung, Thái, Tây Ban Nha, Anh, Pháp, Nhật, Hàn...*) không có chữ trên màn hình, hệ thống tự tách dải giọng trung tâm khỏi nhạc nền stereo + khử nhiễu `noisereduce`, khóa trước ngôn ngữ trên 4 phân đoạn thoại thật (`detect_language`), bơm ngữ cảnh chính tả bản xứ (`INITIAL_PROMPTS_BY_LANG`) và chạy **Pass 3 Quét Khoảng Trống Không Bỏ Sót Câu (`_recover_missed_speech_gaps`)** trên mô hình **Faster-Whisper `🔥 Large-v3 Turbo`** đã nạp sẵn trên ổ cứng.
  2. **Quét Chữ Phụ Đề In Sẵn Trên Màn Hình (`Apple Vision Neural Engine`)**: Khi video có chữ in cứng, tự đối chiếu để khoá chuẩn **99.9% chính tả & dấu câu**, kết hợp bộ soát lỗi đồng âm ngữ cảnh & bộ chặn rò chữ ngoại ngữ 100% khi dịch.
  3. **🎙️ Lồng Tiếng Đa Bản Ngôn Ngữ (`output_{lang}.mp4`) & Lồng Tiếng Ngay Theo Đúng Bản Sub (`1 Chạm`)**: Mỗi ngôn ngữ chọn thêm đều có thể xuất thành **Video `.MP4` lồng tiếng giọng bản xứ riêng biệt** (*Tiếng Việt, Anh, Thái, Tây Ban Nha, Pháp, Trung, Đức, Nhật, Hàn...*). Khi bấm chuyển đổi giữa các bản ngôn ngữ trên khung kết quả, cả **Video + Giọng đọc AI + Khung sửa Sub** đều chuyển đồng bộ sang đúng thứ tiếng đó; hoặc chạy **Chỉ Gắn Phụ Đề** để kiểm tra/sửa từng câu rồi bấm **1 chạm Lồng Tiếng theo Sub** (cũng hỗ trợ nạp sẵn tệp `.SRT / .VTT`).
- **🎙️ Giọng Đọc Rõ Chữ Phòng Thu & Tự Khoét Giọng Người Nói Gốc (`dubber.py`)**:
  - **Tự Động Khoét Giọng Gốc Kênh Trung Tâm (`200Hz–4000Hz`) Khi Giọng AI Đọc**: Loại bỏ triệt để hiện tượng 2 giọng nói đè nhau, giữ trọn tiếng động/nhạc nền stereo tự nhiên ở khoảng nghỉ, kết hợp `transient_mode="crisp"` và EQ cắt ồm `280Hz` / tăng rõ chữ `2950Hz`.
  - **Tự Bắt Cảm Xúc Theo Người Nói Gốc**: Đo cường độ âm lượng (`RMS`), ngữ điệu câu hỏi/cảm thán/tâm sự (`?`, `!`, `…`), giữ nhịp thở tự nhiên giữa các vế câu và chọn **5 phong cách diễn cảm** (*Tự động theo người nói, Kể chuyện sâu lắng, Review năng lượng cao, Điện ảnh kịch tính, Tài liệu điềm đạm*).
  - **Master Âm Ấm Phòng Thu (`Pedalboard`) + Tích Hợp Giọng Diễn Thật `Gemini 2.5 Acting Voice` & `OpenAI GPT-4o-mini-TTS`** cùng hơn 60 giọng Neural Nam/Nữ cho **26 ngôn ngữ quốc tế & Đông Nam Á**.
- **Trung Tâm Kết Nối AI (`Google Gemini • OpenAI ChatGPT • DeepSeek • Groq Cloud miễn phí`) + Từ Điển Xưng Hô (`A=B`)**: Lưu API Key cố định 1 lần cho toàn bộ công cụ (kèm nút kiểm tra độ trễ `ms` & trợ lý viết kịch bản/chuẩn hoá sub trực tiếp), tự động kết hợp **Microsoft Bing Neural + Google GTX Đa Câu Ngữ Cảnh (`14` câu/cụm, `0%` lệch dòng)** khi dùng chế độ miễn phí.
- **Cầu Nối 2 Chiều Chuẩn Gốc Với CapCut Desktop v9.9 (`capcut_bridge.py`)**: **1 chạm đẩy thẳng sang màn hình chính CapCut Desktop (`CapCut.app`) hiện ngay ở vị trí đầu tiên** (kèm ảnh bìa `draft_cover.jpg`, khay tư liệu Media Bin, Track Video sạch + Track Giọng đọc AI đúng ngôn ngữ đang chọn + **Track Chữ Phụ đề rời chỉnh sửa được ngay trong CapCut**), đồng thời hỗ trợ **nhập ngược dự án từ CapCut vào NovaCut** để tách file `.SRT` miễn phí.
- **⚡ Động Cơ Tăng Tốc Đa Luồng (`4x–8x` Nhanh Hơn Cho Phim Dài Hàng Giờ, Giữ Chuẩn Xác 100%)**:
  - **`BatchedInferencePipeline` (`batch_size=10`) + Vectorized 2D-STFT (`~40x` nhanh hơn vòng lặp Python)** cho bước nhận diện giọng nói và tách lọc giọng gốc.
  - **Dò Sớm Hardsub Thông Minh (`14-Frame Parallel Early-Exit Probe`)**: Với phim review dài 50–60 phút không có sub cứng, hoàn tất kiểm tra trong `~1.3 giây` thay vì trích xuất hàng trăm khung hình.
  - **Dịch Ngữ Cảnh Đa Luồng (`6` Luồng Song Song × Cụm `16` Câu) + Giải Mã MP3 C++ Trong Bộ Nhớ (`Pedalboard AudioFile`) + Bộ Nhớ Đệm Giọng Đọc (`tts_cache`)**: Rút ngắn thời gian dịch & lồng tiếng đa ngôn ngữ xuống chỉ còn vài giây khi đổi khung viền hoặc xuất lại.
- **🖼️ 5 Mẫu Khung Viền Ghi Chữ 2 Màu Viral & Chữ Chạy Nhảy Màu Từng Từ (`frame_designer.py` + `subtitles.py`)**:
  - **🎬 YouTube Review Phim 2 Màu Chữ (`16:9`)**: Viền đen điện ảnh Trên & Dưới kèm chữ 2 màu Trắng – Vàng nổi bật (gõ `[từ khoá]` để tô màu nhấn hoặc tự động nhận diện từ khoá).
  - **😂 Facebook Reels Khung Màu Meme Doodle + Chữ Chạy Hồng Từng Từ (`9:16`)**: Khung màu Đỏ/Tuỳ chọn hoạ tiết meme trên-dưới, tiêu đề in hoa viền đen dày, thẻ `#HASHTAG` mờ và **Phụ đề chữ chạy nhảy màu Hồng/Vàng từng từ theo đúng nhịp giọng đọc (`karaoke_word_pop`)** + băng chữ chạy ngang.
  - **📱 3 Mẫu TikTok Tin Tức & Xu Hướng (`9:16`)**: *TikTok 60giay Nền Mờ + Nhãn Ngày Đăng Nghiêng*, *TikTok Bản Tin 2 Màu + Logo Chữ Xếp Tầng*, và *TikTok Khung Viền Cam Phát Sáng (`EyePlus Glow`)*.
- **🛡️ Động Cơ Luật YouTube Reup / Review Phim & Né Content-ID / Bật Kiếm Tiền YPP (`yt_reup_studio.py`)**:
  - **Xoá `100%` Âm Gốc / Nhạc OST Phim → Tự Tổng Hợp Nhạc Nền Điện Ảnh AI Độc Bản (`-26dB`)**: Triệt tiêu hoàn toàn nguy cơ dính bản quyền âm nhạc Content-ID (vốn chiếm `90%` gậy/tắt tiếng trên YouTube), với 4 màu nhạc (*Kịch tính, Cảm động, Bí ẩn, Hài hước*) có sóng âm ngẫu nhiên độc nhất cho từng video.
  - **Nhịp Đổi Góc Máy Vi Mô `3.8 Giây` (`108% ↔ 114%` Dynamic Pan/Zoom + Film Grain + Che Mờ Logo Góc Đài/Hãng Phim)**: Phá chuỗi khớp chuyển động hình ảnh liên tục (`Optical Flow / Center-ROI`) mà vẫn giữ khớp `100%` mốc thời gian giọng đọc AI.
  - **AI Chuyển Thể Thoại Gốc → Lời Bình Review Ngôi Thứ 3 Chuẩn Fair-Use + Rút Gọn Phim Dài (`3.6s/cảnh`) + Chấm Điểm An Toàn Bản Quyền `0–100`**: Giúp video đạt chuẩn giá trị bình luận sáng tạo để bật kiếm tiền YouTube Partner Program (`YPP`) thay vì bị đánh lỗi *Nội dung sử dụng lại (Reused Content)*.
- **🛡️ Khiên Chống Bản Quyền Đa Tầng (YouTube Content-ID • TikTok • Facebook) & 🔒 Khoá Bảo Vệ Phụ Đề Khi Xoay / Lật Video**:
  - **Chống Bản Quyền Hình & Tiếng**: Biến đổi lưới mã băm `pHash/DCT` viền `4%`, xoay pha màu vi mô `2.2°`, tách giọng gốc + lệch cao độ `+0.35 semitones` & pha Haas `0.9ms` riêng trên nền nhạc (giữ giọng đọc AI trong trẻo tự nhiên `100%`) và xoá sạch `100%` Metadata/Chapters gốc.
  - **Khoá Phụ Đề Không Bao Giờ Bị Ngược Khi Xoay / Lật**: Tự động lưu cặp tệp `.SRT` rời + liên kết luồng hình sạch (`sub_locks/registry.json`). Dù bạn **Xoay `90°/180°/270°` hay Lật Ngang / Lật Dọc** ở Phòng Dịch hay Phòng Edit Pro, chỉ có hình ảnh video xoay/lật còn **chữ Phụ đề và chữ Khung viền luôn đứng thẳng 100%**.
- **Phụ Đề Điện Ảnh Chống Đè Nhịp & Cân Dòng Đôi Đa Hệ Chữ (`WrapStyle: 2`)**: Tự động cân đối ngắt 2 dòng chuẩn Netflix cho cả hệ chữ có dấu cách lẫn hệ chữ liền không dấu cách (*Trung, Nhật, Thái, Khmer, Lào, Myanmar*), căn chuẩn `PlayRes` cho toàn bộ 11 tỷ lệ khung hình & video xoay `90°/270°`.

### 3. 🎙️ Gửi Nội Dung → AI Tự Đọc Trong Video + Hiện Sub Căn Khớp & Phòng Thu TTS
- **Đọc nội dung trực tiếp vào Video**: Chọn video hoặc dán link + nhập kịch bản (hỗ trợ đối thoại `[Nữ]: ...` / `[Nam]: ...` hoặc nạp `.TXT`/`.SRT`) → AI tự đọc lồng vào video, chia câu gắn Phụ đề nổi bật và **tự co giãn/lặp khung hình video khớp khít 100% thời lượng lời đọc**.
- **Phòng Thu TTS Thuần**: Chuyển văn bản dài hàng chục nghìn từ thành `.MP3 320kbps` + `.WAV` + `.SRT` đa ngôn ngữ, tuỳ chỉnh tốc độ, cao độ, nghỉ câu và nhạc nền.

### 4. 🎞️ Bàn Cắt Ghép Video Đa Đoạn • Khoét Đoạn Thừa Giữa • Ghép Nhiều Video/Ảnh & Chia Nhỏ Tập
- **Bắt Mốc Trực Tiếp Theo Kim Phát (`0.01s`)**: Xem video tới đâu bấm **`[ Đặt Điểm Đầu (IN)`**, **`Đặt Điểm Cuối (OUT) ]`**, **`✂️ Chẻ Đôi Tại Vị Trí Đang Xem`** hoặc **`🗑️ Khoét Bỏ Khúc Giữa Không Thích`** (giữ phần Đầu + phần Cuối tự động nối khít vào nhau).
- **Ghép Nối Đa Đoạn Không Giới Hạn (Video + Ảnh + Link + Tệp Nặng `10GB+`)**: Chỉnh tốc độ, âm lượng, lật gương riêng từng đoạn; tự đồng bộ mọi khung hình khác cỡ (`16:9`, `9:16`, `4:5`, `1:1`) kèm **7 hiệu ứng chuyển cảnh mượt (`Crossfade`, `Fade Black`, `Flash White`, `Slide`, `Wipe`, `Circle Open`)**, lồng nhạc nền chung & cân bằng âm lượng `loudnorm`.
- **Siêu Tốc `Stream-Copy Lossless`**: Cắt & nối tệp lớn hàng chục GB trong vài giây giữ nguyên `100%` chất lượng gốc không nén lại.
- **Chia Nhỏ Thành Nhiều Tập Đều Nhau (`Phan01, Phan02...`)**: 1 chạm bóc tách phim dài thành từng tập `60s / 90s` hoặc chia đều `N` phần để đăng Series TikTok / Reels / Shorts, kèm **Undo / Redo không giới hạn**.
- **🪟 Ghép Đôi 2 Video Chạy Song Song Trên 1 Màn Hình (`Split-Screen & PiP Reaction`)**: Ghép dọc `9:16` *Trên – Dưới (`50/50` hoặc `60/40` — trên phim chính, dưới gameplay giữ chân người xem)*, ngang `16:9` *Trái – Phải* hoặc *Hình-Trong-Hình (`PiP` ô cam góc viền vàng)*.

### 5. ✂️ Edit Video Pro • Đa Khung Hình (`720p→4K`) • Viền Thu Nhỏ Đăng YouTube • Đa Logo • Làm Mờ • Chỉnh Màu & Đen Trắng
- **Đa Khung Hình & Độ Phân Giải**: Đầy đủ tỷ lệ `16:9` (YouTube), `9:16` (TikTok/Shorts), `1:1`, `4:5`, `4:3`, `3:4`, `21:9` CinemaScope hoặc tự nhập `Rộng × Cao (px)` tuỳ ý; nâng cấp độ nét từ `720p`, `1080p`, **`2K QHD 1440p` (mở VP9 YouTube)** tới **`4K 2160p`**.
- **Thiết Kế Viền Xung Quanh Khi Thu Nhỏ Đăng YouTube (`45%–100%`)**: 9 phong cách nền & viền bao quanh (*Nền Mờ Chuyển Động Ambient Light*, *Khung Rạp Vàng Hoàng Gia*, *Khung Kính Mờ Apple*, *Khung Bản Tin Review*, *Khung Neon Gaming*, *Nâu Ấm*, *Ảnh nền riêng*...) kèm **bo tròn 4 góc**, **đổ bóng nổi khối 3D** và **nhãn chữ nằm gọn trên lề Viền Trên / Viền Dưới**.
- **Đa Lớp Logo & Làm Mờ Trực Quan**: Tải nhiều ảnh Logo kéo thả tự do, **1 chạm tách xoá nền trắng/nền màu thành `.PNG` trong suốt bằng AI (`Rembg ONNX`)**, đổi cỡ, thay ảnh hoặc xoá nếu gắn sai; khoanh chuột làm mờ (`Blur`), che `Pixel Mosaic`, xoá `Delogo`.
- **Bộ Đạo Cụ Mở Rộng GitHub Open-Source (`1 Chạm`)**:
  - **✂️ Tự Cắt Bỏ Khoảng Lặng (`WyattBlue/auto-editor`)**: Xoá toàn bộ đoạn ngập ngừng / chết mic giúp giữ chân người xem TikTok/Reels.
  - **🎞️ AI Tự Tách Cảnh Highlight (`Breakthrough/PySceneDetect`)**: Tự phát hiện chuyển cảnh và bóc tách video dài thành từng clip ngắn độc lập.
  - **🎯 Bám Khuôn Mặt Dọc `9:16` (`opencv/opencv`)**: Nhận diện khuôn mặt người nói để tự động cắt khung ngang `16:9` sang dọc `9:16` TikTok không lệch mặt.
  - **🎚️ Lọc Ồn & Âm Thanh Phòng Thu (`spotify/pedalboard` + `timsainb/noisereduce`)**: Khử tạp âm phổ tần số kết hợp chuỗi DSP phòng thu (`Highpass`, `NoiseGate`, `Compressor`, `PitchShift`, `Limiter`).
- **12 Bộ Màu Điện Ảnh & Đen Trắng (`bw_classic`, `bw_noir`, `sepia`, `vivid`, `warm_film`, `cyberpunk`...)** + 5 thanh kéo chỉnh màu xem trước trực tiếp (giữ nguyên màu gốc của Logo & Sub khi chuyển video sang Đen Trắng).
- Hỗ trợ **Lật ngang/dọc, Xoay góc, Tua ngược Video (`Reverse`), Xuất Ảnh động `.GIF` chuẩn màu cao, Nén nhẹ dung lượng gửi Zalo/Messenger, Đổi nhạc nền siêu tốc `500x` (`-c:v copy`), Chụp khung hình `.PNG`, Tách nhạc `.MP3`, Thiết kế Ảnh Bìa Thumbnail Viral (`16:9 YouTube`, `9:16 TikTok`, `4:5 FB`), Thanh `%` tiến trình thời gian thực** và **Hoàn tác Undo / Redo (`Cmd+Z`) + Quay về Bản Xuất Trước không giới hạn**.

### 6. 🎬 Tạo Phim AI Liền Mạch (`Veo 3 • Muse • Kling`) & Nhân Vật Nữ Nhảy Theo Nhạc
- **Khoá Cứng DNA Nhân Vật & Bộ Nhớ Lịch Sử**: Gõ 1 ý tưởng tự tạo hàng loạt Prompt liền mạch (`Match-Cut Bridge` không lệch mặt/trang phục) và lưu Vũ trụ để làm tiếp Tập 2, Tập 3.
- **Nhân Vật Nữ Giống Thật Nhảy Theo Nhạc (`FLUX Pool`)**, **Nữ MC Thuyết Minh** và **Ghép nối liền mạch nhiều clip có sẵn (`xfade`)**.

### 7. 📡 Tiếp Sóng Livestream Đa Nick • Live 24/7 • Đăng Kênh & Liên Kết Telegram 2 Chiều
- **Tiếp Sóng Livestream Trực Tiếp (`Live-to-Live Relay` • `yt-dlp` + `Streamlink`)**: Dán link đang phát trên **Facebook Live, TikTok Live, YouTube Live, Bilibili, Twitch, Kick, `.m3u8`...** (hỗ trợ Cookie trình duyệt mở khoá phòng riêng tư) → đẩy thời gian thực sang **1 hoặc nhiều Nick YouTube / Facebook / TikTok / Kênh Telegram (`RTMPS`) của bạn cùng lúc**.
- Xử lý trực tiếp trên sóng: **Che mờ Logo/ID kênh gốc**, **Lật gương chống trùng**, **Đổi khung ngang `16:9` sang dọc `9:16` phủ nền mờ**, **Đè Logo & chữ của nick mình**, **Xem khung hình Live trực tuyến** và **Ghi lưu bản `.MP4` song song**.
- Hỗ trợ **Phát lặp danh sách video 24/7** tự nối lại khi rớt mạng + **Đăng video tự động / hẹn giờ đăng (YouTube • TikTok • Facebook • Telegram)**.
- **✈️ Liên Kết Telegram 2 Chiều (`telegram_hub.py`)**:
  - **Đăng & Hẹn Giờ Lên Kênh / Nhóm Telegram**: Đính nút bấm CTA, hỗ trợ **🔍 Tự dò Chat ID** và **tự động nén mượt `< 48MB`** cho các video gốc nặng quá giới hạn `50MB` của Bot API; nút **✈️ Telegram** gửi 1 chạm ngay trên mọi tệp trong Kho.
  - **🤖 Điều Khiển Từ Điện Thoại Qua Bot Telegram**: Nhắn bất kỳ Link Video (YT/TikTok/FB/Bilibili) vào Bot trên điện thoại → Máy Mac ở nhà tự tải chuẩn `H.264` không logo & gửi trả file `.MP4` ngay trong Telegram; hỗ trợ lệnh `/tts` thu âm giọng AI và `/kho` + `/gui_1` lấy tệp từ xa.

### 8. 📂 Kho Tệp Máy Mac (`Output_Files`) & Chọn Tệp Nặng `10GB+` Trong `0 Giây`
- Tích hợp hộp thoại chọn tệp gốc macOS `0 giây` (không tốn RAM hay ổ cứng nhân bản tệp chục GB), **ô tìm kiếm nhanh**, **đổi tên / xoá tệp trực tiếp**, **1 chạm dọn rác bộ nhớ nháp (`Workspace Cache`)** và mở trực tiếp ngoài Finder.

### 9. 🐉 Phim Ngắn Trung Quốc Bilibili / Douyin / YouTube A→Z (`DramaHub Pro` — `dramahub_studio.py`)
- **Săn phim ngắn `短剧` đang hot**: 12 chủ đề (Hôn nhân phản đòn, Tổng tài hào môn, Trọng sinh báo thù, Mẹ chồng nàng dâu, Bé con tìm bố, Cổ trang, Tu tiên Long Vương, Thần y, Tận thế...), gõ tiếng Việt tự đổi sang từ khoá tiếng Trung, lọc trailer/vlog rác, chấm điểm cuốn view `⭐/10`, tiêu đề tiếng Việt 2 vế, xem đủ danh sách tập, đăng nhập **QR Bilibili** & đồng bộ Cookie Douyin.
- **Xưởng làm phim tự động 6 bước**: Tải → Nghe thoại (Groq `whisper-large-v3-turbo` miễn phí hoặc GPU Apple Metal) + căn mốc mở miệng → Dịch & **phân vai Nam/Nữ/Trẻ em theo tần số giọng `F0`** + soát xưng hô đúng vai → Lồng tiếng đa giọng CapCut giữ nhạc nền stereo → Tự dò & làm mờ sub Trung + che logo góc, thanh tên phim, chữ chạy 1 dòng, dựng `9:16` VideoToolbox → Poster 3D + **cắt tập tại khoảng lặng `< 4p50s`**, nhãn `TẬP k/N`, **3 giây cao trào mở đầu**.
- **Poster 3D Vương Miện**: 4 phong cách (Cổ trang, Báo thù, Hào môn, Gia đình), khổ `9:16` và `16:9` gom giữa 30% an toàn cho Facebook Reels.
- **Đăng loạt cả bộ `N` tập**: rải tập cách nhau `>= 10 phút`, giới hạn `<= 25 bài/24h`, caption Reels `< 400` ký tự, khai báo nhãn AI của Meta, lịch giờ vàng `12:00 • 19:00 • 21:00` tự bù lịch khi máy Mac bật lại.
- **9 giọng CapCut Review / Phim Ngắn tiếng Việt mới** dùng chung cho mọi phòng lồng tiếng & TTS.

---

## 🚀 Cài Đặt & Chạy Nhanh

```bash
git clone https://github.com/lenguyentruongson99/novacut-ai-studio.git
cd novacut-ai-studio
chmod +x run.sh Mo_NovaCut_AI_Studio.command
./run.sh
```

*(Trên macOS, bạn cũng có thể nhấp đúp chuột thẳng vào tệp `Mo_NovaCut_AI_Studio.command` trong Finder để mở ứng dụng ngay lập tức!)*

Sau khi chạy `./run.sh`, trình duyệt sẽ tự động mở tại: **http://127.0.0.1:8765**

---

## 📂 Cấu Trúc Thư Mục Chính

```text
novacut-ai-studio/
├── app/
│   ├── main.py                # FastAPI Server & 108 REST API Endpoints
│   ├── yt_reup_studio.py      # Động cơ né Content-ID YouTube (Nhạc AI độc bản, Đổi góc 3.8s, Lời bình Fair-Use, Chấm điểm 0-100 & Rút gọn phim)
│   ├── ai_hub.py              # Trung tâm kết nối Google Gemini, OpenAI ChatGPT, DeepSeek & Trợ lý kịch bản
│   ├── capcut_bridge.py       # Cầu nối 2 chiều chuẩn gốc CapCut Desktop v9.9 (Hiện ngay trên màn hình chính CapCut)
│   ├── hardsub_ocr.py         # Quét chữ phụ đề in sẵn trên màn hình bằng Apple Vision Neural Engine & khử lặp câu
│   ├── telegram_hub.py        # Liên kết Telegram 2 chiều (Đăng kênh, Nén <48MB, Điều khiển từ điện thoại)
│   ├── video_splicer.py       # Bàn cắt ghép đa đoạn, khoét đoạn giữa, chuyển cảnh xfade & chia nhỏ tập
│   ├── creator_extras.py      # Ghép đôi màn hình Split-Screen/PiP, Thumbnail Viral, GIF, Tua ngược & Nén nhẹ
│   ├── oss_powertools.py      # 6 động cơ GitHub Open-Source (Auto-Editor, PySceneDetect, OpenCV, Pedalboard, NoiseReduce, Rembg ONNX)
│   ├── downloader.py          # Bộ tải 4K đa nền tảng & chuẩn hoá H.264 (avc1)
│   ├── transcriber.py         # Faster-Whisper Large-v3 Turbo 3-Pass 0 bỏ sót câu & lọc giọng sạch
│   ├── translator.py          # Dịch ngữ cảnh đa câu 27 -> 26 ngôn ngữ & chống rò chữ ngoại ngữ
│   ├── dubber.py              # Lồng tiếng cảm xúc phân vai Nam/Nữ bám chuẩn 100% theo Sub
│   ├── video_narrator.py      # Gửi nội dung -> AI đọc trong video + căn khớp Sub
│   ├── tts_studio.py          # Phòng thu giọng đọc AI TTS độc lập
│   ├── video_editor.py        # Biên tập đa Logo, Blur/Mosaic, Đen trắng & Màu sắc
│   ├── frame_designer.py      # Đa khung hình TikTok/FB/YT (720p-4K), Bóp khít 4K & Viền 3D
│   ├── vocal_separator.py     # Tách xoá giọng nói gốc giữ nhạc nền & chống Content ID
│   ├── viral_advisor.py       # Cố vấn thuật toán đề xuất, Hook 3 giây đầu & Hashtag xu hướng
│   ├── livestream_engine.py   # Tiếp sóng Live-to-Live đa nick & Phát lặp 24/7
│   ├── auto_publisher.py      # Đăng tự động & hẹn giờ YouTube / FB / TikTok
│   ├── continuity_memory.py   # Bộ nhớ lịch sử nhân vật & tạo Prompt hàng loạt
│   ├── dramahub_studio.py     # DramaHub Pro: săn phim ngắn, phân vai F0, Poster 3D, cắt tập & đăng loạt
│   └── ai_creator/            # Động cơ Veo 3, Muse, Kling, Nữ nhảy FLUX & Nữ MC
├── static/
│   ├── index.html             # Giao diện 9 Phòng NovaCut AI Studio
│   ├── style.css              # Thiết kế Dark Glassmorphism hiện đại
│   └── app.js                 # Canvas kéo thả, Live Preview & Undo không giới hạn
├── requirements.txt
├── run.sh
└── push-to-github.sh
```
