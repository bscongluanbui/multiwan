#!/bin/bash
set -eu
d=$HOME/.config/systemd/user
mkdir -p "$d"
cat > "$d/mw-up@.service" <<'EOF'
[Unit]
Description=MultiWAN queued PPPoE activation %i
[Service]
Type=oneshot
UMask=0077
TimeoutStartSec=600
Environment=LC_ALL=C MW_RETRY_JOB=1
WorkingDirectory=%h/.local/share/multiwan-lab
ExecStart=%h/.local/share/multiwan-lab/env-arm3/bin/python -B native_line.py up %i
ExecStartPost=/usr/bin/systemctl --user --no-block stop mw-retry@%i.timer
EOF
cat > "$d/mw-retry@.timer" <<'EOF'
[Unit]
Description=Retry offline PPPoE %i after 10 minutes
[Timer]
OnActiveSec=10min
OnUnitInactiveSec=10min
AccuracySec=1s
RemainAfterElapse=no
Unit=mw-up@%i.service
EOF
systemctl --user daemon-reload
systemd-analyze --user verify "$d/mw-up@.service" "$d/mw-retry@.timer"
