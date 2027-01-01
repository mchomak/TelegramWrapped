"""Offline, evidence-bearing lexical metrics for Telegram Wrapped.

The standard-library tokenizer deliberately keeps surface forms. Russian
lemmatization and named-entity recognition are not inferred from spelling;
callers may provide reviewed alias and term dictionaries through options.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
import re
import unicodedata
from typing import Iterable, Mapping

from .context import AnalysisContext
from .models import MetricResult, MetricStatus, Message, MessageKey


METHOD_VERSION = "lexical-1.1"
URL_RE = re.compile(r"(?i)(?:https?://|www\.)[^\s<>]+")
HANDLE_RE = re.compile(r"(?<!\w)@[\w_]{2,}", re.UNICODE)
WORD_RE = re.compile(r"[^\W\d_]+(?:[-'’][^\W\d_]+)*", re.UNICODE)
REPEAT_RE = re.compile(r"(.)\1{2,}", re.UNICODE | re.IGNORECASE)
LAUGHTER_RE = re.compile(r"(?iu)(?:(?:а[хг]){2,}а?|х[аеё]+х[аеё]*|л[о0]л+|ржу|гыгы+|хехе+)")
DEFAULT_STOPWORDS = frozenset("и в во не что он на я с со как а то все она так его но да ты к у же вы за бы по только ее мне было вот от меня еще нет о из ему теперь когда даже ну вдруг ли если уже или ни быть был него до вас нибудь опять уж вам ведь там потом себя ничего ей может они тут где есть надо ней для мы тебя их чем была сам чтоб без будто человек чего раз тоже себе под будет ж тогда кто этот того потому этого какой совсем ним здесь этом один почти мой тем чтобы нее сейчас были куда зачем всех никогда можно при этом наконец два об другой хоть после над больше тот через эти нас про всего них какая много разве три эту моя впрочем хорошо свою этой перед иногда лучше чуть том нельзя такой им более всегда конечно всю между".split())
DEFAULT_LAUGHTER = {"аха": "аха", "ахаха": "аха", "хаха": "хаха", "хехе": "хехе", "лол": "лол", "ржу": "ржу"}
DEFAULT_THANKS = frozenset({"спасибо", "спасибки", "благодарю", "благодарствую"})
DEFAULT_APOLOGIES = frozenset({"извини", "извините", "извиняюсь", "прости", "простите", "сорри"})
DEFAULT_FILLERS = frozenset({"типа", "короче", "какбы", "значит", "ну", "вроде"})
DEFAULT_PROFANITY = frozenset()
DEFAULT_COMPLIMENTS = frozenset({"красавица", "красавец", "умница", "солнышко", "милая", "милый", "классная", "классный"})
MORNING = frozenset({"доброе утро", "с добрым утром"})
NIGHT = frozenset({"спокойной ночи", "доброй ночи"})


@dataclass(frozen=True, slots=True)
class Token:
    surface: str
    normalized: str
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class LexicalOptions:
    normalize_yo: bool = True
    stopwords: frozenset[str] = DEFAULT_STOPWORDS
    min_count: int = 3
    min_comparison_words: int = 500
    f8_min_month_words: int = 100
    profanity_terms: frozenset[str] = DEFAULT_PROFANITY
    laughter_terms: Mapping[str, str] = field(default_factory=lambda: DEFAULT_LAUGHTER)
    filler_terms: frozenset[str] = DEFAULT_FILLERS
    thanks_terms: frozenset[str] = DEFAULT_THANKS
    apology_terms: frozenset[str] = DEFAULT_APOLOGIES
    compliment_terms: frozenset[str] = DEFAULT_COMPLIMENTS
    vocative_terms: Mapping[str, str] = field(default_factory=dict)
    english_words: frozenset[str] = frozenset()
    person_aliases: Mapping[str, str] = field(default_factory=dict)
    place_aliases: Mapping[str, str] = field(default_factory=dict)
    top_n: int = 20

    def __post_init__(self):
        if self.min_count < 1 or self.min_comparison_words < 0 or self.top_n < 1:
            raise ValueError("lexical thresholds must be positive")


def _norm(text: str, normalize_yo: bool = True) -> str:
    value = unicodedata.normalize("NFC", text).casefold()
    return value.replace("ё", "е") if normalize_yo else value


def tokenize(text: str, normalize_yo: bool = True) -> tuple[Token, ...]:
    """Return Unicode letter tokens, excluding links, handles and digits."""
    if not isinstance(text, str) or not text:
        return ()
    # Normalize before applying the letter-token regex so decomposed marks do
    # not split otherwise identical words. Token offsets refer to this NFC
    # text, which is the exact string passed to tokenization by each channel.
    text = unicodedata.normalize("NFC", text)
    scrubbed = URL_RE.sub(lambda m: " " * len(m.group(0)), text)
    scrubbed = HANDLE_RE.sub(lambda m: " " * len(m.group(0)), scrubbed)
    result = []
    for match in WORD_RE.finditer(scrubbed):
        surface = scrubbed[match.start():match.end()]
        if any(ch.isdigit() for ch in surface):
            continue
        result.append(Token(surface, _norm(surface, normalize_yo), match.start(), match.end()))
    return tuple(result)


def _result(context: AnalysisContext, metric_id: str, value, units: str, *, status=None, evidence=(), warnings=(), details=None, denominator=None):
    base_status = status or (MetricStatus.PARTIAL if context.coverage.undated_messages or context.coverage.conflicted_keys else MetricStatus.COMPUTED)
    result_warnings = tuple(warnings)
    if not context.messages and not context.coverage.declared_coverage_chat_ids and base_status in (MetricStatus.COMPUTED, MetricStatus.PARTIAL):
        base_status, value, denominator, evidence = MetricStatus.UNAVAILABLE, None, None, ()
        result_warnings += ("No messages or declared coverage available.",)
    if base_status == MetricStatus.COMPUTED and not context.coverage.period_coverage_complete:
        base_status = MetricStatus.PARTIAL
    if context.coverage.period_coverage_warning:
        result_warnings += (context.coverage.period_coverage_warning,)
    return MetricResult(metric_id, value, units, base_status, METHOD_VERSION,
                        scope={"mode": context.config.mode, "timezone": context.config.timezone,
                               "period_start": context.config.period_start.isoformat(), "period_end": context.config.period_end.isoformat()},
                        denominator=denominator, evidence=tuple(evidence),
                        coverage=context.coverage.dated_fraction,
                        warnings=result_warnings, details=details or {})


def _text_records(context: AnalysisContext, mode: str, normalize_yo: bool = True):
    records = []
    for message in context.messages:
        text = message.lexical_text(mode)
        if text:
            text = unicodedata.normalize("NFC", text)
            records.append((message, text, tokenize(text, normalize_yo)))
    return records


def _rank(counter: Counter, forms: Mapping[str, Counter] | None = None, min_count: int = 1, top_n: int = 20):
    rows = []
    for term, count in counter.most_common():
        if count < min_count:
            continue
        row = {"term": term, "count": count}
        if forms and term in forms:
            row["surface_forms"] = dict(forms[term].most_common())
        rows.append(row)
    return rows[:top_n]


def _mode_result(context, metric_id, value, mode, options, **kwargs):
    result = _result(context, metric_id, value, "count", **kwargs)
    return MetricResult(result.metric_id, result.value, result.units, result.status, result.method_version,
                        scope={**dict(result.scope), "mode": mode}, numerator=result.numerator,
                        denominator=result.denominator, evidence=result.evidence, coverage=result.coverage,
                        warnings=result.warnings, details=result.details)


def _emoji_clusters(text: str) -> int:
    """Count common emoji grapheme sequences, including flags and keycaps."""
    clusters = 0
    index = 0

    def emoji_base(char: str) -> bool:
        code = ord(char)
        return 0x1F000 <= code <= 0x1FAFF or 0x2600 <= code <= 0x27BF

    def consume_extenders(position: int) -> int:
        while position < len(text):
            code = ord(text[position])
            if code in (0xFE0E, 0xFE0F) or 0x1F3FB <= code <= 0x1F3FF or 0xE0020 <= code <= 0xE007F:
                position += 1
            else:
                break
        return position

    while index < len(text):
        code = ord(text[index])
        # Emoji keycap sequences: #, * or digit, optional VS16, U+20E3.
        if text[index] in "#*0123456789":
            end = index + 1
            if end < len(text) and ord(text[end]) == 0xFE0F:
                end += 1
            if end < len(text) and ord(text[end]) == 0x20E3:
                clusters += 1
                index = end + 1
                continue
        # A pair of regional indicators forms one flag cluster.
        if 0x1F1E6 <= code <= 0x1F1FF:
            clusters += 1
            index += 2 if index + 1 < len(text) and 0x1F1E6 <= ord(text[index + 1]) <= 0x1F1FF else 1
            continue
        if emoji_base(text[index]):
            clusters += 1
            index = consume_extenders(index + 1)
            while index + 1 < len(text) and ord(text[index]) == 0x200D and emoji_base(text[index + 1]):
                index = consume_extenders(index + 2)
            continue
        index += 1
    return clusters


def _sentence_terms(text: str, options: LexicalOptions):
    for sentence in re.split(r"[.!?\n]+", text):
        toks = tokenize(sentence, options.normalize_yo)
        if toks:
            yield tuple(t.normalized for t in toks)


def _f8_covered_months(context: AnalysisContext) -> tuple[tuple[str, ...], str]:
    """Return full calendar months proven complete for this single chat."""
    zone = __import__("zoneinfo").ZoneInfo(context.config.timezone)
    chat_ids = {(message.key.account_id, message.key.chat_id) for message in context.messages}
    if len(chat_ids) != 1:
        return (), "f8 requires a single chat-scoped context"
    account_id, chat_id = next(iter(chat_ids))
    window = context.config.chat_coverage.get((account_id, chat_id))
    if window is None:
        window = context.config.chat_coverage.get(chat_id)
    if window is None:
        return (), "no declared chat coverage"
    if not window.complete:
        return (), "declared chat coverage is not marked complete"

    period_start = context.config.period_start.astimezone(zone)
    period_end = context.config.period_end.astimezone(zone)
    cursor = datetime(period_start.year, period_start.month, 1, tzinfo=zone)
    months = []
    full_month_count = 0
    while cursor < period_end:
        if cursor.month == 12:
            next_month = datetime(cursor.year + 1, 1, 1, tzinfo=zone)
        else:
            next_month = datetime(cursor.year, cursor.month + 1, 1, tzinfo=zone)
        fully_in_period = period_start <= cursor and next_month <= period_end
        full_month_count += int(fully_in_period)
        starts_in_window = window.start is None or window.start.astimezone(zone) <= cursor
        ends_in_window = window.end is None or next_month <= window.end.astimezone(zone)
        if fully_in_period and starts_in_window and ends_in_window:
            months.append(cursor.strftime("%Y-%m"))
        cursor = next_month
    if not months:
        return (), "no full calendar month is confirmed by chat coverage"
    if len(months) < full_month_count:
        return tuple(months), f"coverage confirms {len(months)} of {full_month_count} full calendar months; remaining months are unknown"
    return tuple(months), ""


def compute_lexical(context: AnalysisContext, options: LexicalOptions | None = None) -> dict[str, MetricResult]:
    """Compute lexical catalog metrics from a shared normalized context.

    Surface-form counts are exact for the supplied tokenizer. Lemmatization,
    named entities and dictionary classes remain explicitly partial because no
    Russian morphology/NER resource is bundled or fetched at runtime.
    """
    options = options or LexicalOptions()
    mode = context.config.mode
    stopwords = frozenset(_norm(word, options.normalize_yo) for word in options.stopwords)
    all_records = _text_records(context, mode, options.normalize_yo)
    tokens_by_record = [(m, text, toks) for m, text, toks in all_records]
    phrase_records = []
    phrase_channels = ("written", "spoken") if mode == "combined" else (mode,)
    for message in context.messages:
        for channel in phrase_channels:
            text = message.lexical_text(channel)
            if text:
                text = unicodedata.normalize("NFC", text)
                phrase_records.append((message, channel, text, tokenize(text, options.normalize_yo)))
    all_tokens = [token for _, _, toks in tokens_by_record for token in toks]
    content = [token for token in all_tokens if token.normalized not in stopwords]
    counts = Counter(t.normalized for t in content)
    forms: dict[str, Counter] = defaultdict(Counter)
    for token in content:
        forms[token.normalized][token.surface] += 1
    word_total = len(all_tokens)
    partial_lex = True  # surface normalization is not Russian lemmatization

    results: dict[str, MetricResult] = {}
    f1 = _rank(counts, forms, options.min_count, options.top_n)
    by_actor = defaultdict(Counter)
    actor_words = Counter()
    actor_forms = defaultdict(lambda: defaultdict(Counter))
    actor_examples = defaultdict(lambda: defaultdict(list))
    for message, _, toks in tokens_by_record:
        actor = message.actor_id or "unknown"
        actor_words[actor] += len(toks)
        for token in toks:
            if token.normalized not in stopwords:
                by_actor[actor][token.normalized] += 1
                actor_forms[actor][token.normalized][token.surface] += 1
                if message.key not in actor_examples[actor][token.normalized] and len(actor_examples[actor][token.normalized]) < 3:
                    actor_examples[actor][token.normalized].append(message.key)
    f2 = {actor: [{**row, "per_1000_words": row["count"] * 1000 / actor_words[actor] if actor_words[actor] else None,
                   "examples": actor_examples[actor][row["term"]]} for row in _rank(by_actor[actor], actor_forms[actor], options.min_count, options.top_n)]
          for actor in sorted(by_actor)}
    results["f1"] = _mode_result(context, "f1", f1, mode, options, status=MetricStatus.PARTIAL,
                                  warnings=("surface-normalized forms; Russian lemmatization is not bundled",),
                                  denominator=word_total, details={"by_actor": f2})
    results["f2"] = _mode_result(context, "f2", f2, mode, options, status=MetricStatus.PARTIAL,
                                  warnings=("surface-normalized forms, not lemmatized",))

    actors = sorted(actor_words)
    f3_rows = []
    compared_actors = actors[:2]
    sample_ready = len(compared_actors) == 2 and all(actor_words[actor] >= options.min_comparison_words for actor in compared_actors)
    if sample_ready:
        a, b = compared_actors
        for term in sorted(set(by_actor[a]) | set(by_actor[b])):
            ca, cb = by_actor[a][term], by_actor[b][term]
            rate_a = (ca + .5) / (actor_words[a] + 1) * 1000
            rate_b = (cb + .5) / (actor_words[b] + 1) * 1000
            if max(ca, cb) >= options.min_count:
                f3_rows.append({"term": term, "count_by_actor": {a: ca, b: cb},
                                "rate_per_1000_by_actor": {a: rate_a, b: rate_b},
                                "rate_ratio": max(rate_a, rate_b) / min(rate_a, rate_b),
                                "leading_actor": a if rate_a > rate_b else b if rate_b > rate_a else None})
    f3_rows.sort(key=lambda row: (-row["rate_ratio"], -max(row["count_by_actor"].values()), row["term"]))
    results["f3"] = _mode_result(context, "f3", f3_rows[:options.top_n], mode, options, status=MetricStatus.PARTIAL,
                                  warnings=("surface forms; minimum comparison sample may be unmet",),
                                  details={"words_by_actor": dict(actor_words), "minimum_words": options.min_comparison_words})

    # Build phrase features per source channel, then combine counts only after
    # tokenization so a W/S boundary can never become a phrase boundary.
    ngram_counts_by_channel = {channel: {n: Counter() for n in range(2, 6)} for channel in phrase_channels}
    for _, channel, text, _ in phrase_records:
        for sentence in _sentence_terms(text, options):
            filtered = tuple(token for token in sentence if token not in stopwords)
            for n in range(2, 6):
                for i in range(max(0, len(filtered) - n + 1)):
                    ngram_counts_by_channel[channel][n][" ".join(filtered[i:i+n])] += 1
    ngram_counts = {n: sum((ngram_counts_by_channel[channel][n] for channel in phrase_channels), Counter()) for n in range(2, 6)}
    f5 = {n: _rank(counter, min_count=options.min_count, top_n=options.top_n) for n, counter in ngram_counts.items()}
    top_ngram_terms = {n: {row["term"] for row in rows} for n, rows in f5.items()}
    results["f5"] = _mode_result(context, "f5", {n: [{"phrase": row["term"], "count": row["count"]} for row in rows] for n, rows in f5.items()}, mode, options, status=MetricStatus.PARTIAL,
                                  warnings=("ngrams use surface forms, not lemmata",),
                                  details={"by_channel": {channel: {n: {phrase: counts[n][phrase] for phrase in top_ngram_terms[n] if counts[n][phrase]}
                                                                      for n in range(2, 6)}
                                                          for channel, counts in ngram_counts_by_channel.items()}})
    unique_by_channel = {}
    unique_by_actor = defaultdict(lambda: {"written": set(), "spoken": set()})
    for channel in ("written", "spoken"):
        unique_by_channel[channel] = set()
        for message, _, tokens in _text_records(context, channel, options.normalize_yo):
            terms = {token.normalized for token in tokens}
            unique_by_channel[channel].update(terms)
            unique_by_actor[message.actor_id or "unknown"][channel].update(terms)
    def unique_counts(channels):
        return {
            "written": {"unique_normalized_forms": len(channels["written"])},
            "spoken": {"unique_normalized_forms": len(channels["spoken"])},
            "combined": {"unique_normalized_forms": len(channels["written"] | channels["spoken"])},
        }
    results["f7"] = _mode_result(context, "f7", {
        **unique_counts(unique_by_channel), "unique_lemmas": None,
        "by_actor": {actor: unique_counts(channels) for actor, channels in sorted(unique_by_actor.items())},
    }, mode, options, status=MetricStatus.PARTIAL, warnings=("unique lemmas unavailable without a morphology resource",))
    longest = max(all_tokens, key=lambda token: len(re.sub(r"[^\p{L}]", "", token.surface)) if False else sum(ch.isalpha() for ch in token.surface), default=None)
    results["f9"] = _mode_result(context, "f9", None if longest is None else {"token": longest.surface, "letter_count": sum(ch.isalpha() for ch in longest.surface),
                                                                                "message_key": next((m.key for m, _, ts in tokens_by_record if longest in ts), None)}, mode, options,
                                  evidence=tuple(m.key for m, _, ts in tokens_by_record if longest and longest in ts))

    # Candidate borrowing signal is evaluated only over complete covered months.
    covered_months, coverage_note = _f8_covered_months(context)
    month_actor_counts = defaultdict(Counter); month_actor_words = Counter(); month_tokens = defaultdict(Counter)
    zone = __import__("zoneinfo").ZoneInfo(context.config.timezone)
    for message, _, toks in tokens_by_record:
        if message.timestamp is None:
            continue
        month = message.timestamp.astimezone(zone).strftime("%Y-%m")
        actor = message.actor_id or "unknown"
        month_actor_words[(month, actor)] += len(toks)
        for token in toks:
            if token.normalized in stopwords:
                continue
            month_actor_counts[(month, actor)][token.normalized] += 1
            if month not in covered_months:
                continue
            month_tokens[(month, token.normalized)][actor] += 1
    f8 = []
    if covered_months:
        term_months = defaultdict(list)
        for month, term in month_tokens:
            term_months[term].append(month)
        terms = set(term_months)
        actor_ids = sorted({actor for _, actor in month_actor_words})
        for term in sorted(terms):
            early = min(term_months[term])
            early_actor = max(month_tokens[(early, term)], key=lambda actor: (month_tokens[(early, term)][actor], actor))
            early_words = month_actor_words[(early, early_actor)]
            if early_words < options.f8_min_month_words:
                continue
            early_rate = month_tokens[(early, term)][early_actor] / early_words
            for later_actor in actor_ids:
                if later_actor == early_actor:
                    continue
                observed_rates = []
                for later in covered_months:
                    if later <= early:
                        continue
                    words = month_actor_words[(later, later_actor)]
                    if words < options.f8_min_month_words:
                        continue
                    count = month_tokens[(later, term)].get(later_actor, 0)
                    rate = count / words
                    observed_rates.append((later, count, words, rate))
                later_candidates = [(month, rate) for month, _, _, rate in observed_rates if rate > early_rate]
                if len(later_candidates) >= 2:
                    later_candidates = later_candidates[:2]
                    f8.append({"term": term, "earlier_actor": early_actor, "later_actor": later_actor, "earlier_month": early,
                               "later_months": [month for month, _ in later_candidates], "earlier_rate": early_rate,
                               "later_rates": [rate for _, rate in later_candidates],
                               "observed_months": [{"month": month, "count": count, "words": words, "rate": rate}
                                                   for month, count, words, rate in observed_rates],
                               "interpretation": "candidate only; not proof of borrowing"})
    if coverage_note == "no declared chat coverage":
        results["f8"] = _mode_result(context, "f8", None, mode, options, status=MetricStatus.UNAVAILABLE,
                                      warnings=(coverage_note, "no borrowing candidates reported without confirmed coverage"))
    else:
        results["f8"] = _mode_result(context, "f8", f8, mode, options, status=MetricStatus.PARTIAL,
                                      warnings=(coverage_note or "complete-month coverage applied", "candidate sequence is not proof of borrowing"))
    # f10/i9/i10 require caller-supplied reviewed alias dictionaries. No NER/model is loaded.
    def aliases_result(metric_id, aliases, unavailable_note):
        if not aliases:
            return _result(context, metric_id, None, "mentions", status=MetricStatus.UNAVAILABLE, warnings=(unavailable_note,))
        normalized = {}
        for alias, entity in aliases.items():
            base = _norm(alias, options.normalize_yo)
            normalized[base] = entity
            # A small spelling-variant table is applied only to the supplied
            # alias; it is intentionally not general Russian morphological NER.
            variants = {"\u043c\u043e\u0441\u043a\u0432\u0430": ("\u043c\u043e\u0441\u043a\u0432\u0435", "\u043c\u043e\u0441\u043a\u0432\u0443", "\u043c\u043e\u0441\u043a\u0432\u043e\u0439", "\u043c\u043e\u0441\u043a\u0432\u0435"),
                        "\u043c\u0430\u0440\u0438\u044f": ("\u043c\u0430\u0440\u0438\u0438", "\u043c\u0430\u0440\u0438\u0435", "\u043c\u0430\u0440\u0438\u044e", "\u043c\u0430\u0440\u0438\u0435\u0439")}
            for variant in variants.get(base, ()):
                normalized[variant] = entity
        rows = []
        for message, _, toks in tokens_by_record:
            for token in toks:
                if token.normalized in normalized:
                    rows.append((normalized[token.normalized], message, token.surface))
        counts_alias = Counter(entity for entity, _, _ in rows)
        return _result(context, metric_id, [{"entity": entity, "count": count} for entity, count in counts_alias.most_common(options.top_n)], "mentions",
                       status=MetricStatus.PARTIAL, evidence=tuple(message.key for _, message, _ in rows),
                       warnings=("dictionary matching only; no NER or inflection resolution",))
    results["f10"] = aliases_result("f10", options.person_aliases, "no reviewed person alias dictionary supplied")
    results["i9"] = aliases_result("i9", options.person_aliases, "no reviewed person alias dictionary supplied")
    results["i10"] = aliases_result("i10", options.place_aliases, "no reviewed place alias dictionary supplied")

    # f11/f12/f16/f17/f18/f20/f15.
    vocative = {_norm(k, options.normalize_yo): v for k, v in options.vocative_terms.items()}
    voc_counts = Counter(); voc_ev = defaultdict(list)
    for message, selected_text, toks in tokens_by_record:
        for token in toks:
            if token.normalized in vocative and (token.start == 0 or selected_text[token.start-1:token.start].isspace() or selected_text[token.start-1:token.start] in ",!"):
                voc_counts[vocative[token.normalized]] += 1; voc_ev[vocative[token.normalized]].append(message.key)
    results["f11"] = _mode_result(context, "f11", [{"term": k, "count": v, "evidence": voc_ev[k]} for k, v in voc_counts.most_common(options.top_n)], mode, options,
                                   status=MetricStatus.PARTIAL, warnings=("only supplied vocative dictionary candidates",))
    filler = {_norm(w, options.normalize_yo) for w in options.filler_terms}; filler_counts = Counter(); filler_total = Counter()
    for message, _, toks in tokens_by_record:
        actor = message.actor_id or "unknown"
        for token in toks:
            filler_total[actor] += 1
            if token.normalized in filler: filler_counts[token.normalized] += 1
    results["f12"] = _mode_result(context, "f12", [{"term": term, "count": count, "per_1000_words": count * 1000 / word_total if word_total else None} for term, count in filler_counts.most_common(options.top_n)], mode, options,
                                   status=MetricStatus.PARTIAL, warnings=("surface dictionary heuristic; contextual uses may be false positives",))
    results["f15"] = _mode_result(context, "f15", _repeat_rows(context.messages), mode, options, status=MetricStatus.PARTIAL,
                                   warnings=("repeated-letter runs are observable; repeated syllables are not inferred",))
    english = {_norm(w, options.normalize_yo) for w in options.english_words}
    latin = [token for token in all_tokens if any("LATIN" in unicodedata.name(ch, "") for ch in token.surface if ch.isalpha())]
    confirmed = [token for token in latin if token.normalized in english]
    results["f16"] = _mode_result(context, "f16", {"latin_token_count": len(latin), "confirmed_english_count": len(confirmed),
                                                    "confirmed_words": dict(Counter(t.normalized for t in confirmed))}, mode, options,
                                   status=MetricStatus.PARTIAL, warnings=("Latin-script tokens are only language candidates unless in supplied dictionary",))
    sentence_counts_by_channel = {channel: Counter() for channel in phrase_channels}
    sentence_ev_by_channel = {channel: defaultdict(list) for channel in phrase_channels}
    for message, channel, text, _ in phrase_records:
        for sentence in _sentence_terms(text, options):
            phrase = " ".join(sentence)
            if len(sentence) <= 12:
                sentence_counts_by_channel[channel][phrase] += 1
                sentence_ev_by_channel[channel][phrase].append(message.key)
    sentence_counts = sum(sentence_counts_by_channel.values(), Counter())
    sentence_ev = defaultdict(list)
    for channel in phrase_channels:
        for phrase, evidence in sentence_ev_by_channel[channel].items():
            sentence_ev[phrase].extend(evidence)
    top_sentences = [(phrase, count) for phrase, count in sentence_counts.most_common(options.top_n) if count >= 2]
    top_sentence_terms = {phrase for phrase, _ in top_sentences}
    results["f17"] = _mode_result(context, "f17", [{"phrase": phrase, "count": count, "evidence": sentence_ev[phrase]} for phrase, count in top_sentences], mode, options,
                                   details={"by_channel": {channel: {phrase: counts[phrase] for phrase in top_sentence_terms if counts[phrase]}
                                                           for channel, counts in sentence_counts_by_channel.items()}})
    monthly = []
    for (month, actor), counter in sorted(month_actor_counts.items()):
        total = month_actor_words[(month, actor)]
        monthly.extend({"month": month, "actor_id": actor, "term": term, "count": count, "per_1000_words": count * 1000 / total if total else None}
                       for term, count in counter.most_common(options.top_n))
    results["f18"] = _mode_result(context, "f18", monthly, mode, options, status=MetricStatus.PARTIAL,
                                   warnings=("only observed months are listed; incomplete month coverage remains unknown",))
    channel_counts = {}
    for channel in ("written", "spoken"):
        counts = Counter()
        surface_forms = defaultdict(Counter)
        for message in context.messages:
            for token in tokenize(message.lexical_text(channel), options.normalize_yo):
                if token.normalized not in stopwords:
                    counts[token.normalized] += 1
                    surface_forms[token.normalized][token.surface] += 1
        channel_counts[channel] = _rank(counts, surface_forms, options.min_count, options.top_n)
    results["f20"] = _mode_result(context, "f20", {
        "overall": f1,
        "by_actor": {actor: _rank(by_actor[actor], actor_forms[actor], options.min_count, options.top_n)
                     for actor in sorted(by_actor)},
        "by_channel": channel_counts,
    }, mode, options, status=MetricStatus.PARTIAL,
                                   warnings=("word cloud data only; no rendering",))

    # Dictionary-based lexical markers, explicit uncertainty, and visible evidence.
    profanity = {_norm(w, options.normalize_yo) for w in options.profanity_terms}
    profanity_rows = _matched_tokens(tokens_by_record, profanity)
    results.update(_profanity_metrics(context, profanity_rows, tokens_by_record, options, mode))
    laughter_rows = _laughter_metrics(tokens_by_record, options, mode, context)
    results.update(laughter_rows)
    results.update(_phrase_marker_metrics(phrase_records, options, mode, context))
    results["g15"] = _expressive(context, mode, options)
    # IDs explicitly deferred by project definitions.
    for metric_id in ("f4", "f6"):
        results[metric_id] = _result(context, metric_id, None, "", status=MetricStatus.DEFERRED,
                                     warnings=("explicitly deferred by METRICS_DEFINITIONS.md",))
    return results


def _repeat_rows(messages: Iterable[Message]):
    rows = []
    for message in messages:
        if not message.written_text:
            continue
        for token in tokenize(message.written_text):
            runs = [len(match.group(0)) for match in REPEAT_RE.finditer(token.surface)]
            if runs:
                rows.append({"token": token.surface, "max_repeat_run": max(runs), "message_key": message.key})
    return sorted(rows, key=lambda row: (-row["max_repeat_run"], row["token"], str(row["message_key"])) )


def _matched_tokens(records, dictionary):
    out = []
    for message, text, tokens in records:
        for token in tokens:
            if token.normalized in dictionary:
                out.append((message, token, dictionary[token.normalized] if isinstance(dictionary, Mapping) else token.normalized))
    return out


def _profanity_metrics(context, rows, records, options, mode):
    if not options.profanity_terms:
        unavailable = {
            metric_id: _result(context, metric_id, None, units, status=MetricStatus.UNAVAILABLE,
                               warnings=("No profanity lexicon was supplied; counts are unknown, not zero.",))
            for metric_id, units in (("g1", "matches"), ("g2", "matches_per_1000_words"),
                                     ("g3", "matches"), ("g4", "matches"), ("g5", "matches"))
        }
        return unavailable
    total = len(rows); by_actor = Counter(); by_day = Counter(); by_msg = Counter(); terms = Counter(); channel = Counter()
    evidence_by_msg = defaultdict(list); zone = __import__("zoneinfo").ZoneInfo(context.config.timezone)
    for message, token, root in rows:
        actor = message.actor_id or "unknown"; by_actor[actor] += 1; terms[root] += 1; channel[mode] += 1
        if message.timestamp: by_day[message.timestamp.astimezone(zone).date()] += 1
        by_msg[message.key] += 1; evidence_by_msg[message.key].append(token.surface)
    rate = {actor: {"count": count, "per_1000_words": count * 1000 / sum(len(ts) for m, _, ts in records if (m.actor_id or "unknown") == actor) if sum(len(ts) for m, _, ts in records if (m.actor_id or "unknown") == actor) else None} for actor, count in by_actor.items()}
    status = MetricStatus.PARTIAL
    warnings = ("dictionary matcher only; verify false positives and inflections", "supplied profanity dictionary may be incomplete")
    results = {
        "g1": _result(context, "g1", {"total_count": total, "by_channel": {mode: total}, "by_actor": dict(by_actor)}, "matches", status=status, warnings=warnings, evidence=tuple(m.key for m, _, _ in rows)),
        "g2": _result(context, "g2", rate, "matches_per_1000_words", status=status, warnings=warnings),
        "g3": _result(context, "g3", [{"term": term, "count": count} for term, count in terms.most_common(options.top_n)], "matches", status=status, warnings=warnings),
        "g4": _result(context, "g4", {"date": max(by_day, key=lambda day: (by_day[day], str(day))) if by_day else None, "count": max(by_day.values(), default=0), "ties": [d for d,n in by_day.items() if n == max(by_day.values(), default=-1)]}, "matches", status=status, warnings=warnings),
        "g5": _result(context, "g5", ({"message_key": max(by_msg, key=lambda key: by_msg[key]), "count": max(by_msg.values()), "matched_forms": evidence_by_msg[max(by_msg, key=lambda key: by_msg[key])]} if by_msg else None), "matches", status=status, warnings=warnings, evidence=tuple(by_msg),
                        details={"original_text_lookup": "message_key", "original_text_included": False,
                                 "lookup_guidance": "Resolve the winning MessageKey against the caller's normalized message store."}),
    }
    return results


def _laughter_metrics(records, options, mode, context):
    rows = []
    for message in context.messages:
        channels = ("written", "spoken") if mode == "combined" else (mode,)
        for channel in channels:
            text = message.lexical_text(channel)
            for token in tokenize(text):
                if not LAUGHTER_RE.fullmatch(token.normalized):
                    continue
                norm = token.normalized
                if norm.startswith(("\u0430\u0445\u0430", "\u0430\u0445")): marker = "\u0430\u0445\u0430"
                elif norm.startswith("\u0445\u0430"): marker = "\u0445\u0430\u0445\u0430"
                elif norm.startswith("\u043b\u043e\u043b"): marker = "\u043b\u043e\u043b"
                elif norm.startswith("\u0440\u0436\u0443"): marker = "\u0440\u0436\u0443"
                else: marker = "\u0433\u044b\u0433\u044b"
                rows.append((message, token, marker, channel))
    by_actor = Counter(); by_date = Counter(); forms = Counter(); channel_counts = Counter()
    forms_by_actor = defaultdict(Counter)
    zone = __import__("zoneinfo").ZoneInfo(context.config.timezone)
    for message, token, marker, channel in rows:
        by_actor[message.actor_id or "unknown"] += 1
        if message.timestamp is not None:
            by_date[message.timestamp.astimezone(zone).date()] += 1
        forms[marker] += 1
        forms_by_actor[message.actor_id or "unknown"][marker] += 1
        channel_counts[channel] += 1
    groups = {"total_groups": len(rows), "by_channel": dict(channel_counts), "by_actor": dict(by_actor)}
    max_row = max((row for row in rows if row[3] == "written"), key=lambda row: len(row[1].surface), default=None)
    max_count = max(by_date.values(), default=0)
    word_totals = Counter()
    for message, _, tokens in records:
        word_totals[message.actor_id or "unknown"] += len(tokens)
    return {
        "g6": _result(context, "g6", groups, "textual_marker_groups", status=MetricStatus.PARTIAL, warnings=("text markers are not evidence of actual laughter",), evidence=tuple(row[0].key for row in rows)),
        "g7": _result(context, "g7", [{"marker": marker, "count": count} for marker, count in forms.most_common()], "groups", status=MetricStatus.PARTIAL, warnings=("dictionary/regex textual marker heuristic",), details={"by_actor": {actor: [{"marker": marker, "count": count} for marker, count in counts.most_common()] for actor, counts in sorted(forms_by_actor.items())}}),
        "g8": _result(context, "g8", None if max_row is None else {"length": len(max_row[1].surface), "text": max_row[1].surface, "message_key": max_row[0].key}, "characters", status=MetricStatus.PARTIAL, warnings=("textual marker only",), evidence=(max_row[0].key,) if max_row else ()),
        "g9": _result(context, "g9", {
            actor: {"count": count,
                    "per_1000_words": count * 1000 / word_totals[actor] if word_totals[actor] else None}
            for actor, count in by_actor.items()
        }, "groups", status=MetricStatus.PARTIAL, warnings=("not a measure of humor",)),
        "g10": _result(context, "g10", {"date": max(by_date, key=lambda day: (by_date[day], str(day))) if by_date else None, "count": max_count, "ties": [day for day,count in by_date.items() if count == max_count]}, "groups", status=MetricStatus.PARTIAL, warnings=("textual marker heuristic",)),
    }


def _phrase_marker_metrics(records, options, mode, context):
    words = {"g11": options.thanks_terms, "g12": options.apology_terms}
    result = {}
    for metric_id, termset in words.items():
        matchset = {_norm(term, options.normalize_yo) for term in termset}; rows = []
        for message, channel, _, tokens in records:
            for token in tokens:
                if token.normalized in matchset:
                    rows.append((message, channel))
        result[metric_id] = _result(context, metric_id, {
            "total_groups": len(rows), "by_actor": dict(Counter(m.actor_id or "unknown" for m, _ in rows)),
            "by_channel": dict(Counter(channel for _, channel in rows)),
        }, "groups", status=MetricStatus.PARTIAL,
            warnings=("explicit dictionary match; idiomatic/context false positives are possible",),
            evidence=tuple(m.key for m, _ in rows))
    channels = ("written", "spoken") if mode == "combined" else (mode,)
    morning_by_channel = Counter(); night_by_channel = Counter()
    morning_actors = Counter(); night_actors = Counter()
    morning_evidence = []; night_evidence = []; compliments=[]
    compliment_terms = {_norm(term, options.normalize_yo) for term in options.compliment_terms}
    for message, _, _, tokens in records:
        for token in tokens:
            if token.normalized in compliment_terms:
                compliments.append((message, token))
    for message in context.messages:
        for channel in channels:
            text = message.lexical_text(channel)
            if not text:
                continue
            actor = message.actor_id or "unknown"
            if _contains_any_phrase(text, MORNING, options.normalize_yo):
                morning_by_channel[channel] += 1
                morning_actors[actor] += 1
                morning_evidence.append(message.key)
            if _contains_any_phrase(text, NIGHT, options.normalize_yo):
                night_by_channel[channel] += 1
                night_actors[actor] += 1
                night_evidence.append(message.key)
    result["g13"] = _result(context, "g13", {
        "morning_count": sum(morning_by_channel.values()),
        "night_count": sum(night_by_channel.values()),
        "by_actor": {"morning": dict(morning_actors), "night": dict(night_actors)},
        "by_channel": {channel: {"morning_count": morning_by_channel[channel], "night_count": night_by_channel[channel]}
                       for channel in channels},
    }, "groups", status=MetricStatus.PARTIAL, warnings=("fixed whole-token phrase matcher; variants may be missed",), evidence=tuple(morning_evidence + night_evidence))
    result["g14"] = _result(context, "g14", [{"term": term, "count": count, "evidence": [m.key for m,t in compliments if t.normalized == term]} for term,count in Counter(t.normalized for _,t in compliments).most_common(options.top_n)], "candidate_mentions", status=MetricStatus.PARTIAL, warnings=("dictionary candidates require human context review",), evidence=tuple(m.key for m,_ in compliments))
    return result


def _contains_any_phrase(text: str, phrases: Iterable[str], normalize_yo: bool) -> bool:
    words = tuple(token.normalized for token in tokenize(text, normalize_yo))
    for phrase in phrases:
        expected = tuple(token.normalized for token in tokenize(phrase, normalize_yo))
        if expected and any(words[index:index + len(expected)] == expected
                            for index in range(len(words) - len(expected) + 1)):
            return True
    return False


def _expressive(context, mode, options):
    rows = []
    for message in context.messages:
        text = message.written_text
        if not text: continue
        caps = sum(1 for token in tokenize(text, options.normalize_yo) if sum(ch.isalpha() for ch in token.surface) >= 2 and token.surface.upper() == token.surface and token.surface.lower() != token.surface)
        repeated = sum(len(REPEAT_RE.findall(token.surface)) for token in tokenize(text, options.normalize_yo))
        rows.append({"message_key": message.key, "exclamation_count": text.count("!"), "emoji_cluster_count": _emoji_clusters(text), "caps_token_count": caps, "repeated_letter_groups": repeated,
                     "score": text.count("!") + _emoji_clusters(text) + caps + repeated})
    rows.sort(key=lambda row: (-row["score"], str(row["message_key"])))
    return _result(context, "g15", rows[:options.top_n], "observable_style_score", status=MetricStatus.PARTIAL,
                   warnings=("formula is punctuation + emoji clusters + caps tokens + repeated-letter groups; not emotion",), evidence=tuple(row["message_key"] for row in rows[:options.top_n]))
