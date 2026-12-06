# 🎬 AI Video Super Studio 5.0 (All-in-One)

Siêu tổ hợp sản xuất, tải, biên tập, dịch thuật, tạo video AI và phát sóng tự động đa nền tảng chạy trực tiếp trên máy Mac / Linux:

## 🌟 6 Phân Khu Chức Năng Chính

1. **⬇️ Tải Video & Nhạc Chất Lượng Cao Đa Nền Tảng (`1800+ Sites & Web Sniffer`)**
   - Tải **YouTube 4K 2160p / 2K / 1080p60**, **TikTok & Douyin Full HD Không Logo**, **Bilibili**, **Facebook, Instagram, X/Twitter, Threads, Vimeo** và **tự động quét mã HTML bắt luồng `.m3u8` / `.mp4` trên mọi trang Web bất kỳ**.
   - Hỗ trợ cắt đoạn nhanh theo mốc giây, xuất riêng nhạc `MP3 320kbps` / `WAV Lossless`, mượn Cookie trình duyệt và **tự động lưu tệp thật vào thư mục trên máy**.

2. **🌐 Phiên Dịch, Lồng Tiếng Đa Giọng & Sub Đa Ngôn Ngữ (`15 → 12 Ngôn Ngữ`)**
   - Nhận diện giọng nói **Whisper + Silero VAD** chống nhiễu nhạc nền.
   - Dịch và lồng tiếng sang **12 ngôn ngữ** (Tiếng Việt, Anh, Thái, Tây Ban Nha, Trung, Nhật, Hàn, Pháp, Đức, Nga, Indonesia, Bồ Đào Nha) kèm xuất trọn bộ `.SRT` đa ngôn ngữ cùng lúc.
   - **Tự nhận diện giọng Nam / Nữ theo tần số âm thanh gốc (`F0`)**, **Tách lọc giọng gốc giữ nhạc nền (`Vocal Isolation`)**, **Làm mờ che sub cứng gốc**, chuyển khung `9:16` TikTok và tự viết tiêu đề/hashtag đăng bài.

3. **✂️ Edit Video Pro • Kéo Chuột Xoá Watermark & Thay Logo Nguồn**
   - Kéo chuột khoanh trực tiếp trên mặt video để xoá tới 6 vùng watermark/nguồn (`FFmpeg delogo` nội suy điểm ảnh, kính mờ `boxblur`, hoặc dải che).
   - Tải ảnh Logo `.PNG` riêng đè thẳng lên vị trí logo cũ, chèn tiêu đề nổi (Hook Banner), cắt gọt, đổi tốc độ `0.5x–2.0x`, cắt viền trên/dưới, xoay/lật gương, chỉnh màu điện ảnh và thay nhạc nền.

4. **🎬 Tạo Video AI (Veo 3 • Muse • Kling • Luma • Wan • Nhân Vật Nữ Nhảy & Nữ MC)**
   - **Đạo diễn AI & Biểu mẫu tạo Prompt**: Tự viết kịch bản phân cảnh đồng nhất nhân vật, phân vai đối thoại và xuất Prompt chuẩn cho Google Veo 3, Tencent Muse, Kling AI, Runway, Sora.
   - **Nhân Vật Nữ Giống Thật Nhảy Theo Nhạc**: 8 mẫu mỹ nhân siêu thực, kho nhạc Vinahouse 136 BPM / EDM / K-Pop hoặc rút nhạc trực tiếp từ link, đảo đa góc máy MV theo từng khuôn nhạc.
   - **Nữ MC / KOL Giống Thật Thuyết Minh** & **Ghép nối liền mạch nhiều clip có sẵn (`xfade`)** + tự tạo ảnh bìa Thumbnail `.JPG`.

5. **📡 Phát Trực Tiếp Liên Tục 24/7 & 🚀 Đăng Tự Động Đa Nền Tảng**
   - Phát Live lặp vô tận `-stream_loop -1` CBR chuẩn 2s GOP đồng thời lên **YouTube Live, Facebook Live, TikTok Live & Custom RTMP** kèm chế độ tự kết nối lại khi rớt mạng.
   - Đăng tự động & hẹn giờ đăng qua **YouTube Data API v3**, **Facebook Graph API**, **TikTok Content Posting API** và **Webhook**.

6. **📂 Kho Tệp Trên Máy (`Output_Files`) & Tích Hợp Finder**
   - Mọi sản phẩm tự động lưu thật vào ổ cứng theo 5 ngăn rõ ràng, hỗ trợ chọn thư mục lưu và mở vị trí tệp trực tiếp ngoài Finder.

---

## 🚀 Cài Đặt & Chạy Nhanh

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
./run.sh
```

Mở trình duyệt tại: **http://127.0.0.1:8765**
