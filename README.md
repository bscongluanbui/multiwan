# MultiWAN · Native và Docker Lab

**[Hướng dẫn triển khai AMD64 và ARM64](docs/PORTABLE.md)** · Native Linux quản lý mạng thật, Docker Compose chạy Lab. Đọc hướng dẫn trước khi chạy trên máy mới.

## Docker Lab · Sprints 1–7


[Tiến độ](progress.md) · [Nghiệm thu](docs/SPRINTS.md) · [Cài đặt](docs/INSTALL.md) · [An toàn](docs/SECURITY.md) · [Sự cố](docs/TROUBLESHOOTING.md) · [Đặc tả](MultiWAN_Dual_Stack_Proxy_Manager_PLAN_V2.md)

Bản lab chỉ giả lập WAN, IP và endpoint. Không mở proxy, không dùng mật khẩu ISP thật. Hai tiến trình web và agent giao tiếp qua Unix socket; agent Docker không có mạng. Màn hình dùng http://127.0.0.1:8085/ trên máy chạy Docker.

## Lần chạy đầu

Trong PowerShell, từ thư mục dự án:

    docker compose -p multiwan-demo -f compose.yaml -f compose.demo.yaml -f compose.lab.yaml up --build --wait --wait-timeout 180

Nếu dashboard đã chạy thì bỏ qua lệnh trên. Mở trang và nếu thấy “Thiết lập quản trị viên”, sao chép mã một lần bằng:

    .\scripts\setup-code.ps1

Dán vào ô mã thiết lập. Chọn tên 3–32 ký tự Latin/số/_.- và mật khẩu riêng 12–128 ký tự. Không gửi mã qua chat. Xóa clipboard sau khi dùng. Mã chỉ có hiệu lực cho đến khi tạo quản trị viên đầu tiên. Đã có tài khoản thì dùng đăng nhập cũ. Nếu hệ thống chặn script PowerShell, xem lệnh trực tiếp trong docs/INSTALL.md.

## Thử nhanh

1. Tại Tổng quan, bấm tên WAN để xem chi tiết. Bấm Mất link trên WAN 1, kiểm tra WAN 2 vẫn trực tuyến, rồi Phục hồi. Tick bên trái để bật/tắt nhiều WAN. Nhật ký và biểu đồ nằm ở các trang riêng.
2. Tạo bí danh PPPoE hoặc proxy mẫu, chọn số WAN tối đa. Gán ở WAN & IPv4/IPv6. Bật/tắt giao thức, chọn cổng, CIDR LAN và giới hạn kết nối. Các chính sách được lưu và kiểm tra, chưa áp dụng vào mạng.
3. Cài đặt → bật IPv6 mẫu. Nhập 192.0.2.1, 2001:db8:1::/56, chỉ số 3, chọn Dual. Xem IPv6 Manager. Không có lease ISP thật.
4. Tạo Operator hoặc Viewer ở Tài khoản. Admin quản lý cả phiên đăng nhập. Hết phiên sau một giờ hoặc khi web khởi động lại.
5. Tải JSON trước khi sửa cấu hình. Khôi phục thay toàn bộ WAN, lịch sử tác vụ, lưu lượng, xóa mật khẩu mẫu; giữ người dùng. JSON không chứa kho mật khẩu. CSV/TXT chỉ để đọc. Bản sao JSON trong DB tạo theo chu kỳ 24 giờ và trước restore; chỉ giữ 10 bản. Tải bản sao ra ngoài máy định kỳ.

## Chạy test

    uv sync --locked
    uv run --locked python -m pytest -q --cov=app --cov=agent --cov-fail-under=80

Dùng Python 3.12. Sau thay đổi dependency, đồng bộ hai lock:

    uv export --locked --format requirements-txt -o requirements.lock
    uv export --locked --no-dev --format requirements-txt -o requirements.runtime.lock

Xem [hướng dẫn kiểm thử](docs/SPRINTS.md) trước khi chạy E2E. Không dùng cơ sở dữ liệu cá nhân cho bài thử tạo tài khoản hay restore.

## Tạo WAN nhanh và dải IPv6

- **PPPoE / Proxy** → nhập bí danh PPPoE mẫu, đặt số WAN tối đa theo hợp đồng, chọn **Dùng làm PPPoE chính**. Hồ sơ đầu tiên mặc định được chọn. Lưu để gán các WAN chưa có hồ sơ; khi đổi hồ sơ chính, WAN đang dùng hồ sơ chính cũ sẽ chuyển theo, WAN gán riêng được giữ nguyên. Nếu đã có hồ sơ, chọn Sửa và lưu lại với tùy chọn trên.
- **Tổng quan → Thêm WAN** → bỏ trống để lấy tên WAN 01, WAN 02… theo số nhỏ nhất còn trống. ID nội bộ không tái sử dụng. Khi đạt giới hạn hồ sơ chính, thao tác tạo bị từ chối.
- **IPv6 Manager** → chọn WAN, prefix mẫu, giao thức HTTP hoặc SOCKS5, số lượng 1–64, cổng bắt đầu. Ví dụ 3 cổng từ 34501 sẽ dùng 34501–34503. Có hai cách cấp: nhiều địa chỉ trong cùng /64 hoặc mỗi địa chỉ một /64. Bấm Xem trước rồi Lưu dải IPv6. Một WAN có một kế hoạch gồm một hoặc hai dải theo giao thức, sửa sẽ thay kế hoạch cũ. Khi prefix hết hạn, địa chỉ không còn hiển thị khả dụng. Chỉ là mô phỏng, không tạo listener hay cấp IP thật.

## Cấu hình mạng · chỉ dành cho Admin

[Xem checklist hai LAN và chia nhiều /64](docs/DUAL_LAN_PILOT.md). Mẫu 2 LAN chọn USB-LAN quản trị, Ethernet tích hợp làm WAN. IPv6 Manager hỗ trợ HTTP + SOCKS5 đồng thời với hai cổng đầu riêng. Mọi thay đổi chỉ lưu ở lab.

Mở **Cấu hình mạng**. Mặc định Wi-Fi quản trị + Ethernet PPPoE. Danh sách đầu tiên là ví dụ, không phải NIC của máy đang mở trình duyệt. Chọn mô hình → chọn card → Kiểm tra cấu hình → Lưu bản mô phỏng. Hoàn tác khôi phục một lần lưu gần nhất trong ứng dụng. Không đổi host, dịch vụ SSH, IP, VLAN, cổng web hay quay PPPoE.

| Mô hình | Điều kiện kiểm tra |
|---|---|
| Wi-Fi + LAN | Wi-Fi quản trị; WAN Ethernet khác, không phải đường SSH/default hiện tại |
| Hai Ethernet | Hai NIC Ethernet vật lý khác nhau; chấp nhận USB-LAN |
| Một LAN VLAN | Cùng một NIC, xác nhận trunk, hai VID khác nhau 1–4094 |
| Một LAN chung | Cùng một NIC, xác nhận hỗ trợ PPPoE passthrough |

Dùng dữ liệu thật: trên **host Linux**, trong phiên SSH từ repo chạy:

    python3 -B scripts/network_inventory.py > nic.json

Hoặc trên PowerShell khi SSH đã được cấu hình:

    Get-Content scripts/network_inventory.py -Raw | ssh USER@HOST 'python3 -B -' | Set-Content -Encoding utf8 nic.json

Trong trang Cấu hình mạng → Nhập danh sách card từ máy Linux → chọn nic.json. Tệp chứa bí danh, loại NIC, driver, link, tốc độ, default route và NIC ước tính từ đường về SSH client. Không xuất SSID, địa chỉ IP hoặc MAC. Nếu chạy trên console thì SSH có thể không xác định. Card ảo không được chọn làm cổng vật lý. Bí danh chỉ có nghĩa trong lần đo đó; nhập lại báo cáo sau khi đổi thiết bị hoặc đường mạng. Cảnh báo link down/thiếu SSH là chưa đủ điều kiện nghiệm thu. Bản sao JSON cấu hình bao gồm cả lựa chọn mạng và báo cáo đã lưu.

