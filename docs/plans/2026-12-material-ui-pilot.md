# Material-inspired UI pilot — 2026-12

Status: **pilot for owner review, not adopted.** Branch `feat/material-ui-pilot`, based on
`main` at `769aa27` (0.8.9). Nothing here is a commitment to a redesign; the purpose is to show
the direction on two representative pages and make the trade-offs visible.

## What this pilot tests

A Material 3-inspired surface and shape language without giving up the compact ledger feel:

- tonal surfaces that step from the page (`canvas`) through cards (`surface`) to table headers
  and inset bars (`surface-container-*`);
- one blue primary with light/dark variants that keep the same token names;
- 16 px cards, 24 px dialogs, pill buttons and navigation;
- 12 px form fields with a visible border, no floating labels;
- dense tables inside rounded cards, with square cell inputs and buttons unchanged.

No Material Web Components, no new font, no Node, and no new runtime dependency. Everything is
CSS variables plus the existing Tailwind standalone build.

## What changed

### Theme tokens

`src/assetboard/static/css/input.css` has a new light/dark palette. Both themes define the same
keys. The four new elevation surfaces are `surface-container-low`, `surface-container`,
`surface-container-high` and `surface-container-highest`; they are exposed through
`tailwind.config.js` with the existing `token()` helper.

| Role | Light | Dark |
| --- | --- | --- |
| Canvas | `#f4f6fb` | `#101418` |
| Surface | `#ffffff` | `#1a1d21` |
| Surface container / low / high / highest | `#f0f2f7` / `#f7f8fc` / `#e9ecf2` / `#e3e6ec` | `#1d2024` / `#16191d` / `#272a2f` / `#32353a` |
| Ink / muted | `#1a1c1e` / `#44474e` | `#e2e2e9` / `#c1c7ce` |
| Primary / hover / soft | `#00639b` / `#004a77` / `#cde5ff` | `#96ccff` / `#c2e7ff` / `#004a77` |
| Danger / success | `#ba1a1a` / `#2e6b30` | `#ffb4ab` / `#a5d6a7` |
| Warning soft / strong | `#ffe0a6` / `#5c4300` | `#3a2a0c` / `#ffddb0` |

`shadow-card` is softened to `0 12px 40px rgba(0, 0, 0, 0.08)`. Contrast and token coverage stay
under test: `tests/unit/test_theme_tokens.py` pins the new values and checks every text pair used
by templates and component classes.

### Shape, elevation and controls

- `.panel`: 16 px radius, line border, `shadow-sm`.
- `.popup`: 16 px radius; `dialog.popup`: 24 px radius.
- `.toast`: 12 px radius.
- `.nav-link` and `.tab-strip > a`: pill shape; the active state keeps `primary-soft` /
  `primary-ink`.
- `.btn`, `.btn-primary`, `.btn-danger`, `.btn-sm`: pills. `.btn-icon` is now 36 px on desktop
  and still grows to a 44 px phone target.
- `.row-menu` / `.row-menu-item`: 16 px / 12 px radii.
- `.form-control` / `.form-select`: 12 px radius, `line-strong` border, `shadow-none`; the focus
  ring and disabled styles are unchanged. There are no floating labels.
- `.sheet`: still `border-collapse` with dense cells; `thead th` now uses
  `bg-surface-container`.
- `.cell-input` and `.cell-button` stay square and transparent/flush, so the ledger grid and the
  F9.9/F2.2 cell tests keep their design.

### Base layout

`base.html` keeps its current structure — no rail, bottom navigation or new JavaScript. The
sidebar stays `bg-surface`, the product mark is 16 px rounded, navigation uses the shared pill,
and the user menu keeps its pill. The demo banner is rounded on this pilot; other notices across
the app are not swept.

### Home

- The month label is a `primary-soft` pill (`data-home-month`).
- Widget grid spacing is `gap-4 sm:gap-6`; equal-height widget panels and lazy HTMX loading are
  unchanged.
- Every widget card inherits the new `.panel`; widget internals are not redesigned.

### Transactions

- Inline notices and banners on this page are 12 px rounded.
- Month picker options are pills.
- The ledger table sits in a `panel overflow-hidden` frame; the table itself is `border-0`, so
  the card is the outer edge. Internal cell rules, row tints, the entry row, edit rows and all
  keyboard/HTMX behavior are unchanged.
- The filter bar uses `surface-container-low` and a 12 px radius.
- On a phone the frame stays inside the page and the table scrolls sideways inside it.

## What did not change

- Information architecture, navigation destinations, page titles and action placement.
- HTMX endpoints, swap targets, focus handling, keyboard behavior and lazy widgets.
- The Month page and other page-specific layouts. They inherit the global tokens and component
  classes, but were not individually redesigned in this pilot.
- Empty states, dialogs' content structure, charts' data and ECharts palettes.
- The favicon and PNG app icons still use the previous brand blue. The manifest colours and the
  `theme-color` metadata do follow the new primary/canvas tokens (required by the existing PWA
  test).
- i18n: no new user-facing strings were added.

## How to evaluate

1. Open Home and Transactions at **390 × 844** and **1440 × 900**.
2. Switch **light/dark** with the sidebar toggle.
3. Check **English and Polish**: the month pill, buttons and table headers must not clip or wrap
   badly with longer translations.
4. Check **density**: is the ledger still scannable, and does the extra card radius/elevation
   help or distract?
5. Check **contrast**: primary buttons, active navigation, muted metadata, table headers and row
   tints in both themes.
6. On a phone, confirm the page itself does not scroll sideways; the ledger scrolls inside its
   card.

## Before and after

The before images were captured from main at the 2026-11-20 demo reference date; the after images
come from this branch with the same script and reference date.

### Desktop, light

| Before | After |
| --- | --- |
| ![Home before, desktop light](../assets/screenshots/material-pilot/before-desktop-light-home.jpg) | ![Home after, desktop light](../assets/screenshots/material-pilot/after-desktop-light-home.jpg) |
| ![Transactions before, desktop light](../assets/screenshots/material-pilot/before-desktop-light-transactions.jpg) | ![Transactions after, desktop light](../assets/screenshots/material-pilot/after-desktop-light-transactions.jpg) |

### Desktop, dark

| Before | After |
| --- | --- |
| ![Home before, desktop dark](../assets/screenshots/material-pilot/before-desktop-dark-home.jpg) | ![Home after, desktop dark](../assets/screenshots/material-pilot/after-desktop-dark-home.jpg) |
| ![Transactions before, desktop dark](../assets/screenshots/material-pilot/before-desktop-dark-transactions.jpg) | ![Transactions after, desktop dark](../assets/screenshots/material-pilot/after-desktop-dark-transactions.jpg) |

### Phone, light

| Before | After |
| --- | --- |
| ![Home before, phone light](../assets/screenshots/material-pilot/before-phone-light-home.jpg) | ![Home after, phone light](../assets/screenshots/material-pilot/after-phone-light-home.jpg) |
| ![Transactions before, phone light](../assets/screenshots/material-pilot/before-phone-light-transactions.jpg) | ![Transactions after, phone light](../assets/screenshots/material-pilot/after-phone-light-transactions.jpg) |

### Phone, dark

| Before | After |
| --- | --- |
| ![Home before, phone dark](../assets/screenshots/material-pilot/before-phone-dark-home.jpg) | ![Home after, phone dark](../assets/screenshots/material-pilot/after-phone-dark-home.jpg) |
| ![Transactions before, phone dark](../assets/screenshots/material-pilot/before-phone-dark-transactions.jpg) | ![Transactions after, phone dark](../assets/screenshots/material-pilot/after-phone-dark-transactions.jpg) |

## Screenshot script

The capture script failed on current main because it seeded the temporary instance with
`secret_key="screenshot-instance-key"`, which is shorter than the 32-character minimum. This
branch changes it to `"screenshot-instance-key-5d364b22dfd4d0ff6f63873"` in
`scripts/capture_screenshots.py` (separate `fix(scripts)` commit). The images above were captured
with:

```sh
uv run python scripts/capture_screenshots.py \
  --output /tmp/opencode/material-after --reference 2026-11-20
```

## Known limitations and possible next steps (only if approved)

- This is a visual pilot, not a full component-library migration. Material Web Components,
  ripples and motion are intentionally out of scope.
- The favicon and the PNG app icons still use the old blue. A real rollout would redraw them
  around `primary`.
- Other pages inherit the new tokens and component shapes, so they will change subtly without
  having been reviewed page by page.
- The dark elevation steps are intentionally quiet; a follow-up could add more separation
  between a card and the canvas if the owner prefers stronger depth.
- Table density is unchanged. If the direction is approved, the next pass could review the Month
  page, dialogs and report filters on the same surface system.
