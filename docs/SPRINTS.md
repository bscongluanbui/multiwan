# Biên bản lab 13/12/2026

Không đánh dấu nghiệm thu sản phẩm thật. Cổng 8085 trên máy dev, hai container web/agent; dữ liệu lab schema 3. Thay đổi giữ nguyên hai WAN mô phỏng v2.

| Sprint | Giao phẩm | Kết quả và giới hạn |
|---|---|---|
| 1 | Agent không có mạng, Unix RPC định kiểu, retry tối đa 3 lần khi lỗi I/O, hủy job cuối còn chờ, trace trạng thái, bootstrap, Operator, thu hồi phiên | Docker QA đã thử ngắt/khôi phục link qua RPC. Chưa có agent chạy lệnh host. |
| 2 | Danh mục PPPoE/proxy, limit gán WAN, kho mật khẩu mẫu, cổng, CIDR LAN, giới hạn kết nối, bật từng giao thức, TXT/CSV | Kiểm tra dữ liệu, không khởi tạo phiên hoặc listener. |
| 3 | Sidebar, giao diện tối, tìm/sắp xếp, chọn nhiều, chi tiết, giám sát, audit, chẩn đoán | CPU/RAM/disk của môi trường web, uptime tiến trình; lưu lượng giả lập lấy mẫu 5 giây, bucket phút giữ 7 ngày, audit 2000 dòng. |
| 4 | IPv6 Manager, subnet lazy /64, preferred/valid, NO_PD, DEPRECATED, PD_EXPIRED, loại bỏ cấu hình chồng lấn | Fixture /48 /54 /56 /60 /64, từ chối /128, đổi prefix và gia hạn. Một chỉ số /64 mỗi WAN; chưa có DHCPv6-PD hay nhiều allocation thực. |
| 5 | Snapshot cấu hình định kỳ, lịch sử, checksum, preview, transaction; sao lưu SQLite và thử rollback | Kiểm tra cả hai dạng snapshot từ volume chỉ đọc. Backup SQLite đầy đủ theo lệnh, chưa tự chuyển ra ổ ngoài. |
| 6 | Compose lab, TLS tùy chọn, native scripts, systemd user, chẩn đoán, tài liệu | Docker local đã chạy; script chỉ kiểm tra sh -n, TLS chỉ kiểm tra Compose config. Chưa cài native hoặc gửi Telegram. |
| 7 | Pytest, Playwright, CI, dependency checks, changelog | 58 passed, 1 warning TestClient; coverage 86,23% mã Python app và agent, không gồm JS. CI chưa chạy trên GitHub. |

## Kiểm tra tái lập

    .venv/Scripts/python.exe -m pytest -q --tb=short --cov=app --cov=agent --cov-fail-under=80

TestClient/SQLite tạm: 16 WAN cùng tồn tại, job được xử lý lần lượt, kiểm tra rớt link và giữ 15 WAN khác. Không phải benchmark 16 PPP. Test mất điện chỉ mô phỏng đóng kết nối DB khi giao dịch chưa commit. Không phải cúp điện thật.

QA browser dùng Edge + Playwright trên project QA và volume trống, tuyệt đối không gắn dữ liệu chính. PowerShell:

    $env:MULTIWAN_PORT='18085'
    $env:MW_IMAGE='multiwan-web:qa7'
    $opts=@('-p','mw-sprints-qa','-f','compose.yaml','-f','compose.demo.yaml','-f','compose.lab.yaml')
    docker compose @opts up --build --wait --wait-timeout 180
    $env:MW_QA_TOKEN=(docker compose @opts exec -T web cat /srv/keys/setup.token)
    python tests/management_smoke.py
    docker compose @opts down
    Remove-Item Env:MW_QA_TOKEN,Env:MW_IMAGE,Env:MULTIWAN_PORT

Kết quả: PASS admin, IPv6, backup/restore, viewer, mobile. Test có thêm kiểm tra RPC, link, hồ sơ, CSV, audit. Volume QA đã dọn sau test. Bài thử là khởi tạo mới, phải dùng project QA trống nếu chạy lại.

## Cổng nghiệm thu tiếp theo

LAN thứ hai, console và xác nhận thử ISP trước P1. Sau đó mới chọn backend, tích hợp PPPoE, quản lý vòng đời, route, DNS, firewall, proxy thật, đối chiếu egress, PD, USB-LAN và thử tải dài. Theo dõi thêm các phần không cần LAN: cài đặt systemd thật, TLS với cert, kiểm thử CI, thông báo Telegram tùy chọn, nhiều allocation trên một WAN và thống kê dài hơn 7 ngày.
