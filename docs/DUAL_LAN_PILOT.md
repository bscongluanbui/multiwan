# Thử hai LAN · chỉ kiểm kê trước P1

**Chưa chuyển hệ thống cũ sang máy mới.** Dashboard lab không tạo PPPoE, không gán IP cho host và không mở cổng. Không rút cáp của box đang phục vụ nếu chưa có cửa sổ bảo trì và phương án cắm trả. Kiểm tra nhãn bridge/routing trên đúng modem trước khi dùng; đây là sơ đồ tham chiếu, không phải chuẩn mọi modem.

## 1. Sơ đồ theo đoạn chat đã xác nhận

- LAN4 Routing → USB-LAN quản trị. Dùng DHCP trước. Hai IP DHCP/dashboard trong hệ thống cũ thuộc cùng box, chưa chứng minh chúng là hai địa chỉ trên một interface. Không sao chép IP cũ khi box đó còn hoạt động.
- LAN1 Bridge → Ethernet tích hợp cho WAN. Không suy ra phải gắn VLAN 10 trên host chỉ vì modem hiển thị VLAN dịch vụ. Chọn Chưa xác minh trước; chỉ chọn modem xử lý khi đầu ra untagged được xác nhận. Nếu host phải gắn tag, nhập VID đã xác minh ở mục riêng; không gắn tag hai lần.
- Giữ console dự phòng. Wi-Fi là đường quản trị dự phòng chỉ khi đã thử đăng nhập độc lập. Không đổi vai trò Ethernet đang duy trì SSH/default route. Không kết nối máy chưa cô lập với cổng bridge đang hoạt động.

## 2. Kiểm kê không quay PPPoE

1. Chuẩn bị hai NIC. Có thể kiểm tra việc nhận diện USB-LAN khi chưa cắm đường WAN. Kiểm thử link trên mạng lab riêng trước. Không chạy lệnh thay route hoặc tự chuyển Wi-Fi.
2. Trên host Linux thật, từ thư mục repo trong phiên SSH quản trị: python3 -B scripts/network_inventory.py > nic.json và python3 -B scripts/preflight.py --p0 > p0.json. Hai file khác mục đích. Không dùng tên NIC từ lần đo cũ.
3. Dashboard → Cấu hình mạng → nhập nic.json → Mẫu 2 LAN. Kiểm tra thủ công đúng card USB và Ethernet tích hợp; nếu có nhiều card, mẫu chỉ chọn ứng viên đầu tiên. Chọn DHCP, IP tĩnh hoặc DHCP + IP tĩnh phụ. Địa chỉ phụ chỉ sau khi xác nhận không xung đột DHCP và thiết bị khác.
4. Kiểm tra cấu hình. Dừng nếu SSH/default route trỏ tới WAN hoặc thiếu link. Lưu và hoàn tác chỉ tác động bản ghi mô phỏng; không thể cứu phiên SSH khi thay dây.
5. Ghi bằng chứng NIC, nguồn, log, trạng thái link và SSH. Chỉ sau xác nhận P0 mới lập kế hoạch thử một phiên, rồi hai phiên. Không thử cả 16 ngay.

## 3. Mô phỏng IPv6 theo repo

Giữ nguyên hai cổng IPv4 trong WAN & IPv4/IPv6. IPv6 Manager → Mỗi IP một subnet /64 → HTTP + SOCKS5. Chọn prefix mẫu 2001:db8:1::/56, chỉ số 0, số lượng 3, HTTP 6000, SOCKS5 7001.

| Subnet | HTTP IPv6 | SOCKS5 IPv6 |
|---|---:|---:|
| 2001:db8:1::/64 | 6000 | 7001 |
| 2001:db8:1:1::/64 | 6001 | 7002 |
| 2001:db8:1:2::/64 | 6002 | 7003 |

Với hai giao thức, mỗi subnet có một địa chỉ nguồn mẫu chung và hai cổng khác nhau. Cộng hai cổng IPv4 là 8 endpoint/WAN cho ví dụ này. Cổng không cấp prefix. Một /64 không chia tiếp được thành nhiều /64; chế độ nhiều địa chỉ cùng /64 là phương án khác. Prefix /56 có 256 subnet /64 lý thuyết, lab giới hạn 64 địa chỉ mỗi WAN. Phải có bằng chứng prefix PD được cấp và định tuyến trước khi dùng thật; một IPv6 WAN riêng lẻ không xác nhận PD. Không xoay IP theo yêu cầu.

## 4. Phạm vi dữ liệu

Hai endpoint IPv4 trong proxy_endpoints, dải IPv6 lưu gọn trong profiles cùng backup JSON. Agent dry-run nhận tối đa bốn endpoint cơ sở; các /64 tiếp theo do bộ lập kế hoạch web tính và xuất TXT/CSV, không phải listener chạy thật. Hai giao thức cũ cấu hình đơn vẫn được giữ nguyên. Tệp backup cũ thiếu trường mới dùng DHCP và VLAN chưa xác minh.
