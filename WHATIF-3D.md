# Phim hoạt hình What If 3D

## Dựng thử trong NovaCut

Giải nén bộ cài, chạy **Mo_NovaCut_AI_Studio.bat** trên Windows hoặc **Mo_NovaCut_AI_Studio.command** trên macOS. Lần đầu cần Internet để cài các thư viện và FFmpeg. Trong **Tạo phim AI**, mở **What If 3D**. Có thể thêm `/#whatif` vào cuối địa chỉ máy chủ để mở thẳng thẻ này.

1. Bấm phát phim mẫu **Vỗ tay là bay!** để xem kết quả. **Thử bóng nảy** dựng lại từ đầu một đoạn kiểm tra 5 giây có tiếng bóng chạm sàn. Máy có thể mất thêm thời gian biên dịch bộ dựng ở lần đầu.
2. Chọn **Trọng lực**, tiếng Việt, 15 giây và khung dọc. Chọn **Việt · Piper trên máy** nếu đã cài giọng Việt, hoặc **Không lời** để thử mà không cần mạng.
3. Bấm **Xuất phim** để dựng ngay. Để duyệt trước, bấm **Viết kịch bản**. Sửa lời kể, chọn biểu cảm, hành động, góc máy, địa điểm, cường độ và số giây cho từng cảnh. Có thể thay màu áo, tóc, da và chữ thương hiệu. Tên nhân vật được lưu trong dự án và gửi cho mô hình khi chọn viết bằng AI.
4. **Xem các cảnh** tạo một bảng ảnh. Bấm vào bảng để xem lớn. **Dựng nháp** tạo MP4 nhỏ ở 12 hình/giây. **Xuất phim** dựng MP4 ở 24 hình/giây, theo khung dọc, ngang hoặc vuông, cạnh ngắn 720 hoặc 1080 pixel.
5. Chọn **Tải trọn bộ ZIP** để lấy MP4, ảnh bìa JPG, âm thanh WAV, phụ đề SRT, kịch bản JSON, thời gian cảnh thực tế trong `timing.json` và GLB nếu đã bật. Tệp cũng nằm trong thư mục xuất video AI của NovaCut, mỗi lần dựng có một thư mục riêng.

## Viết nội dung

- **6 mẫu có sẵn** gồm mất trọng lực, nam châm, tí hon, khổng lồ, dừng thời gian và siêu nhảy. Có bản Việt, Đức, Anh, Thái, Tây Ban Nha và Pháp dài 15, 30, 45 hoặc 60 giây. Chủ đề gợi ý dùng kịch bản biên soạn sẵn. Thay ý tưởng, nguồn viết, ngôn ngữ hoặc thời lượng dự kiến sẽ tạo lại các cảnh ở lần dựng tiếp theo. Lưu JSON trước khi đổi để giữ bản chỉnh tay.
- **Tự viết** bằng nút **Thêm cảnh**. Đổi tiêu đề ảnh bìa và nhập lời kể trên từng thẻ. Mỗi cảnh dài 0,5–15 giây và tối đa 200 ký tự. Phim tối đa 36 cảnh, tổng 180 giây, kể cả phần mở rộng để đọc đủ lời.
- **Claude** dùng qua nút **Sao chép prompt cho Claude**. Nhập ý tưởng, chọn thời lượng và ngôn ngữ rồi bấm nút. Dán yêu cầu vào Claude. Lưu riêng phần JSON trả về dưới dạng văn bản UTF-8 có đuôi .json, không kèm dấu rào mã. Dùng **Mở JSON** để kiểm tra và nhập. NovaCut không tự đăng nhập hoặc chạy mã do AI gửi về.
- **Ollama trên máy** và **AI đám mây** dùng cấu hình tại **Kết nối AI**. Khi chọn đám mây, ý tưởng và tên nhân vật được gửi tới mô hình đã kết nối và có thể phát sinh phí. AI chọn trong thư viện 10 hành động, 5 góc máy, 4 biểu cảm và 3 bối cảnh gồm phòng, quảng trường và sân thượng. Để thêm môi trường hoặc mô hình khác, chỉnh GLB trong phần mềm 3D.
- **Lưu JSON** lưu kịch bản đang sửa. **Phim và bản nháp gần đây** cho phép xem kết quả hoặc mở lại thiết lập từ 30 tác vụ gần nhất. Mở lại kịch bản đã nhập và kiểm tra nguồn viết trước khi yêu cầu AI viết mới. NovaCut chỉ dựng một tác vụ What If mỗi lúc. Đóng trình duyệt vẫn có thể mở lại xem tiến độ khi máy chủ chạy. Tắt máy chủ sẽ ngắt tác vụ.

## Ảnh bìa đa ngôn ngữ

Chọn một trong sáu chủ đề mẫu rồi bấm **Tạo ảnh bìa**. Chọn từng ảnh để xem lớn, tải từng JPG 1280 × 720 hoặc bấm **Tải trọn bộ ZIP** để lấy sáu bản cùng lúc. Có thể tạo ảnh từ kịch bản có sẵn khi không có mạng. Mỗi lần **Xuất phim** cũng có một ảnh bìa theo ngôn ngữ chính của phim.

Dùng **Viết kịch bản** rồi mở **Ảnh bìa cho các ngôn ngữ khác** để sửa từng tiêu đề. Các mẫu có sẵn bản dịch. Với ý tưởng riêng, yêu cầu gửi tới AI cũng đề nghị viết thêm năm tiêu đề. Kiểm tra và điền những ô còn thiếu. Để trống ô nào khi muốn bỏ qua ngôn ngữ đó. Bấm **Xuất bộ ảnh bìa**. **Lưu JSON** giữ cả các tiêu đề đã sửa.

Sáu hình minh họa có sẵn dùng màu mặc định của nhân vật. Nếu đổi màu tóc, da, áo hoặc dùng hành động khác, NovaCut dựng hình trực tiếp từ nhân vật 3D. Font tiếng Thái Kanit ExtraBold được phân phối kèm giấy phép trong `app/ai_creator/Kanit-OFL.txt`.

## Giọng kể

Cả sáu ngôn ngữ có giọng nam và nữ trực tuyến qua Microsoft Edge. Mỗi câu được gửi tới dịch vụ để đọc. Tiếng Thái mặc định dùng giọng nam. Khi đổi ngôn ngữ, hãy kiểm tra tên giọng trước khi xuất phim. Giọng Việt Piper ngoại tuyến hiện ra khi đã cài Piper và giọng VAIS1000 bằng **Công cụ GitHub** của NovaCut. Sau khi cài, tải lại trang. Tệp ZIP phần mềm không kèm trọng số giọng nói. Khi mạng lỗi, có thể chọn lại giọng và thử tiếp, dùng bản thu hoặc xuất không lời. Câu đã thu thành công được lưu lại trên máy để giảm thời gian dựng.

**Bản thu của tôi** nhận WAV, MP3, M4A, AAC, OGG hoặc FLAC dài 1–180 giây, tối đa 24 MB. Thời lượng từng cảnh được co giãn theo tỷ lệ so với bản thu, không nhận dạng thời gian từng từ. Hãy chỉnh số giây từng cảnh theo đoạn nói tương ứng. Tệp âm thanh đã nhập được giữ trong thư mục làm việc của NovaCut. JSON không chứa âm thanh, cần chọn lại bản thu khi chuyển sang máy khác.

## Chỉnh tiếp trong Blender

Bật **Cảnh Blender (.glb)** trước khi xuất. Mở Blender, chọn **File → Import → glTF 2.0** rồi chọn **WhatIf.glb**. Đặt 24 hình/giây, chọn camera nhập vào, đặt tỷ lệ như phim, chỉnh ánh sáng rồi xem chuyển động theo dòng thời gian. GLB lưu lưới 3D, vật liệu, camera và các chuyển động lấy mẫu theo thời gian. Mỗi cảnh có nhóm riêng. Bóng, nền trời, hiệu ứng chữ và âm thanh của NovaCut được xử lý riêng khi xuất MP4. Dùng WAV và SRT trong bộ ZIP nếu dựng lại bằng phần mềm khác.

## Kiểm tra cho người phát triển

Chạy `python -m unittest discover -s tests -p "test_whatif*.py"` trong môi trường Python của NovaCut. Bộ kiểm tra sử dụng dữ liệu mẫu và không yêu cầu tài khoản dịch vụ.
