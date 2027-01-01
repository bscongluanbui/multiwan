# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Network and proxy-farm operators running MultiWAN Native on Linux / Armbian boxes, managing 1 to 64 simultaneous PPPoE WAN lines from a desktop browser over LAN or Tailscale.

## Product Purpose

Provide a single local web dashboard (`scripts/native_web.html`) to monitor live PPPoE WAN status and `mw-mux` proxy throughput, inspect/copy/export active IPv4 and IPv6 `/128` proxy endpoints, manage WAN slots/ports/boot-restore/IPv6 regeneration, maintain encrypted PPPoE profiles, configure proxy ACL and authentication, control Telegram Bot alerts, and tune worker performance/FD limits and admin accounts. Success means scanning 16–64 WANs in seconds, spotting dropped or retrying lines immediately, and copying or exporting active proxies with minimal clicks.

## Positioning

Runs directly on the Linux/Armbian host as a single zero-CDN self-contained HTML console backed by systemd, NetworkManager, and `mw-mux`, orchestrating real multi-line MACVLAN PPPoE sessions and per-IPv6 `/128` proxy pools without cloud dependencies or Docker overhead.

## Operating Context

Primary usage is daily desktop administration over LAN (`http://192.168.x.x:8085`) or Tailscale (`http://100.x.x.x:8085`). Operators frequently scan 16–64 WAN rows at once, track real-time aggregate RX/TX Mbps and FD headroom, redial or rotate IPv6 pools, and copy/export `IPv4.txt` / `IPv6.txt` proxy lists.

## Capabilities and Constraints

- Redesign scope: entire Native Dashboard (`scripts/native_web.html`) covering the Login screen, all 7 navigation sections (`Tổng quan`, `IP & cổng`, `Cấu hình WAN`, `Hồ sơ PPPoE`, `Bảo mật`, `Telegram Bot`, `Cài đặt`), dialogs (Add WAN, WAN Limit, Confirmation), and toast notifications.
- Strictly offline-first: single self-contained HTML file with inline CSS, JS, and SVG icons; zero external CDN requests for fonts, icons, scripts, or stylesheets so it loads fast on Armbian/LAN without Internet access.
- Must preserve 100% of existing backend REST endpoints, Vietnamese UI copy, and automated test/render contracts:
  - Literal auth form marker `<form id="auth" class="card" hidden>` replaced by `scripts/native_web.py` and asserted in `tests/unit/test_render_native.py`.
  - Host and subnet placeholders (`eth1`, `192.168.31.93`, `192.168.31.0/24`, `192.168.1.0/24`, `192.168.1.3`, `192.168.31.10`) substituted by `scripts/render_native.py`.
- Frontend-only updates never alter, disconnect, or reset existing WAN configurations, NetworkManager profiles, encrypted PPPoE credentials, IPv6 sessions, or `mw-mux` listeners.

## Brand Commitments

Product name: `MultiWAN` (`NATIVE` mode indicator). Language: Vietnamese (`lang="vi"`). Honest operational telemetry — never fabricate connectivity, throughput, or ISP claims.

## Evidence on Hand

Incumbent dashboard at `scripts/native_web.html` (functional reference and visual anti-reference), backend at `scripts/native_web.py`, host renderer at `scripts/render_native.py`, and 125 passing automated tests in `tests/`.

## Product Principles

- Scanability at fleet scale: status, throughput, IPv4/IPv6 counts, and failures across 16–64 WANs must read cleanly without visual noise.
- Minimum-click operations: filtering, redialing, rotating IPv6, and copying/exporting proxies should require the fewest transitions possible.
- Offline resilience: zero external asset requests and predictable rendering on low-power ARM64 hosts.
- Safe state transitions: destructive actions (delete WAN, bulk IPv6 rotation, delete admin) require clear confirmation and honest feedback without silently dropping active lines.

## Accessibility & Inclusion

Keyboard navigation with visible focus indicators, WCAG AA contrast (at least 4.5:1 for body text), tabular numerals for aligned IPs/ports/speeds, `prefers-reduced-motion` support, and status indicators that never rely on color alone.
