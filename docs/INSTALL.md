# Cài đặt và vận hành bản lab

## Docker

Docker Engine/ Desktop với Compose hỗ trợ !override. Dùng đủ ba tệp theo đúng thứ tự. Hai volume simulation và keys lưu dữ liệu và mã hóa riêng, rpc chứa socket; không dùng down -v với dữ liệu cần giữ. UID bên trong container là 10001, không cần privileged. Cổng mặc định 8085 trên loopback, đổi bằng MULTIWAN_PORT. Không dùng chung volume giữa hai bản web.

    docker compose -p multiwan-demo -f compose.yaml -f compose.demo.yaml -f compose.lab.yaml ps
    docker compose -p multiwan-demo -f compose.yaml -f compose.demo.yaml -f compose.lab.yaml exec -T web cat /srv/keys/setup.token
    docker compose -p multiwan-demo -f compose.yaml -f compose.demo.yaml -f compose.lab.yaml down

Chỉ đọc mã trên terminal riêng trong lần đầu. Trên Linux: sh scripts/docker-lab.sh start | status | snapshot | stop (chọn một hành động). File .env.example không chứa mật khẩu. Build image đa kiến trúc với builder tương thích:

    docker buildx build --platform linux/amd64,linux/arm64 --load -t multiwan-web:lab .

HTTPS tùy chọn: cung cấp secrets/tls/{cert.pem,key.pem,ca.pem} đọc được bởi UID 10001, chứng chỉ có IP SAN 127.0.0.1, máy khách tin cậy CA. Nối -f compose.tls.yaml sau ba tệp, truy cập https://127.0.0.1:8085. Chưa chạy handshake với chứng chỉ thật.

## Linux native không dùng root

Dành cho Linux ARM64 hoặc x86-64 có systemd user manager, python3.12, venv, pip, curl. Chưa nghiệm thu trên thiết bị. Không chạy cùng lúc với Docker ở 8085. Từ thư mục repo chạy sh scripts/install.sh, kiểm tra sh scripts/diagnostics.sh. Mã khởi tạo tại ~/.config/multiwan-lab/setup.token. Hai unit người dùng multiwan-lab-agent và multiwan-lab-web chạy trong phiên systemd của người dùng; không tự bật linger. Xem log bằng journalctl --user -u multiwan-lab-web. Dữ liệu ở ~/.local/share/multiwan-lab/state.

- sh scripts/upgrade.sh: tạo release riêng, sao lưu DB và chuyển symlink. Nếu healthcheck thất bại sẽ thử quay về mã trước; không tự hạ schema.
- sh scripts/rollback.sh: chuyển về release trước, chỉ dùng nếu schema tương thích; khi lệch schema, dừng dịch vụ và phục hồi bản sao đồng bộ trước.
- sh scripts/uninstall.sh: dừng và bỏ đăng ký service, giữ lại dữ liệu, mã nguồn và khóa.

## Native dev Windows

    uv sync --locked
    $env:MULTIWAN_MODE="demo"
    uv run --locked uvicorn app.main:create_demo_app --factory --host 127.0.0.1 --port 8085

Bản này dùng FakeAgent trong tiến trình; .demo/setup.token và .demo/simulation.sqlite tách khỏi Docker. Dùng một worker. app.main:create_app chỉ phục vụ healthcheck, không phải production network manager.

## Sao lưu đầy đủ và phục hồi

    python -m app.backup snapshot /path/to/simulation.sqlite /path/to/copy.sqlite
    python -m app.backup restore /path/to/copy.sqlite /path/to/new.sqlite

Chạy trong môi trường ứng dụng, đích phải chưa tồn tại. Giữ tệp .sha256 cạnh bản sao; dùng bản sao tin cậy đã đóng, không dùng DB đang ghi làm nguồn restore. Cất vault.key riêng an toàn. Lệnh restore tạo DB mới, không đè DB sống. Dừng cả hai service, giữ nguyên thư mục cũ và các tệp WAL/SHM; dùng thư mục mới với DB đã kiểm tra mang tên simulation.sqlite và đúng khóa. Chạy thử ở cổng khác trước khi chuyển. Bản sao cùng volume không bảo vệ khỏi mất ổ đĩa.

Máy dev đã giữ image multiwan-web:rollback-v2 và bản trước nâng schema ở /srv/demo/before-sprints.sqlite. Chỉ mở bản sao của DB v2 bằng image v2. Không dùng image cũ với volume đang chạy v3.
