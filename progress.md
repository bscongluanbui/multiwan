# Tiến trình MultiWAN

Sau mỗi phiên làm việc, thêm mục mới: ngày, phạm vi, thay đổi, lệnh test, kết quả, tồn đọng và bước tiếp. Dùng duy nhất progress.md (chữ thường).

## 2026-12-13 · Sprint đầu · PR 01 — PASS local

- Khởi tạo Git main cục bộ, chưa commit/push. Tạo skeleton, FastAPI GET /healthz, fixture SQLite tạm, lockfile, CI Ubuntu và README. Không thay đổi mạng hay cài dịch vụ.
- Windows, CPython 3.12.0, uv 0.9.7. Cache mặc định bị từ chối ghi; dùng UV_CACHE_DIR=.uv-cache. uv sync --python 3.12 và uv export --locked --format requirements-txt -o requirements.lock thành công.
- Hai lượt pytest trong sandbox treo ở integration, đã dừng. Chạy ngoài sandbox: .venv/Scripts/python.exe -m pytest -q → 3 passed, 1 warning in 2.13s (exit 0). Kiểm tra SQLite tạm, import không bind/connect/chạy lệnh, GET 200 và POST 405. Starlette cảnh báo TestClient dùng httpx cũ; cần xử lý ở lượt bảo trì.
- Linux CI và ARM64: NOT_RUN. Không có thay đổi hệ thống cần hoàn tác; môi trường cục bộ nằm trong .venv.
- Tiếp: PR 02 — preflight chỉ đọc và fixture cho trường hợp thiếu plugin, thiếu quyền đọc log, kernel Oops.

## 2026-12-13 · Sprint đầu · PR 02 — PASS local

- Thêm scripts/preflight.sh và preflight.py, docs/PREFLIGHT.md, quy tắc LF và 11 ca test mới. Chỉ kiểm kê; không thay đổi mạng, không cần rollback hệ thống. Chưa commit.
- Windows Python 3.12: .venv/Scripts/python.exe -m pytest -q tests/unit → 13 passed in 1.06s. Git Bash bị chặn trong sandbox; chạy lại ngoài sandbox: bash -n scripts/preflight.sh → exit 0; .venv/Scripts/python.exe -m pytest -q → 14 passed, 1 warning in 1.75s (exit 0). Cảnh báo TestClient như PR 01.
- Fixture xác nhận thiếu plugin và Oops → BLOCK, thiếu quyền đọc log → UNKNOWN. Thu thập dữ liệu thật Linux/ARM64 và CI: NOT_RUN; P0 chưa nghiệm thu.
- Tiếp: PR 03 — schema WAN/endpoint/job/event, hợp đồng AgentClient và FakeAgent.

## 2026-12-13 · PR 03 + đa kiến trúc — PASS local

- Mục tiêu Linux ARM64 và x86-64 (không gồm 32-bit). Mở rộng preflight, thêm Dockerfile, runtime lock, Compose, CI hai kiến trúc và cập nhật kế hoạch. Container chỉ chứa web, không có quyền điều khiển host.
- Schema WAN/endpoint/job/event, AgentClient, dispatch giới hạn thao tác, FakeAgent với đồng hồ giả, lỗi mất link, chống lặp, bỏ event cũ. Chưa có RPC thật hoặc hàng đợi bền vững.
- Windows: .venv/Scripts/python.exe -m pytest -q → 30 passed, 1 warning in 2.31s (exit 0, cảnh báo TestClient). docker compose config -q → exit 0.
- Docker Desktop: docker buildx build --platform linux/amd64,linux/arm64 -t multiwan-web:pr03 --load . → exit 0. GET /healthz trong container cô lập read-only: x86_64 và aarch64 UID 10001 đều trả {"status":"ok"}. ARM64 giả lập lần đầu connection refused khi gọi sớm; lần sau chờ khởi động rồi GET đạt. Chưa xác nhận trạng thái Docker healthy trên ARM64. Container thử đã dừng và tự dọn, image giữ local.
- NOT_RUN: CI, box thật, PPPoE. Chưa commit/push. Dừng Compose nếu triển khai bằng docker compose down.
- Tiếp theo PR 04: SQLite, migration, job queue theo WAN.

## 2026-12-13 · PR 04 — PASS local

- SQLite WAL migration 001: wans, proxy_endpoints, wan_runtime, jobs. Tách trạng thái mong muốn và quan sát. ID WAN không tái dùng, cổng duy nhất. FIFO theo WAN, chống trùng request_id, không giữ khóa ghi trong lúc gọi agent. Khi recover: giữ queued, đánh dấu running bị gián đoạn, bỏ trạng thái cũ và giữ generation.
- Windows Python 3.12: .venv/Scripts/python.exe -m pytest -q tests/integration/test_storage.py → 7 passed in 1.06s; .venv/Scripts/python.exe -m pytest -q → 37 passed, 1 warning in 2.23s (exit 0, TestClient).
- docker build -q -t multiwan-web:pr04 . → exit 0; container native --rm --network none --read-only --tmpfs /tmp tạo SQLite tạm và WAN 1 HTTP 31001/SOCKS5 32001 (exit 0). Không thay dữ liệu thật; container tự dọn. Chưa chạy lại ARM64, CI, box thật. Chưa commit/push.
- Tiếp: PR 05 — dashboard mô phỏng loopback, nối web với service, worker và FakeAgent. Compose chưa có volume SQLite; chưa có thao tác mạng thật.

## 2026-12-13 · PR 05 — PASS local

- Dashboard Jinja2, Bootstrap 5.3.3 local, API overview/WAN/jobs, worker SQLite và FakeAgent. Tách factory demo, yêu cầu MULTIWAN_MODE=demo; Docker loopback 8085, volume riêng.
- docker compose -p multiwan-demo -f compose.yaml -f compose.demo.yaml up --build --wait --wait-timeout 75 → exit 0, Healthy. Để chạy tại http://127.0.0.1:8085/. Dừng giữ dữ liệu: docker compose -p multiwan-demo -f compose.yaml -f compose.demo.yaml down.
- .venv/Scripts/python.exe -m pytest -q → 39 passed, 1 warning in 2.87s (exit 0, TestClient). Test thêm/xóa, restart, cách ly WAN, giữ cổng, từ chối chạy demo trong production. python tests/demo_smoke.py → UI PASS 2 / 2 (exit 0, Edge headless, tắt/bật/reconnect và kiểm tra tràn trang ở 390px).
- Chưa test PR 05 trên ARM64, CI hay PPPoE thật; chưa commit/push. Kết thúc sprint mô phỏng. Tiếp PR 06/P0: thu thập preflight trên thiết bị Linux thật và xác minh phần cứng trước PoC.

## 2026-12-13 · PR 06/P0 — chờ xác nhận máy thử

- Thêm --p0 vào scripts/preflight.py và docs/hardware/P0.md. Windows: .venv/Scripts/python.exe -m pytest -q → 42 passed, 1 warning in 3.28s. Docker cô lập chạy python -B - --p0 → container_detected=true, p0=BLOCKED, exit 2 đúng dự kiến.
- SSH tới server LAN do chủ máy chỉ định: Host key verification failed (exit 1), chưa biết khóa ED25519. Chưa đăng nhập, chưa đổi máy đích hoặc mạng. Chờ fingerprint tin cậy và tên user SSH. Server chưa kết nối đủ hai LAN. Box Armbian ARM64 NOT_RUN.

## 2026-12-13 · P0 — xác minh ED25519 PASS, SSH BLOCKED
- Git OpenSSH đọc khóa và ssh-keygen đối chiếu khớp fingerprint chủ máy cung cấp. SSH BatchMode với khóa host tạm: Permission denied (publickey,password), exit 255. Đã dọn file tạm. Chưa chạy preflight trên server; cần đăng nhập tương tác hoặc chạy tại máy đích.

### P0 — 13/12/2026
Chủ máy báo đã chạy xong. Chưa nhận JSON trong chat hoặc thư mục gốc repo; chờ kết quả để đánh giá, không cần chạy lại nếu PowerShell còn hiển thị.

### 13/12/2026 · PR 06/P0 — nhận báo cáo server, BLOCKED
Đã đối chiếu JSON do chủ máy gửi với scripts/preflight.py và cập nhật docs/hardware/P0.md. Armbian noble ARM64, /dev/ppp có mặt. Chưa thấy nft, pppd và plugin; kernel log UNKNOWN, chưa đủ hai LAN. Chưa xác định nguyên nhân cảnh báo đóng socket. Chỉ cập nhật tài liệu, không sửa server hoặc chạy lại test. Tiếp theo kiểm tra gói/PATH và log kernel trước khi quyết định cài đặt.

13/12 P0: chủ máy xác nhận dùng Wi-Fi. SSH BatchMode exit 255, chưa thử mật khẩu. Thêm scripts/p0-box.ps1 cho đăng nhập trực tiếp, đã kiểm tra cú pháp, chưa chạy trên box. Không đổi mạng, chưa thử x86.

13/12 P0 — ưu tiên x86, tạm dừng Armbian. SSH BatchMode đến máy x86 với user mặc định <local-user>: Permission denied (publickey,password), exit 255; chưa xác minh OS/CPU. scripts/p0-x86.ps1 đã kiểm tra cú pháp, chờ đăng nhập tương tác; kết quả riêng .p0-x86.json.

13/12/2026 · P0 x86: SSH Plink thành công, python3 -B - --p0 exit 2 BLOCKED (báo cáo .p0-x86.json cục bộ). dpkg-query và apt-cache xác nhận chưa cài ppp. Kiểm tra bổ sung exit 0, kernel_matches=0. Xem docs/hardware/P0.md. Chưa cài đặt hay đổi mạng. Armbian tạm dừng.

13/12/2026 · PR06 x86 — phần mềm và tải ngắn PASS, P0 còn chờ LAN thứ hai và xác nhận console. Cài duy nhất ppp 2.4.9-1+1.1ubuntu4 exit 0; python3 -B - --p0 exit 1 REVIEW_REQUIRED, không còn thiếu công cụ/plugin. Đối chiếu dmesg riêng: 0 lỗi khớp. Tải một luồng 60 giây exit 0, đỉnh 70 °C, SSH ổn định, route không đổi. Báo cáo .p0-x86-after.json và docs/hardware/P0.md. Chưa P1, không sửa Armbian.

## 13/12/2026 · Quản trị mô phỏng v2 — PASS local

- Sáu nhóm việc không phụ thuộc LAN: dashboard, tài khoản admin/viewer và Argon2id, cấu hình hệ thống, hồ sơ WAN IPv4/IPv6/Dual mẫu, sao lưu JSON + khôi phục giao dịch + CSV, Docker Compose đa kiến trúc. Chỉ local, chưa thay đổi server hay mạng.
- SQLite backup /srv/demo/pre-admin-v1.sqlite trong volume cũ: integrity ok, 2 WAN; migration 002 trên volume chính: user_version=2, integrity ok, 2 WAN. Không đặt sẵn admin. README có hướng dẫn chạy và phương án quay về bản sao v1.
- .venv/Scripts/python.exe -m pytest -q → 43 passed, 1 warning in 4.49s (exit 0, Starlette TestClient). node --check app/static/manage.js → exit 0.
- docker compose -p multiwan-demo -f compose.yaml -f compose.demo.yaml up --build --wait --wait-timeout 90 → Healthy, localhost:8085, session setup=True. python tests/management_smoke.py trên QA riêng → PASS admin, IPv6, backup/restore, viewer, mobile (exit 0); đã dọn QA.
- docker buildx build --platform linux/amd64,linux/arm64 -t multiwan-web:admin-v2 --load . → exit 0, không push. Chưa chạy bản mới trên ARM thật hoặc CI. Chưa kiểm tra CSV qua UI.
- Còn lại: LAN thứ hai và console dự phòng cho P0, P1–P3 thật, secret store PPPoE, xác thực proxy, kiểm chứng egress/PD, recovery host, tải dài. Không coi màn hình IP mẫu là kết quả cấp IP của ISP.

### 13/12/2026 · Rà soát backlog không phụ thuộc LAN
Đối chiếu cây mã với mục 4.3 và 9 của đặc tả. Ưu tiên tách web khỏi FakeAgent, củng cố đăng nhập/restore, bổ sung quản lý tài khoản PPPoE và proxy, RPC thử nghiệm, nhật ký, metrics, IPv6 fixture và đóng gói. Chỉ rà soát, không đổi ứng dụng, không chạy lại test hay thay đổi mạng.

13/12 · Sprint 1–2 · migration 003, bootstrap, sessions, Operator, RPC Unix dry-run, account references/limits, secret write-only và policy từng proxy. Trước triển khai đã backup DB v2 (integrity ok), tag rollback-v2. 43 passed, 1 warning sau thay đổi backend. Chờ test RPC Docker riêng.

13/12 · Sprint 3–5 · Giám sát, biểu đồ giả lập, lỗi link, lease mẫu, audit, archive JSON, CLI sao lưu SQLite. 53 passed, 1 warning; coverage app + agent 85%. QA browser riêng 18085 PASS admin, IPv6, backup/restore, viewer, mobile và kiểm tra Unix RPC. Đang kiểm tra đóng gói.

### 13/12/2026 · Sprint 6–7 · Docker local đã triển khai, chưa nghiệm thu production

- Docker lab 127.0.0.1:8085, agent + web healthy. Đã nâng schema 2→3, giữ hai WAN ONLINE mô phỏng. GET /healthz → {"status":"ok"}, session setup=True; chưa tạo tài khoản thay người dùng. Mã một lần qua scripts/setup-code.ps1, không ghi mã vào repo.
- docker buildx build --platform linux/amd64,linux/arm64 --load -t multiwan-web:lab . → exit 0. Import và tạo DB ARM64 giả lập → aarch64 3. Git Bash sh -n toàn bộ scripts/*.sh PASS. Compose TLS config hợp lệ. Native systemd, CI GitHub, TLS thực, Telegram và chạy trên ARM thật NOT_RUN.
- QA Edge riêng 18085: PASS admin, IPv6, backup/restore, viewer, mobile; có thử CSV, link down/up, Unix RPC. Đã dọn project QA. Backup từ volume chỉ đọc lần đầu lỗi WAL, đã sửa app/backup.py, thử lại bản WAL cũ và file portable v3 đều integrity: ok. Image multiwan-web:rollback-v2 mở bản sao /srv/demo/before-sprints.sqlite trong tmpfs: rollback schema integrity count 2 ok 2. Không hạ DB đang dùng.
- .venv/Scripts/python.exe -m pytest -q --tb=short --cov=app --cov=agent --cov-fail-under=80 → 58 passed, 1 warning in 12.79s, coverage 86.23%, exit 0. Cảnh báo Starlette TestClient. Chi tiết docs/SPRINTS.md. Chưa commit/push, không chạm cấu hình server; P0 còn thiếu LAN và console. Không gắn tag RC.

### 13/12/2026 · Tự đặt tên WAN, PPPoE chính và dải IPv6
- Tên trống lấy WAN NN nhỏ nhất còn trống, ID ổn định. Hồ sơ chính gán cho WAN chưa có hồ sơ và WAN mới trong giới hạn. IPv6 Manager cho xem trước/lưu/xóa một dải 1–64 endpoint mỗi WAN, HTTP hoặc SOCKS5; kiểm tra tràn port, trùng, giới hạn /64. Chỉ mô phỏng.
- pytest -q --tb=short --cov=app --cov=agent --cov-report=term --cov-fail-under=80: 60 passed, 1 warning in 14.12s, 86.85%. Edge QA: sau khi sửa assertion IPv6 tự bật, PASS tạo WAN 03 dùng chung PPPoE, 34501–34503, CSV, restore, viewer, mobile. QA đã dọn.
- Snapshot /srv/demo/pre-ipv6-range.sqlite; image dự phòng multiwan-web:pre-ipv6-range. Build amd64/arm64; localhost:8085 web + agent healthy, v6count có mặt. Không thay đổi server thật.

13/12 · Rà soát phương án một LAN: Wi-Fi quản trị + Ethernet PPPoE là ứng viên thay hai cổng dây. Chưa nghiệm thu; giữ nguyên SSH e1000e x86. Không thay đổi cấu hình.

### 13/12/2026 · Cấu hình mạng 4 mô hình · PASS lab
- Thêm trang Cấu hình mạng và API admin: ưu tiên Wi-Fi quản trị + Ethernet PPPoE, Dual Ethernet, VLAN trunk, LAN dùng chung. Nhập báo cáo Linux, kiểm tra loại card/đường SSH/default/VLAN, lưu SQLite, chống ghi đè cấu hình cũ và hoàn tác một bước. Chỉ lưu dự định; không thay cấu hình host.
- scripts/network_inventory.py chạy chỉ đọc trên x86: NIC-14 e1000e up là SSH và default, NIC-19 iwlwifi down. Đã thử và từ chối gán NIC-14 làm WAN riêng. Báo cáo .p0-x86-network.json không đưa vào Git. Chưa thử trên Armbian.
- pytest -q --tb=short --cov=app --cov=agent --cov-report=term --cov-fail-under=80 → 76 passed, 1 warning in 16.49s (exit 0, Starlette); coverage 87.97%. Edge QA thử cả 4 mô hình, lưu VLAN và undo về Wi-Fi PASS. Build Docker AMD64/ARM64; dự phòng pre-topology.sqlite và multiwan-web:pre-topology. localhost:8085 có topMode, /healthz ok, web + agent healthy. Dọn QA riêng. P0 chờ xác minh đường quản trị độc lập, uplink và console trước P1.

13/12 · PPPoE / Proxy: bổ sung tên đăng nhập riêng với bí danh. Lưu mã hóa, cập nhật cùng giao dịch, bỏ trống mật khẩu để giữ bản cũ. pytest 77 passed, 1 warning, coverage 88,18%. Edge QA thêm và sửa username PASS. Backup pre-ppp-user.sqlite; localhost:8085 có pppUsername, healthz ok. Chỉ mô phỏng.

### 13/12/2026 · Cấu hình box 2 LAN và HTTP/SOCKS5 IPv6 song song
- Đã đọc đoạn chat, dùng mẫu LAN1 Bridge → Ethernet tích hợp, LAN4 Routing → USB-LAN quản trị. Thêm DHCP/tĩnh/DHCP + IP phụ, xử lý VLAN modem hoặc host, cảnh báo console và báo cáo NIC cũ. Không dùng lại IP của box cũ.
- Dải IPv6 giữ cách tính nhiều /64, hai port đầu riêng. Agent lab nhận 4 endpoint cơ sở, cấu hình dải lưu trong profiles. Chưa tạo listener thật. Bằng chứng và checklist: docs/DUAL_LAN_PILOT.md.
- pytest -q --tb=short --cov=app --cov=agent --cov-report=term --cov-fail-under=80 → 80 passed, 1 warning (Starlette), 88.40%, exit 0. Test 16 WAN/64 endpoint cơ sở, trùng dải, restore, giới hạn /64. Edge QA PASS mẫu USB + DHCP phụ, 3 subnet/6 port v6, backup và restore. Dọn QA.
- Build Docker AMD64/ARM64. Snapshot /srv/demo/pre-dual-v6.sqlite và tag multiwan-web:pre-dual-v6. Dashboard localhost:8085 web + agent healthy, topBox và v6socks có mặt. Không sửa modem, máy x86 hay box cũ. Chờ LAN thật, xác minh P0 trước PPPoE và PD.

### armbian-3 · chuẩn bị môi trường native
SSH Plink qua Tailscale. Đã tạo env-arm3 không dùng root; SHA256 lock chuẩn hóa LF af7040815328759d49ca956f2e081040efcff49180894c3c5c9f5e6132d38010 trùng bản local. pip install --only-binary=:all: --require-hashes; pip check → No broken requirements found. Smoke test exit 0: SQLite JSON, Argon2, Fernet, socketpair PASS; FastAPI/Uvicorn import OK. sudo -n yêu cầu mật khẩu. apt-get -s --no-install-recommends install ppp nftables: thêm 5, nâng 0, gỡ 0. scripts/arm3-environment.ps1 chỉ lưu local, đã kiểm tra cú pháp, chưa thực thi bước sudo. Chưa triển khai ứng dụng. Xem docs/hardware/P0.md.

### armbian-3 · hoàn tất cài gói hệ thống
sudo -n true PASS. sudo -n env DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l apt-get -y --no-remove --no-install-recommends install ppp nftables → exit 0, 5 gói mới, không nâng/gỡ; route_unchanged. Kiểm tra SSH lại: pppd thường Permission denied; sudo -n /usr/sbin/pppd --version → 2.4.9; nft 1.0.9; plugin PPPoE và /dev/ppp đủ, dpkg --audit không báo lỗi, pip check PASS. Sửa lệnh xác minh trong helper local. Không mở dịch vụ hay dial. P0 còn Ethernet down, chưa thử tải/hai NIC. Xem docs/hardware/P0.md.

### 2026-12-13 · ARM3 Native và dashboard LAN
Đã triển khai lab-8a4712a8, sau đó lan-93ed96ee. Agent/web systemd user enabled, active, Linger=yes; đã thử restart dịch vụ, chưa reboot. app/demo.py hỗ trợ MULTIWAN_ADMIN_LAN; override ~/.config/systemd/user/multiwan-lab-web.service.d/lan.conf chỉ bind Wi-Fi 192.168.31.93:8085, subnet /24, --no-proxy-headers. Thay thế localhost. Edge headless từ Windows 192.168.31.10: trang chính 200, hiện mã thiết lập (ô nhập), healthz 200, overview chưa đăng nhập 401. Cần giữ IP DHCP, chưa thử PPPoE thật/2 LAN. Khôi phục localhost: chuyển current về releases/lab-8a4712a8, chuyển lan.conf ra ngoài drop-in, systemctl --user daemon-reload rồi restart multiwan-lab-web.

### 2026-12-13 · ARM3 /boot 94% → 61%
Trống 18 → 100 MiB. Sao lưu 4 tệp 6.12.120-ophub (vmlinuz, uInitrd, initrd.img, System.map) tại /var/backups/multiwan-boot-612, SHA256SUMS OK trước khi dọn. uEnv.txt, kernel/initrd 6.18.67, zImage và uInitrd dự phòng giữ nguyên checksum. Dashboard healthz OK, chưa reboot.

### 2026-12-13 · Box thay thế, P0 hai LAN
Native lan-93ed96ee có sẵn, pip check OK, agent/web active enabled, linger yes, Windows HTTP 200 healthz ok. ARM64 6.18.67-ophub RAM 1930 MiB. eth0 meson8b-dwmac 192.168.1.5 100 full; eth1 USB r8152 192.168.1.4 1000 full. Cùng gateway 192.168.1.1, mỗi cổng ping 3/3, lỗi RX/TX 0. PPPoE Discovery hai lượt đảo thứ tự: eth1 PADO 2/2, eth0 timeout 2/2. Đề xuất WAN eth1, quản trị wlan0 192.168.31.93 metric 50. Route giữ nguyên. Chưa quay số, test tải, IPv6-PD hay tách subnet LAN.

ARM3: eth1 UP, chưa có profile PPPoE NetworkManager. Đã tạo ~/.local/bin/mw-first-pppoe (bash -n PASS), chờ chủ máy nhập thông tin ISP tại box; chưa xác nhận IPv4/IPv6.

ARM3: sửa mw-first và helper từ ifname * sang ppp0 trên eth1, bash -n OK. Kích hoạt không tương tác thiếu secret (flags 2), PAP failed. Chưa có IPv4/IPv6 PPP, chưa xác định giới hạn line. Cần nhập tại prompt nmcli --ask.

### 2026-12-13 · ARM3 Native thật, một line
scripts/native_line.py, native_web.py/html, arm3-native-units.sh. Box: ~/.local/share/multiwan-lab, mw-native enabled active, Lab agent/web disabled. Dashboard riêng chỉ admin, dùng lại tài khoản và hồ sơ ppp.home, không chạy mô phỏng. Windows GET /healthz ok native, /line và POST /line/up chưa đăng nhập 401. Chưa kiểm thử thao tác UI sau đăng nhập. Chỉ điều khiển mw-first eth1; không tự tạo WAN. Một lần quay thật bằng stdin: PAP authentication failed, offline, chưa có IP. Giữ route Wi-Fi. mw-retry.timer đã hẹn một lần 17:32:49 +07; tra systemctl --user status mw-up.service. Chưa xác minh IP/PD. Trở lại Lab nếu cần: hủy timer, tắt mw-native rồi bật multiwan-lab-agent và multiwan-lab-web; thao tác này không ngắt PPP.

### 2026-12-13 · Native retry 10 phút
Đã thay lịch 60 phút bằng mw-retry.timer mỗi 10 phút sau thất bại, tự ngừng khi thành công, hủy hẹn hoặc ngắt. Lịch đầu 16:44:19 +07. Test timer độc lập rút ngắn: 2 lượt (lỗi rồi thành công), inactive. Health Native OK; chưa xác nhận IP thật. Bản sao backup-before-retry10 trên box.
Sau khi reload systemd kết thúc kiểm thử, lịch kế tiếp là 16:44:46 +07.

### 2026-12-13 17:51 +07 · Native dual stack PASS
NetworkManager NoSecrets khi PPP yêu cầu mật khẩu. scripts/native_line.py dùng D-Bus UpdateUnsaved tạm thời và khôi phục flags=2 trong finally; cần python3-dbus hệ thống. Backup native_line.before-nm.py trên box. PAP succeeded, mw-first activated eth1 → ppp0. curl -4/-6 --interface ppp0 HTTPS đều 200; 1 IPv4 và 2 IPv6 global cùng /64, chưa xác nhận DHCPv6-PD. Wi-Fi IPv4 metric 50, PPP 750, retry inactive, health native OK.

### ARM3 · IPv6 phiên PPPoE hiện tại
scripts/native_ipv6_session.py apply: 30 địa chỉ /128 mới từ cùng /64 trên ppp0. HTTPS Cloudflare trace gắn thiết bị và IP nguồn: 30/30 khớp. Danh sách ipv6-verified.txt. Không thay route; mất khi ngắt PPP; chưa kiểm tra PD.

### 2026-12-13 · IPv6 Manager Native trên ARM3
scripts/native_ipv6_manager.py + arm3-ipv6.sh, native_web.py/html. mw-ipv6.timer enabled, kiểm tra mỗi 30s sau lượt trước. Khi mw-first/ppp0 có prefix hợp lệ, đồng bộ 0–256 IP /128 theo ipv6-count.json, chỉ gỡ IP đã quản lý. Giữ nguyên 30 IP cũ sau thử thật 30 → 31 → 30, IPv4 PPP không đổi. GET / 200 Edge, không lỗi JS, POST /ipv6 không đăng nhập 401, healthz OK. Đổi prefix cùng interface và phiên mới PASS với test tách biệt, chưa ngắt PPP để kiểm thử thực; chưa thử thao tác UI sau đăng nhập. Dừng đồng bộ: systemctl --user disable --now mw-ipv6.timer. Bản sao web và danh sách gốc tại ~/.local/share/multiwan-lab/before-ipv6-manager. Không dùng helper cũ native_ipv6_session.py khi đang bật timer.

### 2026-12-13 · Thử thêm WAN 02–04
Tạo mw-02/03/04 trên eth1, metric 751–753, autoconnect off. Mỗi phiên thử một lần, cả ba timeout PADO trước xác thực. Không bật retry thêm. native_line.py nhận profile, dashboard hiển thị 4 trạng thái. WAN 01 vẫn <WAN01-IP>, 30 IP bổ sung, HTTPS v4/v6 200. Chưa đủ 1 giờ kể từ 17:51:21 kết nối WAN 01.

### 2026-12-13 · Retry riêng từng WAN
Đã triển khai arm3-multi-retry.sh, native_line.py và native_web.py/html. Dashboard kết nối WAN 02–04 kèm lịch thử lại 10 phút, xếp hàng bằng line.lock; thành công dừng timer riêng. Ba timer đang active, lịch đầu 18:27:22/22/43 +07. Hủy riêng 04 rồi bật lại PASS, chưa đăng nhập 401. WAN 01 activated và 30 IP bổ sung giữ nguyên. Chưa quan sát kết quả lượt tự quay đầu. Backup before-multi-retry.

### 2026-12-13 · Lưu cấu hình 4 WAN và khôi phục lúc boot
Đã triển khai native_settings.py, arm3-restore.sh, native_ipv6_manager.py và native_web.py/html. ~/.local/share/multiwan-lab/wan-settings.json (0600, fsync + atomic replace). Tự quay khi boot cả 4 WAN; IPv4 31001–31004 mỗi line 1 cổng; WAN 01 giữ 30 IPv6 33001–33030, WAN 02–04 mặc định 0 IPv6 bổ sung. Cổng cố định hoặc range, kiểm tra trùng, đủ số, cổng nghe TCP hiện tại. Chỉ phân bổ, chưa có proxy listener. mw-restore, mw-native, mw-ipv6.timer enabled và Linger=yes. Kiểm tra ghi/đọc tách biệt, port lỗi, Edge form, dry-run boot, 401, health native PASS, danh sách 30 IP không đổi. Chưa thử cúp điện hoặc reboot. Backup trước nâng cấp: before-settings.

### 2026-12-13 · Dashboard Native mới
scripts/native_web.html: điều hướng Tổng quan, IP và cổng, Cấu hình WAN; thẻ thống kê, bảng 4 WAN, kết quả gần nhất, lọc địa chỉ và giao diện tối. Edge dữ liệu thử 360/390/1024/1440 px không tràn trang, lưu dải cổng sau refresh, lọc và hủy hẹn đúng WAN. LAN thật: HTTP 200, HTML khớp sau chuẩn hóa xuống dòng, hiện đăng nhập không lỗi JS, health native OK, ppp0 activated. Backup native_web.html.before-ui-57b3596c. Không restart hay thay cấu hình.

### 2026-12-13 19:29 · Lần quay thành công gần nhất
Đã triển khai last-success riêng từng WAN, chỉ ghi sau kích hoạt mới, không ghi đè khi retry lỗi. WAN 01 17:51:21 +07, 30 IPv6 bổ sung. Từ 18:51:21 đến lúc kiểm tra có 10 timeout PADO, chưa đến xác thực. WAN 02–04 vẫn có timer. Edge kiểm thử 4 kích thước PASS; web Native health OK. Backup before-last-success.

### 2026-12-13 · Hồ sơ PPPoE và IP/cổng theo line
Triển khai native_pppoe.py, native_line.py, native_settings.py, native_web.py/html. Quản trị thêm/sửa hồ sơ mã hóa, service/MTU, gán cho từng WAN khi quay lần sau. Tab IP và cấu hình riêng, preview cổng. Edge kiểm thử giao diện tại 4 kích thước, test thêm/sửa profile tách biệt, xác nhận WAN 01 port 33001–33030, đếm [30,10,0,0]. API chưa đăng nhập 401, health OK. Không quay thử bằng hồ sơ mới; cấu hình cũ giữ nguyên, backup before-pppoe-ui. HTTP LAN chưa có TLS, port chỉ phân bổ.

### 2026-12-13 19:45 · Chẩn đoán PPPoE
19:44:09–19:44:58 +07 eth1: 5 PADI đi, 0 PADO về; RX dropped giữ 210, RX/TX errors 0. WAN 01 HTTPS v4/v6 200. Wi-Fi quản trị là điều kiện CHECK_MANAGEMENT và địa chỉ dashboard. Chưa phân biệt được ONT/ISP, không đổi mạng.

### 2026-12-13 19:46 · Đối chiếu box cũ
Người dùng xác nhận hệ cũ 16 phiên đồng thời, IP và MAC riêng, thấy MTU 1500. Box hiện tại: 4 profile cùng eth1 MTU 1500, 0 macvlan, ppp0 MTU 1492. Chưa xác nhận giới hạn theo MAC. Chưa đổi cấu hình.

### 2026-12-13 19:48 · Đối chiếu ảnh dashboard cũ
Ảnh: WAN 06–16 cùng ghi eth1, MAC khác nhau theo WAN, MTU hiển thị 1500; 14/15 Disconnected. Box: cả 4 profile trực tiếp eth1, không có macvlan, chỉ ppp0 hoạt động. Ba lần timeout PADO 19:44:46–19:45:48. Chưa có bằng chứng ONT/ISP giới hạn theo MAC; không đổi mạng.

### 2026-12-13 19:53 · MAC riêng cho 4 WAN
WAN 01 giữ eth1; WAN 02–04 dùng NetworkManager mwlan02–04, macvlan bridge trên eth1, địa chỉ stable, tự kích hoạt, không DHCP. Đã xác minh 4 MAC khác nhau. native_line.py kiểm tra parent từng profile; native_web.html hiển thị MAC. WAN 02 PAP thành công 19:52:15 +07 ngay lần đầu trên giao diện mới. WAN 01 và 02 có IPv4 riêng, prefix IPv6 riêng, HTTPS v4/v6 qua từng thiết bị HTTP 200, thêm 30/10 IPv6. WAN 03–04 còn offline, đã bật lại lịch retry 10 phút. Giữ Wi-Fi, MTU. Chưa thử reboot hoặc xác nhận quy tắc 1 giờ. Bản sao trước đổi: ~/.local/share/multiwan-lab/before-vnic.

### 2026-12-13 · UI/UX Pro Max — Native
Đã chạy skill cục bộ, chỉnh scripts/native_web.html: theme tối/sáng, thanh trạng thái, lọc WAN, mở IP theo line, điều hướng di động và trang đăng nhập. Edge dữ liệu thử 360/390/860/1024/1440, kiểm tra bộ lọc, chuyển WAN, giữ cấu hình chưa lưu, không lỗi JS. LAN thật: HTTP 200, HTML khớp, health OK, ppp0 và ppp1 activated. Backup native_web.html.before-pro-7ba5c815. Không restart.

### 2026-12-13 · Prefix IPv6 theo WAN
Đã triển khai native_line.py và native_web.html. Kiểm tra WAN 01 df23::/64 (30/30, 33001–33030), WAN 02 e754::/64 (10/10, 33301–33310), loại alias /128. Health OK. LAN4 eth1 .4 Gigabit, LAN1 eth0 .5 100 Mbps; chưa có listener proxy. Backup before-prefix-ui.

### 2026-12-13 · Proxy LAN WAN 01
Squid 6.14, mw-lan.service và mw-lan-refresh.timer enabled active. Cấu hình deploy/arm3-lan. HTTP/HTTPS 192.168.31.93:31001 và 192.168.1.5:31001; ACL nguồn 192.168.31.10 và 192.168.1.3, đích web công cộng 80/443, không SOCKS. Windows qua Wi-Fi xác minh HTTP/HTTPS 200, IPv4 ra <WAN01-IP> qua ppp0, nội bộ 403. Chưa thử từ Ubuntu. Dashboard hiện trạng thái, giữ cổng 31001; kiểm tra lưu tạm PASS. Các cổng khác vẫn chỉ phân bổ. Chưa reboot.

### 2026-12-13 · Bảo mật proxy LAN WAN 01
Đã bật truy cập từ 192.168.1.0/24 và 192.168.31.0/24, cùng cổng 31001. scripts/native_acl.py, native_web.py/html, deploy/arm3-lan/mw-access.service, mw-lan.conf. Tùy chọn Basic nhiều user và whitelist IPv4/CIDR, kết hợp AND. Kiểm thử 4 dạng nhập, 403 IP ngoài whitelist, 407 thiếu tài khoản, 200 hợp lệ, LAN không auth 200. Đã xóa tài khoản thử, hai ô tắt. /access không đăng nhập 401, Windows HTTPS qua proxy ra <WAN01-IP>. Backup before-access và /etc/squid/mw-lan.before-access.

### 2026-12-13 · Chốt repo đa nền tảng
Đối chiếu 8 tệp Native và 6 mẫu dịch vụ với ARM3 theo checksum sau chuẩn hóa LF. Tách tham số host, bổ sung render_native.py, init_native.py và docs/PORTABLE.md. 85 pytest PASS. Docker Desktop: build AMD64 và ARM64 (giả lập), sửa timeout healthcheck; Compose web và agent healthy cả hai, GET /, /healthz và /api/v1/session đều 200. Smoke import Native, migration v3 và range 33001–33030 pass hai nền tảng. PPPoE thật chỉ đã thử trên ARM64. Không đưa key, IP phiên, CSDL hay gói tạm vào bản phát hành.
