# wcag-audit-patterns — detailed patterns and worked examples

## Audit Checklist

### Perceivable (Principle 1)

````markdown
## 1.1 Text Alternatives

### 1.1.1 Non-text Content (Level A)

- [ ] All images have alt text
- [ ] Decorative images have alt=""
- [ ] Complex images have long descriptions
- [ ] Icons with meaning have accessible names
- [ ] CAPTCHAs have alternatives

Check:

```html
<!-- Good -->
<img src="chart.png" alt="Sales increased 25% from Q1 to Q2" />
<img src="decorative-line.png" alt="" />

<!-- Bad -->
<img src="chart.png" />
<img src="decorative-line.png" alt="decorative line" />
```
````

## 1.2 Time-based Media

### 1.2.1 Audio-only and Video-only (Level A)

- [ ] Audio has text transcript
- [ ] Video has audio description or transcript

### 1.2.2 Captions (Level A)

- [ ] All video has synchronized captions
- [ ] Captions are accurate and complete
- [ ] Speaker identification included

### 1.2.3 Audio Description (Level A)

- [ ] Video has audio description for visual content

## 1.3 Adaptable

### 1.3.1 Info and Relationships (Level A)

- [ ] Headings use proper tags (h1-h6)
- [ ] Lists use ul/ol/dl
- [ ] Tables have headers
- [ ] Form inputs have labels
- [ ] ARIA landmarks present

Check:

```html
<!-- Heading hierarchy -->
<h1>Page Title</h1>
<h2>Section</h2>
<h3>Subsection</h3>
<h2>Another Section</h2>

<!-- Table headers -->
<table>
  <thead>
    <tr>
      <th scope="col">Name</th>
      <th scope="col">Price</th>
    </tr>
  </thead>
</table>
```

### 1.3.2 Meaningful Sequence (Level A)

- [ ] Reading order is logical
- [ ] CSS positioning doesn't break order
- [ ] Focus order matches visual order

### 1.3.3 Sensory Characteristics (Level A)

- [ ] Instructions don't rely on shape/color alone
- [ ] "Click the red button" → "Click Submit (red button)"

## 1.4 Distinguishable

### 1.4.1 Use of Color (Level A)

- [ ] Color is not only means of conveying info
- [ ] Links distinguishable without color
- [ ] Error states not color-only

### 1.4.3 Contrast (Minimum) (Level AA)

- [ ] Text: 4.5:1 contrast ratio
- [ ] Large text (18pt+): 3:1 ratio
- [ ] UI components: 3:1 ratio

Tools: WebAIM Contrast Checker, axe DevTools

### 1.4.4 Resize Text (Level AA)

- [ ] Text resizes to 200% without loss
- [ ] No horizontal scrolling at 320px
- [ ] Content reflows properly

### 1.4.10 Reflow (Level AA)

- [ ] Content reflows at 400% zoom
- [ ] No two-dimensional scrolling
- [ ] All content accessible at 320px width

### 1.4.11 Non-text Contrast (Level AA)

- [ ] UI components have 3:1 contrast
- [ ] Focus indicators visible
- [ ] Graphical objects distinguishable

### 1.4.12 Text Spacing (Level AA)

- [ ] No content loss with increased spacing
- [ ] Line height 1.5x font size
- [ ] Paragraph spacing 2x font size
- [ ] Letter spacing 0.12x font size
- [ ] Word spacing 0.16x font size

````

### Operable (Principle 2)

```markdown
## 2.1 Keyboard Accessible

### 2.1.1 Keyboard (Level A)
- [ ] All functionality keyboard accessible
- [ ] No keyboard traps
- [ ] Tab order is logical
- [ ] Custom widgets are keyboard operable

Check:
```javascript
// Custom button must be keyboard accessible
<div role="button" tabindex="0"
     onkeydown="if(event.key === 'Enter' || event.key === ' ') activate()">
````

### 2.1.2 No Keyboard Trap (Level A)

- [ ] Focus can move away from all components
- [ ] Modal dialogs trap focus correctly
- [ ] Focus returns after modal closes

## 2.2 Enough Time

### 2.2.1 Timing Adjustable (Level A)

- [ ] Session timeouts can be extended
- [ ] User warned before timeout
- [ ] Option to disable auto-refresh

### 2.2.2 Pause, Stop, Hide (Level A)

- [ ] Moving content can be paused
- [ ] Auto-updating content can be paused
- [ ] Animations respect prefers-reduced-motion

```css
@media (prefers-reduced-motion: reduce) {
  * {
    animation: none !important;
    transition: none !important;
  }
}
```

## 2.3 Seizures and Physical Reactions

### 2.3.1 Three Flashes (Level A)

- [ ] No content flashes more than 3 times/second
- [ ] Flashing area is small (<25% viewport)

## 2.4 Navigable

### 2.4.1 Bypass Blocks (Level A)

- [ ] Skip to main content link present
- [ ] Landmark regions defined
- [ ] Proper heading structure

```html
<a href="#main" class="skip-link">Skip to main content</a>
<main id="main">...</main>
```

### 2.4.2 Page Titled (Level A)

- [ ] Unique, descriptive page titles
- [ ] Title reflects page content

### 2.4.3 Focus Order (Level A)

- [ ] Focus order matches visual order
- [ ] tabindex used correctly

### 2.4.4 Link Purpose (In Context) (Level A)

- [ ] Links make sense out of context
- [ ] No "click here" or "read more" alone

```html
<!-- Bad -->
<a href="report.pdf">Click here</a>

<!-- Good -->
<a href="report.pdf">Download Q4 Sales Report (PDF)</a>
```

### 2.4.6 Headings and Labels (Level AA)

- [ ] Headings describe content
- [ ] Labels describe purpose

### 2.4.7 Focus Visible (Level AA)

- [ ] Focus indicator visible on all elements
- [ ] Custom focus styles meet contrast

```css
:focus {
  outline: 3px solid #005fcc;
  outline-offset: 2px;
}
```

### 2.4.11 Focus Not Obscured (Level AA) - WCAG 2.2

- [ ] Focused element not fully hidden
- [ ] Sticky headers don't obscure focus

````

### Understandable (Principle 3)

```markdown
## 3.1 Readable

### 3.1.1 Language of Page (Level A)
- [ ] HTML lang attribute set
- [ ] Language correct for content

```html
<html lang="en">
````

### 3.1.2 Language of Parts (Level AA)

- [ ] Language changes marked

```html
<p>The French word <span lang="fr">bonjour</span> means hello.</p>
```

## 3.2 Predictable

### 3.2.1 On Focus (Level A)

- [ ] No context change on focus alone
- [ ] No unexpected popups on focus

### 3.2.2 On Input (Level A)

- [ ] No automatic form submission
- [ ] User warned before context change

### 3.2.3 Consistent Navigation (Level AA)

- [ ] Navigation consistent across pages
- [ ] Repeated components same order

### 3.2.4 Consistent Identification (Level AA)

- [ ] Same functionality = same label
- [ ] Icons used consistently

## 3.3 Input Assistance

### 3.3.1 Error Identification (Level A)

- [ ] Errors clearly identified
- [ ] Error message describes problem
- [ ] Error linked to field

```html
<input aria-describedby="email-error" aria-invalid="true" />
<span id="email-error" role="alert">Please enter valid email</span>
```

### 3.3.2 Labels or Instructions (Level A)

- [ ] All inputs have visible labels
- [ ] Required fields indicated
- [ ] Format hints provided

### 3.3.3 Error Suggestion (Level AA)

- [ ] Errors include correction suggestion
- [ ] Suggestions are specific

### 3.3.4 Error Prevention (Level AA)

- [ ] Legal/financial forms reversible
- [ ] Data checked before submission
- [ ] User can review before submit

````

### Robust (Principle 4)

```markdown
## 4.1 Compatible

### 4.1.1 Parsing (Level A) - Obsolete in WCAG 2.2
- [ ] Valid HTML (good practice)
- [ ] No duplicate IDs
- [ ] Complete start/end tags

### 4.1.2 Name, Role, Value (Level A)
- [ ] Custom widgets have accessible names
- [ ] ARIA roles correct
- [ ] State changes announced

```html
<!-- Accessible custom checkbox -->
<div role="checkbox"
     aria-checked="false"
     tabindex="0"
     aria-labelledby="label">
</div>
<span id="label">Accept terms</span>
````

### 4.1.3 Status Messages (Level AA)

- [ ] Status updates announced
- [ ] Live regions used correctly

```html
<div role="status" aria-live="polite">3 items added to cart</div>

<div role="alert" aria-live="assertive">Error: Form submission failed</div>
```

````

## Automated Testing

```javascript
// axe-core integration
const axe = require('axe-core');

async function runAccessibilityAudit(page) {
  await page.addScriptTag({ path: require.resolve('axe-core') });

  const results = await page.evaluate(async () => {
    return await axe.run(document, {
      runOnly: {
        type: 'tag',
        values: ['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']
      }
    });
  });

  return {
    violations: results.violations,
    passes: results.passes,
    incomplete: results.incomplete
  };
}

// Playwright test example
test('should have no accessibility violations', async ({ page }) => {
  await page.goto('/');
  const results = await runAccessibilityAudit(page);

  expect(results.violations).toHaveLength(0);
});
````

```bash
# CLI tools
npx @axe-core/cli https://example.com
npx pa11y https://example.com
lighthouse https://example.com --only-categories=accessibility
```

## Remediation Patterns

### Fix: Missing Form Labels

```html
<!-- Before -->
<input type="email" placeholder="Email" />

<!-- After: Option 1 - Visible label -->
<label for="email">Email address</label>
<input id="email" type="email" />

<!-- After: Option 2 - aria-label -->
<input type="email" aria-label="Email address" />

<!-- After: Option 3 - aria-labelledby -->
<span id="email-label">Email</span>
<input type="email" aria-labelledby="email-label" />
```

### Fix: Insufficient Color Contrast

```css
/* Before: 2.5:1 contrast */
.text {
  color: #767676;
}

/* After: 4.5:1 contrast */
.text {
  color: #595959;
}

/* Or add background */
.text {
  color: #767676;
  background: #000;
}
```

### Fix: Keyboard Navigation

```javascript
// Make custom element keyboard accessible
class AccessibleDropdown extends HTMLElement {
  connectedCallback() {
    this.setAttribute("tabindex", "0");
    this.setAttribute("role", "combobox");
    this.setAttribute("aria-expanded", "false");

    this.addEventListener("keydown", (e) => {
      switch (e.key) {
        case "Enter":
        case " ":
          this.toggle();
          e.preventDefault();
          break;
        case "Escape":
          this.close();
          break;
        case "ArrowDown":
          this.focusNext();
          e.preventDefault();
          break;
        case "ArrowUp":
          this.focusPrevious();
          e.preventDefault();
          break;
      }
    });
  }
}
```

## Widget, Live Region & Structure Checklist

### Common ARIA State & Widget Pattern Violations

Concrete, frequently-missed instances of "inaccessible custom widgets" above —
each maps to a WAI-ARIA Authoring Practices Guide (APG) pattern:

- **Current page/step not announced** (WCAG 1.3.1) — an active nav link, breadcrumb, or step
  indicator that's only styled differently (color, bold, underline) is invisible
  to screen readers. Add `aria-current="page"` (or `="step"`/`="true"` depending
  on context) to the active element.
- **Menu buttons missing popup state** (WCAG 4.1.2) — a button that opens a
  menu (APG menu button pattern) needs `aria-haspopup="menu"` (or `"true"`) and
  `aria-expanded` reflecting whether the menu is open. For dialog triggers,
  `aria-haspopup="dialog"` plus `aria-expanded` is recommended so users know a
  dialog will open, but don't report their absence as a failure: the APG modal
  dialog example uses a plain button. If `aria-haspopup` is used, its value must
  match the popup that actually opens.
- **Dialogs/overlays with no accessible name** (WCAG 4.1.2) — `role="dialog"` alone isn't
  enough. Add `aria-label` or `aria-labelledby` so assistive tech announces what
  the dialog is for (e.g. a search overlay announcing "Search"), not just an
  unnamed region.
- **`aria-expanded` misapplied to plain navigation links** (WCAG 4.1.2) — the opposite
  failure: a link that only navigates to another page (no submenu, nothing it
  expands or collapses) should NOT carry `aria-expanded` at all. Only apply it to
  elements that genuinely manage expandable content.
- **Tabs missing panel association and correct focus order** (WCAG 4.1.2,
  2.4.3) — a tab
  (`role="tab"`) needs `aria-controls` pointing at its panel's id; the panel
  (`role="tabpanel"`) needs `aria-labelledby` pointing back at the tab. Use roving
  tabindex: the active tab has `tabindex="0"` and inactive tabs have
  `tabindex="-1"`, so the whole tablist is a single Tab stop (the tablist
  element itself takes no `tabindex`). Arrow keys move focus between tabs. With
  automatic activation, moving focus also selects the tab; with manual
  activation, Enter or Space selects it. APG recommends automatic activation
  only when panels display without noticeable delay. In either mode, Tab from
  any focused tab must leave the tablist (normally to the tabpanel). With manual
  activation, move `tabindex="0"` with focus and restore it to the selected tab
  when focus leaves the tablist; otherwise Tab from a focused but unselected tab
  can land on the selected tab instead.
- **Combobox (editable, listbox popup) needs more than Tab handling** (WCAG
  4.1.2) — this is
  the common search-suggestions variant. The input needs `role="combobox"`,
  `aria-expanded` (is the suggestion list open), and `aria-controls` pointing at
  the suggestion list's id. The list needs `role="listbox"` and its own
  accessible name (e.g. `aria-label="Search suggestions"`); each suggestion needs
  `role="option"`. Arrow keys update `aria-activedescendant` on the input while
  DOM focus stays on the input. Per APG, only the combobox itself is in the page
  Tab sequence: the popup indicator button (if present), the popup, and every
  element inside it must be excluded. Options should be non-focusable elements
  (e.g. `li`), which are out of the Tab order without any `tabindex`.
  `role="option"` does not remove native focusability, so flag options or a
  popup-indicator button that are in the Tab sequence (e.g. a
  `<button role="option">` without `tabindex="-1"`). For the popup-indicator
  button, `tabindex="-1"` is enough (APG's own example does this). For options,
  prefer non-focusable elements: `tabindex="-1"` removes the Tab stop, but a
  click can still move focus onto the option, so focusable options also need
  pointer handling that keeps DOM focus on the input (e.g. `preventDefault()` on
  `mousedown`).
  Other popup types (grid, tree, dialog)
  follow different rules — e.g. a date-picker combobox with a dialog popup moves
  DOM focus into the dialog.
- **Grouped options inside a listbox can't use headings** (WCAG 1.3.1) — a heading element is
  not a valid descendant of `role="listbox"`. Group suggestion categories (e.g.
  "Popular searches") with `role="group"` and `aria-label` instead of an
  `h2`/`h3`.
- **Keyboard/DOM order that changes meaning or operation** (WCAG 2.4.3) — CSS-based visual
  reordering (flex/grid `order`, absolute positioning) can leave arrow-key or Tab
  order diverging from what's seen on screen. WCAG 2.4.3 doesn't require an exact
  visual match — any order that preserves meaning and operability passes — so
  flag sequences that confuse users or change what the content means (e.g. arrow
  keys jumping between suggestions out of their visible order). These are often
  invisible until ARIA roles make the widget readable by a screen reader. Fix the
  underlying DOM/data order; don't patch it with extra `tabindex`.

Reference: https://www.w3.org/WAI/ARIA/apg/patterns/

### Live Region & Dynamic Content Violations

- **Transient status messages (toasts) not announced** (WCAG 4.1.3) — a toast/snackbar that
  appears without moving focus needs a live region (`role="status"`, which is
  implicitly `aria-live="polite"`, for info/success; `role="alert"` for errors) on the element
  containing the message. A `role="status"` region must already be in the page, empty,
  before the message is inserted; a status region added with its message
  already inside is often not announced (W3C technique ARIA22). `role="alert"`
  is the exception: most screen readers announce an alert inserted with its
  message (APG alert pattern), though a container present from page load is the
  most reliable (technique ARIA19). Either way, verify the announcement with a
  screen reader. Watch for the inverse anti-pattern too: wrapping a toast in
  `role="alertdialog"` + a focus trap only announces it if focus is moved into
  it.
- **Result-count messages not announced** (WCAG 4.1.3) — under WCAG 4.1.3 the list of
  results or suggestions itself is not a status message, so a list updating
  without an announcement is not by itself a violation. A displayed count such
  as "5 results returned" is a status message: if one is shown, it must be
  announced without moving focus (e.g. `role="status"`). Recommended: when
  results or suggestions appear as the user types, provide such a count message
  so screen-reader users learn the new content exists without navigating into
  it.
- **Dynamic badge/count not reflected in the accessible name** (WCAG 4.1.2) — when a button
  shows a visual badge or counter (unread count, item count) that changes at
  runtime, its accessible name must include that same count, not just a static
  label — via `aria-label` (kept in sync with the visible count) or visually
  hidden text inside the button. `aria-describedby` also exposes the count, but
  as the accessible description rather than the name, so it's a weaker choice
  for information this important.

### Structure & Focus Violations

- **Visual heading not marked up as a real heading** (WCAG 1.3.1) — text that
  looks like a section heading must be exposed as a heading at the right level
  for its place in the hierarchy: preferably a native `h1`–`h6`, though
  `role="heading"` with the correct `aria-level` also passes (W3C technique
  ARIA12). A heading inside a list item is valid HTML and not itself a failure;
  the actual issue is a heading that's missing entirely, or placed where it
  misrepresents the content's structure.
- **Invisible elements still reachable by keyboard** (WCAG 2.4.3) — `aria-hidden` only hides
  content from assistive tech; it never removes focusable descendants from the
  Tab order (e.g. closed dialogs/drawers rendered off-screen). Keyboard users
  then land on invisible controls, and screen readers may announce focused
  content that is supposed to be hidden. Use `inert` (or ensure
  `visibility:hidden`/`display:none` is genuinely applied). Never use
  positive `tabindex` values to work around this.
- **Focus indicator removed, or invisible due to clipping** (WCAG 2.4.7) — `outline: none`
  with no replacement leaves keyboard users with no visible focus cue. Even a
  correctly-defined custom focus style can be invisible if an ancestor clips it
  with `overflow: hidden` — verify the indicator is actually visible when
  focused, not just declared in CSS.
- **Decorative elements inside a widget exposed to assistive tech** (WCAG
  1.1.1) — dividers, arrow icons, and other purely visual elements inside an
  interactive widget (e.g. a listbox) must be hidden from assistive tech, or it
  may announce or miscount them as actual options/content. Flag decoration that
  is actually exposed, not the absence of a particular attribute: `alt=""` with
  no `title` attribute on a decorative `<img>` (WCAG technique H67), CSS
  backgrounds, and `aria-hidden="true"` on inline SVG icons or divider elements
  are all valid.
- **Duplicate accessible names across repeated controls** (best practice) —
  when the same control repeats once per item in a list or grid (e.g. an "Edit"
  button per row, or an "Add to wishlist" button per product card), identical
  names are not by themselves a WCAG failure, but screen-reader users browsing a
  list of controls can't tell them apart. Recommend giving each instance a
  unique accessible name that includes the item's own identifying text (e.g.
  "Edit {item title}", "{Product name} add to wishlist"). When doing so, follow
  WCAG 2.5.3 (Label in Name): the name must contain the full visible label. Both
  "{Product name} add to wishlist" and "Add to wishlist: {Product name}" do;
  starting with the visible label is optional. Avoid splitting the label, as in
  "Add {Product name} to wishlist".
