# Xử lý lỗi

- 404 tại /: dùng đủ các tệp Compose lab, không phải app mặc định cổng 8080.
- Không có setup.token: kiểm tra GET /api/v1/session. Nếu setup:false, dùng tài khoản đã đăng ký. Không xóa DB để đặt lại mật khẩu.
- Agent không healthy: kiểm tra hai container gắn cùng volume rpc, UID 10001, thư mục /srv/run. Không cấp privileged.
- Cấu hình 422: kiểm tra port, CIDR LAN, độ dài prefix, subnet, giới hạn gán tài khoản. Bỏ gán trước khi xóa hồ sơ. Chuyển mọi line sang IPv4 trước khi tắt IPv6.
- Phiên bản DB không khớp: không sửa PRAGMA bằng tay. Dùng snapshot và mã cùng phiên bản.
- Thiếu vault.key: phục hồi đúng khóa của volume. Không sinh khóa mới cho ciphertext cũ.
- Dữ liệu CPU/đĩa phụ thuộc góc nhìn hệ điều hành hoặc container. Nhiệt độ N/A là không có cảm biến đọc được, không phải 0°C.
