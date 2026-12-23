# Visual upgrade: make SnapMatch look like a finished product

For Claude Code. Apply to the code that exists now (snapmatch2). Read `app/static/css/tokens.css`, `app/static/css/app.css`, `app/templates/components/` and `/styleguide` first, and change what is there rather than adding a second system. Keep CLAUDE.md hard rules. Commit after each part with `pytest -q` passing.

**Constraints**: free fonts only (Fraunces, Inter, Noto Sans Tamil, self hosted woff2, already in place). No build step, no framework: Jinja and vanilla JS. Keep the Tamil toggle, `lang` switching, WCAG 2.2 AA and `prefers-reduced-motion`. No new services, no CDN calls at runtime. Never show another guest's photos or faces outside the existing match rules (no photo mosaics on loading screens).

**Freeze tags**: **[NOW]** is CSS, template or copy work that is safe before the 20 Jan freeze. **[NOW, careful]** touches JS on the guest path; do it early and rehearse it. **[DEFER]** waits until after 27 Jan. Aim to finish all [NOW] work by 13 Jan so the last week is rehearsal only.

## Direction

Warm and editorial, like a printed wedding album, not a SaaS dashboard. Photos lead, interface recedes.

- **Type**: Fraunces for event names, page titles and big numbers, with real contrast in size (event name 44 to 56 px on phones, set tight, `opsz` high). Inter for everything else at 15 to 16 px. Use Fraunces italic for the couple's names on the welcome screen and poster. Numbers use `tabular-nums`.
- **Colour**: ivory paper (`--bg`), deep ink text, the event accent used sparingly: the primary button, the active tab, the focus ring, one detail on the welcome screen. Nothing else is coloured. Gallery and viewer sit on near black in both themes so photos glow.
- **Space**: fewer boxes. Remove borders where spacing already separates things. One card style, one radius scale (`--r-sm/md/lg` only), one shadow for sheets. Generous vertical rhythm on the 4 px grid.
- **Motion**: quiet and quick. 150 ms press, 250 ms sheets, photos fade in from `--surface-2` as they load, new photos slide in. No bounce, no confetti. All of it off under reduced motion.
- **Icons**: Lucide only, one stroke width (1.75), one size per context (20 in UI, 24 in the viewer). No emoji used as icons.

**Tells that make it look generated, hunt for and remove**: default blue or underlined links, mixed button heights and radii, everything centred, cards inside cards, grey text on grey, emoji icons, gradients used as decoration, `alert()` or `confirm()`, raw error codes, placeholder used as a label, inconsistent capitalisation ("Take A Selfie"), loose letter spacing on body text.

## Part 1: Foundations [NOW]

1. **Tokens**: audit `tokens.css` against docs/12 and add only what is missing: `--ink-photo` (#0E0D0C) for gallery and viewer backgrounds, `--scrim` for text over photos, `--ease-out` (`cubic-bezier(.2,.7,.2,1)`), `--dur-1` 150ms, `--dur-2` 250ms, `--safe-b` (`env(safe-area-inset-bottom)`).
2. **Fonts**: `<link rel="preload">` the two Inter weights and the Fraunces file used above the fold, `font-display: swap`. Check the Tamil subset covers every glyph in `ta.json`.
3. **Tamil**: under `:lang(ta)` set Noto Sans Tamil first, line height 1.65 for body and 1.35 for headings, no letter spacing, display sizes down about 15% because Tamil words run long. Buttons must wrap to two lines cleanly, never clip.
4. **Buttons**: one component, heights 44 (md) and 52 (lg), radius `--r-md`, pressed state `scale(.98)`, loading state keeps the label with a spinner. Guest primary buttons sit in a sticky bottom bar with `padding-bottom: calc(16px + var(--safe-b))` and a hairline top border.
5. **Focus**: 2 px accent ring with 2 px offset on every interactive element, visible on dark too.
6. **Dark mode**: verify every component in `/styleguide` in both themes. Accent in dark uses the lighter tint from the existing contrast function; add a test that every preset accent passes 4.5:1 on its button in both themes.

## Part 2: Guest screens, ranked by impact (phones first, design at 360 px)

1. **G1 Welcome** [NOW]. Cover photo full bleed at the top (about 55% of the screen), a bottom scrim so the title reads, event title in Fraunces over it, names in italic, date and venue in small caps style Inter. No cover: a solid accent band with a fine 1 px inset frame. Below: the three steps as a compact row of icon plus one line, then the consent card (two clean checkbox rows, full row tappable), then the sticky "Take a selfie" bar. Language toggle as a small pill top right on the photo. Returning guest goes straight to the gallery as today.
2. **G2 Selfie** [NOW, careful]. Live preview fills the screen on black with an oval face guide; outside the oval dims to 60%. One line of guidance above ("Fit your face in the oval"). Big round shutter (72 px) in the thumb zone, with a ring that fills over the three frames and a soft white flash per frame. After capture: the selfie in a circle, "Use this photo" and "Retake". Errors from the server appear as a card under the preview with an icon, the plain copy from docs/13 and a retry button; the preview stays. File input fallback (LAN mode) gets the same layout with a large "Open camera" button. Change only markup, CSS and the capture UI; do not change the frame logic or the API.
3. **G3 Finding you** [NOW]. The guest's own selfie in a circle with a slow pulsing accent ring, Fraunces line "Looking through 1,240 photos", and a thin progress line underneath. After 10 s swap to the "Still looking" copy. Reduced motion: static ring, text only.
4. **"Is this you?"** [NOW]. Three large circular crops in a row (or stacked at 360 px), each with two clear buttons, Me (accent) and Not me (secondary). Selected state: check badge and the other button fades. "Skip" as a text button. Sheet slides away into the gallery when done.
5. **G5 Gallery** [NOW]. Near black background. Compact sticky header: event title small, then "48 photos of you" in Fraunces. Tabs as a segmented control. Grid edge to edge, 2 px gaps, square thumbs, each tile fades in on load. "New" as a small accent dot, not a word, on tiles. The "3 new photos" pill floats at the top, frosted (`backdrop-filter: blur(12px)`, with a solid fallback). Bottom bar frosted with "Download all" and "Add your photos". Share link is an icon button with label in the header. Skeleton tiles shimmer once and then stay still.
6. **G6 Viewer** [NOW for styling, DEFER for gesture rewrite]. Always on black. Chrome (counter, close, actions) fades out on tap. Actions as icon over label buttons in a bottom bar. Keep the current swipe code; only restyle it. Preloading neighbours and a new swipe engine wait.
7. **Empty and error states** [NOW]. One component: Lucide icon in a 64 px soft accent circle, Fraunces title, one line, optional button. Use docs/13 copy for: no matches yet (with "Last checked 10 seconds ago"), backlog banner, laptop offline banner, link no longer works, event closed, event not found. Banners sit under the header, full width, never as toasts.
8. **G7 Download all, G8 Settings, G9 Add photos** [NOW]. Restyle as bottom sheets on phones and centred dialogs from 600 px using the shared sheet component. Per file progress in G9 as thin bars, summary line in Fraunces.
9. **Privacy notice page** [NOW]. Readable article layout, 65 character measure, Fraunces headings.

## Part 3: Organiser screens (laptop first, 1280 px, must work at 960 px)

1. **login.html** [NOW]. Known gap: still on dead pre design system CSS. Rebuild on `base.html` and components: centred 400 px card on `--bg`, studio name or logo, password field with label, error state, primary button.
2. **O8 Share kit and poster** [NOW]. Guests see this printed, so it is high impact. Poster: couple's names in Fraunces italic, event title, a large QR inside a fine accent frame, "Scan, take a selfie, see your photos" in English and Tamil, small "Made with SnapMatch". Check print CSS at A4 and the A6 table cards with cut marks.
3. **O4 Event dashboard** [NOW]. Top row: status badge, QR card, and the three actions. Stats as a clean row of Fraunces numbers with small labels, no boxed tiles. Processing panel with progress bar, rate and ETA. Activity feed as a quiet list with time on the right.
4. **O2 Events home** [NOW]. Event cards with cover, title, date and status badge. Header link health dot with text label, not colour only.
5. **O1 Wizard, O5 Photos, O6 Guests, O9 Settings, O10 Health** [NOW, light touch]. Apply tokens, spacing, tables (sticky header, row hover, right aligned numbers) and the shared dropzone. No layout redesign before the wedding.
6. **Admin dark mode polish, keyboard shortcuts, dashboard charts** [DEFER].

## Part 4: Verify with Playwright screenshots

Add `tests/visual/test_screens.py` (Playwright, already a test dependency) that seeds a demo event with a cover, about 40 photos and one matched guest, then saves PNGs to `tests/visual/out/` (gitignored).

- Widths: 360x780 and 390x844 (phones), 1280x800 (laptop). Guest screens at phone widths, organiser screens at laptop and 960.
- Each guest screen in English light, English dark and Tamil light: G1, G2 (fallback layout and one error), G3, Is this you, G5 (with photos, empty, offline banner), G6, G7 sheet, G8.
- Organiser: login, O2, O4, O8 poster (print media emulated), O10, `/styleguide` in both themes.
- Asserts in the same test: no horizontal scroll at 360; every button and link at least 44 px tall on guest pages; no text clipped in Tamil (`scrollWidth <= clientWidth` on buttons); no console errors; no request to any external host.
- Run the full suite after the visual pass; it must still be 221 or more passing.
- Vijay reviews the PNGs on his phone, not only on the Mac.

## Do not change before the freeze
Matching, the selfie API, frame averaging, token handling, the feed and polling, image signing, ZIP streaming. This file is visual only.
