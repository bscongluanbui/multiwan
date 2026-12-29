# Triển khai MultiWAN · Linux AMD64 / ARM64

## Chọn chế độ

| Chế độ | Yêu cầu | Phạm vi đã thử |
|---|---|---|
| Docker Lab | Docker Engine/ Desktop, Compose v2 hỗ trợ !override | linux/amd64 và linux/arm64 (ARM giả lập trên Desktop). Web + agent healthy. Không thao tác WAN thật. |
| Native | Linux 64-bit, Python 3.12, systemd user, NetworkManager, D-Bus | Box ARM64 thực. AMD64: đã kiểm tra mô-đun, SQLite và tính cổng, chưa thử modem thật. |

Không hỗ trợ x86 32-bit, ARMv7, Windows Native hoặc macOS Native. Windows/macOS có thể chạy bản Linux bằng Docker Desktop. Docker không thay thế NetworkManager của host. Không cấp privileged hoặc mount Docker socket.

## Docker Lab

Chạy tại thư mục gốc. Dùng project riêng; đổi MULTIWAN_PORT nếu 8085 đã bận.

~~~sh
docker compose -p mwlab -f compose.yaml -f compose.demo.yaml -f compose.lab.yaml up -d --build --wait --wait-timeout 240
curl -fsS http://127.0.0.1:8085/healthz
docker compose -p mwlab -f compose.yaml -f compose.demo.yaml -f compose.lab.yaml ps
~~~

Xem README để thiết lập lần đầu. Docker tự chọn nền tảng Linux của máy. Để dừng, dùng cùng nhóm file và lệnh down (không thêm -v nếu muốn giữ dữ liệu). Để đóng gói OCI đa kiến trúc với Buildx có hỗ trợ multi-platform:

~~~sh
docker buildx build --platform linux/amd64,linux/arm64 --output type=oci,dest=multiwan-lab.oci.tar .
~~~

## Native: máy Linux mới

Không chạy quy trình khởi tạo trên box đã cài. Dùng tài khoản dịch vụ riêng, không chạy dashboard bằng root. Chọn địa chỉ tĩnh hoặc DHCP reservation. Đảm bảo có đường quản trị dự phòng. Bản render hỗ trợ hai mạng quản trị và LAN riêng /24. Không sao chép IP, key, MAC, token hay CSDL của máy cũ.

1. Kiểm tra python3.12, python3.12-venv, python3-dbus cho /usr/bin/python3, iproute2, network-manager, ppp có plugin PPPoE, openssl, sudo, systemd. Xem docs/PREFLIGHT.md. Xác định tên card bằng ip -br addr và nmcli device. Kiểm tra thiết bị PPP, route quản trị và xung đột cổng. Lệnh ví dụ sau chỉ tạo thư mục mới, không sửa mạng:

~~~sh
python3.12 scripts/render_native.py --admin 10.20.0.8/24 --lan 10.21.0.8/24 --management wlp2s0 --uplink enp1s0 --output release/host
~~~

Mặc định dashboard nghe trên IP quản trị, IP LAN và localhost. Thêm từng địa chỉ thực của máy bằng `--admin-extra 10.21.0.9/24 --admin-extra 100.100.10.8/10` (ví dụ). Prefix cũng xác định mạng khách được phép. Không dùng IP PPPoE. Kiểm tra từ máy khách: / trả 200, /line chưa đăng nhập trả 401. Nếu một IP timeout, kiểm tra định tuyến và ACL giữa hai mạng.

2. Kiểm tra tệp đã render trước khi dùng. Script tạo tệp LF, không ghi đè thư mục có sẵn. Giữ tên env-arm3 trên cả hai kiến trúc vì đây là đường dẫn trong unit, không phải binary ARM.

~~~sh
BASE="$HOME/.local/share/multiwan-lab"
mkdir -p "$BASE" "$HOME/.config/systemd/user"
python3.12 -m venv "$BASE/env-arm3"
"$BASE/env-arm3/bin/python" -m pip install --require-hashes -r requirements.runtime.lock
"$BASE/env-arm3/bin/python" scripts/init_native.py
install -m 600 release/host/native_*.py release/host/native_web.html "$BASE/"
bash release/host/arm3-native-units.sh
bash release/host/arm3-multi-retry.sh
install -m 644 release/host/mw-manage@.service release/host/mw-mac@.service release/host/mw-ipv6-action@.service release/host/mw-mux.service release/host/mw-telegram.service "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable --now mw-native.service
~~~

3. Mở http://IP-quản-trị:8085 trên mạng tin cậy, đăng nhập bằng tài khoản mới tạo. Tạo hồ sơ PPPoE mới và gán cho từng WAN. Hồ sơ ppp.home là tham chiếu tương thích với dữ liệu cũ, không có mật khẩu mặc định. HTTP không mã hóa đường truyền. Không mở dashboard ra Internet.

4. Native phụ thuộc profile NetworkManager **có sẵn trên host**: mw-first/ppp0 trên uplink, mw-02/ppp1, mw-03/ppp2, mw-04/ppp3 lần lượt trên mwlan02–04. Chỉ bật WAN đã được cấp và cấu hình. Profile PPPoE phải tắt autoconnect, password-flags=2; thiết bị quản trị phải là đường mặc định. Cần rà soát quyền sudo -n của helper trên từng máy; không cấp sudo không giới hạn. Bỏ chọn tự quay các line chưa triển khai. Không chạy arm3-restore.sh trước khi kiểm tra cấu hình; defaults cũ bật boot cho 4 WAN.

~~~sh
bash release/host/arm3-ipv6.sh
install -Dm644 release/host/20-home-priority.conf "$HOME/.config/systemd/user/mw-restore.service.d/20-home-priority.conf"
bash release/host/arm3-restore.sh
sudo loginctl enable-linger "$USER"
systemctl --user is-enabled mw-restore mw-native mw-ipv6.timer
"$BASE/env-arm3/bin/python" "$BASE/native_settings.py" check
~~~

Kiểm tra `PATHS` trong `native_home.py` trước khi bật khôi phục. Mẫu ARM3 kiểm tra HTTPS bằng curl qua router chính 192.168.1.1 trên eth0 hoặc eth1, không qua PPPoE. Máy khác cần chỉnh đúng interface và gateway. Nếu chưa có Internet, dịch vụ khôi phục chờ và thử lại sau 5 giây. Không áp trần số phiên theo router.

5. Squid LAN là phần tùy chọn, **không tự cài**. Mẫu chỉ dành cho HTTP/HTTPS IPv4 WAN 01, cổng 31001. Không phải SOCKS5 hoặc proxy cho từng địa chỉ IPv6. Kiểm tra subnet, DNS, proxy UID/GID, table 31001, priority 15001, cổng và ACL. Tệp triển khai nằm trong release/host sau render. Tệp mw-lan.conf tương ứng /etc/squid/mw-lan.base và cấu hình ban đầu /etc/squid/mw-lan.conf; mw-lan-route tương ứng /usr/local/sbin/mw-lan-route (755); native_acl.py tương ứng /usr/local/lib/mw-apply-acl.py (644). Các tệp hệ thống phải do root sở hữu, không cho phép dashboard sửa. mw-lan.service cùng mw-lan-refresh.service/timer là system units; mw-access.service là user unit. Không bật trên mạng không tin cậy; mẫu ban đầu cho phép toàn bộ hai LAN. Cài đặt trên host khác cần quản trị viên duyệt quyền và route trước.

## Worker Native: HTTP và SOCKS5

- Trước khi bật worker, cần có `$BASE/access.json` do dashboard lưu sau khi triển khai mw-access, hoặc chính sách đã được quản trị viên kiểm tra theo native_acl.py. Không chép mật khẩu, khóa hoặc dữ liệu phiên từ máy cũ. Bật bằng `systemctl --user enable --now mw-mux.service`.
- WAN 01 dùng trực tiếp cổng `31001` (hoặc cổng IPv4 đã gán) trên `mw-mux` cho cả HTTP/HTTPS và SOCKS5; không còn dùng cổng alias `32001` hay Squid `mw-lan.service`. Các WAN khác dùng cổng IPv4 đã gán. Mỗi IPv6 bổ sung dùng một cổng. Xuất hai file theo giao thức tại **IP & cổng**. Các địa chỉ quản trị bổ sung không tự mở proxy trên đó.
- Tổng quan hỗ trợ thêm, Stop, Retry và xóa theo số WAN ổn định. Mặc định 16, tối đa 64 cấu hình. Khi xóa, bản ghi trống giữ nguyên số thứ tự các WAN khác.
- Cài đặt giới hạn băng thông chia theo WAN cho cả hai họ IP. Chỉ áp dụng trong worker. Dự toán FD = số socket lắng nghe (1 hoặc 2 mỗi cổng, cộng thêm 1 cho mỗi IPv6 bổ sung, khi bật Tailscale cộng thêm 1 socket/cổng trên `tailscale0` và không còn cộng thêm cổng alias riêng của WAN 01) + 2 × tổng kết nối + 128, tối đa 16384. Không bảo đảm thông lượng chỉ dựa trên số FD.
- Khi nâng cấp máy có sẵn, sao lưu trước, giữ các biến MULTIWAN_ADMIN_EXTRA và cấu hình riêng, cài lại mã và unit, daemon-reload rồi khởi động lại dịch vụ trong thời gian bảo trì. Không chạy lại init_native.py.

## Kiểm tra và khôi phục

- Kiểm tra /healthz, systemctl --user status mw-native, địa chỉ LAN, phiên PPP, IPv6 và route quản trị, rồi mới thử reboot có giám sát.
- Kiểm tra Internet qua router LAN mặc định ở địa chỉ .1; dùng `--home-gateway` khi render nếu router dùng địa chỉ khác.
- Không chạy song song Lab và Native trên cùng cổng, CSDL hoặc thư mục dữ liệu. Không chạy native_ipv6_session.py thủ công khi timer đang chạy.
- Sao lưu dữ liệu cấu hình máy riêng, mã hóa bản sao và giữ ngoài Git. Trước nâng cấp, dừng lịch liên quan và sao lưu cả bộ tệp/units hiện có. Khi cần, khôi phục chúng đồng bộ, daemon-reload đúng phạm vi rồi kiểm tra lại. Không khôi phục địa chỉ phiên cũ trên box mới.
- Các bản ghi trong progress.md mô tả thử nghiệm lịch sử, không phải giá trị cấu hình cho máy mới.

### Retry IPv6 riêng từng WAN
Cài helper từ repo trên box: `sudo install -o root -g root -m 0755 deploy/arm3-lan/mw-ipv6-rs /usr/local/sbin/mw-ipv6-rs`. Kiểm tra tài khoản dịch vụ có quyền chạy đúng helper qua sudo -n. Không cấp quyền chạy Python tùy ý.
Nút **Retry IPv6 · Xin lại prefix** chỉ gửi tối đa 3 Router Solicitation trên PPP đang chọn nếu thiếu /64 hoặc tuyến mặc định. Khi đã có mạng IPv6, timer đồng bộ địa chỉ bổ sung. Không quay PPPoE; không đảm bảo khôi phục nếu IPv6CP chưa thiết lập hoặc ISP không trả lời. **Tạo lại IPv6 bổ sung** là thao tác khác, thay IP /128 đang dùng.

## Chế độ một dây LAN, tài khoản quản trị & hồ sơ PPPoE

- **Một dây LAN (`--single-lan`)**: Khi box chỉ có một cổng Ethernet vật lý giữ cả DHCP LAN quản trị và đường PPPoE (PPPoE passthrough / bridge chung dây), render với `--single-lan` cùng `--admin` / `--lan` / `--management` / `--uplink` trỏ chung một IP và card (ví dụ `eth0`), kèm `--dns-nameservers` và `--activate-helper /usr/local/sbin/mw-nm-activate`. Ở chế độ này WAN 01 dùng `mwlan01` (macvlan bridge trên cổng vật lý) thay vì bám trực tiếp `eth0`, tránh ngắt kết nối quản trị; `mw-lan.service` bổ sung `LogsDirectory=squid` cho hệ thống RAMlog/tmpfs và helper kích hoạt được tách thành file độc lập cho `sudoers`.
- **Quản lý tài khoản quản trị Dashboard**: Tab **Cài đặt → Tài khoản quản trị Dashboard** cho phép đổi tên đăng nhập/mật khẩu tài khoản hiện tại (băm Argon2id, giữ phiên hiện tại và thu hồi các phiên khác của cùng user), thêm quản trị viên mới (tối đa 16 admin) và xóa tài khoản admin khác.
- **Xóa và tự gắn hồ sơ PPPoE**: Có thể xóa bất kỳ hồ sơ PPPoE nào kể cả `ppp.home`; nếu hồ sơ đang gán cho WAN, hệ thống tự gỡ liên kết sang trạng thái chưa gán mà không ngắt phiên đang chạy. Khi tạo WAN mới sẽ tự gắn vào hồ sơ hiện có đầu tiên (và ngược lại khi tạo hồ sơ PPPoE đầu tiên cho các WAN chưa gán).
- **Hai NIC chung một lớp mạng (`--single-subnet`) & `--home-probe {https,link}`**: Khi box dùng 2 card mạng trên cùng một subnet `/24` (ví dụ cổng Ethernet onboard chạy L2 thuần để quay toàn bộ PPPoE qua bridge LAN 4 và USB-LAN dùng cho quản trị + kiểm tra Internet gốc qua router), render với `--single-subnet --management <nic_quản_trị> --uplink <nic_PPPoE>` và chọn `--home-probe https` (mặc định kiểm tra HTTPS ra ngoài qua NIC quản trị) hoặc `link` (khi đường uplink chỉ có gateway/ICMP).
- **Telegram Bot & cảnh báo WAN (`mw-telegram.service`, tab Telegram Bot)**: Mã hóa Bot Token bằng Fernet vào `telegram.json` (mode `0600`), lọc chặt theo `chat_ids` cho phép, tự động báo mất WAN, quay thành công/lên lại, thêm/xóa WAN, đổi IPv4 và lỗi quay PPPoE; hỗ trợ điều khiển qua lệnh (`/menu`, `/status`, `/wans`, `/wan`, `/up`, `/stop`, `/retry`, `/cancel`, `/addwan`, `/delwan`, `/proxy`, `/perf`) và nút bấm inline.
- **Tái tạo tất cả IPv6 (`POST /ipv6/retry-all`)**: Nút **Tái tạo tất cả IPv6** trong **Cấu hình WAN** xóa toàn bộ địa chỉ IPv6 bổ sung `/128` cũ và tạo mới trên mọi WAN đang trực tuyến có `count > 0`, vẫn giữ nguyên subnet `/64`, IPv4, IPv6 `/64` gốc, cổng proxy và phiên PPPoE của từng WAN.
