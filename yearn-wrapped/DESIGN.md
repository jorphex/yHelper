# Yearn Wrapped design

Yearn Wrapped opens with a single viewport for wallet entry. After lookup, the recap shows one main fact per slide. The design uses Yearn typography and marks, restrained motion, and charts tied to the payload. See the [build and verification guide](BUILD.md) and the [payload and service reference](REFERENCE.md).

## Typography and brand

| Element | Treatment |
| --- | --- |
| Display and body text | Aeonik Regular or Bold. |
| Values, labels, and addresses | Aeonik Mono Regular or Bold. |
| Main headline | `clamp(46px, 7.2vw, 104px)` on the landing page and `clamp(46px, 7.6vw, 104px)` in replay. Tracking is usually between `-0.03em` and `-0.02em`. |
| Supporting slide statement | 19 to 27 px. |
| Supporting and label text | About 14 to 21 px for body copy and 10 to 13 px for short labels and chart ticks. |

Reserve uppercase and wide tracking for short mono labels. Keep headlines and body copy in sentence case. Keep essential explanations at body size. Check wraps and descenders at narrow widths. System fonts cover startup and font failures.

The header and PNGs use the same [Yearn Wrapped lockup](site/assets/yearn-wrapped-lockup.svg). The SVG retains the official Yearn symbol, wordmark paths, and spacing. The added “wrapped” uses Aeonik Bold, with a matching lowercase height and baseline. The lockup is 24 px high on the site and 32 px high in exports. See [brand asset regeneration](BUILD.md#regenerate-brand-or-cohort-assets).

The hero and loader extrude [the traced Yearn symbol](site/assets/yearn-symbol-contour.json). The dense ring contour preserves the silhouette of the official PNG.

## Color and layout

| Role | Token or treatment |
| --- | --- |
| Base and primary text | `#0a0a0a` and `#fafafa` |
| Secondary and muted text | `#a0a0a0` and `#8b93a1` |
| Yearn action blue and soft blue | `#0657e9` and `#3b82f6` |
| Teal and purple | `#2dd4bf` and `#a855f7` |
| Positive, negative, and warning | Component-specific greens, `#f87171`, and `#fbbf24` |
| Hairlines | White at 0.06, 0.10, or 0.15 opacity |

Use type size, weight, and spacing to set priorities. Measure contrast against the rendered background. Ordinary text needs at least 4.5:1 and large text needs 3:1. Review gradient text over the animated scene. Labels and shapes carry meaning alongside color. [WCAG minimum contrast](https://www.w3.org/TR/WCAG22/#contrast-minimum).

The active slide has no outer border. The wallet entry panel uses an 18 px radius, tint, hairline, shadow, and pointer highlight to group its controls. The sparkline panel uses a 14 px radius, tint, and hairline. Inputs and main buttons use 12 px radii. Share buttons use 6 px radii. Chips, bars, and utility controls use their own geometry.

Use glow for the primary action, the hero's metallic highlights, and the scene behind the deck. The status dot has a static teal shadow. The landing headline uses a blue shimmer. Large slide figures fade from primary text into the scene color. Body text stays solid. Charts and exports use the shared chart palette.

The landing contains the headline, supporting copy, and wallet or address entry. Place the symbol clear of the text. In portrait, use the smaller emblem above the copy. Keep the landing within one viewport. Let the Yearn symbol provide the illustration and use charts for data. Keep decorative grids, accent stripes, icon tiles, nested cards, and extra scene flares out of the layout.

## Slide composition

The deck separates the header, slide, and action footer into rows. Short cards center. Dense cards scroll within the available height. Keep controls clear of slide content.

The active slide rests level. Center the title and sticker on separate rows. Center stat columns and align their values and labels. Comparison rows can use left and right columns. Show holding windows as `MM/DD–MM/DD`.

Give each card one subject and one dominant fact or graphic. Monthly and hourly charts use payload values. If a monetary metric is unavailable, show a non-monetary state or omit the card. The final card leads with eligible estimated yield, longest hold, or vault count, in that priority order. Include supporting counts and the period.

## Motion

- Reveal the landing UI and its selected background together. Keep any static or font fallback selected at startup for that page load. [Startup time limits](REFERENCE.md#startup-and-replay).
- Use the shared DOM pointer loop in [`site/motion.js`](site/motion.js). The hero, background, and loader have separate render loops. Magnetic controls move at most 3 px within 56 px. The entry panel tilts at most ±1° and lifts at most 4 px. Both effects require a fine pointer with hover.
- Limit cursor tracking to the symbol and its glint. Keep the camera, canvas, particles, and aurora anchored while ambient motion runs. The symbol oscillates gently.
- Layer the aurora, soft particles, extruded symbol, bloom, and UI. A vignette keeps the copy legible. Landing particle opacity is 0.38. Aurora intensity is 0.36 on desktop and 0.28 in portrait. The portrait symbol uses scale 0.3, y 1.62, and z -1.2. Replay uses dim canvas points and a subdued scene wash.
- The hero composer uses a multisampled half-float target with four samples. The samples preserve the edge of the symbol through bloom.
- Use one linear cover for the transition to replay. The cover releases over the loader or a cached recap. Defer WebGL renderer preparation until the cover fades. The loader holds a Yearn mark in place until its 3D bounce is ready. Render through the visible fade, then dispose of resources, including any that arrive after cancellation.
- Keep slide swaps short and let content settle level. A small vertical, scale, or blur transition can stagger content. Charts keep their final scales throughout. Exports use final values immediately.
- Under reduced motion, use still graphics, immediate values, and short opacity fades. Disable shimmer, continuous graphics, travel, blur, magnetic pull, and tilt. Use the existing Three.js, GLSL, and spring code.

## Actions and exports

Copy, save, and post use 44 px square icon buttons with a hairline and 6 px radius. Give each button an accessible name and hover title. Confirm success with a check and a live announcement. Keep class names neutral to avoid social-button filters. Preserve keyboard navigation, focus rings, deliberate horizontal swipes, and vertical scrolling.

The identity card disables sharing in both the controls and event handlers. Other cards omit raw addresses and wallet query parameters from images and captions. Exported financial facts may still identify a wallet.

The PNG uses the same lockup, typography, scene, semantic colors, centered title and sticker, and material qualifiers as the slide. Include complete supporting stats. Monthly and hourly charts use raw values. Share chart scales between slides and PNGs. State where the charts use independent or square-root scales. The ETH PNG keeps its headline, chart, and two supporting facts.

## Copy

Use numbers, dates, and vault labels to explain the result. Keep secondary copy short. Keep "estimated", coverage, and partial-year qualifiers where they affect interpretation. Use the [payload definitions](REFERENCE.md#payload) for methodology.

Base quips on a fact in the payload. Describe missing coverage as missing data. A cohort median describes sampled active wallets. Keep labels, placeholders, and accessible names specific to their controls.

## Review criteria

Review desktop and mobile with dense and sparse recaps, failure states, and exports. Primary actions need a 44 px target. Other targets have a 24 px minimum. Verify visible keyboard focus, reachable cards, legible zoom, 320 CSS px reflow without horizontal overflow, and still graphics under reduced motion.

Inspect screenshots and slide-to-PNG comparisons. `tests/a11y-check.cjs` checks contrast and reflow across viewports. It reports gradient text separately for visual review. Save evidence under `data/verification/`. [Local verification steps](BUILD.md#verify-with-local-fixtures), [WCAG reflow](https://www.w3.org/TR/WCAG22/#reflow), [keyboard](https://www.w3.org/TR/WCAG22/#keyboard), [target size](https://www.w3.org/TR/WCAG22/#target-size-minimum), [reduced motion](https://www.w3.org/TR/mediaqueries-5/#prefers-reduced-motion).
