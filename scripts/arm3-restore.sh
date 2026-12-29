#!/bin/bash
set -eu
cd ~/.local/share/multiwan-lab
env-arm3/bin/python -B native_settings.py init
d=$HOME/.config/systemd/user
cat > "$d/mw-restore.service" <<'EOF'
[Unit]
Description=Restore saved MultiWAN lines on boot
[Service]
Type=oneshot
Environment=LC_ALL=C
WorkingDirectory=%h/.local/share/multiwan-lab
ExecStart=%h/.local/share/multiwan-lab/env-arm3/bin/python -B native_settings.py restore
Restart=on-failure
RestartSec=30s
[Install]
WantedBy=default.target
EOF
systemctl --user daemon-reload
systemd-analyze --user verify "$d/mw-restore.service"
systemctl --user enable mw-restore.service mw-ipv6.timer mw-native.service
