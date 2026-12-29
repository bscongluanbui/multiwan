#!/bin/sh
# Per-user lab releases only. No sudo; no network configuration.
set -eu
umask 077
cd "$(dirname "$0")/.."
base="$HOME/.local/share/multiwan-lab"
units="$HOME/.config/systemd/user"
db="$base/state/simulation.sqlite"
web=multiwan-lab-web.service
agent=multiwan-lab-agent.service
ctl() { systemctl --user "$@"; }
health() {
    curl --fail --silent --show-error --max-time 3 --retry 8 --retry-connrefused --retry-delay 1 http://127.0.0.1:8085/healthz
}
activate() {
    ln -sfn "$1" "$base/next"
    mv -Tf "$base/next" "$base/current"
    mkdir -p "$units"
    for name in "$agent" "$web"; do
        cp "$base/current/deploy/systemd/$name" "$units/$name"
    done
    ctl daemon-reload
    ctl enable --now "$agent" "$web"
}
case "${1:-}" in
    install|upgrade)
        if [ "$1" = install ]; then
            test ! -e "$base/current" || { echo "Use upgrade"; exit 1; }
        else
            test -L "$base/current"
        fi
        case "$(uname -m)" in x86_64|aarch64) ;; *) exit 1;; esac
        for exe in python3.12 curl systemctl; do command -v "$exe" >/dev/null; done
        mkdir -p "$base/releases" "$base/state" "$base/snapshots"
        release=$(mktemp -d "$base/releases/release.XXXXXXXX")
        cp -R app agent migrations deploy "$release/"
        python3.12 -m venv "$release/venv"
        "$release/venv/bin/python" -m pip install --require-hashes -r requirements.runtime.lock
        (cd "$release" && MULTIWAN_MODE=demo venv/bin/python -B -c "from app.main import create_demo_app; create_demo_app()")
        if [ -L "$base/current" ]; then
            ctl stop "$web" "$agent"
            ln -sfn "$(readlink "$base/current")" "$base/previous"
            if [ -f "$db" ]; then
                if ! "$release/venv/bin/python" -B -m app.backup snapshot "$db" "$base/snapshots/$(basename "$release").sqlite"; then
                    ctl start "$web"; exit 1
                fi
            fi
        fi
        activate "$release"
        if ! health; then
            ctl stop "$web" "$agent"
            if [ -L "$base/previous" ]; then activate "$(readlink "$base/previous")"; fi
            exit 1
        fi ;;
    rollback)
        test -L "$base/previous"
        ctl stop "$web" "$agent"
        activate "$(readlink "$base/previous")"
        health ;;
    uninstall)
        ctl disable --now "$web" "$agent"
        for name in "$web" "$agent"; do
            if [ -f "$units/$name" ]; then mv "$units/$name" "$base/$name.disabled"; fi
        done
        ctl daemon-reload
        if [ -L "$base/current" ]; then mv -Tf "$base/current" "$base/disabled"; fi
        echo "Retained releases, database and keys" ;;
    diagnostics)
        uname -sm
        ctl is-active "$agent" "$web"
        health ;;
    *) echo "Usage: sh scripts/lab.sh install|upgrade|rollback|uninstall|diagnostics"; exit 2 ;;
esac
