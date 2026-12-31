---
description: Canonical Harborlight iOS Safari full-bleed scenic background, blur, mobile focal framing, and pull-to-refresh settings (locked final baseline 084de1f / v=20261230safari14).
---

# iOS Safari Full-Bleed Scenic Background & Blur Rules (Harborlight)

Preserve these exact verified settings (`commit 084de1f`, `v=20261230safari14`) whenever touching `static/styles.css`, `static/graphite.css`, `static/scenic_backgrounds.js`, `static/index.html`, `static/sw.js`, or `static/backgrounds/*`:

## 1. Desktop (`> 900px` fine pointer)
- Keep `.hl-scenic-bg` at exact viewport geometry: `position: fixed; inset: 0; width: 100%; height: 100%; overflow: hidden; background: transparent;`.
- Never add negative offsets (`top: -160px`, `bottom: -260px`) or oversized `min-height: calc(100lvh + 420px)` on `.hl-scenic-bg`.
- `.hl-scenic-layer` renders the **full-resolution original `.webp`** (`assetUrl`) with the original silky CSS blur: `filter: blur(12px); transform: scale(1.06);` and smooth 800ms crossfades.

## 2. Mobile & Touch (`@media (max-width: 900px), (hover: none) and (pointer: coarse)`)
- **Single-layer `<html>` canvas only**: Set `.hl-scenic-bg { display: none !important; }` so no clipped `position: fixed` layer competes with `<html>` or creates horizontal seams/mismatched blur between the top bar, middle viewport, and bottom URL bar.
- **Keep `<body>` transparent**: `body.has-scenic-bg` must stay `background-color: transparent !important; background-image: none !important;` so `<body>` never paints a duplicate offset copy over `<html>`.
- **Full-bleed bottom coverage & native pull-to-refresh**:
  - `html.has-scenic-bg` uses `min-height: calc(100lvh + 100px) !important;` so the photo extends completely behind iOS 26 Safari's expanded bottom Liquid Glass bar at rest.
  - Keep `overscroll-behavior-y: auto !important;` and `overflow-x: visible !important;` on `html` / `body` (never `overscroll-behavior-y: none !important;` or `overflow-x: hidden/clip` on `html`/`body`, which break pull-to-refresh and safe-area canvas propagation).
- **2×-tall vertically mirrored `blur(8px)` mobile tiles (`*-mobile.webp`)**:
  - Built from high-quality edge-clamped `blur(8px)` `-soft.webp` assets (top half upright, bottom half vertically flipped).
  - Applied to `<html>` with `background-repeat: no-repeat, no-repeat, repeat-y`, `background-size: 100% 28px, 100% 48px, auto 200%` (switching on `resize`/`orientationchange` to `100% 28px, 100% 48px, 100% auto` at `50% 0%` when `(min-aspect-ratio: 16/9)`).
- **Top & bottom seamless edge feathers + synced status bar color**:
  - Layer a **28px top feather** (`linear-gradient(to bottom, ${edgeColor} 0px, rgba(0, 0, 0, 0) 28px)` at `0 0`) and **48px bottom feather** (`linear-gradient(to top, ${edgeColor} 0px, rgba(0, 0, 0, 0) 48px)` at `0 100%`) over the mirrored tile.
  - Sync both `<meta name="theme-color">` (replacing the node on dynamic scene switches) and `document.documentElement` `background-color` to each scene's sampled top-row sky `edgeColor` (never `#222226` and never `transparent` on `html`, which causes a white status bar in Safari tabs).

## 3. Canonical Per-Scene Mobile Framing & Sky Colors
| Scene | `mobileFocalPosition` | `edgeColor` | Desktop `focalPosition` |
| :--- | :--- | :--- | :--- |
| `big-bear-mountain-view` | `56% 0%` | `#3080d6` | `50% 45%` |
| `forest-calm` | `50% 0%` | `#a6acad` | `50% 50%` |
| `sunrise-serenity` | `24% 0%` | `#cda69f` | `50% 42%` |
| `winter-wonderland` | `42% 0%` | `#4094e5` | `50% 45%` |
| `nature-accent` | `12% 0%` | `#7c7138` | `50% 35%` |

## 4. Required Viewport Meta & Cache Busting
- Keep `viewport-fit=cover` and `apple-mobile-web-app-status-bar-style="black-translucent"` in `static/index.html`.
- Always bump query strings in `static/index.html`, `static/sw.js` (`CACHE_NAME` + `SHELL_ASSETS`), and asset URLs when updating CSS/JS/images so iOS Safari never serves stale cached shells.
