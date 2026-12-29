# Zalo Stranger Cleaner

Ứng dụng Windows giúp quét danh sách hội thoại trong tab **Người lạ** của Zalo để người dùng chọn và xử lý. Ứng dụng có thể đóng gói thành **một file EXE duy nhất**, không cần cài Python trên máy sử dụng.

> **Cẩn thận:** Tính năng xóa sẽ xóa hội thoại đã chọn khỏi Zalo. Hãy kiểm tra kỹ danh sách và xác nhận trước khi tiếp tục. Ứng dụng yêu cầu xác minh hội thoại và nhãn **Người lạ** trước khi xóa; các trường hợp không xác minh được sẽ bị bỏ qua.

## Dành cho người dùng

1. Tải `ZaloStrangerCleaner.exe` từ mục **Releases** của dự án.
2. Chép file vào một thư mục mà tài khoản Windows có quyền ghi, ví dụ một thư mục riêng trong `Documents`. Không nên chạy trực tiếp từ `Program Files`.
3. Mở Zalo trên máy tính và đăng nhập.
4. Trong Zalo, vào **Tin nhắn → Phân loại → Tin nhắn từ người lạ**. Kiểm tra bộ lọc đang hiện **Người lạ**.
5. Chạy `ZaloStrangerCleaner.exe`. Ứng dụng sẽ hỏi xác nhận trước mỗi lần quét; chỉ bấm **OK** khi đã bật đúng bộ lọc. Bấm **Hủy** nếu chưa.
6. Chọn những hội thoại cần xử lý, kiểm tra lại lựa chọn rồi dùng chức năng xóa và xác nhận khi ứng dụng hỏi.

Trong khi quét hoặc xóa, không thao tác chuột/bàn phím trên Zalo. Chỉ chạy một bản ứng dụng tại một thời điểm.

Ứng dụng tạo các file `conversations.txt`, `selected_conversations.txt`, `delete_log.txt` và `scan_log.txt` cạnh file EXE. Giữ EXE trong thư mục có quyền ghi để ứng dụng lưu danh sách và nhật ký.

### Yêu cầu

- Windows 10/11 64-bit.
- Zalo Desktop đã cài đặt và đăng nhập.
- Zalo đang mở khi quét hoặc xóa; giao diện Zalo cần hiển thị đúng tab **Người lạ**.
- Kết nối Internet không bắt buộc cho ứng dụng, nhưng Zalo có thể cần Internet để hoạt động.


## Khắc phục sự cố

- **Không quét được:** Mở Zalo, đăng nhập, chuyển sang tab **Người lạ**, sau đó nhấn **Quét lại**. Xem `scan_log.txt` cạnh file EXE nếu cần.
- **Không lưu được danh sách/nhật ký:** Chuyển EXE đến thư mục người dùng có quyền ghi.
- **Windows cảnh báo ứng dụng tải từ Internet:** Chỉ tiếp tục nếu bạn tin tưởng nguồn tải và đã xác minh bản phát hành.
- **Một số hội thoại bị bỏ qua:** Ứng dụng sẽ bỏ qua mục không thể xác minh an toàn; hãy kiểm tra trạng thái và nhật ký trước khi thử lại.
