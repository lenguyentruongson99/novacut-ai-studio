# Tạo từng cảnh từ NovaCut bằng tài khoản web

Đây là tiện ích thử nghiệm cho Chrome và Microsoft Edge trên máy tính. Tiện ích thêm nút **Tạo video cho cảnh này** vào trang NovaCut đang chạy trên máy. Bạn cần có quyền tạo video trên Muse hoặc Google Flow. Các trang này có thể thay đổi giao diện, giới hạn khu vực và trừ lượt theo tài khoản.

## Cài một lần

1. Giải nén NovaCut và giữ nguyên thư mục `browser_bridge`. Kiểm tra mã tiện ích trước khi cài.
2. Trên Chrome, mở `chrome://extensions`. Trên Edge, mở `edge://extensions`. Bật **Chế độ dành cho nhà phát triển** và chọn **Tải tiện ích đã giải nén**.
3. Chọn thư mục `browser_bridge` có tệp `manifest.json`. Mở lại NovaCut và tải lại các tab Muse hoặc Flow đã mở. Nếu cập nhật mã, bấm nút tải lại trên trang tiện ích rồi tải lại các tab.
4. Khi muốn ngừng sử dụng, tắt hoặc xóa tiện ích trong trang quản lý tiện ích của trình duyệt.

## Làm phim

1. Mở **Tạo phim AI → Từ ý tưởng**. Chọn **Muse · Tài khoản web** hoặc **Veo · Google Flow trên web** rồi viết kịch bản.
2. Bấm **Đăng nhập** và hoàn tất đăng nhập trên trang dịch vụ. Trong cùng cửa sổ trình duyệt, chỉ giữ một tab của dịch vụ đó. Mở dự án và chọn tạo video, mô hình, thời lượng, số bản và tỉ lệ mong muốn. Kiểm tra chi phí, chọn một đầu ra nếu chỉ cần một clip. Để trống ô mô tả.
3. Trở lại NovaCut, chọn cảnh và bấm **Tạo video cho cảnh này**. Đọc mô tả và xác nhận. Nếu tìm thấy ô mô tả và nút phù hợp, tiện ích sẽ điền nội dung và nêu yêu cầu tạo một lần trên tab vừa mở. Dịch vụ quyết định có thực hiện yêu cầu hay không. Phiên đăng nhập do trang dịch vụ quản lý.
4. Bấm **Kiểm tra video** để tìm video mới trên tab hoặc **Mở tab dịch vụ** để xem kết quả. Luôn kiểm tra đúng video trước khi tải. Tải clip trên trang dịch vụ rồi nhập lại vào NovaCut. Khi cần nối cảnh, tải ảnh cuối từ NovaCut và gắn thủ công làm khung đầu trước khi tạo tiếp.
5. Nếu trang không cho tự điền, không nhận diện được nút hoặc mất kết nối, hãy mở tab dịch vụ kiểm tra lịch sử trước khi bấm lại. Bạn vẫn có thể tự dán mô tả, tạo clip và nhập tệp.

Tiện ích chỉ chuyển văn bản của một cảnh sau khi xác nhận. Tiện ích không đọc mật khẩu, cookie, mã truy cập, không tự giải xác minh, không tự tải tệp và không yêu cầu khóa API video. Nút kiểm tra dựa trên video mới hiển thị trong trang, có thể không nhận ra kết quả nếu giao diện thay đổi. Bản này chưa được kiểm chứng bằng tài khoản có tính phí.

## Kiểm thử ngoại tuyến

Chạy `node --test browser_bridge/tests/*.test.js` từ thư mục dự án. Các kiểm thử mô phỏng giao diện và xử lý tin nhắn, không tiêu lượt của tài khoản.
