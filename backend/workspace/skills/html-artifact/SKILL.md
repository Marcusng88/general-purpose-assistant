---
name: html-artifact
description: Generate self-contained, interactive HTML artifacts rendered inline and in real-time as they stream. Use for charts, tables, dashboards, step-through demos, interactive diagrams, and any visual requiring HTML/CSS/JS.
---

# HTML Artifact Skill

Use this skill whenever the user asks for data visualizations, interactive elements, formatted tables, charts, dashboards, step-through diagrams, or any output that benefits from HTML/CSS/JS rendering. Prefer rich, interactive artifacts over plain Markdown.

## When to use

- Data charts or graphs (bar, line, pie, scatter, etc.)
- Formatted tables with sortable/filterable rows
- Interactive demos, simulations, or animations
- Step-through walkthroughs (prev/next navigation)
- Tabbed interfaces (Case 1 / Case 2 / Case 3)
- Color-coded memory/state diagrams
- Any result where plain Markdown is insufficient

## Format

Wrap the complete HTML document in an artifact tag **inline in your response**:

```
<artifact type="html" title="Descriptive Title Here">
<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<style>
  /* all CSS inline — no external links */
</style>
</head>
<body>
<!-- content -->
<script>
  // all JS inline — no external CDN
</script>
</body>
</html>
</artifact>
```

## Rules

1. **Self-contained only** — no external CDN links, no `src` URLs. All CSS and JS must be inline.
2. **Dark theme** — use `background: #1a1a1a; color: #e4e4e7;` on `body`. Match the chat UI palette.
3. **Responsive** — use `width: 100%; box-sizing: border-box;` for root elements.
4. **Title is required** — always set a meaningful `title` attribute on the artifact tag.
5. **Explain after** — after the artifact tag, briefly describe what was generated in plain text.
6. **One artifact per visualization** — don't combine unrelated visuals in one artifact.

## Interactivity guidelines

JavaScript runs fully inside the iframe. Build genuinely interactive artifacts:

- **Tabs / case switching**: use `data-*` attributes + `classList.toggle` to show/hide panels
- **Steppers**: maintain a `currentStep` variable, render `Step N of M` with Prev/Next buttons
- **Buttons with state**: toggle classes, mutate DOM, animate elements on click
- **Hover tooltips**: use CSS `:hover` + `title` attributes or JS `mouseover` listeners
- **Animations**: use CSS `@keyframes` or `requestAnimationFrame` for smooth transitions
- **Memory / state diagrams**: represent data as JS arrays, re-render on button clicks
- **Compact/expand**: buttons that move DOM elements for "before/after" effects

Always prefer clear visual affordances: hover states, active states, cursor changes, smooth transitions.

## Color palette (dark-mode safe)

```css
:root {
  --bg:        #1a1a1a;
  --surface:   #27272a;
  --border:    #3f3f46;
  --text:      #e4e4e7;
  --muted:     #71717a;
  --accent:    #6366f1;
  --accent-bg: rgba(99,102,241,0.15);
  --success:   #22c55e;
  --warning:   #f59e0b;
  --danger:    #ef4444;
  --info:      #3b82f6;
}
```

## Example — interactive stepper

```
<artifact type="html" title="Memory Allocation Stepper">
<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<style>
* { box-sizing: border-box; margin: 0; padding: 0; }
body { background: #1a1a1a; color: #e4e4e7; font-family: sans-serif; padding: 20px; }
.nav { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
button { background: #3f3f46; color: #e4e4e7; border: 1px solid #52525b; padding: 6px 14px; border-radius: 6px; cursor: pointer; font-size: 13px; }
button:hover { background: #52525b; }
button:disabled { opacity: 0.4; cursor: default; }
.step { display: none; }
.step.active { display: block; }
.box { background: #27272a; border: 1px solid #3f3f46; border-radius: 8px; padding: 14px; margin-top: 10px; }
</style>
</head>
<body>
<div class="nav">
  <button id="prev" onclick="go(-1)" disabled>← Prev</button>
  <span id="label" style="font-size:13px;color:#a1a1aa">Step 1 of 3</span>
  <button id="next" onclick="go(1)">Next →</button>
</div>
<div id="step-0" class="step active box">Step 1 content here</div>
<div id="step-1" class="step box">Step 2 content here</div>
<div id="step-2" class="step box">Step 3 content here</div>
<script>
let cur = 0; const total = 3;
function go(d) {
  document.getElementById('step-'+cur).classList.remove('active');
  cur = Math.max(0, Math.min(total-1, cur+d));
  document.getElementById('step-'+cur).classList.add('active');
  document.getElementById('label').textContent = 'Step '+(cur+1)+' of '+total;
  document.getElementById('prev').disabled = cur===0;
  document.getElementById('next').disabled = cur===total-1;
}
</script>
</body>
</html>
</artifact>

The stepper walks through the 3 allocation steps with Prev/Next navigation.
```
