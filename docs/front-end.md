# Front end

Technical notes on the interface. The application behaviour it presents is
described in the Task 1 and Task 2 notes; this covers only how it is built and
why.

## Shape

Two static files, served by the same container that serves the pages:

| File | Role |
| --- | --- |
| `app/static/css/app.css` | design tokens and every component |
| `app/static/js/app.js` | optional enhancements, one plain file |

No framework, no bundler, no `npm`. A build step would mean a second toolchain
in a Python repository and a second thing to install in CI, for a four-page
application. The cost is not worth it here, and the absence of one is why the
Dockerfile and the CI pipeline needed no changes at all.

Nothing about serving them needed configuring either:

- `COPY app/ .` in the Dockerfile already brings `app/static/` into the image,
  and `static` is Flask's default static directory.
- `ProxyFix(..., x_prefix=1)` was already in place, so `url_for('static', ...)`
  emits `/app/static/...` behind Nginx and `/static/...` when the app is
  reached directly. Both work without a second Nginx `location` block.

## Progressive enhancement

The page is built to work with JavaScript switched off, and `app.js` is layered
on top. This is not a nod to a rare browser — it is what keeps the interface
honest about where the authority lives.

| Feature | Without JavaScript |
| --- | --- |
| Filter by status | works — real links with a `status` query parameter |
| Change a status | works — real `POST` with a redirect afterwards |
| Create a claim | works — real `POST`, validated server-side |
| Search the table | absent, and the box is not rendered |
| Sort a column | absent, and the headers stay plain text |
| Theme toggle | absent; the OS setting still applies |

Two deliberate details:

- Controls that need JavaScript carry `class="js-only"`, which the stylesheet
  hides. `app.js` removes that class on load. A dead control is worse than a
  missing one, so the page never shows one.
- Sortable headers are plain text in the HTML. `app.js` replaces the text with
  a `<button>`. Shipping the button in the markup would mean shipping something
  that looks clickable and is not.

The browser-side validation in `app.js` mirrors the rules in `app.py`. The
server stays the authority — the form carries `novalidate` and every rule is
re-checked on arrival. The browser copy only saves a round trip on an obvious
mistake, and `_validate()` is what actually protects the database.

## Colour

Status colour comes from a fixed four-role palette, checked rather than chosen
by eye:

| Status | Hex | Role |
| --- | --- | --- |
| submitted | `#fbb315` | awaiting a decision |
| approved | `#0aac23` | decided favourably |
| paid | `#257de0` (dark `#338ced`) | settled, terminal |
| rejected | `#dc3c3d` | declined, terminal |

Run through a contrast and colour-blindness check against both surfaces, this
set passes separation on every adjacent pair — worst case ΔE 8.9 under
protanopia, 26.4 for normal vision — and **fails one gate**: `#fbb315` is
1.82:1 against the white surface, below the 3:1 bar.

That failure is accepted rather than designed around, and the mitigation is
structural: **no status is ever identified by colour alone.**

- Every chip prints the status name, and the name is rendered in the normal
  text ink rather than the status hue, so the word always clears contrast even
  where the hue does not. The colour rides on a dot and a 13% tint behind it.
- Every segment of the summary bar is either directly labelled with its share
  or named in the legend beside it.
- The full table sits directly below the chart, so every figure in it is
  available as text.

Swapping in a darker amber would pass the gate and would also stop *submitted*
reading as "waiting", which is the one thing that colour is doing usefully
here. Given that the name is always present, the trade was worth making — but
it is a trade, not a clean pass.

Dark mode is a selected set of values against the dark surface, not an
inverted copy. The four status hues are deliberately unchanged between modes,
because a status that changes colour with the theme is a status people stop
recognising. The stored theme choice is applied by a small inline script in
`<head>`: doing it from `app.js` at the end of the body is one frame too late
and shows a white flash on every reload.

## The summary bar

One whole split into parts: the share of claims in each status, in the order a
claim actually moves through them, with the dead end last.

- Widths are exact; the printed percentages are rounded, so they can sum to 99.
- A status holding no claims draws no segment, but keeps its legend entry, so
  it does not disappear from the page.
- A segment under 8% cannot fit its own percentage, so that figure moves to the
  legend rather than being clipped.
- It is backed by one grouped query, and that query is **deliberately
  unfiltered**: the summary describes the whole book of claims and stays still
  while the table below it is filtered. A summary that moved with the filter
  would be read as the totals for everything. There is a test for this.

## Tests

Three existing tests counted the string `class="status status-approved"` as a
proxy for the number of rows. That couples the test suite to the stylesheet:
any restyle fails CI while nothing is actually broken, and CI gates deployment.
They now count a `data-status` attribute on each row, which exists as a test
and scripting hook and has no styling attached to it.

Fourteen tests were added, covering the summary figures, the segmented bar
including the empty-status case, the short-money filter across seven
magnitudes, and the fact that both static assets are actually served. That
last one earns its place: if `app/static/` were ever left out of the image, the
page would still return 200 and still pass the health check, and would simply
render unstyled. Nothing else in the system would notice.

## Known gap

The layout has not been viewed in a browser by the assistant that wrote it —
the sandbox refused to run a headless browser, so there are no screenshots in
this repository. It was verified by reading the served HTML, by the test suite,
and by opening it manually. Rendering in a real browser was a human step.
