#!/bin/bash
set -eu
cd ~/.local/share/multiwan-lab
d=$HOME/.config/systemd/user
for a in up down; do
cat > "$d/mw-$a.service" <<EOF
[Unit]
Description=MultiWAN PPPoE $a
[Service]
Type=oneshot
UMask=0077
TimeoutStartSec=130
Environment=LC_ALL=C
WorkingDirectory=%h/.local/share/multiwan-lab
ExecStart=%h/.local/share/multiwan-lab/env-arm3/bin/python -B native_line.py $a
EOF
done
cat > "$d/mw-retry.timer" <<'EOF'
[Unit]
Description=Retry PPPoE every 10 minutes until connected
[Timer]
OnActiveSec=10min
OnUnitInactiveSec=10min
AccuracySec=1s
RemainAfterElapse=no
Unit=mw-up.service
EOF
echo 'ExecStartPost=/usr/bin/systemctl --user --no-block stop mw-retry.timer' >> "$d/mw-up.service"
cat > "$d/mw-native.service" <<'EOF'
[Unit]
Description=MultiWAN Native
[Service]
UMask=0077
NoNewPrivileges=yes
Environment=LC_ALL=C
Environment=MULTIWAN_ADMIN_LAN=192.168.31.93/24
Environment=MULTIWAN_ADMIN_EXTRA=192.168.1.5/24,127.0.0.1/32
WorkingDirectory=%h/.local/share/multiwan-lab
ExecStart=%h/.local/share/multiwan-lab/env-arm3/bin/python -B native_web.py
Restart=on-failure
RestartSec=6
[Install]
WantedBy=default.target
EOF

systemctl --user daemon-reload
systemd-analyze --user verify "$d"/mw-{up,down,native}.service "$d"/mw-retry.timer
