# Core integration guide

## Imports and execution

```python
from telegram_wrapped.analytics.context import AnalysisContext
from telegram_wrapped.analytics.models import AnalysisConfig
from telegram_wrapped.analytics.registry import compute_all, get_metric
from telegram_wrapped.analytics.quantitative import compute_quantitative
from telegram_wrapped.analytics.habits import compute_habits
from telegram_wrapped.analytics.media_reactions import compute_media_reactions
from telegram_wrapped.analytics.lexical import LexicalOptions, compute_lexical

config = AnalysisConfig(mode="written")  # or "spoken" / "combined"
context = AnalysisContext.from_messages(normalized_messages, config)
options = LexicalOptions(person_aliases={"reviewed alias": "entity"})
results = compute_all(context, lexical_options=options)
one_group = compute_quantitative(context)
lexical = compute_lexical(context, options)
one_metric = get_metric("i9", context, lexical_options=options)
```

`get_metric` currently dispatches all calculator groups before returning one result; it is not a selective fast path. Pass `LexicalOptions` through `lexical_options` to `compute_all` or `get_metric`, or pass it directly to `compute_lexical`.

## Input and coverage contract

Pass normalized `Message` records keyed by `MessageKey(account_id, chat_id, message_id)`, with timezone-aware timestamps. Populate stable author identity, message type, written/spoken text, forward origin, reply/reaction metadata and media metadata when known. Supply spoken text only for completed ASR. Keep unknown fields unknown.

`AnalysisConfig` defaults to Europe/Moscow and the half-open period `[2025-12-01T00:00:00+03:00, 2027-01-01T00:00:00+03:00)`. A `CoverageWindow` is per account/chat (a plain chat ID is a fallback). `complete=True` must still have boundaries spanning the entire configured period before `period_coverage_complete` can be true. `AnalysisContext` filters service, out-of-period and out-of-window rows, deduplicates stable keys and quarantines conflicting copies.

`context.coverage.dated_fraction` is timestamp completeness among retained rows, not period coverage. Inspect `coverage_by_chat` and `period_coverage_complete` separately. Incomplete or absent full-period coverage makes otherwise computed metrics partial with a warning.

## Results and limits

`MetricResult` exposes metric ID, value, units, scope, method version, evidence, coverage and status (`computed`, `partial`, `unavailable`, `not_applicable`, `deferred`, `error`). Preserve null for unknown values or zero denominators.

- Set the text mode in `AnalysisConfig` to `written`, `spoken` or `combined`; use `LexicalOptions` for reviewed local alias/term dictionaries. Without a person alias dictionary, f10 and i9 are unavailable; without a place alias dictionary, i10 is unavailable. Matching is dictionary-based, not NER.
- f8 requires one chat and uses only calendar months covered by a declared complete window. Its output is a lexical candidate sequence, not proof of borrowing.
- g5 returns a message key and sets `details.original_text_lookup` to `message_key`; it does not copy original text into metric results.
- e6-e9 support common flags, keycaps, VS16 forms and ZWJ sequences, but remain partial because unsupported sequences may be missed or split.
- Analytics never open local media paths. Explicit IDs or a supplied valid SHA-256 digest are required for media identity fallback.
- Reaction snapshot tallies and identified recent events are separate; do not add them together.
- L3/L4 remain deferred. A registry entry or suite pass does not certify every metric formula.

The latest tests and benchmark-update status are in `TEST_REPORT.md`, `PROGRESS.md` and `IMPLEMENTATION_REPORT.md`.
