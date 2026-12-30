# Implementation report - Stage 02B

## Architecture

`src/telegram_wrapped/analytics/` contains normalized typed input/output models, a deterministic shared context, RESP/session helpers, category calculators, and an embedded metric registry. `compute_all(context)` dispatches group calculators and returns all 142 registry IDs. L3/L4 are deferred. Group registration does not certify every formula.

- `compute_quantitative`: a/b/c, 36 IDs.
- `compute_habits`: d1-d19, 19 IDs, using the response/session module.
- `compute_media_reactions`: e*, h*, and i23.
- `compute_lexical`: f*, g*, i9 and i10. Heuristic and dictionary-dependent methods retain explicit limitations.

## Coverage and status

`CoverageStats.dated_fraction` reports timestamped retained records only. Separate `coverage_by_chat` and `period_coverage_complete` indicate whether each account/chat has a declared complete window spanning the configured half-open analysis period. Incomplete or unknown coverage downgrades computed results to partial with a warning. Unavailable and deferred statuses remain unchanged.

## Local file handling and Unicode

Analytics never opens `Message.media_path`. Sticker/GIF/forwarded-file identity may use explicit IDs or a supplied SHA-256 digest after validating its 64-hex format. e6-e9 support common regional-indicator flags, keycaps, VS16 emoji forms, modifiers and ZWJ sequences. They are marked partial because this hand-written Unicode scanner may miss or split unsupported sequences. No external Unicode dependency or runtime download was added.

## Verification

Latest analytics pytest: 94 passed. Latest full project pytest: 137 passed, 1 skipped, 4 passing subtests. Project unittest discovery: 118 tests, 1 skipped, OK; analytics-only unittest discovery: 74 tests, OK. Exact commands are in `TEST_REPORT.md`.

Every active ID has a registry function and a named test reference in the matrix. Quantitative tests have an independent expected value for all 36 a/b/c IDs. Not every formula branch has an independent expected-value assertion. No direct function copy from TeleLens/TelAnalysis is confirmed; provenance is recorded separately.

## Final synthetic benchmark

Latest full `compute_all` measurements after the g13 production fix at 10,000, 100,000 and 200,000 synthetic messages:

| Messages | Generation, s | Context, s | `compute_all`, s | Total, s | Traced peak, bytes | Retained / input |
|---:|---:|---:|---:|---:|---:|---:|
| 10,000 | 0.468 | 1.416 | 17.222 | 19.105 | 27,396,596 | 10,000 / 10,000 |
| 100,000 | 9.318 | 19.296 | 177.643 | 206.258 | 269,790,028 | 100,000 / 100,000 |
| 200,000 | 14.015 | 39.112 | 352.864 | 405.992 | 538,649,014 | 200,000 / 200,000 |

All runs returned 142 results with 101 partial, 9 unavailable and 32 deferred. Traced peak is Python allocation tracing, not RSS. These figures describe the recorded synthetic profile and do not formally validate metric formulas. Exact command, phase timings and caveats are in `BENCHMARK_REPORT.md`.

This stage does not implement the final Analytics Core, import pipeline, API or UI.
