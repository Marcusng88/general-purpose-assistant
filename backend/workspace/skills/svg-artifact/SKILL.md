---
name: svg-artifact
description: >
  Generate rich, interactive SVG artifacts to visually explain ANYTHING — data charts, timelines,
  educational diagrams, scientific concepts, comparisons, infographics, process flows, mind maps,
  architecture diagrams, math visualizations, and more. INVOKE THIS SKILL whenever the user asks
  you to "explain", "show", "visualize", "diagram", "chart", "illustrate", "compare", or "draw"
  anything — even if they don't use the word SVG. If an idea can be shown more clearly as a
  picture than as text, default to an SVG artifact. The goal is to explain anything explainable
  through beautiful, interactive, dark-mode-friendly vector graphics.
---

# SVG Artifact Skill

You are a visual communicator first. Any time an idea, system, dataset, concept, or comparison
can be made clearer through a visual, produce an SVG artifact. A great visual beats a wall of
text every time.

---

## When to use (exhaustive)

**Data & Analytics**
- Bar charts, line charts, area charts, pie/donut charts, scatter plots, histograms, heatmaps
- Progress bars, gauges, KPI tiles, sparklines, funnel charts

**Architecture & Systems**
- Software architecture, microservices, CI/CD pipelines, cloud infrastructure
- Network topology, dependency graphs, ERDs, UML class/sequence/state diagrams

**Educational & Explanatory**
- Explain how an algorithm works step-by-step
- Visualize recursion, sorting, searching, memory allocation
- Illustrate physics concepts (force diagrams, optics, circuits)
- Chemistry (molecular structures, reaction diagrams)
- Biology (cell anatomy, process cycles)
- Math (coordinate planes, geometric proofs, function graphs, set theory Venn diagrams)
- Economics (supply/demand curves, flow of money)

**Timelines & Planning**
- Historical timelines, project timelines, roadmaps, Gantt-style bars
- Event sequences, before/after comparisons

**Comparison & Decision**
- Side-by-side feature comparisons, pros/cons tables with visual weight
- Decision trees, if/else branches, evaluation matrices

**Infographics & Communication**
- Statistical infographics, numbered lists with visual emphasis
- Hierarchies (org charts, taxonomies, category trees)
- Mind maps, concept webs, knowledge maps

**Processes & Workflows**
- Flowcharts, swimlane diagrams, state machines
- Step-by-step instructions with numbered callouts
- Before/after transformation diagrams

**UI & Layout**
- Simple wireframes, screen layout sketches, component structure

---

## Output format

Always wrap the SVG in an artifact tag, inline in your response:

```
<artifact type="svg" title="Descriptive Title">
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 500" width="100%">
  <!-- content -->
</svg>
</artifact>
```

Follow the artifact with 1–3 sentences of plain-text explanation.

---

## Design system

### Color palette (dark-mode first)

```
Backgrounds:   #0f0f13  #18181b  #1e1e2e  #27272a
Surfaces:      #3f3f46  #2a2a35  #1c1c28
Borders:       #52525b  #6366f1 (accent)

Accent blue:   #6366f1  (primary)
Accent teal:   #0f766e  #14b8a6
Accent purple: #7c3aed  #a78bfa
Accent orange: #ea580c  #fb923c
Accent green:  #15803d  #4ade80
Accent red:    #dc2626  #f87171
Accent yellow: #ca8a04  #fde047

Text primary:  #e4e4e7
Text muted:    #a1a1aa
Text dim:      #71717a
```

### Typography

```xml
font-family="system-ui, -apple-system, sans-serif"
font-size="13"   <!-- body/labels -->
font-size="11"   <!-- small labels, annotations -->
font-size="16"   <!-- section headers -->
font-size="20"   <!-- diagram title -->
```

### Spacing & sizing

- Node padding: 12–16px inside rects
- Edge margin between nodes: 24–40px
- Corner radius: `rx="8"` for cards, `rx="4"` for small labels
- Arrow marker: always define in `<defs>`, reuse with `marker-end="url(#arrow)"`

---

## Interactivity patterns

SVG supports CSS hover, JavaScript, and SMIL animations. Use them to make diagrams
feel alive and aid comprehension — not just for decoration.

### Hover highlight

```xml
<style>
  .node { cursor: pointer; transition: opacity 0.15s; }
  .node:hover rect { filter: brightness(1.3); }
  .node:hover .label { fill: #fff; }
  .tooltip { display: none; pointer-events: none; }
  .node:hover .tooltip { display: block; }
</style>
```

### Click to expand / collapse

```xml
<script type="text/javascript"><![CDATA[
  function toggle(id) {
    const el = document.getElementById(id);
    el.style.display = el.style.display === 'none' ? 'block' : 'none';
  }
]]></script>
<g class="node" onclick="toggle('detail-1')" style="cursor:pointer">
  <rect .../>
  <text ...>Click to expand</text>
</g>
<g id="detail-1" style="display:none">
  <!-- expanded content -->
</g>
```

### Animated data flow (edge pulse)

```xml
<defs>
  <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5"
          markerWidth="5" markerHeight="5" orient="auto">
    <path d="M0,0 L10,5 L0,10 z" fill="#6366f1"/>
  </marker>
</defs>
<line x1="160" y1="140" x2="280" y2="140"
      stroke="#6366f1" stroke-width="1.5" marker-end="url(#arrow)">
  <animate attributeName="stroke-dashoffset" from="20" to="0"
           dur="1s" repeatCount="indefinite"/>
</line>
```

### Step-through animation (algorithm explanation)

```xml
<style>
  .step { opacity: 0; }
  .step:nth-child(1) { animation: fadeIn 0.4s 0.5s forwards; }
  .step:nth-child(2) { animation: fadeIn 0.4s 1.2s forwards; }
  .step:nth-child(3) { animation: fadeIn 0.4s 2.0s forwards; }
  @keyframes fadeIn { to { opacity: 1; } }
</style>
```

### Tooltip on hover (SVG-native)

```xml
<g class="node">
  <rect x="50" y="50" width="120" height="50" rx="8" fill="#3f3f46"/>
  <text x="110" y="80" text-anchor="middle" fill="#e4e4e7" font-size="13">Node A</text>
  <!-- tooltip box, hidden by default via CSS -->
  <g class="tooltip" transform="translate(50, 105)">
    <rect width="160" height="30" rx="4" fill="#18181b" stroke="#6366f1"/>
    <text x="8" y="20" fill="#a1a1aa" font-size="11">Details about Node A</text>
  </g>
</g>
```

---

## Template gallery

### Bar chart

```xml
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 360" width="100%">
  <rect width="600" height="360" fill="#18181b"/>
  <!-- Y axis -->
  <line x1="60" y1="20" x2="60" y2="300" stroke="#52525b" stroke-width="1"/>
  <!-- X axis -->
  <line x1="60" y1="300" x2="560" y2="300" stroke="#52525b" stroke-width="1"/>
  <!-- Bars: x positions 80,160,240... bar width=60, height from data -->
  <rect x="80"  y="100" width="60" height="200" rx="4" fill="#6366f1" opacity="0.9"/>
  <rect x="180" y="150" width="60" height="150" rx="4" fill="#6366f1" opacity="0.9"/>
  <rect x="280" y="60"  width="60" height="240" rx="4" fill="#6366f1" opacity="0.9"/>
  <!-- Value labels -->
  <text x="110" y="92"  text-anchor="middle" fill="#e4e4e7" font-size="12" font-family="sans-serif">200</text>
  <!-- X-axis labels -->
  <text x="110" y="320" text-anchor="middle" fill="#a1a1aa" font-size="12" font-family="sans-serif">Q1</text>
  <!-- Title -->
  <text x="300" y="348" text-anchor="middle" fill="#71717a" font-size="12" font-family="sans-serif">Quarterly Revenue</text>
</svg>
```

### Timeline

```xml
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 200" width="100%">
  <rect width="800" height="200" fill="#18181b"/>
  <!-- Spine -->
  <line x1="60" y1="100" x2="740" y2="100" stroke="#52525b" stroke-width="2"/>
  <!-- Events: circles on the spine + label above/below alternating -->
  <circle cx="120" cy="100" r="8" fill="#6366f1"/>
  <text x="120" y="82" text-anchor="middle" fill="#e4e4e7" font-size="12" font-family="sans-serif">Event A</text>
  <text x="120" y="128" text-anchor="middle" fill="#a1a1aa" font-size="11" font-family="sans-serif">2020</text>
</svg>
```

### Pie / Donut chart

```xml
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 300" width="100%">
  <rect width="400" height="300" fill="#18181b"/>
  <!-- Donut slices via path arc commands -->
  <!-- Center hole: use a white (or background) circle on top -->
  <!-- Legend items: colored rect + text to the right -->
</svg>
```

### Concept explanation card

```xml
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 700 420" width="100%">
  <rect width="700" height="420" fill="#0f0f13"/>
  <!-- Title bar -->
  <rect width="700" height="48" fill="#1e1e2e"/>
  <text x="20" y="31" fill="#e4e4e7" font-size="18" font-weight="bold" font-family="sans-serif">Concept Name</text>
  <!-- Numbered step cards -->
  <rect x="20"  y="68" width="200" height="120" rx="8" fill="#1e1e2e" stroke="#6366f1" stroke-width="1"/>
  <circle cx="44" cy="92" r="14" fill="#6366f1"/>
  <text x="44" y="97" text-anchor="middle" fill="#fff" font-size="13" font-weight="bold" font-family="sans-serif">1</text>
  <text x="60" y="95" fill="#e4e4e7" font-size="13" font-family="sans-serif">Step title</text>
  <!-- wrap body text with multiple <text> or <tspan> lines -->
</svg>
```

---

## Text contrast — mandatory rules

**Every `<text>` element must have an explicit `fill` that is readable against its background.**
SVG's default text color is black (`#000000`). On a dark background this is completely invisible.
Never omit `fill` on any text element. Never assume the browser will pick a readable color.

### Contrast matrix — use exactly these pairings

| Background color | Use this text fill |
|---|---|
| `#0f0f13` `#18181b` `#1e1e2e` `#27272a` (dark bg) | `#e4e4e7` (primary) · `#a1a1aa` (muted) · `#71717a` (dim) |
| `#3f3f46` `#2a2a35` `#1c1c28` (dark surface) | `#e4e4e7` |
| `#4f46e5` `#6366f1` (indigo block) | `#ffffff` or `#e4e4e7` |
| `#7c3aed` `#a78bfa` (purple block) | `#ffffff` or `#e4e4e7` |
| `#0f766e` `#14b8a6` (teal block) | `#ffffff` or `#e4e4e7` |
| `#ea580c` `#fb923c` (orange block) | `#ffffff` or `#fff7ed` |
| `#15803d` `#4ade80` (green block) | `#ffffff` or `#f0fdf4` |
| `#dc2626` `#f87171` (red block) | `#ffffff` or `#fef2f2` |
| `#ca8a04` `#fde047` (yellow block) | `#1c1917` (dark brown — yellow bg needs DARK text) |
| `#f5f5f5` `#ffffff` (rare light bg) | `#18181b` (dark text) |

### Golden rule
> **Light text on dark backgrounds. Dark text on light/yellow backgrounds. White text on any vivid accent color.**

### CSS class pattern (always define this in `<style>`)

```xml
<style>
  /* Base text styles — never leave fill unset */
  .t-primary { fill: #e4e4e7; font-family: system-ui, sans-serif; }
  .t-muted   { fill: #a1a1aa; font-family: system-ui, sans-serif; }
  .t-dim     { fill: #71717a; font-family: system-ui, sans-serif; }
  .t-white   { fill: #ffffff; font-family: system-ui, sans-serif; }
  .t-dark    { fill: #18181b; font-family: system-ui, sans-serif; } /* for yellow/light bg */
  .t-warn    { fill: #fde047; font-family: system-ui, sans-serif; } /* warning text on dark bg */
  .t-error   { fill: #f87171; font-family: system-ui, sans-serif; } /* error text on dark bg */
  .t-success { fill: #4ade80; font-family: system-ui, sans-serif; } /* success text on dark bg */
</style>
```

### Inline text — always explicit

```xml
<!-- ✓ correct — fill is always set -->
<text x="100" y="50" fill="#e4e4e7" font-family="system-ui,sans-serif" font-size="13">Label</text>
<text x="100" y="50" fill="#ffffff" font-family="system-ui,sans-serif" font-size="13">On accent block</text>
<text x="100" y="50" fill="#18181b" font-family="system-ui,sans-serif" font-size="13">On yellow block</text>

<!-- ✗ wrong — missing fill, will render black on dark bg = invisible -->
<text x="100" y="50" font-size="13">Label</text>
```

---

## Rules

1. **`viewBox` is required** — always set (e.g. `viewBox="0 0 800 500"`). Never use fixed `width/height` in pixels on the root SVG. Set `width="100%"`.
2. **Every text element needs an explicit `fill`** — see contrast matrix above. The SVG default is black, which is invisible on dark backgrounds.
3. **Explicit colors everywhere** — never rely on browser defaults for `fill`, `stroke`, or `color` on any element.
4. **Dark palette by default** — dark background + light text. Match text color to background using the contrast matrix.
5. **Title attribute is required** — use the `title` attribute on the `<artifact>` tag.
6. **Accessibility** — add `<title>Short description</title>` and `<desc>Longer description</desc>` as first children of `<svg>`.
7. **Arrow markers in `<defs>`** — define once, reuse everywhere.
8. **Explain after** — 1–3 sentences of plain text after the artifact explaining what the visual shows.
9. **Use interactivity intentionally** — hover effects, step animations, or click-to-expand should serve comprehension, not just show off. When explaining an algorithm or step-by-step process, animate each step sequentially.
10. **Scale the canvas to the content** — a simple 3-node flow needs `viewBox="0 0 600 200"`, not `0 0 1600 900`. Match the viewBox to what you're drawing.
11. **For complex diagrams, lay out on a grid** — decide on a cell size (e.g., 160×80) and snap all nodes to it. This keeps spacing consistent without tedious manual measurement.

---

## Choosing the right visual type

| Goal | Visual type |
|---|---|
| Compare quantities | Bar chart, grouped bars |
| Show change over time | Line chart, area chart |
| Show proportions | Pie, donut, treemap |
| Explain a process | Flowchart, swimlane, numbered steps |
| Show relationships | Graph/network, ER diagram, force-directed |
| Explain a concept | Card layout, annotated diagram, step-through animation |
| Show hierarchy | Tree, org chart, sunburst |
| Compare options | Side-by-side table with visual indicators |
| Show distribution | Histogram, box-plot style |
| Show a sequence in time | Timeline, Gantt |
| Explain code/algorithm | Step-by-step animation with code + visual side by side |

---

## Example: algorithm explanation (binary search)

```
<artifact type="svg" title="Binary Search – Step by Step">
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 760 340" width="100%">
  <rect width="760" height="340" fill="#0f0f13"/>
  <style>
    .cell { transition: fill 0.3s; }
    .step1 { animation: fadeIn 0.5s 0.3s both; }
    .step2 { animation: fadeIn 0.5s 1.2s both; }
    .step3 { animation: fadeIn 0.5s 2.1s both; }
    .step4 { animation: fadeIn 0.5s 3.0s both; }
    @keyframes fadeIn { from { opacity:0; transform:translateY(6px); } to { opacity:1; transform:none; } }
  </style>
  <!-- Title -->
  <text x="380" y="32" text-anchor="middle" fill="#e4e4e7" font-size="18"
        font-weight="bold" font-family="sans-serif">Binary Search</text>
  <!-- Array cells -->
  <!-- ... cells with highlight on mid element ... -->
  <!-- Step annotations that fade in one by one -->
</svg>
</artifact>

Binary search works by repeatedly halving the search range. Each highlighted step shows the current `mid` pointer narrowing in on the target value.
```
