# Stage 02B progress

Updated: 2026-12-26.

## Current state

- Embedded registry: 142 IDs (L1 67, L2 43, L3 20, L4 12). L3/L4 are deferred.
- Group functions and metric-specific test references exist for all 110 L1/L2 IDs. Quantitative tests now assert an independent expected value for each of their 36 a/b/c IDs. Coverage is not exhaustive across formula branches or edge cases.
- Coverage is tracked separately from timestamp completeness. Incomplete or unknown declared period coverage downgrades computed results to partial with a warning.
- Media analytics never open `media_path`. Identity fallback uses supplied validated SHA-256 metadata only.
- e6-e9 count common flag, keycap, VS16 and ZWJ forms, and remain partial because unsupported Unicode sequences may be missed or split.
- Latest analytics pytest: 94 passed. Latest full project pytest: 137 passed, 1 skipped, 4 passing subtests.
- Latest project unittest: 118 tests, 1 skipped, OK. Analytics unittest: 74 tests, OK.
- Latest synthetic full `compute_all` benchmark after the g13 production fix is complete for 10k/100k/200k inputs. Compute times: 17.222/177.643/352.864 s; total run times: 19.105/206.258/405.992 s; traced Python allocation peaks: 27,396,596/269,790,028/538,649,014 bytes. All generated messages were retained. Each run returned 142 results: 101 partial, 9 unavailable, 32 deferred. These performance measurements do not formally validate metric formulas.

## Open work

- Add independent expected-value and boundary assertions for remaining important branches across L1/L2; current tests do not exhaust every formula edge.
- Benchmark throughput and traced Python allocation peaks do not formally verify formulas.
- The coverage config supports one coverage window per account/chat; disjoint interval unions are not represented.

## Reproduction commands

Exact pytest and unittest commands are in `TEST_REPORT.md`. Benchmark command: `$env:PYTHONPATH='src'; .\.venv\Scripts\python.exe scripts/benchmark_analytics.py --sizes 10000 100000 200000`.
