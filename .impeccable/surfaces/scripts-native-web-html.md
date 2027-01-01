---
version: 1
slug: "scripts-native-web-html"
primary_target: "scripts/native_web.html"
related_targets: []
---

# Surface Brief: MultiWAN Native Dashboard

- **Primary target:** `scripts/native_web.html`
- **Mode:** `operate`
- **Audience:** Network and proxy-farm operators managing 1–64 PPPoE WAN lines on Linux/Armbian over LAN or Tailscale.
- **Job:** Rapidly scan fleet health and live `mw-mux` RX/TX bandwidth, pinpoint dropped or retrying lines, copy/export active IPv4 & IPv6 `/128` proxies, and configure WANs, PPPoE profiles, proxy ACL, Telegram Bot, worker limits, and admin accounts.
- **Constraints:** Single self-contained zero-CDN offline HTML file; preserve 100% of backend API contracts, DOM IDs/form fields, Vietnamese UI copy, `<form id="auth" class="card" hidden>`, and `scripts/render_native.py` placeholders (`eth1`, `192.168.31.93`, `192.168.31.0/24`, `192.168.1.0/24`, `192.168.1.3`, `192.168.31.10`). Dual Dark (default) and Light modes.

## Direction contract

- **THESIS:** MultiWAN Native operates as a matte-carbon catalog console for 1–64 PPPoE lines, refusing the category's glowing blue-navy rounded-card SaaS template.
- **OWN-WORLD:** True matte obsidian (`#0b0c0f` / `#13151a`) in Dark mode and matte archival paper (`#f1f2f5` / `#ffffff`) in Light mode, 1px structural hairlines, crisp chalk/carbon primary actions, stacked hairline pulsar throughput traces, and numbered industrial status code blocks (`01`–`64`).
- **STORY:** An operator opens the console over LAN/Tailscale, reads live aggregate RX/TX bandwidth and 1–64 WAN fleet health in under two seconds, clicks any faulted or active slot block to inspect or copy/redial immediately, and manages IP/ports, WAN config, PPPoE profiles, ACL, Telegram Bot, and worker limits in one unified visual grammar.
- **FIRST VIEWPORT:** Slim 212px navigation rail on the left (7 sections, host indicator, Dark/Light toggle, logout), clean single-line header (`Tổng quan mạng`, live sync pill, `Làm mới`, `+ Thêm WAN`), a 60/40 split top telemetry deck (stacked hairline pulsar bandwidth chart on the left; interactive numbered 1–64 WAN color-code fleet strip + instant inline decoder + 4 hairline fleet stats on the right), and the high-density hairline PPPoE table immediately below.
- **FORM:** Competitive catalog challenger `brand-identity-canon-saville-catalog-sleeve` fused into Operate mode (`seed:ebc33ca6df94ba44`).
- **FINISH:** "unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance"
