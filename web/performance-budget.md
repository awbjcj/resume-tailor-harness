# Web performance budget

`npm run build` runs `perf:check` against Vite's production manifest. It sums
gzip bytes for every transitive static JavaScript import, counting each asset
once. Route totals include the entry, authenticated shell, and selected route.
CSS, fonts, API payloads, and the separately loaded Chinese catalog are excluded.
These are download-size measurements, not browser latency or Core Web Vitals.

| Surface | Target / regression ceiling | Local measurement, 2026-10-30 |
| --- | ---: | ---: |
| Initial static JavaScript | 200 KB target; 270 KB ceiling | 265.61 KB gzip (2026-12-05; previously 263.01 KB) |
| Cold Dashboard JavaScript | 360 KB ceiling | 354.57 KB gzip, previously 355.01 KB |
| Cold Pipeline JavaScript | 625 KB ceiling | 618.08 KB gzip, previously 617.03 KB |
| Largest deferred JavaScript chunk | 120 KB ceiling | chart dependencies, ~104 KB gzip |
| Board page response | 150 KB | enforced by pipeline payload tests |

KB means 1,000 bytes. The 200 KB startup target remains **unmet**. The older
131.72 KB claim counted only two named chunks and omitted transitive imports.
The ceilings prevent regression from this measured baseline; they are not a
claim that the target has been reached. The script prints exact byte counts.

Public routes avoid the authenticated shell. Manual entry, URL import, file
import, and email composition download their form bodies only on first use.
Their triggers remain mounted and loaded form state survives closing. English
and Chinese loading/error messages are available immediately. Failed module
downloads offer an explicit reload because browsers can cache failed imports;
reloads are never automatic and can discard other unsaved page input.

Job skill additions load the personal library's shared editor on demand for
names, aliases, types, and groups, with an option to add the job wording as
an alias of an existing skill. Closing this editor cancels its draft.

The build groups only modules already in the initial static graph. This avoids
extra compression overhead from small shared chunks without pulling optional
forms into startup. Cold Dashboard bytes are effectively unchanged; Pipeline
is 0.2% larger. The gain is in the initial/public graph and on-demand forms,
not a claimed reduction in every authenticated route's download size.

Further work toward 200 KB should profile the synchronous translation catalog
and shared UI imports. Preserve translated first render and language switching;
moving bytes to an unconditional asynchronous download is not a startup win.
Cold-route totals deliberately expose costs that entry-only measurements hide.

Workflow continuation (2026-11-02) retains these ceilings. The measured build is
263,816 initial gzip bytes, 359,388 for Dashboard, and 624,211 for Pipeline;
the largest deferred chunk is 103,412 bytes. The 200 KB target remains unmet.
Workflow and Application update copy register with their consuming views, while
password-manager copy registers with settings rather than public startup.
Application update review loads its form only when opened, and a Job's next-step
module loads alongside the detail request after opening that Job. Both retain
translated loading and retry feedback; these are download-size measurements.
