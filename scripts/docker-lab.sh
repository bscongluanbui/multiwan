#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
compose() {
    docker compose -p multiwan-demo -f compose.yaml -f compose.demo.yaml -f compose.lab.yaml "$@"
}
case "${1:-status}" in
  start) compose up --build --wait --wait-timeout 180 ;;
  stop) compose down ;;
  status) compose ps ;;
  snapshot) compose exec -T web python -m app.backup snapshot /srv/demo/simulation.sqlite "/srv/demo/snapshot-$(date +%Y%m%d-%H%M%S).sqlite" ;;
  *) exit 2 ;;
esac
