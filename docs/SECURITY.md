# Phạm vi bảo vệ

Lab dành cho máy cá nhân. Không expose ra Internet. Không dùng dữ liệu thuê bao, tài khoản thật, khóa SSH hoặc mật khẩu tái sử dụng trong UI. Mã khởi tạo một lần, Argon2id cho tài khoản quản trị, session lưu trong RAM, cookie HttpOnly SameSite Strict và Secure khi HTTPS. Các thao tác ghi yêu cầu header riêng, từ chối Sec-Fetch-Site cross-site, không bật CORS. Giới hạn đăng nhập sai dùng chung cho một tiến trình.

- Viewer: tổng quan, số liệu, đổi mật khẩu cá nhân.
- Operator: thêm thao tác job, hủy job mới nhất còn queued, giả lập mất/phục hồi link.
- Admin: cấu hình, quản lý hồ sơ, tài khoản, phiên và bản sao lưu.
- Mật khẩu mẫu được Fernet mã hóa trong SQLite; khóa Docker ở volume keys chỉ web truy cập. Đây chưa phải secret store root-only của agent thật. Máy chủ có quyền đọc cả hai volume vẫn có thể giải mã. JSON và log không xuất mật khẩu; bản sao SQLite chứa hash, ciphertext, dữ liệu cá nhân nên phải bảo vệ.
- Cảnh báo thử nghiệm tắt mặc định. Nếu cần, cấu hình MULTIWAN_TELEGRAM_FILE trỏ tới file JSON cục bộ được mount chỉ đọc với trường token và chat_id. Chỉ gửi thông báo lỗi mô phỏng chung, tối đa một lần mỗi WAN trong 5 phút. Chưa gửi thử tới bên ngoài.
- Nút ẩn IP chỉ thay hiển thị tổng quan và bảng IPv6, không che file export hay dữ liệu API. Không chia sẻ màn hình chứa mã thiết lập.
