#!/bin/bash
set -eu
d=$HOME/.config/systemd/user
mkdir -p "$d"
cat > "$d/mw-ipv6.service" <<'EOF'
[Unit]
Description=Reconcile managed IPv6 addresses on mw-first
[Service]
Type=oneshot
TimeoutStartSec=240
Environment=LC_ALL=C
UMask=0077
WorkingDirectory=%h/.local/share/multiwan-lab
ExecStart=%h/.local/share/multiwan-lab/env-arm3/bin/python -B native_ipv6_manager.py
EOF
cat > "$d/mw-ipv6.timer" <<'EOF'
[Unit]
Description=Check active PPP prefix and IPv6 count
[Timer]
OnActiveSec=2s
OnUnitInactiveSec=30s
AccuracySec=1s
[Install]
WantedBy=timers.target
EOF
systemctl --user daemon-reload
systemd-analyze --user verify "$d/mw-ipv6.service" "$d/mw-ipv6.timer"
systemctl --user enable --now mw-ipv6.timer