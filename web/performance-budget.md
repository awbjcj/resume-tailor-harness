# Web performance budget

`npm run build` runs `perf:check` against the production Vite manifest. It
sums gzip bytes for all transitive static JavaScript imports, counting each
asset once. Route totals include the entry, authenticated shell and route.
CSS, fonts, API payloads and optional language downloads are separate.
These figures measure transfer size. Measure latency in the browser.

| Surface | Enforced limit in bytes | Local build on 2026-12-12 |
| --- | ---: | ---: |
| Initial static JavaScript | 200,000 | 193,772 |
| Cold Dashboard JavaScript | 360,000 | 320,480 |
| Cold Pipeline JavaScript | 625,000 | 361,727 |
| Largest deferred JavaScript chunk | 120,000 | 116,739 (charts) |
| Board page response | 150,000 | Checked by pipeline payload tests |

The initial graph fell from 265,666 to 193,772 gzip bytes on the same
checkout. The build now fails above 200,000 bytes. Keep measuring the
complete graph, including all shared chunks.

## Startup and language switching

The translation transform emits each English default alongside its call in
the consuming module. The generated English JSON still supports type and
catalog checks without adding the entire catalog to startup. Chinese copy
loads before first render or a language change to Chinese. Keep localized
loading and error messages available while optional views load. Changes to
the transform, classifier or catalog invalidate cached Vitest transforms.

Public routes avoid the authenticated shell. The root imports the tooltip
provider directly so popup positioning code can load with its consumers.
The React runtime has its own cacheable file. Both startup groups are
limited to static imports and count toward the same total.

## Deferred interactions

Manual entry, URL import, file import and email composition load their form
bodies on first use. Keep triggers mounted for focus return and preserve
loaded form state across closes. Show an explicit reload option after failed
imports. Browsers can cache import failures and an automatic reload could
discard other unsaved input.

Job skill additions load the shared library editor on demand. It supports
names, aliases, types and groups, including adding the job wording as an
alias of an existing skill. Closing this editor cancels its draft.

Application update review loads when opened. A job's next-step module loads
alongside its detail request. Keep workflow, application update and settings
copy with the corresponding views and preserve translated retry feedback.
