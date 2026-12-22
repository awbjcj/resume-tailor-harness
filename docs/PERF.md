# Workspace read performance

## 2026-12-12

Run `uv run --frozen python scripts/bench_workspace_reads.py` from the repository
root. Use the same script and Python environment for both revisions. These
measurements compare `285a832c` with the revised code on Windows, Python 3.13.2.
All fixtures use temporary files and SQLite. Direct calls to Python handlers
exclude HTTP, authentication, browser rendering and real provider latency.

The first invocation collects SQL counts. The next seven give the median and
range in milliseconds. Session history also has three separate `tracemalloc`
probes reporting the median peak of Python allocations. Fixture creation falls
outside the timed sections.

| Workload | SQL statements before → after | Median ms before → after | Verdict and reason |
| --- | ---: | ---: | --- |
| Freeze 250 members for a tier operation preview | 2,005 → 5 | 470.00 → 2.54 | Kept. No `BEGIN IMMEDIATE` for current members. The preview itself is still written. |
| Show 25 of 250 accounts with 2,500 usage events | 3,002 → 3 | 753.82 → 4.26 | Kept. Filter and page in SQLite before summing lifetime usage. |
| Show 50 tiers | 102 → 2 | 27.08 → 2.72 | Kept. Group member counts separately from spending in open periods that have yet to end. |
| Dashboard with 2,000 Jobs and 4,000 résumé versions | 6 → 5 | 79.92 → 16.00 | Kept. Only 100 versions need eligibility checks. The 900 tracked Applications also supply the applied count. |
| Review 50 pending Application update proposals | 101 → 1 | 29.55 → 2.35 | Kept. Optional Job labels arrive without reading descriptions. |
| Career Lab history | 1 → 1 | 188.85 → 162.87 | Kept for peak memory, 21.63 → 0.65 MiB. |
| Mock Interview history | 0 → 0 | 212.58 → 178.08 | Kept for peak memory, 22.04 → 0.65 MiB. Timing ranges overlap. |

The first five timing ranges were disjoint. The slowest revised account page
took 8.27 ms and the fastest original page took 733.96 ms. In an intermediate
run, narrowing the renewal sweep alone removed 2,000 of the 3,002 statements
on that page. Paging before aggregation removed another 999. A separate probe
of the renewal sweep alone went from 2,001 statements to one.

Both history fixtures contain 120 files with 40 turns of 4,096 characters each.
Each read still opens and validates every file. Only summaries survive into
sorting and pagination. File I/O varies enough that peak memory is the primary
measure for this change.

## Regression checks

The offline suite checks work counts and results without hard-coded latency
thresholds. Run the focused checks with

```sh
uv run --frozen pytest -n 0 tests/api/test_quota_reads.py tests/api/test_application_continuation.py tests/api/test_notification_timeline_capture.py tests/test_session_store.py
```

The account tests cover the current-period fast path and actual account
initialization, expiry, credits and ledger entries. When periods are due, each
affected member still goes through the locked writer. Tier summaries report
stored membership and exclude elapsed spend without issuing grants. Session
checks include invalid nested turns, ended sessions, archives and an assertion
that list summaries never dump complete models.
