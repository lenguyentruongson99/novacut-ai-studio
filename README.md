# 🎬 NovaCut AI Studio (All-in-One Creator Suite)

Tổ hợp sản xuất, tải, phiên dịch lồng tiếng, đọc kịch bản gắn Sub căn khớp, biên tập khung viền & màu sắc chuyên sâu, tạo phim AI và tiếp sóng Livestream đa nick chạy trên máy tính qua trình duyệt.

---

> **Phiên bản hiện tại: `v11.0.0` — DramaHub Pro** (9 phòng chức năng, phím tắt `Alt+1..9`).

## Làm hoạt hình What If 3D

Mở **Tạo phim AI → What If 3D**, chọn một chủ đề và bấm **Xuất phim**. Có kịch bản, lời kể và phụ đề tiếng Việt, Đức, Anh, Thái, Tây Ban Nha và Pháp. Bấm **Tạo ảnh bìa** để tải 6 bản JPG của một chủ đề mẫu, hoặc **Xem các cảnh** để duyệt trước khi dựng. NovaCut dựng nhân vật, đạo cụ và máy quay bằng CPU, có thể xuất cả cảnh động GLB để chỉnh trong Blender. Xem [hướng dẫn, cách dùng Claude và giới hạn](WHATIF-3D.md).

## Tải về và mở NovaCut

1. Trên [GitHub](https://github.com/lenguyentruongson99/novacut-ai-studio), chọn **Code → Download ZIP**. Giải nén **toàn bộ** vào thư mục có quyền ghi. Trên Windows, nên dùng đường dẫn ngắn như `C:\NovaCut`. Đừng mở tệp chạy ngay bên trong ZIP.
2. Mở tệp tương ứng trong bảng. Lần đầu cần mạng để tải Python 3.12 nếu thiếu, thư viện, Node.js và bộ FFmpeg. Chừa vài GB trống cho phần mềm, thêm dung lượng cho video và mô hình. Không cần cài Git nếu dùng ZIP.
3. Giữ cửa sổ lệnh mở. Khi máy chủ sẵn sàng, trình duyệt sẽ mở NovaCut. Nếu trình duyệt không tự mở, dùng địa chỉ hiện trong cửa sổ lệnh. Nhấn **Ctrl+C** để dừng sau khi lưu công việc.

| Hệ điều hành mục tiêu | Cách mở |
|---|---|
| Windows 10 hoặc 11 x64 | Nhấp đúp **Mo_NovaCut_AI_Studio.bat**. Trình cài dùng Windows PowerShell và không cần đổi chính sách chạy script. |
| macOS Apple Silicon hoặc Intel | Nhấp đúp **Mo_NovaCut_AI_Studio.command** hoặc mở Terminal ở thư mục dự án và chạy `bash run.sh`. |
| Linux x64 có glibc | Chạy `bash run.sh`. Cần Bash, curl hoặc wget, tar và sha256sum. Nên cài DejaVu Sans hoặc Noto Sans để hiển thị tiếng Việt. |

Bản này nhắm tới máy tính 64-bit. Chưa xác nhận Windows 7/8/8.1, Windows 32-bit, Windows ARM hoặc mọi cấu hình GPU. Trên Linux, hộp chọn tệp cần Zenity, KDialog hoặc Tk. Khi không mở được hộp thoại, hãy chọn video bằng trình duyệt và nhập đường dẫn thư mục lưu.

**Phạm vi cài đặt.** Bạn có thể mở giao diện và dùng các công cụ dựng video trên máy mà không cần khóa AI. Chế độ Muse tự động cần Gateway. Chế độ tài khoản web chỉ cần đăng nhập trên trang của dịch vụ để tạo và tải clip. Mô hình giọng nói, Whisper và các công cụ bổ sung tải khi cần. Dịch vụ bên ngoài có thể yêu cầu mạng, hạn mức hoặc phí. Nhận dạng bằng MLX chỉ dành cho Apple Silicon và quét chữ bằng Apple Vision cần macOS. Các máy khác dùng Faster-Whisper để nhận dạng lời nói. CapCut trên Windows và Linux nhận gói ZIP để chuyển thủ công, không tự đưa bản nháp vào ứng dụng.

**Dữ liệu cá nhân.** Video xuất mặc định ở `Output_Files`. Giữ riêng `.env`, `workspace`, `.runtime` và thư mục thành phẩm. Khi cập nhật hãy sao lưu dự án, không chép môi trường `.venv` giữa các máy. Chỉ chạy NovaCut trên máy cá nhân tin cậy. Địa chỉ máy chủ mặc định là `127.0.0.1`.

## Làm phim từ một ý tưởng

Mở **Tạo phim AI → Từ ý tưởng**. Bấm logo NovaCut để về đây từ bất kỳ phòng nào. Các phòng còn lại nằm trong **Công cụ**.

### Chọn thời lượng và nối cảnh

Trong **Thời lượng phim**, chọn **30 giây**, **1 phút**, **2 phút** hoặc **3 phút**. NovaCut chia kịch bản thành 6, 12, 24 hoặc 36 cảnh tương ứng, mỗi cảnh dài 5 giây trên phim hoàn chỉnh. Chọn **Tự chỉnh** nếu muốn tự đặt số cảnh và thời lượng từng cảnh.

Khi viết kịch bản, hãy mô tả rõ ngoại hình, trang phục, địa điểm và mục tiêu của nhân vật. NovaCut dùng đoạn kết của cảnh trước để viết phần mở đầu cảnh sau. Bạn có thể xem và sửa lại kịch bản trước khi tạo video.

Với bốn mốc thời lượng có sẵn, **Muse Pool · API** và **Veo 3.1 · API có phí** chạy từng cảnh theo thứ tự. NovaCut gửi khung hình cuối làm ảnh mở đầu cho cảnh kế tiếp. Nếu một cảnh lỗi hoặc thiếu thời lượng, hãy kiểm tra trạng thái bên dịch vụ trước khi bấm thử lại để tránh mất thêm lượt. Hình ảnh do AI tạo vẫn có thể thay đổi giữa các cảnh.

Muse nhận yêu cầu 5 giây mỗi cảnh. Với Veo, NovaCut yêu cầu 6 giây mỗi cảnh rồi điều chỉnh tốc độ để giữ trọn chuyển động trong 5 giây. Ví dụ, phim 3 phút cần 36 clip Veo, tương đương 216 giây tạo video trước khi ghép. Kiểm tra hạn mức hoặc chi phí trước khi xác nhận.

### Dùng tài khoản Muse hoặc Google Flow mà không cần API video

**Gửi cảnh từ NovaCut sau khi đăng nhập.** Nếu dùng Chrome hoặc Edge trên máy tính, bạn có thể [cài tiện ích đi kèm](browser_bridge/README.md). Mở trang quản lý tiện ích, bật chế độ nhà phát triển và chọn **Tải tiện ích đã giải nén** với thư mục `browser_bridge`. Tải lại cả hai tab. Làm bước 1 và 2 bên dưới rồi mở dự án, chọn chế độ video và kiểm tra chi phí trên trang dịch vụ. Quay lại NovaCut, chọn cảnh, bấm **Tạo video cho cảnh này** và xác nhận. Dùng **Kiểm tra video** để tìm kết quả. Vẫn cần tải clip và nhập vào NovaCut trước khi ghép. Tiện ích đang thử nghiệm, tùy giao diện trang và quyền tài khoản. Nếu không nhận ra nút hoặc ô nhập, kiểm tra lịch sử tạo trên trang dịch vụ rồi dùng cách thủ công dưới đây.

1. Chọn **Muse · Tài khoản web** hoặc **Veo · Google Flow trên web** ở **Cách dựng**. Bấm **Viết kịch bản cho Muse** hoặc **Viết kịch bản cho Google Flow**. Nếu đã có kịch bản, mở lại và chọn **Dùng tài khoản web**.
2. Bấm **Đăng nhập Muse** hoặc **Đăng nhập Google Flow**. Đăng nhập tại [Muse](https://muse.ai/) hoặc [Google Flow](https://flow.google.com/) trong trình duyệt. Phiên đăng nhập ở lại trên trang của dịch vụ. NovaCut không yêu cầu mật khẩu hay cookie.
3. Chọn cảnh, bấm **Sao chép mô tả**, dán trên trang vừa mở rồi tự tạo và tải clip về. Tính năng tạo video và số lượt dùng tùy tài khoản. Sau khi **Nhập clip** vào NovaCut, bấm **Tải ảnh cuối để tạo cảnh tiếp** và dùng ảnh này làm khung đầu trên trang tạo video nếu có hỗ trợ.
4. Nếu đã có nhiều clip, đặt tên theo thứ tự như `01.mp4`, `02.mp4` rồi chọn **Nhập nhiều cảnh**. NovaCut xếp theo tên tệp từ cảnh đang chọn. **Chia một video dài** chia đều video thành toàn bộ số cảnh của kịch bản, phù hợp với video đã chia nhịp đều. NovaCut lưu clip trên máy theo kịch bản.
5. Xem trước các cảnh rồi bấm **Ghép và xuất phim**. Tải MP4 và phụ đề khi hoàn tất. Chọn **Viết trên máy** nếu muốn dùng kịch bản có sẵn. Các giọng Microsoft Edge cần Internet.

NovaCut nhận MP4 hoặc MOV, tối đa 512 MiB cho mỗi clip và 2 GiB cho một video cần chia. Với bốn mốc thời lượng có sẵn, mỗi cảnh nhập phải dài từ 2,5 đến 120 giây. Nên dùng clip gần 5 giây và cùng tỉ lệ khung hình để chuyển động tự nhiên.

### Podcast đa ngôn ngữ từ 30 giây đến 90 phút

Vào **Tạo phim AI → Podcast** để làm video luyện nghe với hai giọng đọc, tranh minh họa theo chương, chữ trên màn hình và khoảng nghỉ cho người nghe nhắc lại.

1. **Thử trước** với *Chuyến tàu cuối*, B1, 10 phút 30 giây. Bấm **Viết kịch bản** để xem bốn chương, 96 lượt thoại của Mara và Jonas. Mẫu có các bản cắt 30 giây, 1, 2, 3, 5 và 10 phút. Lời Đức, Việt, Anh cùng tiêu đề mẫu ở mười ngôn ngữ có sẵn trên máy.
2. **Viết tập riêng** bằng cách nhập ý tưởng hoặc mở **Gợi ý tập mới** để chọn trong 571 gợi ý theo chủ đề, trình độ A1–C1 và thời lượng. Đây là các đề bài, nhiều đề cùng tình huống với diễn biến khác nhau. Chọn Ollama đã cài hoặc kết nối AI đám mây. Mô hình viết theo chương và nhận tóm tắt, hai vai cùng các câu cuối của chương trước. AI đám mây có thể tính phí cho từng chương. Bạn cũng có thể chọn **Tự nhập kịch bản**, nhập mỗi dòng một lượt thoại hoặc mở tệp JSON đã lưu.
3. **Minh họa và tiêu đề** dùng bốn tranh ở ga tàu nếu chưa chọn ảnh. Với câu chuyện khác, thêm tối đa tám ảnh tĩnh của bạn, ảnh đầu làm bìa. Chọn ngôn ngữ ảnh bìa độc lập với video, chỉnh từng tiêu đề nếu muốn rồi tạo JPG 1280 × 720. NovaCut tự bố trí chữ, không tự vẽ tranh mới cho mỗi ý tưởng.
4. **Xuất bản** bằng cách chọn tiếng Đức, Việt, Anh, Pháp, Tây Ban Nha, Ý, Bồ Đào Nha, Nhật, Hàn hoặc Trung. Có thể tắt dòng phụ đề thứ hai. Khi đảo tiếng đọc thành ngôn ngữ phụ đề, tiếng gốc chuyển xuống dòng hai. Mỗi bản gồm JPG, JSON, SRT và MP4 H.264/AAC 720p. Tải kết quả ở **Lịch sử podcast** hoặc tìm thư mục `Podcast_…` trong thư mục video đã chỉnh sửa.

#### Chọn giọng, nhịp đọc và ảnh bìa

- **Hội thoại tự nhiên** điều chỉnh khoảng nghỉ theo lượt nói và giữ nhịp chuyển vai. Bật **Theo nhịp thoại · chỉ đọc một lượt** nếu muốn nghe như một cuộc trò chuyện. Thời lượng video lúc đó phụ thuộc vào lời đọc. Để giữ số phút đã chọn, bỏ dấu tích. Nếu đủ thời gian, tập sẽ phát lại để luyện tập. **Luyện nhắc lại** giữ cách đọc chậm và khoảng nghỉ của phiên bản trước.
- **Nghe thử giọng** đọc tối đa bốn lượt đầu bằng ngôn ngữ đã chọn. NovaCut lưu bản thu cục bộ và dùng lại các câu phù hợp khi xuất video. Nếu đã đổi lời, giọng, chế độ hoặc cấp độ, hãy nghe thử lại. Video có thể điều chỉnh nhẹ tốc độ khi cần khớp thời lượng.
- **Edge** là giọng mặc định. Cần Internet để gửi lời thoại đến Microsoft. Để dùng hai giọng tiếng Việt ngoại tuyến, chọn **Việt** trong nhóm video, bật **Đọc tiếng Việt trên máy** rồi bấm **Mở thiết lập VieNeu Turbo**. Nếu đã có Turbo, đóng hộp thoại và nghe thử. Nếu chưa có, chọn **Cài Turbo cho Podcast** và xác nhận tải VieNeu v3 Turbo cùng bộ giải mã MOSS. Đợi cài xong rồi chọn **Tiếng Việt** ở **Nghe thử bằng**. Chế độ **Luyện nhắc lại** cần cài thêm **Piper** với giọng nữ VAIS1000.
- **Diễn cảm bằng OpenAI** là lựa chọn có phí, mặc định tắt. Dùng khóa API OpenAI trực tiếp trong **Kết nối AI** với quyền Realtime. Sau khi xác nhận, lời thoại cần thu được gửi tới OpenAI để tạo giọng AI Marin và Cedar. Cả nghe thử và xuất phim đều có thể tính phí. Nếu lời đọc trả về khác chữ, NovaCut dừng để bạn kiểm tra. Nên viết số bằng chữ. Mỗi lần chọn chế độ này đều cần xác nhận, kể cả khi mở lại lịch sử. Khi xuất bản hãy cho người nghe biết đây là giọng AI.
- **Minh họa · Chữ xanh viền trắng** dùng ảnh toàn khung, huy hiệu cấp độ tròn bên trái và tiêu đề ở dưới. **Cổ điển** giữ nền tối với chữ trắng, vàng ở bên trái. Chọn ảnh đầu trong danh sách để đổi tranh bìa. Tiêu đề ngắn giúp người xem đọc rõ trên điện thoại. Kiểu minh họa dùng phông Montserrat kèm [giấy phép OFL](app/ai_creator/Montserrat-OFL.txt).

Khi thiếu bản dịch, NovaCut gửi phần cần dịch đến Google Translate. Khi bị giới hạn dịch, thử lại sau hoặc tự điền bản dịch và tiêu đề. Máy cần phông chữ tương ứng cho tiếng Nhật, Trung, Hàn. Nếu thu âm bị gián đoạn, mở tập trong lịch sử và xuất lại để dùng các câu đã thu.

### Hoạt hình tiếng Đức có phụ đề Đức – Việt

1. Nhập ý tưởng, chẳng hạn “Gọi món ở quán cà phê”. Trong **Hoạt hình tiếng Đức**, chọn **A1**, **A2**, **B1**, **B2** hoặc **C1**.
2. Giữ **Hoạt hình 2D trên máy** rồi bấm **Tạo hoạt hình tiếng Đức** theo trình độ đã chọn. NovaCut chia cảnh, phân vai nữ Katja và nam Conrad, tạo giọng Đức qua Microsoft Edge, dựng chuyển động theo lời và chèn hai dòng phụ đề. Cần Internet để gửi lời thoại đến Microsoft Edge và nhận âm thanh.
3. Xem kết quả ngay dưới ô ý tưởng. Chọn **Tải MP4** hoặc **Tải phụ đề Đức – Việt .srt**. Ở chế độ **Tự chỉnh**, phim 2D tự rút ngắn mỗi cảnh theo câu nói. Thời gian trong SRT xuất cùng phim khớp với bản dựng cuối.

**Viết trên máy** có 9 chủ đề ở 5 trình độ. Bạn có thể chọn làm quen, gọi món ở quán cà phê, đi siêu thị, hỏi đường, bị lạc ở Berlin, mua vé tàu, đặt phòng khách sạn, thuê nhà hoặc phỏng vấn xin việc. Bốn mốc thời lượng dùng các phiên bản hội thoại từ 6 đến 36 lượt, mỗi cảnh một lượt. Với **Tự chỉnh**, dùng mẫu ngắn 2–6 lượt và đặt **Giây mỗi cảnh** từ 4 trở lên.

**Ý tưởng riêng** cần mô hình viết kịch bản. Trong **Cách viết**, chọn Ollama đã cài mô hình hỗ trợ tiếng Đức và tiếng Việt hoặc dịch vụ AI đã kết nối. Bạn có thể bấm **Viết kịch bản trước**, sửa từng câu thoại và bản dịch, lưu cảnh rồi bấm **Tạo phim từ kịch bản này**.

**Hoạt hình 2D trên máy** dùng hai nhân vật và các bối cảnh có sẵn, không cần Muse hay Google Cloud. Muốn NovaCut tự tạo hình ảnh qua dịch vụ, chọn **Muse Pool · API** hoặc **Veo 3.1 · API có phí**. Muse dùng hạn mức ở Gateway. Veo tính phí trên dự án Google Cloud đã chọn.

### Làm phim và tạo video theo lô bằng Google Veo 3.1

Bạn có thể chọn Veo cho phim thường và hoạt hình tiếng Đức. Chế độ API tự động dùng Google Cloud ở vùng `us-central1`. Chuẩn bị dự án có thanh toán, bật Vertex AI API (`aiplatform.googleapis.com`) và dùng tài khoản có quyền tạo video. Xem [hướng dẫn của Google](https://docs.cloud.google.com/gemini/platform/models/video/generate-videos-from-text) và [bảng giá Veo](https://cloud.google.com/model-garden/pricing#veo) trước khi chạy.

1. Cài [Google Cloud CLI](https://cloud.google.com/sdk/docs/install), chạy `gcloud auth login` rồi mở lại NovaCut. Nếu không cài CLI, bạn có thể nhập mã truy cập OAuth 2.0 ngắn hạn của Google Cloud cho phiên hiện tại. Giữ riêng mã này. Khóa Gemini API và khóa Muse không dùng được cho Veo.
2. Mở **Tạo phim AI → Từ ý tưởng**. Chọn **Veo 3.1 · API có phí** tại **Cách dựng** rồi mở **Cài đặt Veo 3.1**. Nhập **Project ID**, chọn **Fast** hoặc **Standard** và số video chạy cùng lúc từ 1 đến 4. Lần đầu nên chọn 1. Có thể điền sẵn mã dự án bằng biến `NOVACUT_VEO_PROJECT` trong `.env`. Nếu đã đăng nhập bằng CLI, để trống ô mã truy cập.
3. Bấm **Kiểm tra cấu hình**. Bước này kiểm tra thông tin cục bộ hoặc lấy mã từ CLI, không tạo video. Quyền dùng mô hình, hạn mức và thanh toán do Google Cloud kiểm tra khi nhận yêu cầu thật.
4. Nhập ý tưởng và chọn thời lượng phim hoặc **Tự chỉnh** với **4, 6 hoặc 8 giây mỗi cảnh**, khung dọc **9:16** hoặc ngang **16:9**. Nếu học tiếng Đức, chọn trình độ trước rồi chọn lại Veo trong **Cách dựng** của chế độ tiếng Đức. Có thể xem và sửa kịch bản trước. Kiểm tra dự án, số cảnh và tổng thời lượng trên hộp xác nhận phí trước khi gửi.
5. Để tạo nhiều video từ danh sách mô tả, mở **Tạo phim AI → Muse & Veo 3.1**, chọn **Dịch vụ → Google Veo 3.1**, mỗi dòng một prompt. Tải từng MP4 từ lịch sử. Chọn một bản mỗi cảnh để ghép phim theo đúng thứ tự. Các công cụ kể chuyện, nhảy tiêu chuẩn, nấu ăn và MC cũng dùng chung phần cài đặt Veo.

**Âm thanh và dữ liệu.** NovaCut yêu cầu hình 720p không có tiếng gốc. Muốn có giọng đọc và phụ đề, dùng **Từ ý tưởng**. Prompt hình ảnh có dấu tiếng Việt được dịch sang tiếng Anh bằng Google Translate trước khi gửi đến Google Cloud. Có thể nhập trực tiếp prompt tiếng Anh. Công cụ dùng ảnh mở đầu cũng gửi ảnh đã chọn cho Google Cloud. Giọng lồng tiếng được tạo ở bước ghép, riêng với Veo.

**Khi gián đoạn.** Tạm dừng sẽ ngừng gửi các cảnh mới. Các cảnh đã gửi có thể vẫn phát sinh phí. Khi mở lại phim hoặc lô, chọn đúng Project ID, cấp lại mã nếu cần và bấm **Tiếp tục**. NovaCut dùng mã tác vụ đã lưu để kiểm tra kết quả. Nếu mất mạng đúng lúc gửi và không nhận được mã tác vụ, hãy kiểm tra dự án trước khi bấm **Thử lại**, vì tạo lại có thể tính thêm phí. Khi đã tải đủ cảnh, ghép lại phim dùng các tệp trên máy.

### Tạo phim tự động qua Muse

1. Lần đầu, thêm các tài khoản của bạn vào Muse Gateway. Trong **Cài đặt Muse**, kiểm tra địa chỉ Gateway, khóa API nếu cần, mô hình và số video chạy đồng thời. Có thể đặt `MUSE_GATEWAY_URL` và `MUSE_GATEWAY_API_KEY` trong `.env` để dùng cho những lần sau.
2. Nhập ý tưởng, chẳng hạn “Một chú mèo vàng đeo khăn đỏ đi tìm chiếc chuông bạc trong khu chợ đêm Hội An”. Nếu đã có dàn ý, viết từng hành động trên một dòng. Mặc định là 6 cảnh dọc × 8 giây, tổng dự kiến 48 giây. Bạn có thể chọn từ 1 đến 1.000 cảnh, chỉnh thời lượng, khung hình và đặc điểm của nhân vật.
3. Bấm **Tạo phim tự động** một lần. NovaCut gợi ý người xem và mục đích, viết phần mở đầu trong 3 giây đầu, rồi tạo prompt nối cảnh. Mỗi cảnh gửi đi dùng hạn mức Muse cho một video. Khi đã tải đủ, NovaCut lồng tiếng, căn phụ đề, ghép theo thứ tự kịch bản và kiểm tra hình, âm thanh, thời lượng trước khi lưu vào **Kho tệp**.
4. Xem phim hoặc tải MP4 ngay dưới ô ý tưởng. Mở **Người xem, mục đích và mở đầu** để sao chép một trong 3 caption cho Facebook và TikTok. NovaCut không tự đăng bài.

**Tuỳ chỉnh nội dung, hình ảnh và giọng đọc** cho phép đặt người xem và mục đích cụ thể, khóa nhân vật, bối cảnh, phong cách, chọn giọng và bật hoặc tắt phụ đề. Mặc định giọng Hoài My đọc lời dẫn bằng tiếng Việt qua Microsoft Edge, cần Internet và gửi phần lời dẫn đến dịch vụ này. Khi đọc, NovaCut hạ âm thanh gốc, sau đó đưa âm lượng trở về mức ban đầu. Chọn **Giữ tiếng gốc** để bỏ lồng tiếng. Bạn vẫn có thể bật phụ đề riêng.

Phụ đề trên phim và bản **SRT** đi kèm dùng thời lượng từng cảnh sau khi ghép. Khi có giọng đọc, NovaCut căn từng cụm từ theo thời lượng lời đọc và khoảng ngắt. Bản SRT trong trình sửa kịch bản trước khi chạy Muse dùng thời lượng dự kiến. Ở bước gửi lô, NovaCut lưu một bản lời dẫn đi cùng các cảnh để việc sửa kịch bản sau này không làm lệch lời đọc của phim đang chạy.

Bạn có thể đóng tab trong lúc chạy. Giữ máy, NovaCut và Gateway hoạt động. **Tạm dừng** ngừng gửi thêm cảnh và chờ phần đang xử lý. Mở lại **Từ ý tưởng** để xem tiến độ. Sau khi khởi động lại NovaCut, bấm **Tiếp tục** để xử lý phần còn lại. Nếu đã nhập khóa trực tiếp ở Muse Pool, bạn cần nhập lại khi mở phiên mới.

**Thử lại cảnh lỗi** xử lý cảnh lỗi, cảnh thiếu thời lượng và các cảnh đang chờ nối tiếp. Thao tác này có thể dùng thêm hạn mức. Nếu đã tải đủ cảnh và chỉ gặp lỗi khi ghép, đổi giọng, chọn giữ tiếng gốc hoặc tắt phụ đề rồi bấm **Ghép lại phim**. Thao tác này không dùng thêm lượt Muse. Nếu giọng đọc quá dài, NovaCut báo cảnh cần kiểm tra để tránh cắt mất lời.

### Tùy chọn chạy trên máy

- **Viết trên máy** dùng mẫu và dàn ý, không cần cài mô hình. Nếu đã có Ollama, mở **Công cụ GitHub → Ollama** để chọn mô hình đã tải. Lựa chọn lưu tại `workspace/ollama_model.txt` và được ưu tiên hơn `NOVACUT_OLLAMA_MODEL` trong `.env`. NovaCut gọi `127.0.0.1:11434/api/chat`. Chọn mô hình có thể trả về JSON tiếng Việt.
- **Linh** dùng giọng tiếng Việt của macOS. NovaCut thử tạo một câu ngắn trên máy trước khi gửi cảnh. Nếu macOS chưa cài giọng hoặc không tạo được âm thanh, hãy chọn giọng khác.
- **VieNeu-TTS** có hai lựa chọn cài đặt trong **Công cụ GitHub**. Nút **Cài đặt** ở mục **Thiết lập và mã nguồn** tải v3 Nano cho lời dẫn phim. Nút **Cài Turbo cho Podcast** tải riêng v3 Turbo và bộ giải mã MOSS. Gói tùy chọn này cần Internet và dung lượng ổ đĩa, giữ nguyên bản Nano đang có. Nếu máy đã có bản Turbo tương thích, NovaCut có thể dùng lại bản đó.
- **Piper** đọc bằng giọng tiếng Việt `vi_VN-vais1000-medium` trên máy. Với bản cài riêng, cần tệp `.onnx` và `.onnx.json` cùng tên. Giọng cục bộ không tự chuyển sang nhà cung cấp trực tuyến nếu gặp lỗi.
- Chỉ chế độ **Muse Pool · API** cần Muse Gateway. Khi chọn giọng Microsoft Edge hoặc dịch vụ AI trực tuyến, dữ liệu tương ứng được gửi đến nhà cung cấp đã chọn.

### Công cụ GitHub

Mở **Tạo phim AI → Từ ý tưởng → Công cụ GitHub**. Dấu xanh cho biết NovaCut đã nhận diện chương trình hoặc dịch vụ cần dùng. Mở **Thiết lập** trên từng mục để xem hướng dẫn, cài gói còn thiếu hoặc khởi động dịch vụ. Bấm **Kiểm tra lại** sau khi thiết lập. Chỉ cài những công cụ cần cho công việc của bạn. Việc tải mô hình có thể cần nhiều GB và kết nối Internet.

| Công cụ | Dùng trong NovaCut | Cần chuẩn bị |
| --- | --- | --- |
| [Ollama](https://github.com/ollama/ollama) | Chọn mô hình viết kịch bản và prompt | Ứng dụng Ollama và mô hình cục bộ hỗ trợ JSON ở cổng 11434 |
| [Open WebUI](https://github.com/open-webui/open-webui) | Mở cuộc trò chuyện riêng để lên ý tưởng, chép ý tưởng về NovaCut | Cài và mở ở cổng 8081 |
| [ComfyUI](https://github.com/Comfy-Org/ComfyUI) | Viết mô tả và tạo ảnh | Cổng 8188 và checkpoint SD 1.5 hoặc SDXL dạng `.safetensors` trong `models/checkpoints` của ComfyUI |
| [IOPaint](https://github.com/Sanster/IOPaint) | Tô vùng cần xóa hoặc chọn ảnh mặt nạ | Cổng 8089 và mô hình LaMa |
| [Upscayl](https://github.com/upscayl/upscayl) | Phóng to ảnh 2× hoặc 4× | GPU hỗ trợ Vulkan. Bản đi kèm dành cho Windows x64, Linux x64 và macOS từ 12.7 |
| [Faster-Whisper](https://github.com/SYSTRAN/faster-whisper) | Nhận dạng lời thoại và tạo phụ đề | Đi kèm NovaCut, tải mô hình khi cần |
| [VieNeu-TTS](https://github.com/pnnbao97/VieNeu-TTS) | Đọc lời dẫn phim và hội thoại Podcast tiếng Việt | Chọn **Cài Turbo cho Podcast** khi cần hai giọng trên máy |
| [Piper](https://github.com/rhasspy/piper) | Đọc tiếng Việt bằng ONNX | Trình cài dùng [gói đang được duy trì](https://github.com/OHF-Voice/piper1-gpl) |
| [Remotion](https://github.com/remotion-dev/remotion) | Dựng MP4 xem trước bằng chữ chuyển động, không có âm thanh | Node.js, npm và kịch bản đủ cảnh. Có thể dùng **Chỉ tạo prompt** trước |
| [MoneyPrinterTurbo](https://github.com/harry0703/MoneyPrinterTurbo) | Dựng một video từ chủ đề với tư liệu Pexels, giọng Việt và phụ đề | API ở cổng 8080, cấu hình AI và khóa Pexels trong `config.toml` |
| [Auto-Editor](https://github.com/WyattBlue/auto-editor) | Mở trình sửa video và cắt khoảng lặng | Video có lời thoại hoặc âm thanh |

**Mã nguồn và cài đặt.** Tệp ZIP của 11 dự án nằm trong `.runtime/github/sources`. Danh sách phiên bản nằm trong `app/ai_creator/github_sources.json`. Nếu chuyển sang máy mới, bấm **Tải toàn bộ mã nguồn** để tải lại những kho còn thiếu. Tải ZIP không tự cài hoặc chạy mã. Các môi trường riêng nằm ở `.runtime/github/<tên công cụ>` và không được đưa vào Git. Xem giấy phép riêng của mỗi dự án và từng mô hình trước khi phân phối hoặc sử dụng thương mại.

**Dịch vụ trên máy.** NovaCut mở dịch vụ theo yêu cầu qua địa chỉ `127.0.0.1`. Dịch vụ do NovaCut khởi động sẽ dừng khi thoát máy chủ NovaCut. Dịch vụ bạn tự mở vẫn chạy. Cài ComfyUI và MoneyPrinterTurbo từ nút trong giao diện hoặc khai báo thư mục có `.venv` trong `.env`. Với bản cài do NovaCut quản lý, đặt checkpoint trong `.runtime/github/comfyui/models/checkpoints` và sửa cấu hình ở `.runtime/github/moneyprinter/config.toml`.

**MoneyPrinterTurbo** dùng dịch vụ AI, tư liệu và đọc tiếng trực tuyến đã cấu hình, có thể tính phí. Giữ `upload_post_auto_upload = false` trong mục `[app]` rồi khởi động lại dịch vụ sau khi sửa. NovaCut kiểm tra tệp cấu hình này trước khi gửi ý tưởng. Bản xem trước Remotion và video MoneyPrinterTurbo được lưu trong Kho tệp. Cả hai chạy riêng với lô Muse, không tự khởi chạy khi bạn bấm **Tạo phim tự động**.

### Xem và sửa prompt trước khi chạy

Chọn **Chỉ tạo prompt** để viết kịch bản mà chưa gửi cảnh cho Muse. **Viết trên máy** dùng dàn ý và mẫu có sẵn. Với cốt truyện dài, nên thêm các mốc truyện hoặc kết nối AI rồi chọn Gemini, OpenAI, DeepSeek hay Groq trong **Cách viết**. Chế độ AI gửi nội dung tới nhà cung cấp đã chọn, có thể tính phí và lưu sau mỗi nhóm tối đa 8 cảnh.

Chọn cảnh để sửa hành động, góc máy, lời dẫn và khung cuối. **Lưu cảnh** cập nhật mô tả mở đầu của cảnh tiếp theo. Có thể sao chép, tải TXT (một prompt mỗi dòng), hoặc tải SRT theo thời lượng dự kiến. Khi chuyển prompt thủ công sang Muse, lời dẫn được lưu riêng. Nút **Tạo phim tự động** mới lồng tiếng và chèn phụ đề theo tùy chọn đã chọn.

Bấm **Chuyển sang Muse** rồi xác nhận tạo lô. Khi mọi cảnh đã tải đủ, chọn **Ghép các cảnh thành phim** ở Muse Pool. Các lô nhiều bản mỗi cảnh hoặc lô cũ thiếu thông tin cần chọn clip trong phòng **Cắt ghép**.

**Kịch bản đã lưu** cho phép mở lại, viết tiếp sau khi tạm dừng hoặc bắt đầu **tập tiếp theo** từ mô tả khung cuối. Kịch bản và lời dẫn nằm trong `workspace/film_plans.sqlite3`. Xóa kịch bản không xóa lô Muse hay video đã tạo.

Tính liên tục dựa vào mô tả nhân vật, bối cảnh và điểm nối giữa các prompt. Mỗi clip Muse được tạo riêng. Hãy xem thử vài cảnh trước khi chạy lô lớn vì khuôn mặt, chuyển động và thời lượng thực tế có thể thay đổi.

## 🌟 9 Phòng Chức Năng Tích Hợp

### 1. ⬇️ Tải Video & Nhạc Chất Lượng Cao Đa Nền Tảng (`4K / 2K / 1080p60`)
- Tải video **YouTube (`4K 2160p / 2K / 1080p60`)**, **TikTok & Douyin Full HD không logo**, **Bilibili**, **Facebook, Instagram, X/Twitter** và tự bắt luồng `.m3u8` / `.mp4` trên mọi trang Web.
- Tự động chuẩn hoá sang định dạng quốc dân **`H.264 (avc1) + AAC + faststart`** xem mượt trên mọi thiết bị, hỗ trợ cắt đoạn nhanh theo giây, xuất riêng `.MP3 320kbps` / `.WAV Lossless` và mượn Cookie trình duyệt.

### 2. 🌐 Phiên Dịch Ngữ Cảnh Điện Ảnh, Bắt Chữ Sub Gốc Trên Hình & Giọng Đọc Cảm Xúc Nhấn Nhá (`27 → 26 Ngôn Ngữ`)
- **Chống Sai Chính Tả 4 Lớp Cho Cả Video Không Có Chữ Lẫn Video Có Sub Cứng (`transcriber.py` + `hardsub_ocr.py`)**:
  1. **Tách Giọng Nói/Hát Sạch + Nhận Dạng Lời Nói Đa Ngữ (`prepare_clean_asr_audio_16k` + `Large-v3 Turbo`)**: Với các video nước ngoài (*Trung, Thái, Tây Ban Nha, Anh, Pháp, Nhật, Hàn...*) không có chữ trên màn hình, hệ thống tự tách dải giọng trung tâm khỏi nhạc nền stereo + khử nhiễu `noisereduce`, khóa trước ngôn ngữ trên 4 phân đoạn thoại thật (`detect_language`), bơm ngữ cảnh chính tả bản xứ (`INITIAL_PROMPTS_BY_LANG`) và chạy **Pass 3 Quét Khoảng Trống Không Bỏ Sót Câu (`_recover_missed_speech_gaps`)** trên mô hình **Faster-Whisper `🔥 Large-v3 Turbo`** đã nạp sẵn trên ổ cứng.
  2. **Quét Chữ Phụ Đề In Sẵn Trên Màn Hình (`Apple Vision Neural Engine`)**: Khi video có chữ in cứng, tự đối chiếu để cải thiện chính tả và dấu câu, kết hợp bộ soát lỗi đồng âm ngữ cảnh & bộ chặn rò chữ ngoại ngữ 100% khi dịch.
  3. **🎙️ Lồng Tiếng Đa Bản Ngôn Ngữ (`output_{lang}.mp4`) & Lồng Tiếng Ngay Theo Đúng Bản Sub (`1 Chạm`)**: Mỗi ngôn ngữ chọn thêm đều có thể xuất thành **Video `.MP4` lồng tiếng giọng bản xứ riêng biệt** (*Tiếng Việt, Anh, Thái, Tây Ban Nha, Pháp, Trung, Đức, Nhật, Hàn...*). Khi bấm chuyển đổi giữa các bản ngôn ngữ trên khung kết quả, cả **Video + Giọng đọc AI + Khung sửa Sub** đều chuyển đồng bộ sang đúng thứ tiếng đó; hoặc chạy **Chỉ Gắn Phụ Đề** để kiểm tra/sửa từng câu rồi bấm **1 chạm Lồng Tiếng theo Sub** (cũng hỗ trợ nạp sẵn tệp `.SRT / .VTT`).
- **🎙️ Giọng Đọc Rõ Chữ Phòng Thu & Tự Khoét Giọng Người Nói Gốc (`dubber.py`)**:
  - **Tự Động Khoét Giọng Gốc Kênh Trung Tâm (`200Hz–4000Hz`) Khi Giọng AI Đọc**: Loại bỏ triệt để hiện tượng 2 giọng nói đè nhau, giữ trọn tiếng động/nhạc nền stereo tự nhiên ở khoảng nghỉ, kết hợp `transient_mode="crisp"` và EQ cắt ồm `280Hz` / tăng rõ chữ `2950Hz`.
  - **Tự Bắt Cảm Xúc Theo Người Nói Gốc**: Đo cường độ âm lượng (`RMS`), ngữ điệu câu hỏi/cảm thán/tâm sự (`?`, `!`, `…`), giữ nhịp thở tự nhiên giữa các vế câu và chọn **5 phong cách diễn cảm** (*Tự động theo người nói, Kể chuyện sâu lắng, Review năng lượng cao, Điện ảnh kịch tính, Tài liệu điềm đạm*).
  - **Master Âm Ấm Phòng Thu (`Pedalboard`) + Tích Hợp Giọng Diễn Thật `Gemini 2.5 Acting Voice` & `OpenAI GPT-4o-mini-TTS`** cùng hơn 60 giọng Neural Nam/Nữ cho **26 ngôn ngữ quốc tế & Đông Nam Á**.
- **Trung Tâm Kết Nối AI (`Google Gemini • OpenAI ChatGPT • DeepSeek • Groq Cloud miễn phí`) + Từ Điển Xưng Hô (`A=B`)**: Lưu API Key cố định 1 lần cho toàn bộ công cụ (kèm nút kiểm tra độ trễ `ms` & trợ lý viết kịch bản/chuẩn hoá sub trực tiếp), tự động kết hợp **Microsoft Bing Neural + Google GTX Đa Câu Ngữ Cảnh (`14` câu/cụm, `0%` lệch dòng)** khi dùng chế độ miễn phí.
- **CapCut Desktop**. NovaCut có thể tạo gói ZIP chứa dự án. Chỉ khi cập nhật được danh sách dự án trên máy thì giao diện mới báo đã thêm vào CapCut. Nên đóng CapCut trước khi xuất nếu muốn cập nhật trực tiếp trên macOS.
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

#### Muse Pool · Tạo tối đa 1.000 video mỗi lô

NovaCut gửi công việc tới một [Muse Gateway](https://github.com/lynbyte/muse-gateway). Gateway quản lý tài khoản và chia việc. Tính năng này nằm ở **Tạo phim AI → Muse & Veo 3.1 → Muse Pool**, độc lập với Tencent Muse Cloud trong phần dựng phim.

1. Chạy Gateway trên máy hỗ trợ theo [hướng dẫn của dự án](https://github.com/lynbyte/muse-gateway/blob/main/npm/README.md). Với NovaCut trên Mac, có thể dùng Gateway trên máy Windows khác qua HTTPS. Dùng `http://127.0.0.1:1412/v1` nếu Gateway đang chạy trên cùng máy.
2. Trên bảng điều khiển Gateway, thêm các tài khoản Muse mà bạn được phép dùng vào cùng một nhóm, chọn chia luân phiên (round-robin) hoặc song song và tạo khóa có quyền dùng `muse-video` hoặc nhóm mô hình Video. Kiểm tra hạn mức và điều khoản của Muse trước khi chạy số lượng lớn.
3. Chọn **Muse Pool** trong tab **Muse & Veo 3.1**, nhập địa chỉ Gateway và khóa, bấm **Kiểm tra kết nối** rồi chọn mô hình. Để lưu cấu hình trên máy, điền `MUSE_GATEWAY_URL` và `MUSE_GATEWAY_API_KEY` trong `.env` ở thư mục dự án hoặc đặt hai biến môi trường này. Khóa nhập trên giao diện chỉ dùng trong phiên xử lý. Sau khi mở lại, nhập lại khóa đã dùng cho lô nếu chưa lưu trong cấu hình.
4. Dán mỗi prompt một dòng, nhập tệp TXT UTF-8 hoặc lấy các cảnh đã tạo từ **Phim liền mạch**. Chọn 1–60 giây, khung hình và số video cho mỗi prompt. Thử 1 video trước. Để tạo 1.000 video, dùng 1.000 dòng × 1 hoặc 100 dòng × 10. Mỗi bản sao là một yêu cầu tạo video mới với cùng prompt.
5. Chọn số video chạy cùng lúc (mặc định 4, tối đa 100) rồi xác nhận tổng số video. Mỗi lần chỉ chạy một lô. Gateway quyết định tài khoản nhận việc. Với 100 tài khoản, số video thực tế trên từng tài khoản tùy tình trạng và hạn mức. **Đã ghi nhận** đếm số mã tài khoản khác nhau Gateway trả về khi tạo xong video trong lô. Kiểm tra tổng số tài khoản sẵn sàng trên bảng điều khiển Gateway.

**Lưu và khôi phục**

- Giữ NovaCut và Gateway đang chạy. Có thể đóng tab trình duyệt. **Tạm dừng gửi mới** vẫn cho các video đang xử lý chạy xong. Sau khi mở lại NovaCut, chọn lô và bấm **Tiếp tục**. Tắt Gateway giữa chừng có thể làm hỏng tác vụ đang chạy.
- MP4 được tải về ngay trong thư mục xuất đã chọn khi bắt đầu lô, mặc định là `Output_Files/03_Video_AI_Veo3_Muse_Dance/Muse_<mã lô>_<số thứ tự>.mp4`. Mở từ lịch sử Muse Pool hoặc Kho tệp. Mục **Thiếu thời lượng** là clip ngắn hơn yêu cầu do Gateway đánh dấu. Mỗi MP4 tối đa 512 MiB. Tool dự phòng 1 GiB ngoài dung lượng tải.
- Nếu gặp lỗi kết nối kéo dài, thiếu dung lượng, lỗi khóa hoặc 5 lỗi liên tiếp, kiểm tra thông báo trước khi tiếp tục. **Thử lại video lỗi** chỉ xử lý mục lỗi. NovaCut dùng lại mã tác vụ hoặc đường dẫn cũ khi tải lỗi. Nếu Muse báo tác vụ bị hủy hoặc thất bại, việc thử lại có thể tốn thêm hạn mức. Gateway chỉ giữ 500 tác vụ đã kết thúc gần nhất và có thể dọn tệp cũ.
- Hàng đợi, prompt và mã tác vụ nằm trong `workspace/muse_pool/queue.sqlite3` trên máy. Giữ lại thư mục này để tiếp tục lô. Khóa API và thông tin đăng nhập Muse không được lưu trong hàng đợi.
- Kiểm thử ngoại tuyến bằng `.venv/bin/python -m unittest discover -s tests -v`. Bộ kiểm thử dùng Gateway giả lập, bao gồm lô 1.000 video với 100 mã tài khoản.

### 7. 📡 Tiếp Sóng Livestream Đa Nick • Live 24/7 • Đăng Kênh & Liên Kết Telegram 2 Chiều
- **Tiếp Sóng Livestream Trực Tiếp (`Live-to-Live Relay` • `yt-dlp` + `Streamlink`)**: Dán link đang phát trên **Facebook Live, TikTok Live, YouTube Live, Bilibili, Twitch, Kick, `.m3u8`...** (hỗ trợ Cookie trình duyệt mở khoá phòng riêng tư) → đẩy thời gian thực sang **1 hoặc nhiều Nick YouTube / Facebook / TikTok / Kênh Telegram (`RTMPS`) của bạn cùng lúc**.
- Xử lý trực tiếp trên sóng: **Che mờ Logo/ID kênh gốc**, **Lật gương chống trùng**, **Đổi khung ngang `16:9` sang dọc `9:16` phủ nền mờ**, **Đè Logo & chữ của nick mình**, **Xem khung hình Live trực tuyến** và **Ghi lưu bản `.MP4` song song**.
- Hỗ trợ **Phát lặp danh sách video 24/7** tự nối lại khi rớt mạng + **Đăng video tự động / hẹn giờ đăng (YouTube • TikTok • Facebook • Telegram)**.
- **✈️ Liên Kết Telegram 2 Chiều (`telegram_hub.py`)**:
  - **Đăng & Hẹn Giờ Lên Kênh / Nhóm Telegram**: Đính nút bấm CTA, hỗ trợ **🔍 Tự dò Chat ID** và **tự động nén mượt `< 48MB`** cho các video gốc nặng quá giới hạn `50MB` của Bot API; nút **✈️ Telegram** gửi 1 chạm ngay trên mọi tệp trong Kho.
  - **Điều khiển từ điện thoại**. Nhập ID cá nhân dạng số của từng người được phép dùng bot, ngăn cách bằng dấu phẩy. Bạn có thể lấy ID từ cuộc trò chuyện riêng với bot qua chức năng dò Chat ID. Nếu chưa có ID hợp lệ, bot sẽ ngừng nhận lệnh. Chat ID nhận bài đăng là cài đặt riêng.
  - Nhắn `/kho` trước, sau đó dùng `/gui_1` để lấy tệp đầu tiên trong danh sách vừa xem. Nếu tệp thay đổi, hãy gọi lại `/kho`. Lệnh `/tts` tạo giọng đọc từ văn bản.
- Khi hẹn giờ, hãy chọn thời điểm trong tương lai. Xóa lịch sử đăng vẫn giữ các bài đang tải lên hoặc đã có lịch. Nếu máy tắt giữa lúc đăng, kiểm tra kênh đích trước khi gửi lại để tránh đăng trùng.

### 8. Kho tệp và chọn video lớn
- Chọn video trực tiếp từ ổ đĩa, tìm kiếm, đổi tên và mở thư mục chứa tệp bằng trình quản lý tệp của hệ điều hành. Dọn tệp nháp sau khi hoàn thành công việc.
- Kho hiển thị 24 mục mỗi trang. Tìm kiếm áp dụng cho toàn bộ danh sách. Tệp xuất trùng tên được thêm hậu tố như `_2`, `_3` để giữ lại các bản trước.
- Xóa lịch sử dịch hoặc TTS vẫn giữ tệp đã xuất trong kho. Xóa tệp trong Kho hoặc xác nhận xóa video ở phòng Tải sẽ xóa bản tương ứng trên đĩa.
- Dùng nút đồng bộ để đưa các video đã xuất trước đây vào thư mục thành phẩm. Mở kho sẽ không tự tạo lại các bản sao đã dọn.

### 9. 🐉 Phim Ngắn Trung Quốc Bilibili / Douyin / YouTube A→Z (`DramaHub Pro` — `dramahub_studio.py`)
- **Săn phim ngắn `短剧` đang hot**: 12 chủ đề (Hôn nhân phản đòn, Tổng tài hào môn, Trọng sinh báo thù, Mẹ chồng nàng dâu, Bé con tìm bố, Cổ trang, Tu tiên Long Vương, Thần y, Tận thế...), gõ tiếng Việt tự đổi sang từ khoá tiếng Trung, lọc trailer/vlog rác, chấm điểm cuốn view `⭐/10`, tiêu đề tiếng Việt 2 vế, xem đủ danh sách tập, đăng nhập **QR Bilibili** & đồng bộ Cookie Douyin.
- **Xưởng làm phim tự động 6 bước**: Tải → Nghe thoại (Groq `whisper-large-v3-turbo` miễn phí hoặc nhận dạng trên máy) + căn mốc mở miệng → Dịch & **phân vai Nam/Nữ/Trẻ em theo tần số giọng `F0`** + soát xưng hô đúng vai → Lồng tiếng đa giọng CapCut giữ nhạc nền stereo → Tự dò & làm mờ sub Trung + che logo góc, thanh tên phim, chữ chạy 1 dòng, dựng `9:16` VideoToolbox → Poster 3D + **cắt tập tại khoảng lặng `< 4p50s`**, nhãn `TẬP k/N`, **3 giây cao trào mở đầu**.
- **Poster 3D Vương Miện**: 4 phong cách (Cổ trang, Báo thù, Hào môn, Gia đình), khổ `9:16` và `16:9` gom giữa 30% an toàn cho Facebook Reels.
- **Đăng loạt cả bộ `N` tập**: rải tập cách nhau `>= 10 phút`, giới hạn `<= 25 bài/24h`, caption Reels `< 400` ký tự, khai báo nhãn AI của Meta, lịch giờ vàng `12:00 • 19:00 • 21:00` tự bù lịch khi máy bật lại.
- **9 giọng CapCut Review / Phim Ngắn tiếng Việt mới** dùng chung cho mọi phòng lồng tiếng & TTS.

---

## Khắc phục sự cố và kiểm thử

- Nếu tải gián đoạn, mở lại tệp khởi động. Nếu thiếu thư viện, chạy lệnh cài lại trong bảng. Cài lại có thể cần tải lại các gói Python. Bộ cài giữ lại môi trường Python cũ không tương thích trong `.runtime`.
- Nếu thiếu FFmpeg, kiểm tra kết nối đến GitHub hoặc đặt cả `ffmpeg` và `ffprobe` trong `.runtime/ffmpeg/bin` (trên Windows dùng hai tệp `.exe`).
- Mặc định NovaCut thử cổng 8765 đến 8774 và mở lại đúng bản đang chạy. Để cố định cổng, sao chép `.env.example` thành `.env` và bỏ dấu `#` trước `PORT=8765`. Nếu đặt cổng cố định đã bị chiếm, chọn cổng khác.
- Các khóa AI trong `.env` được dùng khi chưa nhập khóa trong giao diện và vẫn dùng địa chỉ mặc định của nhà cung cấp. Không đưa khóa cá nhân lên GitHub.

| Thao tác trong thư mục NovaCut | Windows PowerShell | macOS / Linux |
|---|---|---|
| Cài và kiểm tra, không mở giao diện | `.\Mo_NovaCut_AI_Studio.bat --setup-only` | `bash run.sh --setup-only` |
| Cài lại thư viện | `.\Mo_NovaCut_AI_Studio.bat --repair` | `bash run.sh --repair` |
| Kiểm thử ngoại tuyến sau khi cài | `.\.venv\Scripts\python.exe -m unittest discover -s tests -v` | `.venv/bin/python -m unittest discover -s tests -v` |

GitHub Actions được cấu hình để kiểm tra cài đặt, mở máy chủ hai lần và chạy kiểm thử trên Windows, macOS và Ubuntu. Xem kết quả của từng lần chạy trong mục **Actions**.

Các bài kiểm thử dùng video ngắn tạo trong thư mục tạm. Gateway, tài khoản, dịch vụ giọng đọc, đăng bài và đích phát trực tiếp được mô phỏng. Lần chạy 1.000 video kiểm tra hàng đợi và trạng thái, không tiêu tốn lượt tạo video trên Muse.

## 📂 Cấu Trúc Thư Mục Chính

```text
novacut-ai-studio/
├── app/
│   ├── main.py                # FastAPI Server & 108 REST API Endpoints
│   ├── yt_reup_studio.py      # Động cơ né Content-ID YouTube (Nhạc AI độc bản, Đổi góc 3.8s, Lời bình Fair-Use, Chấm điểm 0-100 & Rút gọn phim)
│   ├── ai_hub.py              # Trung tâm kết nối Google Gemini, OpenAI ChatGPT, DeepSeek & Trợ lý kịch bản
│   ├── capcut_bridge.py       # Xuất dự án CapCut và đọc bản nháp cục bộ
│   ├── hardsub_ocr.py         # Quét chữ phụ đề in sẵn trên màn hình bằng Apple Vision Neural Engine & khử lặp câu
│   ├── telegram_hub.py        # Liên kết Telegram 2 chiều (Đăng kênh, Nén <48MB, Điều khiển từ điện thoại)
│   ├── video_splicer.py       # Bàn cắt ghép đa đoạn, khoét đoạn giữa, chuyển cảnh xfade & chia nhỏ tập
│   ├── creator_extras.py      # Ghép đôi màn hình Split-Screen/PiP, Thumbnail Viral, GIF, Tua ngược & Nén nhẹ
│   ├── oss_powertools.py      # 6 động cơ GitHub Open-Source (Auto-Editor, PySceneDetect, OpenCV, Pedalboard, NoiseReduce, Rembg ONNX)
│   ├── downloader.py          # Bộ tải 4K đa nền tảng & chuẩn hoá H.264 (avc1)
│   ├── transcriber.py         # Faster-Whisper Large-v3 Turbo nhận dạng và lọc giọng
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
