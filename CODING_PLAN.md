# MultiWAN — Kế hoạch coding và nghiệm thu

Nguồn: [Đặc tả V2](MultiWAN_Dual_Stack_Proxy_Manager_PLAN_V2.md), đặc biệt mục 7, 9–13 và 15. Đây là backlog đề xuất, chưa có hạng mục triển khai nào được nghiệm thu.

**Mốc đầu tiên:** chạy dashboard trên máy dev, tạo hai WAN giả lập, ngắt WAN 1 và thấy WAN 2 vẫn online. Không cần quyền root, tài khoản ISP hay box. **Mốc phát hành v0.1.0:** lặp lại trên ARM64 với hai WAN thật, kiểm tra cả đường ra và phục hồi. Không lấy demo thay cho nghiệm thu.

## 1. Sprint đầu — 5 ngày công dự kiến

Mỗi dòng là một PR độc lập, theo thứ tự merge. Dùng cấu trúc thư mục mục 9; giữ file đặc tả gốc làm nguồn duy nhất.

| Ngày / PR | Tệp và phần việc | Kiểm tra bắt buộc |
|---|---|---|
| 1 / 01 | README.md, PROGRESS.md, pyproject.toml, requirements.lock, app/main.py, tests/conftest.py. Python 3.12, FastAPI, pytest, SQLite tạm; tạo CI Linux. | Cài từ môi trường sạch; GET /healthz trả 200; import app không mở listener proxy, gọi lệnh Linux hay đòi root. |
| 2 / 02 | scripts/preflight.sh và docs/PREFLIGHT.md: báo cáo chỉ đọc về OS/ARM64, kernel/Oops, RAM, disk, NIC/driver, route quản trị, PPP/plugin và công cụ mạng. | Fixture đủ, thiếu plugin, thiếu quyền đọc log, có Oops. Phân biệt PASS/WARN/BLOCK/UNKNOWN; không tự cài gói hoặc sửa mạng. |
| 3 / 03 | app/schemas/, agent/rpc.py, tests/fakes/: hợp đồng WAN, endpoint, job, event; FakeAgent nhận kịch bản lỗi và đồng hồ giả. | Từ chối thao tác ngoài danh sách, port trùng và ID sai; sự kiện cũ không ghi đè phiên mới; dữ liệu nhạy cảm không xuất hiện trong lỗi. |
| 4 / 04 | migrations/001, app/db/, app/services/wan_service.py: lưu cấu hình và trạng thái quan sát riêng; hàng đợi tuần tự theo WAN. | Tạo hai WAN, xóa một không đổi ID còn lại; gửi lại cùng yêu cầu chỉ tạo một job; restart không nhân đôi bản ghi. |
| 5 / 05 | app/api/, app/templates/, app/static/: trang dev chỉ bind loopback, nhãn MÔ PHỎNG, Jinja2 + Bootstrap local. Tạo WAN, xem job, ngắt/kết nối lại qua fake. | Hai WAN có cặp port 31001/32001 và 31002/32002. Ngắt WAN 1 chỉ vô hiệu hóa endpoint 1, reconnect giữ port. Chế độ production từ chối fake. |

Lệnh mục tiêu sau PR 05 (chưa có ở repo hiện tại):

    python -m pytest -q tests/unit tests/integration -m "not hardware and not privileged"
    python -m uvicorn app.main:create_demo_app --factory --host 127.0.0.1 --port 8080

Tách test phần cứng khỏi bộ mặc định bằng cơ chế opt-in; không để pytest tự quay PPPoE. Nếu chưa có box sau PR 05, tiếp tục UI, migration, auth và test giả lập; chưa chốt backend mạng.

## 2. Hợp đồng để các module ghép được với nhau

- Web không root → service → cổng AgentClient → FakeAgent hoặc Unix socket → agent duy nhất quản lý mạng. UI không truyền lệnh shell. Agent kiểm tra lại dữ liệu và chỉ nhận thao tác định kiểu. Secret thật nằm ngoài SQLite và repo; web lưu tham chiếu.
- API /api/v1 theo mục 7.2. Thao tác dài trả 202 và job_id; job đi từ queued → running → succeeded/failed. Khóa theo wan_id, chống lặp bằng request_id. Lưu generation trong event để bỏ hook đến muộn.
- DB theo mục 7.1. Cấu hình mong muốn không đồng nghĩa với trạng thái online. Ràng buộc duy nhất cho port, kiểm tra xung đột dịch vụ trước apply. Không suy ra IP public từ IP PPP.
- Dashboard đọc cache mỗi 5–10 giây. Health monitor kiểm tra riêng mỗi 60–120 giây/WAN, giới hạn đồng thời. Lỗi dịch vụ đo chỉ làm dữ liệu cũ đi, không tự redial.
- Mỗi thay đổi mạng có bước kiểm tra trước, ghi nhận trạng thái cũ, apply, xác minh SSH và đường ra, hoàn tác khi lỗi. Chỉ dọn tài nguyên do ứng dụng sở hữu. Thử hoàn tác trong lab trước khi áp dụng trên box.

## 3. Backlog sau sprint đầu

Ước lượng cho một lập trình viên, không tính thời gian chờ thiết bị, ISP hoặc chạy tải dài. P0 dưới đây chỉ tính phần xác minh thật sau PR 02.

| Phase / ngày công | PR theo thứ tự | Điều kiện chuyển tiếp |
|---|---|---|
| P0 / 1–2 | 06: chạy preflight trên box; ghi docs/hardware/P0.md đã ẩn định danh; kiểm tra nguồn, nhiệt, tải và USB-LAN. | SSH ổn định, không Oops khi thử tải, xác định đúng hai NIC và phương án khôi phục. Nếu log không đọc được thì chưa kết luận đạt. |
| P1 / 2–4 | 07: PoC tách khỏi dịch vụ production; 08: docs/adr/001-network-backend.md ghi bằng chứng và quyết định. | Sau khi chủ thiết bị cho phép, thử 1 rồi 2 phiên. Đo từng đường ra, so sánh route quản trị trước/sau và sau cleanup. Ưu tiên namespace nếu đạt; chỉ chọn policy routing khi đã kiểm chứng riêng. Cả hai chưa đạt thì dừng P2 thật. |
| P2 / 4–6 | 09: agent/networking.py và firewall.py; 10: pppoe.py, hook, reconcile.py và retry có giới hạn. | Linux lab rồi box: mất PPP 1 thì lưu lượng line 1 dừng, không đi LAN hay WAN 2; WAN 2 và SSH vẫn hoạt động. Apply hai lần không tạo tài nguyên trùng. |
| P3 / 3–5 | 11: agent/proxy.py, cấu hình 3proxy ARM64 ghim phiên bản, ingress LAN có xác thực; 12: health_monitor.py và metrics.py. | Thử cả HTTP CONNECT và SOCKS5 TCP trên từng line; kiểm tra DNS, IP quan sát, từ chối sai mật khẩu, đổi IP vẫn giữ port; không mở từ Internet. |
| P4 / 4–6 | 13: đăng nhập, session, CSRF và wizard; 14: CRUD account/WAN/proxy, job, nhật ký, export TXT/CSV; 15: thay fake bằng RPC thật. | Chạy trọn luồng tạo hai WAN từ web LAN. Export mặc định không có mật khẩu; thao tác hàng loạt có xác nhận; refresh không phát sinh kiểm tra IP mới. |
| P5 / 2–4 | 16: deploy/systemd và reconcile khi boot; 17: backup/restore và phục hồi USB-LAN. | Reboot, rút/cắm USB, restart agent giữa job: không nhân đôi PPP/listener, không bật lại WAN đã tắt; phục hồi bản sao trên môi trường thử. |
| P6 / 3–5 | 18: install/upgrade/uninstall, rollback migration; 19: docs/INSTALL.md, SECURITY.md, TROUBLESHOOTING.md và biên bản release. | Cài sạch ARM64, thử nâng cấp và quay về bản trước trên bản sao, đạt checklist mục 11 và MVP mục 13 rồi mới gắn tag v0.1.0. |

**Tổng đến MVP: 24–37 ngày công** gồm sprint đầu. Đây là ước lượng lập kế hoạch, cần tính lại sau P1. Không cam kết 16 line từ kết quả hai line.

## 4. Dual Stack sau IPv4

1. **PR 20 trước P7:** test fixture pool /48, /54, /56, /60, /64, /128, overlap, index sai, preferred/valid lifetime, đổi prefix và firewall. Tính subnet theo nhu cầu, không tạo danh sách toàn bộ. Test migration V1 giữ nguyên port và tham chiếu bí mật, IPv6 mặc định tắt.
2. **P7 / PR 21:** xác minh IPv6CP và bằng chứng IA_PD/IAPREFIX trên 1 rồi 2 line. Đo đường ra từng subnet nếu được cấp. Chỉ có IPv6 WAN không chứng minh có PD. Không có PD thì báo NO_PD, giữ IPv4, hoãn phần cấp phát P8.
3. **P8 / PR 22–24:** lease và allocation → endpoint theo family → IPv6 Manager. Khi đổi prefix, đóng endpoint bị ảnh hưởng trước, chỉ mở lại sau khi xác minh. Test IPv6-only không chuyển sang IPv4; mất PD không làm rớt IPv4. Đối chiếu mục 15.7–15.8.
4. **Nghiệm thu tải:** tăng 2 → 5 → 10 → 16 trong giới hạn hợp đồng. Ghi CPU/RAM/nhiệt/disk, kết nối, băng thông, lỗi và thời gian phục hồi từng mức. Dừng tăng nếu có Oops, mất SSH, sai đường ra hoặc thiếu tài nguyên. Chạy tải 24–72 giờ ở mức mục tiêu. Đo giới hạn endpoint riêng.
5. **P9:** chỉ xếp lịch báo cáo, cảnh báo và quản trị từ xa sau nghiệm thu lõi.

## 5. Quy tắc bàn giao

Mỗi PR cập nhật README và PROGRESS.md: phase, commit, môi trường (fake/Linux lab/box), lệnh test, kết quả thực, đường dẫn bằng chứng đã che dữ liệu, rollback và việc còn chặn. Dùng NOT_RUN, BLOCKED, PASS hoặc FAIL riêng cho từng môi trường. Không lưu mật khẩu, capture thô hay định danh thuê bao vào Git.

Đầu vào trước P1: báo cáo preflight đã che thông tin riêng, NIC quản trị và uplink, topology ONT bridge, yêu cầu VLAN/MAC, mô hình tài khoản, giới hạn phiên, thời gian được phép thử và cách truy cập dự phòng. Không cần gửi mật khẩu.

## 6. Prompt bắt đầu PR 01

> Đọc đặc tả V2 mục 9, 13 và CODING_PLAN.md. Chỉ triển khai PR 01. Tạo skeleton Python/FastAPI, cấu hình phụ thuộc có lock, healthz, pytest với SQLite tạm, CI Linux và hướng dẫn chạy local. Không thay đổi mạng, không dial PPPoE, không cài dịch vụ. Chạy test thực tế, ghi lệnh và kết quả vào PROGRESS.md, nêu phần chưa chạy và dừng trước PR 02.

## Cập nhật phạm vi 13/12/2026 — áp dụng từ PR 03

Linux ARM64 và x86-64 là hai nền tảng mục tiêu ngang nhau. Web có thể chạy native hoặc Docker Compose. Preflight và agent mạng chạy trên host Linux; không cấp quyền quản trị host cho container. P0–P6 cần biên bản riêng mỗi kiến trúc. Không suy từ test giả lập sang nghiệm thu phần cứng. Ghi nhật ký tại progress.md.
