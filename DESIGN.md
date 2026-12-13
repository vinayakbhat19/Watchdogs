# DESIGN.md — Watchdog 2.0

How the interface is built and why. This file is the contract: if a screen
disagrees with it, the screen is wrong.

---

## 1. What the interface is for

Watchdog shows someone what an AI agent built in their repository, and how
much of it can be trusted. Every screen therefore has to answer two questions
at once:

1. What is here?
2. How do we know?

The second question drives most of the design decisions below. A view that
looks confident but cannot cite its source is the failure mode this product
exists to fix, so the UI is built to make evidence visible and absence
visible, not to look clean by hiding both.

**Tone:** an instrument, not a dashboard. Plain, dense, quiet. No celebration,
no gradients, no illustration. The only colour that shouts is a blocker.

---

## 2. Tokens

Define once, in `:root`. Never hardcode a hex in a component.

```css
:root {
  /* ground and surface */
  --paper:        #F6F4EF;   /* app background, always with the dot grid */
  --surface:      #FFFFFF;   /* panels, cards, tables */
  --surface-sunk: #FBFAF8;   /* inset areas, inputs, diagram beds */
  --surface-mute: #F1EEE7;   /* segmented controls, chips, bubbles */

  /* ink */
  --ink:          #1A1917;   /* body and headings */
  --ink-2:        #3A362F;   /* secondary nav, list text */
  --ink-3:        #5E5A52;   /* supporting copy inside components */
  --ink-4:        #6B6760;   /* captions */
  --ink-5:        #7A766E;   /* eyebrow labels, metadata. 4.6:1 on paper */

  /* lines */
  --line:         #E4E0D8;   /* panel borders */
  --line-2:       #EDE9E1;   /* dividers inside a panel */
  --line-edge:    #C7C0B3;   /* diagram connectors */
  --dot:          #DAD4C8;   /* canvas dot grid */

  /* status — meaning, never decoration */
  --good:         #0F6E63;
  --warn:         #8A6A12;
  --bad:          #A33024;
  --bad-ink:      #8A2619;   /* bad text on a light tint */

  /* radius */
  --r-chip: 6px;  --r-ctl: 8px;  --r-card: 12px;
  --r-panel: 16px; --r-pill: 999px;

  /* elevation — two levels only */
  --e-card:  0 1px 3px rgba(20,18,12,.05);
  --e-float: 0 2px 14px rgba(20,18,12,.07);
  --e-paper: 2px 4px 11px rgba(20,18,12,.15);  /* sticky notes only */
}
```

### Component palette

Every component in a user's codebase is classified into one of six kinds.
The kind decides the colour, everywhere it appears — canvas node, legend,
inspector swatch, file-tree dot, sequence participant. A kind never changes
colour between screens.

| Kind | Border / label | Fill | Used for |
|---|---|---|---|
| Interface | `#3B4FA8` | `#EEF0FA` | UI, frontend, CLI, anything a person touches |
| Service | `#0F6E63` | `#E7F3F1` | APIs, orchestrators, application services |
| Agents | `#B8541F` | `#FBEEE6` | workers, jobs, anything fanned out |
| Model | `#8A6A12` | `#FAF3DF` | ML, inference, scoring, model gateways |
| Storage | `#6B3FA0` | `#F2ECF9` | databases, caches, queues, buckets |
| External | `#4A5560` | `#EEF0F2` | third-party services, MCP, exporters |

Hues differ in lightness as well as hue, so the set survives colour-blindness
and greyscale print. Never add a seventh kind without checking both.

### Type

Two families, loaded from Google Fonts. Nothing else.

- **Inter** — all UI text.
- **JetBrains Mono** — every file path, line number, commit SHA, symbol,
  command, model id. If it exists in the codebase, it is set in mono. This is
  the rule that makes the product feel like a developer tool.
- **Caveat** — handwriting, and only on sticky notes. Never in chrome.

| Role | Size | Weight | Notes |
|---|---|---|---|
| Page heading | 21–23px | 600 | `letter-spacing: -0.022em` |
| Panel heading | 16.5–18px | 600 | `-0.015em` |
| Body | 13–13.5px | 400 | `line-height: 1.6` |
| Dense body | 12.5px | 400 | inside panels |
| Caption | 11–11.5px | 400 | `--ink-4` |
| Eyebrow | 10px | 600 | `letter-spacing: .09em`, uppercase, `--ink-5` |
| Code inline | 11–12px | 400 | mono, one step below its surroundings |

Never below 10px. Grey text under 24px must clear 4.5:1 — `--ink-5` is the
lightest grey allowed for small text.

### Spacing

4px base. Use 4, 6, 8, 10, 12, 14, 16, 18, 20, 24. Panel padding is 16–20.
Gap between floating panels and the viewport edge is always 20.

---

## 3. Layout

### Chrome

Three fixed elements, identical on every screen, floating over the ground:

- **top-left (20, 18)** — 30px black rounded square with a mono `w`, then the
  product name at 14.5/600 and the project path in mono 10.5 beneath it.
- **top-centre** — the nav, a glass pill. Items at 12.5px, 7px/15px padding.
  The active item is a solid `--ink` pill with white text. Five items:
  Canvas · Architecture · Decisions · Review · Chat.
- **top-right (20, 18)** — a glass pill holding model status: a status dot,
  the model id in mono, and a button. On pages that use no model it says so
  instead of showing a fake connection.

Glass is one recipe, used nowhere else:

```css
.glass {
  background: rgba(255,255,255,.74);
  backdrop-filter: blur(16px);
  -webkit-backdrop-filter: blur(16px);
  border: 1px solid rgba(255,255,255,.85);
  box-shadow: var(--e-float);
}
```

### Page body

Content starts at 76px from the top. **Put that 76px as `padding-top` on the
positioned wrapper, never as `margin-top` on a block child** — a top margin on
the first child collapses out of the container and the content slides under
the chrome.

Two patterns only:

- **Canvas pages** — full-bleed dot grid, absolutely positioned nodes, glass
  panels floating on top. Panels occupy the left and right gutters; the node
  board lives between them and must not overlap either.
- **Panel pages** — a flex row of white `--r-panel` panels with 16px gaps.
  Main pane `flex: 999 1 560px; min-width: 0`. Side panes are fixed-basis
  (`flex: 0 0 300px`). This wraps cleanly to one column at phone width without
  a media query.

Every page must work at 375px: panels stack, the nav pill wraps, tables scroll
inside `overflow-x: auto`. Canvas boards may scroll horizontally; that is the
one acceptable exception.

---

## 4. Components

### Node (a component on a diagram)

```
border: 1.5px solid <kind border>;  background: <kind fill>;
border-radius: 13px; padding: 11px 13px; box-shadow: var(--e-card);
```
Three lines: kind eyebrow (9.5/600, kind colour), name (13.5/600),
meta (11px, `--ink-3`, usually a file count). A node being edited right now
gets `border-width: 2px` plus `box-shadow: 0 0 0 6px <kind border at 12%>`
and a small black `EDITING` tag — never a colour change, because colour
already means kind.

A group of sibling files (eight agents) is a dashed container in the kind's
colour holding mono chips, not eight separate nodes.

### Connectors

One `<svg>` per edge, absolutely positioned, `overflow: visible`. A cubic
bezier plus a hand-drawn triangle; no shared `<marker>` ids.

```html
<svg width="92" height="30" style="position:absolute;left:163px;top:53px;overflow:visible" aria-hidden="true">
  <path d="M0,14 C30,14 50,14 74,14" fill="none" stroke="#C7C0B3" stroke-width="1.5"/>
  <path d="M80,14 l-7,-4 l0,8 z" fill="#C7C0B3"/>
</svg>
```

One svg per edge, not one for the diagram — the editor and the reader both
need to select an edge on its own.

| Line | Means |
|---|---|
| solid `--line-edge` 1.5 | a traced call |
| dashed `#D9A99F` 1.3 | a failure path |
| dashed kind-coloured 1.2 | a sticky note's tether |
| solid, 2–3px | an aggregated edge; weight = number of imports |

Edges route through gaps, never across a node or a label. Labels sit beside a
line on a `--surface-sunk` chip, never on it.

### Sticky note

Paper, not a card. Four ingredients, all required:

```
background: <paper colour>; border-radius: 4px;
box-shadow: var(--e-paper); transform: rotate(-2.4deg);
padding: 13px 14px 15px;
```
plus a 10px round pin at the top centre, in the colour of whatever the note is
about. Rotation is between −2.5° and +2°, varied per note, never 0.
Body text is Caveat at 17px. The eyebrow and the file path stay in Inter and
mono respectively, at 10px/9px, at 65–80% opacity.

Paper colours: `#FBE98C` yellow for a recorded reason, `#F7C9A8` peach for a
second turn, `#BFE3F0` blue for *no reason recorded*. The blue one is the odd
one out on purpose.

### Badge

10px/600, `.06em` tracking, 3px/7px padding, `--r-chip`. Tinted background,
dark text of the same hue. Six in use: RECORDED, INFERRED, UNKNOWN, BLOCKER,
WATCH, NOTE, DISMISSED. Never a bare colour dot without its word.

### Evidence chip

A mono link to a file and line: `background: --surface-mute;
border: 1px solid #E2DDD3; border-radius: 6px; padding: 2px 7px; 10.5px`.
Any claim the product makes should have one of these next to it.

### Table

Plain `<table>` with `border-collapse: separate; border-spacing: 0;
overflow: clip`. Lines on cells, one side each. Header row is
`--surface-mute` with eyebrow type. Widths as `%` on the first row only.

### Segmented control

`--surface-mute` track, 3px padding, `--r-ctl` items. The active item is
white with `--e-card`. Used for sub-views (Components / How it runs /
Sequence / Files, and Ask / Interview).

---

## 5. Writing in the interface

The copy carries as much of the product promise as the layout does.

- **State the source, every time.** "Grouping and edges from the parser ·
  names from the model." "No model used on this page."
- **Name what is missing, with a number.** "104 of 111 files assigned ·
  7 unexplained." A view that covered part of the data says so in its footer.
- **Say "I don't know" in the UI, not in a tooltip.** When no call chain is
  long enough to draw, the Sequence tab hides itself and the toolbar explains
  why. Empty is better than invented.
- **Never dress an inference as a fact.** "Inferred from the diff. The agent
  stated no reason, and code alone cannot prove intent."
- **Quote the agent, don't paraphrase it.** Sticky notes carry the agent's own
  words. Where Codex encrypts the full reasoning, the note says "summary only"
  rather than implying it has everything.
- No exclamation marks. No "Oops". No emoji anywhere in the product.

---

## 6. Accessibility

- Real elements: `<button>`, `<a href>`, `<input>` with a `<label>`, even in a
  mockup. Never `onClick` on a `div`.
- Icon-only controls carry `aria-label`. Decorative svg carries
  `aria-hidden="true"`.
- Body text 4.5:1 minimum. `--ink-5` at 11px passes on `--paper`; nothing
  lighter is allowed at that size.
- Kind colours must stay distinguishable in greyscale — the fills differ in
  lightness, and the kind name is always written out next to the swatch.
- Targets 44px minimum on anything touchable.
- Status is never colour alone: a blocker is red **and** says BLOCKER.

---

## 7. Motion

Motion explains, it does not decorate.

| Event | Motion |
|---|---|
| a file changes | its node pulses once, 400ms |
| a new edge is traced | the path draws in, 300ms |
| a sticky arrives | fades and settles 4px, 200ms |
| panel open | 160ms ease-out |

**Inside the product, nothing loops.** Nothing moves that is not reporting a
real event — a node that animates while nothing happened is a lie about live
data. The opening screen is the single exception, and even there the loop is
reporting something true: work is in progress.

Honour `prefers-reduced-motion` everywhere by dropping to opacity only.

---

## 8. The opening screen

The one place the brand speaks. It shows while the first scan runs, and it
carries exactly two things: the mark and a loading state. No feature list, no
tagline stack, no statistics — the boot log and the file counts belong on the
first-run screen, not here.

### The mark

A 21px-radius `--ink` square holding a lowercase mono `w` in `--paper`. That
is the whole logo. It appears at 30px in the chrome and 74px on the opening
screen, and it is never recoloured, outlined, or given a wordmark lockup other
than the name set beside it in Inter 600.

### The sequence

| ms | What |
|---|---|
| 0 | dot grid fades up over 1.2s |
| 0–620 | mark scales `.8 → 1.04 → 1`, `cubic-bezier(.2,.8,.25,1)` |
| 260 | wordmark rises 8px and fades in, 500ms |
| 420 | tagline rises, 500ms |
| 580 | loading group fades in, 400ms |
| from 0, looping | two rings ping out of the mark, 2.8s, second offset 1.4s |
| looping | indeterminate bar slides across a 190px track, 1.5s |
| looping | status line breathes between 50% and 100% opacity, 2s |

```css
@keyframes markIn { 0%{opacity:0;transform:scale(.8)} 60%{opacity:1;transform:scale(1.04)} 100%{opacity:1;transform:scale(1)} }
@keyframes ping   { 0%{transform:scale(1);opacity:.32} 70%{opacity:0} 100%{transform:scale(2.4);opacity:0} }
@keyframes rise   { from{opacity:0;transform:translateY(8px)} to{opacity:1;transform:translateY(0)} }
@keyframes slide  { 0%{transform:translateX(-120%)} 100%{transform:translateX(320%)} }
@keyframes breathe{ 0%,100%{opacity:.5} 50%{opacity:1} }
```

The rings are the idea of the product made visible — something watching — and
they double as the sign that the scan is alive. They are the only decorative
loop allowed anywhere in Watchdog.

### Reduced motion

Rings are removed entirely, every entrance is skipped with elements at their
final state, the bar sits still at 62% width, and the status line stops
breathing. The screen still reads correctly as "loading".

```css
@media (prefers-reduced-motion:reduce){
  .bg,.mark,.word,.sub,.load{animation:none;opacity:1;transform:none}
  .ring{display:none}
  .bar{animation:none;width:62%}
  .st{animation:none;opacity:1}
}
```

### Leaving it

The opening screen is never a gate. The moment the deterministic scan
finishes — before any model has named anything — the canvas is usable, so the
screen hands over then rather than waiting on the model. If naming is still
running, the canvas opens with directory names and fills in behind the user.

---

## 9. Build notes

- **React + Vite**, built into the Python package and served from loopback.
  No CDN at runtime; fonts are bundled.
- **The canvas is not a library.** Nodes are absolutely positioned divs;
  positions are computed once by the layout pass (ELK or a simple layered
  algorithm) and then **stored in SQLite**. A node never moves on its own
  after that, including after a rescan — a picture that re-shuffles under the
  reader is unreadable. New nodes get a free slot; existing ones keep theirs.
- **The live feed is an `EventSource`** over SSE from the Python server. Each
  event names a component id so the right node pulses. Rendering is diffed,
  never re-mounted.
- **Nothing in the UI calls a model.** The client reads the evidence store
  through the local API. If the model is absent, components come back named
  after their directory and every view still renders — that is the test.
- **Browser storage is for per-viewer convenience only** (last tab, zoom
  level, collapsed panels). Everything real lives in SQLite.

---

## 10. The short version

If you remember six things:

1. Colour means component kind. Status is the only other use of colour.
2. Mono for anything that exists in the codebase.
3. Every claim shows its evidence chip; every partial view shows its coverage.
4. Sticky notes are paper, rotated, pinned, handwritten. Everything else is flat.
5. Nothing loops except the opening screen.
6. Build it so it still works with the model switched off.
