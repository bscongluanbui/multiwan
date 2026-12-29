# Preflight — kiểm kê trước P0

Trên box Linux ARM64 hoặc x86-64 có Python 3.10+ bằng tài khoản thường, từ thư mục gốc:

    sh scripts/preflight.sh
    echo $?

Giữ cả preflight.sh và preflight.py trong scripts/. Không cần .venv. Công cụ chỉ đọc, in JSON ra stdout, không tự nâng quyền, cài gói, đổi route hay quay PPPoE.

| Trạng thái | Exit | Diễn giải |
|---|---:|---|
| PASS | 0 | Các mục kiểm kê có dữ liệu và không phát hiện lỗi đã định nghĩa. |
| WARN | 1 | Xem lại driver, thiết bị PPP, giới hạn RAM, USB reset hoặc công cụ phụ. |
| UNKNOWN | 1 | Thiếu dữ liệu; ví dụ dmesg bị giới hạn. Cần quản trị viên xác nhận trước khi kết luận. |
| BLOCK | 2 | Sai nền tảng, lỗi kernel nghiêm trọng hoặc thiếu công cụ/plugin bắt buộc. |

Ưu tiên BLOCK > UNKNOWN > WARN > PASS. Đọc từng checks kể cả khi đã có BLOCK. PASS không xác nhận độ ổn định khi tải, phiên bản plugin tương thích hay NIC quản trị. Đối chiếu default_ipv4_devices với đường SSH thực và sơ đồ dây. Kiểm tra dung lượng, RAM và trạng thái từng NIC thủ công. Không tự chọn uplink từ danh sách.

Báo cáo không in log thô, cmdline, địa chỉ IP hay MAC riêng. Tên NIC dạng enx có thể chứa MAC; thay bằng bí danh trước khi chia sẻ.

P0: python3 -B scripts/preflight.py --p0 tự thay tên NIC bằng bí danh, bổ sung RAM khả dụng, nhiệt độ và cờ container. Xem [biên bản](hardware/P0.md).
