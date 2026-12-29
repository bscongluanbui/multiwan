# MultiWAN Dual Stack Proxy Manager — Kế hoạch xây dựng và triển khai

**Phiên bản đặc tả:** 2.0 · 12/12/2026  
**Nền tảng:** Armbian ARM64 (ưu tiên Ubuntu 24.04 Noble Server)  
**Mục đích:** thay thế phần mềm MultiWAN Proxy trên Android TV Box cũ, quản trị bằng web tại `IP_BOX:PORT`.  
**Đối tượng sử dụng tài liệu:** lập trình viên hoặc coding agent (Codex, Antigravity). Đây là đặc tả để phát triển, không phải phần mềm đã được cài đặt hoặc kiểm thử trên thiết bị thật.

## 1. Mục tiêu và phạm vi

- Sử dụng gói MultiWAN/PPPoE đã đăng ký với nhà mạng để duy trì tối đa 16 line PPPoE theo gói đã đăng ký, hỗ trợ IPv4 và IPv6 đồng thời khi ISP cấp. Triển khai IPv4 trước, IPv6 theo các điều kiện tại mục 15.
- Mỗi WAN cung cấp một hoặc cả hai proxy HTTP CONNECT và SOCKS5, có xác thực, với cổng truy cập ổn định ngay cả khi WAN đổi IP.
- Mọi thao tác thường ngày thực hiện trên dashboard: cấu hình tài khoản, tạo WAN, bật/tắt, kết nối lại, kiểm tra IP, theo dõi trạng thái và xuất danh sách proxy.
- Tự khởi động khi mất điện, tự phục hồi khi rớt PPPoE hoặc USB-LAN; không để proxy đi nhầm ra WAN khác hay qua mạng quản trị.
- Cài trực tiếp trên Armbian, không yêu cầu Docker, không cần VPS, không phụ thuộc cloud. Tailscale là lựa chọn quản trị từ xa.
- Không triển khai cân bằng tải tự động giữa các proxy, browser automation, public open proxy hoặc cơ chế vượt giới hạn phiên của ISP.

### 1.1. Phần cứng và các giả định cần xác minh

| Thành phần | Thông tin hiện có | Ghi chú |
|---|---|---|
| Android box | Skyworth E900V22C/D hoặc OEM, PCB 5800-2AMBA04 | Tên thương mại chưa xác nhận |
| CPU | Amlogic S905L3A, ARM64 | Nhận định từ ảnh và DTB đã boot |
| RAM | Dự kiến 2 GB | Kiểm tra `free -h`; có thể thấp hơn nếu đang giới hạn `mem=` |
| eMMC | 8 GB danh định | Log kernel nhận 7.22 GiB |
| NIC quản trị | LAN tích hợp | Tên và tốc độ thực tế cần kiểm tra |
| NIC WAN | USB-to-Ethernet | Tên có thể là `enx...`, chipset chưa biết |
| Armbian | Kernel từng báo Oops trong quá trình boot | Phải xác nhận ổn định trước khi chạy 24/7 |
| ISP | Gói MultiWAN 16 line; hệ thống cũ có một IPv4 và một IPv6 quan sát được trên mỗi line | Số tài khoản, MAC/VLAN, DHCPv6-PD và kích thước prefix chưa xác minh |

Các địa chỉ, port, tên NIC và số phiên trong tài liệu là **giá trị đề xuất hoặc ví dụ**, không phải thông số đã đo trên thiết bị.

## 2. Kiến trúc mạng

```mermaid
flowchart TD
    ISP[ISP MultiWAN] --> ONT[Router / ONT nhà mạng]
    ONT --> L1[LAN1: mạng nội bộ]
    ONT --> L4[LAN4: PPPoE Bridge]
    L1 --> MGMT[LAN tích hợp: quản trị]
    L4 --> WAN[USB-LAN: PPPoE uplink]
    MGMT --> UI[Dashboard IP_BOX:8080]
    MGMT --> ENTRY[Proxy ingress: các port cố định]
    WAN --> W1[WAN 1 / PPPoE]
    WAN --> W2[WAN 2 / PPPoE]
    WAN --> WN[WAN N / PPPoE]
    ENTRY --> P1[Proxy 1]
    ENTRY --> P2[Proxy 2]
    ENTRY --> PN[Proxy N]
    P1 --> W1
    P2 --> W2
    PN --> WN
```

- LAN1: giữ DHCP hoặc DHCP reservation, default route của host qua router, SSH và dashboard.
- LAN4: bridge lớp 2 cho PPPoE. Không bật DHCP client, không cấp default route cho host từ NIC này. Không bridge LAN1 với LAN4 trong Linux.
- Nếu ONT đã xử lý VLAN thì không tạo VLAN trùng trên box; chỉ cấu hình VLAN khi ISP xác nhận cần thiết.
- Dùng MAC vật lý/đường dẫn thiết bị để nhận diện NIC qua reboot; không giả định NIC luôn là `eth1`.
- Ví dụ IP quản trị: `192.168.1.50`; dashboard: `http://192.168.1.50:8080`. IP thật xác định bằng `ip -br -4 addr`.

### 2.1. Phân bổ cổng

| WAN ID | HTTP proxy | SOCKS5 proxy | Dashboard |
|---:|---:|---:|---|
| 1 | 31001 | 32001 | 8080 (dùng chung) |
| 2 | 31002 | 32002 | 8080 |
| 3 | 31003 | 32003 | 8080 |
| N | 31000 + N | 32000 + N | 8080 |

Cho phép đổi port; kiểm tra khoảng 1024–65535, trùng cổng SSH/dashboard và các dịch vụ khác. ID ổn định, không đánh lại ID khi xóa WAN. Địa chỉ WAN public không phải địa chỉ mà client cần kết nối proxy.

## 3. Công nghệ và quyết định kiến trúc

| Lớp | Lựa chọn |
|---|---|
| PPPoE | `pppd` và plugin PPPoE đi kèm distro |
| Networking | iproute2, Linux network namespace, veth, macvlan nếu được ISP hỗ trợ |
| Proxy | 3proxy, bản ARM64 được ghim phiên bản |
| IPv6 (sau PoC IPv4) | IPv6CP, DHCPv6-PD client tương thích PPP, Python ipaddress |
| Firewall | nftables, bảng/rule riêng của ứng dụng |
| Backend | Python 3.12+ tùy OS, FastAPI, Uvicorn một worker |
| Frontend | HTML/Jinja2, Bootstrap 5, JavaScript nhẹ (asset local, không cần CDN) |
| Database | SQLite, WAL, migration có version |
| Lifecycle | systemd, agent điều phối, PPP hooks |
| Kiểm thử | pytest, integration test Linux netns, Playwright tùy chọn trên máy dev |

### 3.1. Phương án ưu tiên: mỗi WAN có network namespace riêng

Sau khi xác nhận ISP chấp nhận mô hình kết nối, dùng `mw-wan-<id>` để cô lập từng WAN. Namespace có một interface lớp 2 đi đến NIC USB-LAN, một interface PPP và một veth nội bộ đi đến host. Macvlan là một lựa chọn lớp 2 nếu nhà mạng cho phép mỗi phiên dùng MAC khác nhau; không sử dụng để né chính sách hoặc giới hạn ISP.

- `pppd` chạy trong namespace, interface PPP là `ppp0` trong từng namespace (không xung đột giữa các namespace).
- Route mặc định bên trong namespace chỉ đi qua PPP. Host vẫn dùng default route qua LAN quản trị.
- Dùng một cặp veth cho mỗi WAN, cấp subnet /30 từ một dải RFC1918 không xung đột (ví dụ `10.250.0.0/16`, cần kiểm tra trước khi dùng).
- 3proxy chạy trong namespace, listen trên địa chỉ veth của namespace; chỉ bật HTTP/SOCKS5 cần thiết. Không cần khởi tạo lại listener khi IPv4 PPP thay đổi nếu cấu hình sử dụng route động.
- Host có TCP ingress listener trên IP quản trị và port cố định. Dùng relay TCP nhẹ (ví dụ systemd-socket-proxyd với socket/service phù hợp, hoặc relay chuyên dụng đã kiểm thử) tới địa chỉ veth/port tương ứng. Relay giữ nguyên nội dung giao thức và xác thực proxy nhưng không bảo toàn IP client tại 3proxy; ACL theo IP client phải áp dụng trên host trước relay.
- MVP hỗ trợ SOCKS5 TCP CONNECT và HTTP/HTTPS qua HTTP CONNECT. SOCKS5 UDP ASSOCIATE, BIND không thuộc MVP và phải chặn rõ ràng nếu chưa được kiểm thử.
- Namespace firewall chỉ cho phép kết nối outbound ra PPP đến đích hợp lệ và phản hồi kết nối ingress qua veth; không cho mở kết nối mới ra veth về host/LAN. Không cấp route dự phòng qua veth. Chặn IPv6 egress trong MVP IPv4; chỉ bật có kiểm soát trong giai đoạn P7–P8 theo mục 15.
- DNS của mỗi proxy phải được phân giải qua WAN tương ứng: resolver riêng trong namespace (`/etc/netns/<name>/resolv.conf` nếu dùng `ip netns exec`), hoặc cấu hình DNS trực tiếp của 3proxy. Không dùng stub `127.0.0.53` của host; kiểm thử DNS thực tế, kể cả TCP fallback.
- Khởi tạo firewall trước khi mở listener. Khi PPP mất, đóng ingress hoặc trả lỗi trong thời gian ngắn, và tuyệt đối không fallback sang host hay WAN khác.

### 3.2. Phương án dự phòng: PPPoE cùng NIC, policy routing trên host

Nếu ISP chỉ chấp nhận cùng MAC vật lý hoặc namespace/macvlan không tương thích, chạy nhiều `pppd` trên uplink trong host namespace theo cấu hình ISP cho phép. Mỗi WAN có interface, routing table và proxy worker độc lập. Dùng source-based policy routing kết hợp ràng buộc egress (3proxy `-e`/`-De` nếu phiên bản và quyền hỗ trợ), route `unreachable` dự phòng trong từng bảng, và firewall theo worker/interface để fail-closed. Phải kiểm thử đường phản hồi về LAN, DNS và xử lý IP thay đổi trước khi bật mode này. Không coi riêng `ip rule from ...` là đủ để chống leak. Không trộn hai backend trong MVP; chọn sau PoC.

### 3.3. Tách quyền quản trị

```mermaid
flowchart LR
    Browser --> Web[FastAPI: user không root]
    Web --> DB[(SQLite)]
    Web --> Sock[Unix socket có ACL]
    Sock --> Agent[Agent đặc quyền: API lệnh hữu hạn]
    Agent --> PPP[pppd / systemd]
    Agent --> Route[netns / iproute2 / nftables]
    Agent --> Proxy[3proxy / TCP relay]
    PPP --> Hooks[PPP hooks]
    Hooks --> Agent
```

Web không chạy root và không có sudo toàn quyền. Agent đặc quyền chỉ thực hiện các action đã định nghĩa; xác thực peer Unix socket, giới hạn message size, kiểm tra schema, giới hạn WAN ID/port/interface và không nhận shell command tùy ý. Gọi subprocess bằng danh sách argv, timeout và kiểm tra return code. Không cho frontend ghi trực tiếp peer files hoặc firewall.

## 4. Giao diện dashboard

### 4.1. Truy cập và wizard ban đầu

- Port mặc định `8080/TCP`, đổi được. Bind IP LAN đã chọn; không bind toàn bộ interface mặc định, không mở port trên PPP WAN.
- Tạo user admin và mật khẩu ngẫu nhiên hoặc qua CLI cục bộ khi cài; không có mật khẩu mặc định công khai.
- Wizard: chọn NIC quản trị, chọn NIC WAN, kiểm tra link/PPPoE discovery, khai báo tài khoản, nhập số phiên được ISP cấp phép, chọn protocol, base port, thử một WAN rồi áp dụng.
- Hiển thị lỗi bằng tiếng Việt, responsive cho điện thoại và desktop. Không cần Internet để load giao diện.
- HTTP chỉ dành cho mạng quản trị tin cậy; hỗ trợ HTTPS nội bộ hoặc quản trị qua Tailscale. Không port-forward dashboard ra Internet.

### 4.2. Trang tổng quan

```text
MULTIWAN PROXY MANAGER                         [Cài đặt] [Đăng xuất]
Box: 192.168.1.50 | Uptime: ... | NIC WAN: UP | CPU/RAM/Disk: ...

[WAN Online  8/10] [IPv4 duy nhất  8] [Proxy Online 16/20] [Lỗi 2]
[+ Thêm WAN] [Khởi động WAN đã chọn] [Kiểm tra IP] [Xuất proxy]

ID   PPPoE       IP PPP      IPv4 public    HTTP   SOCKS5  Trạng thái
01   account-a   ...         ...            31001  32001   Online
02   account-a   ...         ...            31002  32002   Online
03   account-a   --          --             31003  32003   Offline

[Chi tiết] [Start] [Stop] [Reconnect] [Test] [Log] (theo từng hàng)
Biểu đồ RX/TX tổng và theo WAN | Nhật ký sự kiện mới nhất
```

Số liệu trên là mockup, không phải số liệu thiết bị. Phân biệt IP PPP được cấp với IP public quan sát được; nếu IP PPP thuộc RFC1918/CGNAT hoặc khác IP public, cảnh báo và vẫn đo kết nối thực tế. Không cam kết ISP cấp IP mới khi reconnect.

### 4.3. Menu và chức năng

| Trang | Chức năng |
|---|---|
| Tổng quan | WAN/proxy online, IP khác biệt, CPU/RAM/disk, uptime, biểu đồ băng thông, cảnh báo |
| WAN/PPPoE | CRUD, chọn tài khoản, bật/tắt, reconnect thủ công, test IP, trạng thái link và lỗi, thao tác theo nhóm |
| Proxy | HTTP/SOCKS5, port, user/pass riêng hoặc dùng chung, bật/tắt, kiểm tra qua proxy, copy/export TXT/CSV |
| IPv6 Manager | Prefix thực tế theo từng WAN, subnet /64, địa chỉ được cấp phát, trạng thái lease, proxy IPv6, kiểm thử và cảnh báo (mục 15) |
| Tài khoản PPPoE | Thêm/sửa/xóa, mật khẩu dạng write-only, giới hạn phiên theo hợp đồng |
| Mạng | Hiển thị NIC, MAC, driver, link/speed, IP LAN; PPPoE discovery, cấu hình VLAN nếu cần |
| Nhật ký | Lọc WAN, severity, thời gian; log lỗi đã loại bỏ bí mật; tải chẩn đoán |
| Cài đặt | Port dashboard, LAN allowlist, interval kiểm tra, giới hạn kết nối, backup/restore, version |

### 4.4. Hành vi UI

- Poll trạng thái 5–10 giây khi đang xem trang; không gọi IP-check ngoài Internet cho mỗi lần refresh UI.
- Job dài chạy qua hàng đợi, trả job ID; hiển thị queued/running/succeeded/failed và thông báo lỗi; khóa nút trong thời gian chạy, hỗ trợ idempotency.
- Xác nhận trước Stop all, xóa WAN, restore hoặc thay đổi NIC. Không tự đổi IP/default route quản trị khi người dùng đang SSH.
- Có chế độ ẩn IP public/tài khoản khi chụp màn hình, không hiển thị lại password PPPoE.
- Export mặc định không chứa password. Nếu export có credentials, cần xác nhận lại admin và cảnh báo file nhạy cảm. Không lưu file export lên web root.

## 5. Luồng PPPoE và quản lý vòng đời

1. Validate cấu hình: NIC, số phiên cho phép, port, account, trùng ID, tài nguyên.
2. Chuẩn bị namespace/route/firewall hoặc backend host đã chọn.
3. Tạo peer config và secret với quyền 0600. Dò `pppd --version` và plugin thực tế (`rp-pppoe.so` hay `pppoe.so`); không hardcode theo một bản distro.
4. Start `pppd` foreground dưới systemd (`nodetach`); chọn một cơ chế giám sát phù hợp, tránh hai vòng restart cạnh tranh. Host mode phải dùng `nodefaultroute`; namespace mode cho phép PPP làm default route riêng.
5. PPP `ip-up` báo interface và IP cho agent, agent kiểm tra route/firewall, khởi động proxy/ingress, thực hiện health check.
6. PPP `ip-down` báo sự kiện, đóng ingress, đánh dấu Offline/Degraded; firewall vẫn đảm bảo không rò rỉ. Không làm mất SSH hoặc mạng quản trị.
7. Khi PPP đổi IP, cập nhật thông tin runtime, policy nếu dùng host mode; port của proxy giữ nguyên.
8. Khi mất mạng: reconnect có exponential backoff (ví dụ 5–120 giây + jitter), tối đa 1–2 phiên dial đồng thời lúc boot, không reconnect liên tục khi lỗi xác thực hoặc ISP từ chối.
9. Khi Stop: đặt desired state Disabled trước, dừng ingress, proxy, PPP; cleanup tài nguyên do ứng dụng sở hữu. Khi reboot chỉ khởi động WAN có desired state Enabled.

### 5.1. State machine

```text
DISABLED -> PREPARING -> DIALING -> PPP_UP -> VERIFYING -> ONLINE
                |          |           |           |          |
                +----------+-----------+-----------+-> DEGRADED
                           |                                  |
                           +-> AUTH_ERROR / CONFIG_ERROR      |
                                     RECOVERING <-------------+
Any state -- Stop --> STOPPING --> DISABLED
```

`ONLINE` chỉ khi PPP có địa chỉ IPv4, định tuyến đúng, proxy hoạt động và kiểm tra egress thành công gần đây. Trạng thái duplicate public IP là warning riêng, không tự quay liên tục để tìm IP khác. Phân biệt `AUTH_ERROR`, `LINK_DOWN`, `NO_PADO`, `ISP_REJECTED`, `NO_IPV4`, `DNS_FAIL`, `PROXY_FAIL`, `CHECK_UNAVAILABLE`.

## 6. Kiểm tra IP và thống kê

- Kiểm tra public IPv4 qua từng proxy bằng endpoint HTTPS trả địa chỉ nguồn (cho phép người dùng chọn endpoint tin cậy); timeout 5–10 giây, cache kết quả, giới hạn concurrency và tần suất mặc định 60–120 giây/WAN.
- Dùng hai endpoint độc lập khi cần xác nhận IP; lỗi endpoint không đồng nghĩa WAN mất mạng. Không gửi thông tin PPPoE hoặc proxy password đến endpoint.
- Kiểm tra DNS, TCP, HTTP CONNECT, SOCKS5 TCP CONNECT bằng proxy thật; không chỉ kiểm tra `ip addr`.
- So sánh WAN public với nhau để cảnh báo trùng IP; hiển thị lần kiểm tra gần nhất và tuổi dữ liệu.
- Đếm RX/TX từ interface PPP, tính tốc độ theo delta counter/time; xử lý counter reset khi reconnect. Chỉ lưu aggregate theo phút/giờ và giới hạn thời gian lưu.
- Health check không được tự chuyển traffic sang WAN khác. Tránh reconnect do một endpoint đo bị lỗi.

## 7. Database và REST API

### 7.1. Bảng dữ liệu

| Bảng | Trường chính |
|---|---|
| `admin_users` | id, username, password_hash, created_at, last_login_at |
| `pppoe_accounts` | id, label, username, secret_ref, authorized_session_limit |
| `wans` | id, label, account_id, desired_enabled, backend, nic_ref, vlan_id, timestamps |
| `proxy_endpoints` | id, wan_id, protocol, listen_port, credential_ref, enabled, connection_limit |
| `wan_runtime` | wan_id, state, ppp_ip, public_ip, last_check, last_error, connected_at |
| `jobs` | id, action, target_id, status, created_at, completed_at, sanitized_error |
| `events` | id, wan_id, severity, code, message, timestamp |
| `traffic_samples` | wan_id, timestamp, rx_bytes, tx_bytes, rx_bps, tx_bps |
| `settings` | key, value, updated_at |

Dữ liệu desired state lưu bền; runtime phải reconcile với kernel/systemd sau reboot, không tin status cũ trong DB. Không đưa password plaintext vào bảng hoặc log. Agent giữ secret store root-only; mật khẩu PPPoE phải dùng dạng có thể đọc để xác thực, bảo vệ bằng quyền file (mã hóa backup nếu xuất). Mật khẩu dashboard dùng Argon2id; credentials proxy tùy định dạng 3proxy hỗ trợ, ưu tiên dạng hash tương thích hoặc secret file hạn chế quyền.

### 7.2. API đề xuất (`/api/v1`)

| Method | Path | Mục đích |
|---|---|---|
| POST | `/auth/login`, `/auth/logout` | Phiên quản trị |
| GET | `/overview`, `/interfaces` | Tổng quan, NIC |
| GET/POST | `/accounts` | Danh sách, tạo tài khoản |
| PATCH/DELETE | `/accounts/{id}` | Sửa, xóa nếu không được WAN dùng |
| GET/POST | `/wans` | Danh sách, tạo WAN |
| GET/PATCH/DELETE | `/wans/{id}` | Chi tiết, sửa, xóa |
| POST | `/wans/{id}/start`, `/stop`, `/reconnect`, `/check` | Điều khiển WAN (cùng prefix `/wans/{id}`) |
| POST | `/wans/batch` | Action theo nhóm trong giới hạn cấu hình |
| GET/PATCH | `/proxies`, `/proxies/{id}` | Danh sách, cập nhật endpoint theo ID |
| POST | `/proxies/{id}/check`, `/proxies/export` | Kiểm thử, xuất danh sách |
| GET | `/jobs/{id}`, `/events`, `/metrics` | Job, nhật ký, thống kê |
| GET/PATCH | `/settings` | Cấu hình |
| POST | `/backup`, `/restore`, `/diagnostics` | Sao lưu, phục hồi, chẩn đoán |

Dùng Pydantic schema, error code nhất quán, HTTP 202 cho job dài, 409 khi xung đột, 422 cho input lỗi. Authentication và authorization cho mọi API trừ trang login/health tối thiểu. Session cookie HttpOnly, SameSite, Secure khi dùng HTTPS; chống CSRF cho mutating requests; rate limit login, không CORS wildcard.

## 8. Bảo mật và chống rò rỉ

- Firewall mặc định deny truy cập từ WAN vào dashboard/proxy/SSH; allowlist LAN quản trị và Tailscale nếu bật. Proxy bắt buộc xác thực; không mở public open proxy.
- Chặn proxy truy cập loopback, link-local, metadata endpoints, multicast, private/CGNAT và subnet quản trị theo mặc định; kiểm tra cả IP sau DNS resolution để chống DNS rebinding. Ngoại lệ nội bộ chỉ thêm khi được admin chủ động cho phép và không phá cô lập.
- Namespace không có đường đi tới Internet qua veth, kể cả khi PPP tắt. DNS không đi qua host; IPv6 bị chặn đối với data plane MVP IPv4; bản dual stack thay bằng firewall IPv6 fail-closed tại mục 15. Không thay đổi IPv6 của cả host nếu không cần.
- Firewall rule theo interface/routing backend; kiểm thử bằng packet capture trên LAN1/USB-LAN/PPP. Không chỉ dựa vào IP-check HTTP.
- Không reset toàn bộ nftables, không `flush ruleset`, không sửa firewall/route ngoài phạm vi ứng dụng. Apply atomically, kiểm tra cú pháp, rollback khi lỗi. Giữ SSH hiện hữu.
- Giới hạn connections/file descriptors/log size; không ghi URL/traffic payload hoặc password vào log mặc định. Chỉ lưu log sự kiện vận hành.
- Backup secret chỉ khi được yêu cầu, mã hóa bằng passphrase; restore kiểm tra schema, archive path traversal và validate NIC/port trước khi áp dụng.
- Ghim phiên bản dependency và checksum nguồn tải; không dùng `curl | bash`. Chạy 3proxy với user không root sau bước chuẩn bị có đặc quyền. Giữ hệ thống cập nhật bảo mật nhưng không tự đổi kernel đã ổn định.

## 9. Cấu trúc repository

```text
multiwan-proxy-manager/
├── README.md
├── PLAN.md
├── pyproject.toml
├── requirements.lock
├── scripts/
│   ├── install.sh
│   ├── uninstall.sh
│   ├── upgrade.sh
│   ├── preflight.sh
│   └── diagnostics.sh
├── app/
│   ├── main.py
│   ├── api/
│   ├── auth/
│   ├── db/
│   ├── schemas/
│   ├── services/
│   │   ├── wan_service.py
│   │   ├── proxy_service.py
│   │   ├── health_monitor.py
│   │   ├── ipv6_service.py
│   │   └── metrics.py
│   ├── templates/
│   └── static/
├── agent/
│   ├── main.py
│   ├── rpc.py
│   ├── reconcile.py
│   ├── pppoe.py
│   ├── dhcpv6_pd.py
│   ├── ipv6_pool.py
│   ├── ipv6_routes.py
│   ├── networking.py
│   ├── firewall.py
│   ├── proxy.py
│   └── secrets.py
├── deploy/
│   ├── systemd/
│   ├── ppp-hooks/
│   ├── dhcpv6-hooks/
│   └── templates/
├── migrations/
├── tests/
│   ├── unit/
│   ├── integration/
│   └── hardware/
└── docs/
    ├── INSTALL.md
    ├── TROUBLESHOOTING.md
    └── SECURITY.md
```

Đường dẫn cài đặt: `/opt/multiwan-proxy-manager` (code), `/etc/multiwan` (cấu hình, secrets riêng root-only), `/var/lib/multiwan` (SQLite/state), `/run/multiwan` (socket/runtime), journald (log). Dịch vụ dự kiến: `multiwan-agent.service`, `multiwan-web.service`, `multiwan-ppp@.service`, `multiwan-proxy@.service`, ingress socket/service theo endpoint. Tên unit/kiến trúc relay có thể điều chỉnh sau PoC. Agent reconcile định kỳ và sau boot; chỉ một instance được quyền thay đổi trạng thái mạng.

## 10. Triển khai theo giai đoạn

| Giai đoạn | Công việc | Điều kiện hoàn thành |
|---|---|---|
| P0: Hardware | Ổn định kernel, RAM, nguồn, USB-LAN, NIC quản trị; backup eMMC nếu cần | Không còn Oops trong kiểm thử tải; SSH ổn định |
| P1: PPPoE PoC | Discovery, quay một rồi hai phiên hợp lệ, đo IPv4 public; chọn backend | Hai phiên đồng thời có đường ra xác minh được; WAN management không đổi |
| P2: Network core | Namespace hoặc policy routing, firewall, lifecycle, reconnect | Fail-closed và độc lập giữa các WAN |
| P3: Proxy core | HTTP CONNECT, SOCKS5 TCP, xác thực, DNS per WAN, ingress | Mỗi endpoint ra đúng WAN; port giữ nguyên khi IP đổi |
| P4: Dashboard MVP | Login, wizard, CRUD WAN/account/proxy, job, test IP, export | Quản trị được qua IP:8080 trên LAN |
| P5: Recovery | systemd boot, reconcile, unplug/plug USB-LAN, retry, backup | Không cần thao tác tay sau reboot/mất mạng thông thường |
| P6: Release | Kiểm thử bảo mật, tải, cài mới, nâng cấp/rollback, tài liệu | Đạt checklist nghiệm thu; phát hành tag v0.1.0 |
| P7: IPv6 PoC | IPv6CP, DHCPv6-PD, route, thử hai subnet được cấp phép | Xác minh PD và egress IPv6 thật trước khi mở rộng |
| P8: Dual Stack | IPv6 Manager, pool, lifecycle, proxy IPv6, kiểm thử 16 line | Đạt checklist mục 15; giữ nguyên chức năng IPv4 |
| P9: Nâng cao | Tailscale, báo cáo băng thông, Telegram alert tùy chọn | Chỉ thực hiện sau bản lõi ổn định |

### 10.1. Preflight chạy trên box trước khi viết/cài network core

```bash
uname -a
cat /etc/os-release
free -h
cat /proc/cmdline
lsblk -o NAME,SIZE,FSTYPE,MOUNTPOINTS
ip -br link
ip -br -4 addr
ip route
lsusb
sudo dmesg -T | grep -Ei 'oops|panic|paging request|usb.*reset|I/O error'
```

Sau khi xác nhận hệ điều hành ổn định, cài dependencies từ distro phù hợp. Với Ubuntu/Debian, kiểm tra tên package trước khi cài:

```bash
sudo apt update
sudo apt install ppp pppoe iproute2 nftables ethtool curl python3-venv
pppd --version
sudo modprobe ppp_generic
sudo modprobe pppoe
ls -l /dev/ppp
find /usr/lib /lib -name '*pppoe*.so' 2>/dev/null
```

Nếu module được build-in thì có thể không xuất hiện trong `lsmod`; kiểm tra chức năng thực tế. Khi đã xác định đúng NIC bridge (không phải NIC SSH), dùng `pppoe-discovery -I <WAN_IF>` trong môi trường kiểm thử để xác nhận PADO. Không sửa cấu hình mạng quản trị từ xa khi chưa có console/rollback. Không cung cấp tài khoản PPPoE thật trong issue, repo hoặc prompt AI.

### 10.2. Cài đặt sản phẩm sau khi phát triển

Mục tiêu của installer (các lệnh dưới đây là giao diện dự kiến, chưa tồn tại trong file này):

```bash
git clone <REPOSITORY_URL>
cd multiwan-proxy-manager
sudo bash scripts/preflight.sh
sudo bash scripts/install.sh --dashboard-port 8080
```

Installer phải idempotent, detect distro/architecture, kiểm tra dung lượng, package/plugin, port, lưu trạng thái trước khi thay đổi, không bật PPPoE nếu wizard chưa hoàn tất. In URL dashboard dựa trên IP LAN thực tế. Upgrade phải backup database/config, chạy migration, health check và rollback bản ứng dụng nếu lỗi. Uninstall chỉ xóa tài nguyên của ứng dụng; hỏi riêng trước khi xóa config/database/secrets. Không flash eMMC hoặc thay kernel tự động.

## 11. Tiêu chí nghiệm thu và kiểm thử

- [ ] P0: box boot ổn định; không có kernel Oops, lỗi I/O hoặc USB reset bất thường trong kiểm thử RAM và tải mạng.
- [ ] PPPoE discovery nhận phản hồi trên đúng NIC WAN; SSH vẫn truy cập được qua LAN1.
- [ ] Quay thử 1 rồi 2 phiên PPPoE trong giới hạn ISP; xác nhận public IPv4 thực tế bằng endpoint ngoài mạng.
- [ ] Tạo 2 WAN và cả HTTP/SOCKS5 qua dashboard, kiểm tra đúng IP mỗi endpoint.
- [ ] Dùng thông tin xác thực sai hoặc client ngoài allowlist: bị từ chối.
- [ ] Dừng riêng WAN 1: proxy 1 không kết nối được, WAN 2 và dashboard vẫn hoạt động.
- [ ] Capture chứng minh không có kết nối proxy/DNS đi ra default route quản trị trong sự cố WAN, IP đổi hoặc IPv6.
- [ ] Kiểm tra đích private/metadata/loopback bị chặn, kể cả hostname resolve ra IP cấm.
- [ ] Reconnect WAN: port/credentials giữ nguyên, IP mới (nếu được ISP cấp) cập nhật chính xác.
- [ ] IP trùng nhau được cảnh báo; không redial vô hạn.
- [ ] Unplug USB-LAN, cắm lại: recovery đúng; không mất SSH; lỗi auth không retry dồn dập.
- [ ] Reboot hoặc mất điện trong môi trường test: cấu hình được phục hồi, không nhân đôi process/rule/namespace.
- [ ] Apply config sai hoặc port trùng: từ chối an toàn, rollback, dashboard vẫn hoạt động.
- [ ] Test backup/restore, upgrade/rollback, uninstall không ảnh hưởng dịch vụ khác.
- [ ] Kiểm thử tải từ 2 đến 5, 10 rồi số phiên được ISP cấp phép; đo CPU, RAM, nhiệt, throughput, latency và kết nối đồng thời.
- [ ] Kiểm thử chạy liên tục tối thiểu 24 giờ, sau đó 72 giờ trước khi vận hành lâu dài.

Ví dụ kiểm thử từ client LAN (thay địa chỉ/credentials mẫu bằng cấu hình thật; tránh lưu secret trong shell history):

```bash
curl -4 --max-time 15 --proxy http://192.168.1.50:31001 \
  --proxy-user '<USER>:<PASS>' https://api.ipify.org
curl -4 --max-time 15 --proxy socks5h://192.168.1.50:32001 \
  --proxy-user '<USER>:<PASS>' https://api.ipify.org
```

`socks5h` yêu cầu phân giải hostname qua proxy; kiểm tra DNS riêng vẫn bắt buộc. IP endpoint chỉ là ví dụ, có thể thay bằng dịch vụ tin cậy do người quản trị chọn.

## 12. Tài nguyên và vận hành trên box ARM

- Mục tiêu MVP ban đầu: 2–10 WAN để đo tải, sau đó tăng dần đến 16 line đã đăng ký, không phải cam kết năng lực thiết bị. Tăng dần theo giới hạn ISP và benchmark; không mở hàng loạt phiên theo một nút bấm nếu chưa kiểm tra tài nguyên.
- Một FastAPI worker; frontend nhẹ, không cần Node.js runtime, Redis, PostgreSQL hoặc Docker trên box.
- Ghi log có giới hạn (ví dụ journald 50–100 MiB, điều chỉnh theo dung lượng), dữ liệu traffic aggregate giữ 7–30 ngày tùy dung lượng; dọn dữ liệu theo lịch. Cảnh báo khi disk gần đầy.
- Theo dõi free RAM, file descriptor, conntrack nếu dùng, CPU, nhiệt độ và băng thông. Tốc độ NIC thực tế đo bằng `ethtool`, USB có thể là nút thắt cổ chai.
- Nếu Armbian còn boot với `mem=` giới hạn, tính dung lượng theo RAM Linux thực tế nhận; không gỡ tham số hoặc flash eMMC chỉ để chạy ứng dụng.
- Không coi việc cài được Linux là bằng chứng kernel/RAM ổn định. Nếu Oops tái diễn, xử lý phần cứng/kernel trước, không dùng hệ thống làm proxy 24/7.

## 13. Chỉ dẫn cho Codex / Antigravity

Dùng nội dung file này làm đặc tả chính. Bắt đầu bằng repository skeleton, interface contracts, preflight chỉ đọc và test harness. Viết PoC cho P1 trước khi quyết định backend networking; không giả định macvlan hoặc phiên cùng MAC hoạt động nếu chưa có kết quả kiểm tra ISP. Sau đó triển khai từng phase, commit nhỏ, có test và cập nhật README. Mỗi thay đổi mạng phải có rollback và bảo toàn SSH. Dùng fixture/mock để phát triển dashboard khi chưa có PPPoE thật. Không chạy test dial trên ISP khi chưa được chủ thiết bị cho phép; không mở proxy ra Internet. Không tự đánh dấu hoàn thành checklist khi chưa chạy kiểm thử tương ứng. Khi cần thông tin thật, yêu cầu output preflight, tên NIC, số phiên theo hợp đồng và mô hình account; không yêu cầu gửi mật khẩu vào chat/repo.

### Definition of done cho MVP

Cài mới trên ARM64 ổn định, mở web theo `IP_BOX:8080`, đăng nhập, tạo hai WAN hợp lệ, có hai nhóm HTTP/SOCKS5 với port cố định, IP public được kiểm tra độc lập, reconnect và reboot hoạt động, mất WAN không leak, firewall/xác thực mặc định an toàn, có tài liệu cài đặt và xử lý lỗi. Chỉ tăng số phiên sau khi đã đạt các tiêu chí này. Định nghĩa hoàn thành bản Dual Stack V2 nằm tại mục 15.8.

## 14. Tài liệu kỹ thuật tham khảo

Các nguồn dưới đây dùng để xác minh khả năng của công cụ; chúng không chứng minh box hay ISP cụ thể đã tương thích.

- PPP project: https://github.com/ppp-project/ppp
- pppd manual (plugin, options, hook): https://man7.org/linux/man-pages/man8/pppd.8.html
- PPP release notes (đổi tên plugin): https://github.com/ppp-project/ppp/blob/master/NEWS
- 3proxy: https://github.com/3proxy/3proxy
- 3proxy configuration manual: https://3proxy.org/doc/man3/3proxy.cfg.3.html
- 3proxy HTTP proxy manual: https://3proxy.org/doc/man8/proxy.8.html
- Linux network namespaces: https://man7.org/linux/man-pages/man7/network_namespaces.7.html
- iproute2 netns manual: https://man7.org/linux/man-pages/man8/ip-netns.8.html
- nftables documentation: https://wiki.nftables.org/
- FastAPI: https://fastapi.tiangolo.com/
- systemd-socket-proxyd manual: https://www.freedesktop.org/software/systemd/man/latest/systemd-socket-proxyd.html

## 15. Mở rộng Dual Stack: IPv6 Prefix Delegation và IPv6 Manager (V2)

### 15.1. Yêu cầu thực tế và giới hạn

- Gói nhà mạng hiện tại: **16 line PPPoE**. Box cũ có một IPv4 và một IPv6 quan sát được trên từng line. Mong muốn giữ nguyên IPv4 và tận dụng prefix IPv6 thực sự được cấp để phân bổ các mạng /64 phục vụ kết nối, kiểm thử và sử dụng proxy hợp lệ trên mạng của chủ thiết bị.
- Hai IPv6 mẫu người dùng cung cấp thuộc hai subnet /64 khác nhau nhưng cùng một /48. Điều này chỉ chứng minh quan hệ toán học giữa các địa chỉ, không chứng minh ISP cấp toàn bộ /48 hoặc /54 cho từng line.
- Chỉ cấp phát trong prefix được ISP delegate và định tuyến về đúng phiên PPPoE; không tự suy ra prefix lớn hơn từ một địa chỉ WAN. Không vượt số phiên, số địa chỉ hoặc điều kiện sử dụng theo hợp đồng ISP.
- Phân biệt IPv6CP (thiết lập IPv6 trên PPP), địa chỉ WAN nhận qua RA/IA_NA và prefix định tuyến nhận qua IA_PD. Độ dài prefix của địa chỉ trên interface không phải bằng chứng DHCPv6-PD.
- Nếu chỉ có địa chỉ /128 hoặc không có PD, chỉ sử dụng địa chỉ đã được cấp sau khi xác minh egress; không tạo thêm subnet /64. Nếu PD /64 thì chỉ có một subnet; nếu có nhiều lease thì kiểm tra trùng/chồng lấn trước khi tính dung lượng.

| Prefix PD mỗi line | Số /64 mỗi line | Tổng lý thuyết nếu 16 prefix độc lập |
|---|---:|---:|
| /48 | 65.536 | 1.048.576 |
| /52 | 4.096 | 65.536 |
| /54 | 1.024 | 16.384 |
| /56 | 256 | 4.096 |
| /60 | 16 | 256 |
| /62 | 4 | 64 |
| /64 | 1 | 16 |
| /128 (chỉ địa chỉ) | 0 | 0 |

Công thức với prefix P không dài hơn /64: 2^(64-P). Đây là dung lượng subnet lý thuyết, không phải số proxy chạy đồng thời. Tổng thực tế phải trừ vùng không được phép cấp phát, prefix bị loại trừ, phần dành riêng và phần chồng lấn. Với prefix dài hơn /64, không có subnet /64 đầy đủ.

### 15.2. Kiến trúc và kiểm chứng PD

```mermaid
flowchart TD
    ONT[LAN4 Bridge] --> PPP[16 phiên PPPoE được phép]
    PPP --> NS[Namespace riêng từng WAN]
    NS --> V4[IPv4 IPCP]
    NS --> V6[IPv6CP + RA / DHCPv6]
    V6 --> PD[IA_PD: prefix và lease]
    PD --> Pool[IPv6 Pool: subnet /64 theo nhu cầu]
    V4 --> Proxy[Proxy theo WAN]
    Pool --> Proxy
    Proxy --> Web[LAN1: IP_BOX:8080]
```

- Giữ backend namespace như mục 3.1 nếu PoC thành công. Mỗi namespace có DHCPv6 client và trạng thái IPv6 riêng; ưu tiên đánh giá `odhcp6c` hoặc client distro tương thích PPP và có event hook cho IA_PD. Không mặc định client hoạt động trên interface point-to-point nếu chưa kiểm thử.
- PPPoE bật IPv6CP trên từng phiên theo tùy chọn `pppd` phiên bản cài thực tế. Sau IPv6CP up, kiểm tra link-local, RA/default route, chạy client yêu cầu IA_PD trên PPP nếu phù hợp cơ chế ISP. Default route IPv6 trong namespace phải đi đúng PPP; không giả định DHCPv6 cấp default gateway.
- Lưu DUID/IAID ổn định qua reconnect theo từng WAN theo yêu cầu ISP; không đổi định danh để tìm prefix mới hoặc vượt giới hạn cấp phát. Không dùng chung một lease cho nhiều namespace nếu chưa được ISP xác nhận.
- Agent nhận event bind/renew/rebind/expire/release và cập nhật runtime từ nguồn lease thực tế, kèm preferred lifetime, valid lifetime, T1/T2 nếu có, generation ID, interface và thời điểm nhận.
- Thử trước trên một line, rồi hai line. Đối chiếu prefix DHCPv6 với dữ liệu ISP, kiểm tra route và thử kết nối từ một địa chỉ được cấp hợp lệ trong từng subnet được chọn. Chỉ bật pool khi đường ra đã được xác minh.

Lệnh chẩn đoán chỉ đọc (chạy sau khi PPP và client DHCPv6 đã được cấu hình, tên namespace ví dụ):

```bash
sudo ip netns exec mw-wan-1 ip -6 addr show
sudo ip netns exec mw-wan-1 ip -6 route show table all
sudo ip netns exec mw-wan-1 ip -6 rule show
sudo ip netns exec mw-wan-1 tcpdump -ni ppp0 -vvv 'udp port 546 or udp port 547'
```

Capture cần thực hiện đồng thời với một chu kỳ DHCPv6 hợp lệ để thấy IA_PD/IAPREFIX. Nếu chọn host backend, bỏ `ip netns exec ...` và chỉ định đúng interface PPP. Không đăng capture chứa định danh thuê bao lên repo công khai. Kiểm tra cả RA, ICMPv6 và lỗi client. Không có IA_PD thì hiển thị rõ `NO_PD`, không coi là lỗi IPv4.

### 15.3. Pool và vòng đời địa chỉ

- Tính subnet bằng `ipaddress.IPv6Network`; dùng chỉ số subnet và phép tính lazy, không tạo toàn bộ danh sách hàng triệu mạng trong RAM hoặc SQLite. Chỉ lưu những phân bổ đang được yêu cầu.
- Kiểm tra prefix canonical, subnet thuộc parent, không chồng lấn với subnet dành riêng, prefix WAN khác hoặc mạng quản trị. Nếu ISP cấp prefix trùng, đánh dấu conflict và tạm dừng cấp phát liên quan cho đến khi xác minh.
- Mỗi allocation có ID ổn định, WAN ID, subnet index, địa chỉ được cấp phát, trạng thái và lease generation. Subnet /64 là mạng, không phải địa chỉ nguồn; endpoint dùng một địa chỉ IPv6 unicast cụ thể đã được cài đặt và kiểm tra.
- Khởi tạo một số ít địa chỉ/subnet theo nhu cầu đã duyệt, đo tải trước khi tăng. Không sinh hàng loạt interface, địa chỉ, process hoặc listener. Không thiết kế IP rotation theo request, né rate limit, né chặn dịch vụ hoặc vượt quyền ISP.
- Khi prefix thay đổi: ngừng endpoint IPv6 bị ảnh hưởng, cập nhật pool và route một cách nhất quán, kiểm tra địa chỉ mới thuộc lease hiện hành rồi mới mở lại. Nếu subnet index cũ không còn hợp lệ, chuyển trạng thái cần cấu hình lại, không tự mượn prefix của WAN khác.
- Khi lease hết preferred lifetime, ngừng cấp mới và ưu tiên địa chỉ còn hợp lệ; khi hết valid lifetime hoặc bị thu hồi, dừng sử dụng địa chỉ và cleanup tài nguyên. Không phục hồi lease đã hết hạn từ SQLite sau reboot.
- Giữ port và ID proxy ổn định nếu có thể; địa chỉ public có thể thay đổi theo lease. Không cam kết giữ prefix cố định sau redial.

### 15.4. Proxy IPv4, IPv6 và Dual Stack

- IPv4-only: giữ nguyên các endpoint cũ (HTTP/SOCKS5), không fallback IPv6.
- IPv6-only: kết nối client vẫn có thể đi vào bằng IPv4 LAN; kết nối từ proxy đến đích dùng IPv6 thuộc WAN đã chọn. Website đích chỉ có IPv4 phải báo lỗi rõ ràng, không fallback ra IPv4 ở chế độ này.
- Dual Stack: cho phép IPv4 hoặc IPv6 của cùng WAN; ưu tiên họ địa chỉ do admin chọn. Không fallback sang WAN khác. 3proxy hỗ trợ chỉ định họ địa chỉ (`-4`, `-6`, `-46`, `-64`) và địa chỉ nguồn; phải kiểm tra phiên bản, cách xử lý đích IP literal, DNS và hành vi fallback thực tế. Firewall là lớp cưỡng chế, không chỉ tin tùy chọn resolver.
- Giữ dải port IPv4 31001–31016 (HTTP), 32001–32016 (SOCKS5). Endpoint IPv6/Dual Stack mới lấy từ pool port quản trị cấu hình được, không trùng SSH, dashboard hoặc listener khác. Không bắt buộc mỗi subnet phải có một listener; chỉ cung cấp endpoint khi có nhu cầu sử dụng và đủ tài nguyên.
- DNS riêng theo namespace, kiểm tra AAAA/A và đường đi DNS, IPv6 literal, HTTP CONNECT, SOCKS5 TCP CONNECT. Chặn kết nối nội bộ trái phép, IPv4-mapped IPv6 và các đích đặc biệt; giữ allowlist/xác thực như IPv4.
- Firewall IPv6 cho phép lưu lượng control plane cần thiết (ICMPv6, neighbor/router discovery và DHCPv6 phù hợp interface), không chặn ICMPv6 một cách blanket gây lỗi PMTU. Chỉ cho phép egress từ địa chỉ đã được cấp hợp lệ qua đúng PPP; từ chối ingress Internet tới dashboard/proxy. Không thêm default route qua veth quản trị, không dùng NAT66 để che lỗi định tuyến PD.
- Trạng thái IPv4 và IPv6 độc lập: mất lease IPv6 không được làm ngừng IPv4 nếu IPv4 còn tốt; mất cả PPP thì đóng tất cả endpoint của line đó.

### 15.5. Dashboard IPv6 Manager (IP_BOX:8080)

Thêm menu **IPv6 Manager** vào dashboard cũ, dùng chung đăng nhập và quyền admin.

```text
MULTIWAN DUAL STACK MANAGER                  [Cài đặt] [Đăng xuất]
[Tổng quan] [PPPoE] [Proxy] [IPv6 Manager] [Nhật ký]
[Line online 16/16] [IPv4 public 16] [PD hợp lệ ...] [IPv6 proxy ...]
WAN | IPv4 | IPv6 WAN | Delegated prefix | /64 khả dụng | Lease | IPv6 status
01  | ...  | ...      | ...             | ...         | ...   | ONLINE/NO_PD
02  | ...  | ...      | ...             | ...         | ...   | DEGRADED
[Chi tiết prefix] [Kiểm tra IPv6] [Phân bổ subnet] [Danh sách endpoint]
```

Dữ liệu minh họa, không phải số đo thực tế. Trang cần có:

- Bảng 16 line, địa chỉ PPP IPv4, public IPv4, địa chỉ WAN IPv6, prefix PD thực tế, số subnet /64 lý thuyết và khả dụng, số phân bổ hiện có, lease expiry và thời điểm kiểm tra.
- Chi tiết từng WAN: subnet đang dùng, trạng thái định tuyến, preferred/valid lifetime, sự kiện renew/rebind, cảnh báo trùng prefix, trạng thái `NO_PD`, `PD_CONFLICT`, `PD_EXPIRED`, `IPV6_UNREACHABLE`.
- Wizard phân bổ theo nhu cầu, kiểm tra trước khi apply, xem và thu hồi phân bổ, cấu hình endpoint IPv4-only/IPv6-only/Dual Stack, hiển thị IP nguồn quan sát được qua endpoint tin cậy.
- Export TXT/CSV có cột WAN, protocol, family, LAN endpoint, subnet và địa chỉ nguồn hiện hành, trạng thái. Mặc định không xuất credentials. Không xuất toàn bộ prefix thành danh sách địa chỉ chưa được phân bổ.
- Hiển thị giới hạn số endpoint hoạt động, tài nguyên box và số kết nối; không suy diễn tổng số /64 thành khả năng chịu tải.

### 15.6. Database và API bổ sung

| Bảng / thay đổi | Trường đề xuất |
|---|---|
| `ipv6_leases` | id, wan_id, prefix, prefix_length, generation, obtained_at, preferred_until, valid_until, t1, t2, state |
| `ipv6_allocations` | id, wan_id, lease_id, subnet_index, subnet, source_address, state, created_at |
| `wan_runtime` | ipv6_wan_address, ipv6_state, last_ipv6_check, ipv6_error |
| `proxy_endpoints` | address_family, ipv6_allocation_id nullable, observed_public_ipv6, last_ipv6_check |
| `settings` | ipv6_enabled, endpoint_limit, ipv6_check_interval |

Migration từ V1 phải giữ nguyên endpoint IPv4, credentials và port. IPv6 mặc định tắt đến khi wizard/PoC xác nhận; không tự dial hoặc tạo allocation khi nâng cấp.

| Method | Path (prefix `/api/v1`) | Mục đích |
|---|---|---|
| GET | `/ipv6/overview` | Tóm tắt trạng thái IPv6 và dung lượng |
| GET | `/wans/{id}/ipv6` | Lease, prefix, route và trạng thái |
| POST | `/wans/{id}/ipv6/check` | Kiểm tra egress có giới hạn |
| GET/POST | `/wans/{id}/ipv6/allocations` | Xem và tạo phân bổ đã validate |
| DELETE | `/wans/{id}/ipv6/allocations/{allocation_id}` | Thu hồi sau khi kiểm tra phụ thuộc |
| PATCH | `/proxies/{id}` | Chọn address family, allocation hợp lệ |

Áp dụng auth, CSRF, job queue, giới hạn tài nguyên và RPC whitelist hiện hữu. Agent sở hữu thao tác mạng; API web không root. Hook chỉ gửi event có schema, không nhận shell tùy ý.

### 15.7. Kiểm thử IPv6 và nghiệm thu 16 line

- [ ] Xác nhận 1 rồi 2 line có IPv4 và IPv6 đồng thời; ghi nhận prefix thực sự cấp, không lấy độ dài IPv6 WAN làm PD.
- [ ] Test fixture /48, /54, /56, /60, /64, /128, prefix chồng lấn, subnet index ngoài phạm vi, lease hết hạn và prefix bị thu hồi.
- [ ] Nếu PD cho phép nhiều /64, xác minh ít nhất hai subnet hợp lệ có địa chỉ nguồn hoạt động qua đúng line bằng đích IPv6 tin cậy.
- [ ] Kiểm tra endpoint IPv4-only, IPv6-only, Dual Stack với DNS A/AAAA và IP literal; xác nhận IPv6-only không fallback IPv4.
- [ ] Kiểm tra đường đi thực tế bằng packet capture trên PPP/veth/LAN1; không leak khi PPP down, PD hết hạn, đổi prefix, client lỗi hoặc DNS lỗi.
- [ ] Renew/rebind không nhân đôi route/listener; renumber an toàn, endpoint IPv4 không bị gián đoạn không cần thiết; rollback khi apply lỗi.
- [ ] Chặn truy cập dashboard/proxy từ WAN IPv4 lẫn IPv6; kiểm tra đích nội bộ, DNS rebinding, IPv4-mapped IPv6 và MTU/PMTU.
- [ ] Reboot, cúp điện, rút USB-LAN và phục hồi; lease và trạng thái được reconcile thay vì dùng dữ liệu hết hạn.
- [ ] Tăng số line 2 -> 5 -> 10 -> 16 trong phạm vi hợp đồng; ghi CPU, RAM, nhiệt độ, băng thông, số kết nối và disk; kiểm thử tải 24–72 giờ. Số endpoint IPv6 tăng riêng theo benchmark, không dựa trên số subnet lý thuyết.

### 15.8. Definition of done — V2

Dashboard LAN `IP_BOX:8080` quản lý 16 line đã đăng ký nếu phần cứng/ISP đáp ứng; tất cả tiêu chí IPv4 V1 vẫn đạt. IPv6 Manager báo đúng khả năng từng line (kể cả không có PD), phân bổ subnet hợp lệ theo lease, quản lý endpoint có xác thực và kiểm chứng IPv6 thực tế, xử lý thay đổi prefix và mất kết nối fail-closed. Nếu ISP không cấp PD lớn hơn /64, bàn giao tính năng IPv6 trong phạm vi được cấp và báo rõ không thể mở rộng nhiều /64 trên mỗi line. Không đánh dấu đã nghiệm thu phần cứng nếu chưa chạy kiểm thử thật.

### 15.9. Tài liệu tham khảo IPv6

- DHCPv6, IA_PD/IAPREFIX, lease lifetime: https://www.rfc-editor.org/rfc/rfc9915.html (RFC 9915, thay thế RFC 8415).
- pppd, IPv6CP và hook: https://man7.org/linux/man-pages/man8/pppd.8.html
- DHCPv6 client ứng viên: https://github.com/openwrt/odhcp6c (cần kiểm tra tương thích PPP/Armbian).
- 3proxy IPv4/IPv6: https://3proxy.org/howtoe.html
- 3proxy config và lựa chọn họ địa chỉ: https://github.com/3proxy/3proxy/wiki/3proxy.cfg
- Python ipaddress: https://docs.python.org/3/library/ipaddress.html

### 15.10. Chỉ dẫn bổ sung cho coding agent

Triển khai P0–P6 trước, không làm suy giảm IPv4 đang hoạt động. Viết test cho pool, lease state machine và firewall IPv6 bằng fixture trước P7. Chỉ bật P8 sau khi PD và đường đi thực tế được xác nhận. Cập nhật `PROGRESS.md` theo từng phase, lưu kết quả test và quyết định kiến trúc, không coi số /64 tính được là bằng chứng được ISP cấp quyền sử dụng. Giữ bí mật tài khoản PPPoE và lease identifiers.

---
**Những quyết định chưa xác nhận:** IP LAN thật, dashboard port (đề xuất 8080), giới hạn kỹ thuật phiên ISP (gói đã đăng ký 16 line), kích thước IPv6 PD và việc ISP định tuyến từng prefix, cách cấp tài khoản PPPoE, MAC/VLAN bắt buộc, USB-LAN driver và tốc độ, kernel/RAM ổn định, khả năng namespace/macvlan. Tài liệu chủ động chọn namespace làm phương án ưu tiên có điều kiện và host policy routing làm phương án dự phòng; chốt bằng PoC trước khi triển khai phần lõi. Chưa có mã ứng dụng hoặc kết quả kiểm thử phần cứng đi kèm file này.
