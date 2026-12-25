# 12. Design system

Goal: calm, premium, photo first. The photos are the product, so the interface stays quiet: warm neutrals, one accent colour per event, generous space, no gradients or decoration.

## Direction since 25 December 2026 (wins over anything older below)
- **Logo**: two portrait ovals ("cameos") and the filled shape where they meet, which is the match. `ui.mark()` is the mark, `ui.logo()` the mark with the name as outlines. Files for other uses: `app/static/brand/`.
- **The same two ovals everywhere**: the cover photo is a cameo inside them, an event with no cover gets its initials in them (`ui.crest(name)`: "Asha and Rohan" is A and R, one letter in one oval otherwise), and they move together while a selfie is being matched.
- **Type**: Bodoni Moda 500 for names, titles and numbers (italic for the event's name), Jost 400/500 for everything else, Noto Sans Tamil. All self-hosted, SIL OFL.
- **Colour**: claret `--house` #6A1024 is SnapMatch's own: the organiser's top bar, log in, set-up. White pages, near-black text. An event's accent fills whole areas on the guest side: welcome, top of the gallery, poster, guest code panel. `accent_pair` (app/web.py) gives a colour with the text colour that reads on it.
- **Shape**: square corners (`--r-md` 2px), hairlines, no gradients and no blur. Photos have no corners rounded.
- **Forms and referrers**: admin pages must send `referrer: same-origin`. `no-referrer` makes browsers send `Origin: null` and the admin app then refuses its own forms (tests/test_admin_playwright.py).

## Principles
1. **Photos lead.** Chrome (headers, buttons) is small and neutral. Photos are large and edge to edge on phones.
2. **One action per screen** in the guest flow. The next step is always the big button at the bottom, in thumb reach.
3. **Say what is happening.** Every wait shows progress in words ("Looking through 1,240 photos").
4. **Plain words.** No "upload failed: 413". Say "That photo is too big. Try one under 25 MB."
5. **Works on a ₹8,000 Android on weak 4G.** Small pages, lazy images, no heavy scripts.

## Implementation
- One file `app/static/css/tokens.css` (custom properties) and `app/static/css/app.css` (components). No build step, no Tailwind.
- Fonts self hosted as woff2 in `app/static/fonts/`, subset to Latin and Tamil. All under the SIL Open Font Licence:
  - Display: **Fraunces** (headings, event names)
  - UI: **Inter** (everything else)
  - Tamil: **Noto Sans Tamil**
- Icons: **Lucide** (ISC licence), copy only the icons used into one SVG sprite `app/static/icons.svg`.
- Dark mode via `prefers-color-scheme`, plus a manual toggle stored in localStorage.

## Tokens
### Colour (light / dark)
| Token | Light | Dark | Use |
|-------|-------|------|-----|
| `--bg` | #FAF8F5 | #121110 | Page |
| `--surface` | #FFFFFF | #1C1A18 | Cards, sheets |
| `--surface-2` | #F2EEE8 | #262320 | Inputs, skeletons |
| `--border` | #E4DED5 | #34302C | Dividers |
| `--text` | #1E1B18 | #F3EFE9 | Body |
| `--text-muted` | #6B635A | #A69E94 | Secondary text |
| `--accent` | event colour, default #7A4E2D | lighter tint of event colour | Primary buttons, links, focus |
| `--on-accent` | computed | computed | Text on accent |
| `--success` | #2F7A4F | #5CB685 | |
| `--warning` | #A86A00 | #E0A33A | |
| `--danger` | #B3261E | #F2726A | |

**Event accent rule**: the organiser picks any colour. The app computes `--on-accent` as white or `--text`, whichever has the higher contrast, and if neither reaches 4.5:1 it darkens (light mode) or lightens (dark mode) the accent until one does. Unit test this function.

Offer 8 preset accents in the colour picker (maroon, rose, gold, teal, navy, emerald, plum, charcoal) so most organisers never type a hex code.

### Type scale (rem at 16 px base)
| Token | Size / line height | Font | Use |
|-------|-------------------|------|-----|
| `--fs-display` | 2.25 / 1.15 (1.75 under 600 px) | Fraunces 500 | Event name on welcome screen |
| `--fs-h1` | 1.75 / 1.2 | Fraunces 500 | Page titles |
| `--fs-h2` | 1.25 / 1.3 | Inter 600 | Section titles |
| `--fs-body` | 1 / 1.5 | Inter 400 | Body |
| `--fs-small` | 0.875 / 1.45 | Inter 400 | Help text |
| `--fs-micro` | 0.75 / 1.4 | Inter 500, letter spacing 0.02em | Labels, badges |

Numbers in stats use `font-variant-numeric: tabular-nums`.

### Spacing, radius, shadow, motion
- Spacing on a 4 px grid: `--s1` 4, `--s2` 8, `--s3` 12, `--s4` 16, `--s5` 24, `--s6` 32, `--s7` 48, `--s8` 64.
- Page side padding: 16 px on phones, 24 px from 600 px, content max width 1120 px (dashboard), 560 px (guest forms).
- Radius: `--r-sm` 6, `--r-md` 10, `--r-lg` 16, `--r-full` 999. Photos in grids: 4.
- Shadow: `--sh-1` 0 1px 2px rgb(0 0 0 / .06); `--sh-2` 0 8px 24px rgb(0 0 0 / .12) for sheets and menus only.
- Motion: 150 ms for hover and press, 250 ms for sheets, ease out. Everything off under `prefers-reduced-motion`.
- Breakpoints: base 360, `600`, `960`, `1280`.

## Components
Each component is a Jinja macro in `app/templates/components/` with a matching CSS block. Build a hidden page `/admin/styleguide` that renders every component in every state; screenshots of it are the visual test.

| Component | Variants and states | Notes |
|-----------|--------------------|-------|
| Button | primary, secondary, ghost, danger; sizes md, lg; states hover, focus, pressed, disabled, loading (spinner + label kept) | Min height 44 px. Guest primary buttons are full width and stick to the bottom on phones. |
| Text field | default, focus, error with message, disabled | Label above, help text below. Never placeholder as label. |
| Checkbox | default, checked, error | Whole row is the tap target, at least 44 px tall |
| Toggle | on, off, disabled | Settings only |
| Card | plain, interactive | Surface, border, `--r-lg` |
| Stat | number + label + optional trend | Dashboard event home |
| Progress | bar with text, indeterminate | Text says what and how many ("312 of 1,240 photos") |
| Stepper | 3 steps | Guest flow: Welcome, Selfie, Your photos |
| Photo grid | 3 columns at 360, 4 at 600, 6 at 960; square thumbs, `object-fit: cover`, 2 px gap | Lazy load with `loading="lazy"` plus IntersectionObserver batches (doc 14) |
| Photo viewer | full screen, swipe left and right, tap to hide chrome, download, share, "Not me" | Uses web size image, original on "Download original" |
| Bottom sheet | phones; becomes a centred dialog from 600 px | Focus trapped, Escape closes |
| Toast | info, success, error; auto hide 4 s, errors stay until closed | `aria-live="polite"` |
| Banner | info, warning (offline, laptop busy), danger | Full width under header |
| Empty state | icon, title, one line, optional action | See doc 13 for every copy |
| Skeleton | grid tiles, text lines | Shown for loads over 300 ms |
| Badge | neutral, accent, success, warning | "New", "Shared by a guest", "Processing" |
| Tabs | 2 to 4 items | Gallery: All, From the photographer, From guests |
| Dropzone | idle, drag over, uploading, done, error | Dashboard photo upload |
| QR card | QR, link, copy and download buttons | Dashboard and poster |
| Table | sortable header, row hover, empty | Dashboard guests and photos lists |
| Status dot | online, starting, offline | Link health in the dashboard header |

## Accessibility
WCAG 2.2 AA: contrast 4.5:1 for text, visible focus ring (2 px accent plus 2 px offset), every image has alt text ("Photo 12 of 48"), all actions reachable by keyboard, `lang` attribute switches with the language toggle, forms announce errors.

## Voice
Short, warm, specific. Address the guest as "you". Use the event's names ("Priya and Arjun's wedding"). No exclamation marks except on the success screen. Every string lives in `app/i18n/en.json` and `ta.json` so translation is one file per language.

## Branding and white label (per event)
| Field | Default | Shown on |
|-------|---------|----------|
| Event title | required | All guest pages, poster |
| Subtitle (names, date, venue) | empty | Welcome, poster |
| Accent colour | #7A4E2D | Buttons, links, poster |
| Cover photo | none (plain accent background) | Welcome screen header, cropped 16:9, max 300 KB after resize |
| Logo (organiser or studio) | none | Guest header, poster; PNG or SVG, max 200 KB |
| Welcome line | "Take a selfie to see every photo you are in." | Welcome |
| Languages | English; Tamil optional | Guest pages |
| "Made with SnapMatch" footer | on | Guest footer; can be turned off later by licence tier (doc 15) |

Organiser studio defaults (logo, accent) are saved once and prefilled for each new event.
