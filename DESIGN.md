---
name: MultiWAN Native — Obsidian Catalog Pulse
description: Matte-carbon catalog console with dual Dark/Light modes for operating 1–64 PPPoE WAN lines and mw-mux proxies offline.
colors:
  obsidian-ground: "#0b0c0f"
  carbon-surface: "#13151a"
  carbon-elevated: "#191c23"
  carbon-hover: "#20242e"
  rail-abyss: "#08090c"
  hairline-dark: "#262a34"
  hairline-dark-strong: "#394050"
  chalk-ink: "#f1f2f5"
  slate-muted: "#9aa2b2"
  slate-subtle: "#7c8598"
  paper-ground: "#f1f2f5"
  paper-surface: "#ffffff"
  paper-elevated: "#f7f8fa"
  paper-hover: "#ebedf2"
  hairline-light: "#d4d9e2"
  hairline-light-strong: "#b4bccb"
  graphite-ink: "#111318"
  graphite-muted: "#4b5563"
  emerald-live: "#10b981"
  emerald-live-ink: "#34d399"
  emerald-light: "#047857"
  amber-pending: "#f59e0b"
  amber-pending-ink: "#fbbf24"
  amber-light: "#b45309"
  red-fault: "#ef4444"
  rose-fault-ink: "#fb7185"
  red-light: "#c81e1e"
  cobalt-tx: "#3b82f6"
  cobalt-tx-ink: "#60a5fa"
  cobalt-light: "#1d4ed8"
typography:
  page-title:
    fontFamily: "\"Segoe UI\", system-ui, -apple-system, sans-serif"
    fontSize: "20px"
    fontWeight: 700
    lineHeight: 1.25
    letterSpacing: "-0.015em"
  section-heading:
    fontFamily: "\"Segoe UI\", system-ui, -apple-system, sans-serif"
    fontSize: "15px"
    fontWeight: 650
    lineHeight: 1.3
    letterSpacing: "-0.01em"
  body:
    fontFamily: "\"Segoe UI\", system-ui, -apple-system, sans-serif"
    fontSize: "13.5px"
    fontWeight: 400
    lineHeight: 1.45
    letterSpacing: "0em"
  speed-readout:
    fontFamily: "\"Cascadia Mono\", Consolas, ui-monospace, \"Courier New\", monospace"
    fontSize: "27px"
    fontWeight: 700
    lineHeight: 1.1
    letterSpacing: "-0.025em"
  label:
    fontFamily: "\"Segoe UI\", system-ui, -apple-system, sans-serif"
    fontSize: "11px"
    fontWeight: 700
    lineHeight: 1.2
    letterSpacing: "0.07em"
  mono-data:
    fontFamily: "\"Cascadia Mono\", Consolas, ui-monospace, \"Courier New\", monospace"
    fontSize: "12px"
    fontWeight: 500
    lineHeight: 1.4
    letterSpacing: "0em"
rounded:
  xs: "2px"
  sm: "3px"
  md: "4px"
spacing:
  gap-tight: "6px"
  gap-group: "8px"
  gap-deck: "14px"
  pad-card: "16px 18px"
  pad-compact: "12px 14px"
  pad-topbar: "12px"
components:
  button-primary-dark:
    backgroundColor: "{colors.chalk-ink}"
    textColor: "{colors.obsidian-ground}"
    rounded: "{rounded.sm}"
    padding: "6px 12px"
    height: "34px"
  button-primary-light:
    backgroundColor: "{colors.graphite-ink}"
    textColor: "{colors.paper-surface}"
    rounded: "{rounded.sm}"
    padding: "6px 12px"
    height: "34px"
  button-secondary-dark:
    backgroundColor: "{colors.carbon-elevated}"
    textColor: "{colors.chalk-ink}"
    rounded: "{rounded.sm}"
    padding: "4px 9px"
    height: "28px"
  chip-live-dark:
    backgroundColor: "rgba(16,185,129,.12)"
    textColor: "{colors.emerald-live-ink}"
    rounded: "{rounded.xs}"
    padding: "3px 8px"
  card-dark:
    backgroundColor: "{colors.carbon-surface}"
    textColor: "{colors.chalk-ink}"
    rounded: "{rounded.md}"
    padding: "16px 18px"
  card-light:
    backgroundColor: "{colors.paper-surface}"
    textColor: "{colors.graphite-ink}"
    rounded: "{rounded.md}"
    padding: "16px 18px"
  fleet-tile:
    backgroundColor: "{colors.carbon-elevated}"
    textColor: "{colors.chalk-ink}"
    rounded: "{rounded.xs}"
    padding: "0px"
    size: "28px"
  input-dark:
    backgroundColor: "#0d0f14"
    textColor: "{colors.chalk-ink}"
    rounded: "{rounded.sm}"
    padding: "7px 10px"
    height: "36px"
---

# Design System: MultiWAN Native — Obsidian Catalog Pulse

## Overview
**Creative North Star: "The Matte-Carbon Catalog Console"**

MultiWAN Native replaces glowing blue-navy SaaS dashboard tropes with an industrial, zero-CDN catalog console built for managing 1 to 64 PPPoE WAN lines on Linux and Armbian hardware. Every surface favors crisp 1px structural hairlines, flat matte tonal steps, and zero-noise high-contrast typography so operators can read fleet status, live `mw-mux` throughput, and IPv4/IPv6 `/128` proxy allocations in under two seconds.

Both **Dark Mode** (default, matte carbon obsidian) and **Light Mode** (archival off-white paper) are first-class citizens toggleable in one click from the topbar (`#quickModeBtn`), the login screen (`#authModeBtn`), the sidebar theme popover, or Settings. Six optional accent palettes (`obsidian` default, `emerald`, `cobalt`, `cyan`, `amber`, `rose`) persist locally via `localStorage` (`mwMode`, `mwPalette`).

Visual anti-references intentionally excluded: rounded-bubble SaaS cards, diffuse colored glow shadows, gradient headings, kicker/eyebrow labels above headings, numbered navigation prefixes (`01 / 02`), one-sided accent bars on rounded boxes, and nested card frames.

**Key Characteristics:**
- Zero external dependencies: 100% inline CSS, vanilla JS, system fonts, and uniform 1.75px-stroke inline SVG icons inside a single `scripts/native_web.html` file.
- Dual-mode matte contrast: Dark obsidian (`#0b0c0f` ground, `#13151a` surfaces, `#f1f2f5` chalk ink) and Light archival paper (`#f1f2f5` ground, `#ffffff` surfaces, `#111318` graphite ink).
- Signature Overview Telemetry Deck: 60/40 split combining a stacked hairline pulsar bandwidth chart (`#trafficChart`) with an interactive 1–64 numbered WAN status code strip (`#fleetStrip`) and inline instant decoder (`#fleetDecoder`).
- Strict operational honesty and preservation of backend REST contracts, Vietnamese UI copy, `<form id="auth" class="card" hidden>`, and `scripts/render_native.py` placeholders.

## Colors
High-contrast matte neutrals carry 90% of the viewport; saturated color is reserved exclusively for live telemetry traces, semantic state coding, and optional user-selected accent overrides.

### Primary & Brand
- **Chalk Ink / Obsidian Brand** (`#f1f2f5` dark, `#111318` light): Default primary action buttons (`+ Thêm WAN`, `Lưu cấu hình`, `Đăng nhập`), active segmented indicators, text selection background, and focus outlines.
- **Six Optional Accent Palettes (`data-palette`)**:
  - `obsidian` (default): Chalk/graphite monochrome controls with emerald RX and cobalt TX traces.
  - `emerald`: `#10b981` dark / `#047857` light.
  - `cobalt`: `#60a5fa` dark / `#1d4ed8` light.
  - `cyan`: `#22d3ee` dark / `#0e7490` light.
  - `amber`: `#f59e0b` dark / `#b45309` light.
  - `rose`: `#fb7185` dark / `#be123c` light.

### Semantic Telemetry
- **Emerald Live** (`#10b981` dark, `#047857` light, text `#34d399` dark): Connected PPPoE sessions, healthy `mw-mux` worker, live RX download trace, active port badges, and online fleet tiles.
- **Cobalt TX** (`#3b82f6` dark, `#1d4ed8` light, text `#60a5fa` dark): Live TX upload trace, IPv6 `/128` prefix/allocation bars, and clickable proxy links.
- **Amber Pending** (`#f59e0b` dark, `#b45309` light, text `#fbbf24` dark): Retrying or waiting PPPoE lines, unsaved configuration badges, and warning toasts.
- **Red Fault** (`#ef4444` dark, `#c81e1e` light, text `#fb7185` dark): Failed PPPoE activations, destructive actions (`Xóa`, `Delete IPv6`), and faulted fleet tiles.

### Neutral Surfaces & Hairlines
- **Dark Mode**: Rail Abyss (`#08090c`), Obsidian Ground (`#0b0c0f`), Input Recess (`#0d0f14`), Carbon Surface (`#13151a`), Carbon Elevated (`#191c23`), Hover (`#20242e`), Hairline (`#262a34`), Strong Hairline (`#394050`).
- **Light Mode**: Paper Ground (`#f1f2f5`), Paper Rail (`#fafbfc`), Paper Surface (`#ffffff`), Paper Elevated (`#f7f8fa`), Hover (`#ebedf2`), Hairline (`#d4d9e2`), Strong Hairline (`#b4bccb`).

### Named Rules
**The Earned Color Rule.** Structural chrome stays strictly neutral; color enters only when it encodes live state (`on`, `wait`, `off`), chart direction (RX vs TX), IPv6 pool coverage, or an explicitly selected accent palette.
**The Zero-Shadow Hairline Rule.** Every card, input, chip, and panel is separated by a crisp 1px border (`--border` / `--border-strong`), reserving tight elevation shadows strictly for floating popovers, dialogs, and toast notifications.

## Typography
**Display & Body Font:** `"Segoe UI", system-ui, -apple-system, sans-serif` — zero network font requests for instant offline loading on Armbian/LAN.
**Mono Data Font:** `"Cascadia Mono", Consolas, ui-monospace, "Courier New", monospace` — reserved strictly for IP addresses, MACs, ports, CIDR prefixes, Mbps speeds, FD counts, timestamps, and fleet tile indices with `font-variant-numeric: tabular-nums`.

### Hierarchy
- **Page Title (`h1`)** (700, 20px, 1.25 line-height, -0.015em tracking): Topbar view titles (`Tổng quan mạng`, `Cài đặt & giao diện`).
- **Section Heading (`h2`)** (650, 15px, 1.3 line-height, -0.01em tracking): Panel and table headings (`Phiên PPPoE`, `Mã trạng thái khe WAN`).
- **Speed Readout** (700, `clamp(22px, 2vw, 27px)` mono, 1.1 line-height, -0.025em tracking): Live aggregate RX and TX Mbps figures; unit `(Mbps)` appears once in the label to avoid repetition.
- **Body** (400, 13.5px, 1.45 line-height): Prose descriptions, controls, and form guidance.
- **Mono Data** (500–700, 11.5px–12.5px mono): Table IPv4/IPv6 columns, port tags, timestamps, and worker counters.
- **Label Floor** (700, 11px minimum, uppercase, 0.07em tracking): Metric labels and table column headers; nothing functional drops below 11px.

## Layout
A fixed left navigation rail (216px wide on desktop, collapsing to 196px at `<=1020px`, then turning into a compact top grid header at `<=850px` with 4-column nav at `<=520px`) frames a fluid main workspace (`max-width: 1680px`, horizontal padding `clamp(14px, 2.2vw, 26px)`).

- **Overview Hero Deck (`.hero-deck`)**: `grid-template-columns: minmax(0, 1.42fr) minmax(0, 1fr)` with `14px` gap on desktop (`>1240px`), stacking cleanly to 1 column at `<=1240px`.
- **PPPoE Session Table (`#lines`)**: Full-width hairline table with `.act-cell` width `292px` and wrapping `.act-group` (`gap: 4px`) so 4-button rows (`Kết nối`, `Retry`, `Hẹn thử lại`, trash icon) never clip on desktop. Below `850px`, rows reflow into 2-column stacked cards with full-width action rows.
- **Bottom Grid (`.bottom-grid`)**: `1fr 1.35fr` split (`Khôi phục & IPv6` alongside recent events), stacking at `<=1020px`.
- **Settings & Performance**: 4-column `.perf-kpis` grid (`<=1240px` -> 2 cols, `<=520px` -> 1 col).

## Elevation & Depth
Flat matte tonal layering with 1px structural borders drives separation across the entire workspace. Only transient overlays carry tight offset shadows.

**Shadow Vocabulary:**
- **Popover / Dialog Shadow (Light):** `0 6px 18px rgba(17, 19, 24, 0.14)`
- **Popover / Dialog Shadow (Dark):** `0 8px 20px rgba(0, 0, 0, 0.48)`

## Shapes
Industrial precision uses sharp, restrained corner radii:
- **XS (`2px`)**: Fleet status tiles (`01`–`64`), status chips, port tags, prefix pills, switch tracks, progress tracks.
- **SM (`3px`)**: Buttons, inputs, selects, sub-panes, inline hints, theme swatches.
- **MD (`4px`)**: Primary cards, dialogs, theme popover, toast notifications.
- **Zero-radius (`0px`)**: Custom thin scrollbar thumbs.

## Components
- **Navigation Rail (`aside`)**: Full-height matte sidebar with 7 Vietnamese navigation tabs (no section numbers), live online pill (`17/20`), Telegram status badge, host footer box (`ip · nic`), `Giao diện & màu` popover trigger, and `Đăng xuất`. Active state uses tinted background and crisp 1px border.
- **Primary & Secondary Buttons**: Crisp 3px-radius bordered controls (`34px` default height, `28px` compact `.sm`). Default primary uses high-contrast Chalk-on-Obsidian (Dark) or Graphite-on-Paper (Light). Destructive actions use subtle red tint borders on row delete icons and solid red only on explicit confirmation buttons (`danger-solid`).
- **Pulsar Bandwidth Chart (`#trafficChart`)**: SVG stacked hairline chart featuring 4 receding offset traces (`--trace-1` to `--trace-4`) behind live emerald RX and cobalt TX polylines, paired with FD budget progress bar and single-line `mw-mux` badge.
- **1–64 WAN Fleet Strip & Decoder (`#fleetStrip`, `#fleetDecoder`)**: Signature catalog strip of numbered 28px square color-coded tiles (`01`–`64`). Clicking any tile selects it with a high-contrast outline and immediately updates the inline decoder panel with state, interface, ISP profile, IPv4, port, IPv6 pool, `Sao chép proxy`, and `Tới dòng`.
- **Status Chips (`.chip`)**: Compact 2px-radius labels pairing a 6px dot with explicit text (`Đã kết nối`, `Lỗi kết nối`, `Hẹn thử lại`, `Đã ngắt`) so meaning never relies on color alone.
- **Forms, Switches & Dialogs**: Hairline-bordered inputs with clear `:focus-visible` outlines (`2px solid var(--brand)`), rectangular 2px-radius toggle switches (`40×22px`), 3 native `<dialog>` modals (Add WAN, WAN Limit, Confirmation), and bottom-right toast stack.
- **Login Screen (`#authWrap`)**: Centered carbon/paper card preserving literal `<form id="auth" class="card" hidden>` contract, flanked by top-right Mode (`Tối`/`Sáng`) and Palette quick toggles.

## Do's and Don'ts
### Do:
- **Do** keep `scripts/native_web.html` 100% self-contained offline (zero CDN fonts, scripts, icons, or external stylesheets).
- **Do** preserve literal `<form id="auth" class="card" hidden>` and every `scripts/render_native.py` placeholder (`eth1`, `192.168.31.93`, `192.168.31.0/24`, `192.168.1.0/24`, `192.168.1.3`, `192.168.31.10`).
- **Do** use `font-variant-numeric: tabular-nums` and `--font-mono` for all IPs, ports, Mbps readings, MACs, CIDRs, FD counts, and fleet indices.
- **Do** verify every UI change in both Dark (`.dark`) and Light (`:root`) modes and at mobile `390×844` using real viewport emulation.
- **Do** pair every status color with explicit Vietnamese text or icon so operators never rely on color alone.
- **Do** keep functional typography at or above `11px` and contrast ratios at or above WCAG AA (`4.5:1`).

### Don't:
- **Don't** add eyebrow/kicker labels above headings, numbered prefixes on navigation tabs, or one-sided colored border bars on rounded boxes.
- **Don't** nest bordered cards inside cards with heavy elevation shadows; use subtle flat surface tints (`--surface-2`, `--input-bg`) and 1px hairlines.
- **Don't** repeat literal measurement units (like `"Mbps"`) across every metric inside the same telemetry card; state the unit once cleanly in the label or scale.
- **Don't** modify backend API contracts, DOM IDs, or Vietnamese form labels when refining layout or styling.
- **Don't** drop wide diffuse shadows onto hairline-bordered panels; keep overlay shadows tight (`0 8px 20px rgba(0,0,0,.48)` dark / `0 6px 18px rgba(17,19,24,.14)` light).
