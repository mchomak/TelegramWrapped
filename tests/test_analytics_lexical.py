from datetime import datetime
from zoneinfo import ZoneInfo
import unittest

from telegram_wrapped.analytics import AnalysisConfig, AnalysisContext, CoverageWindow, Message, MessageKey
from telegram_wrapped.analytics.lexical import LexicalOptions, compute_lexical, tokenize


class LexicalTests(unittest.TestCase):
    def setUp(self):
        self.zone = ZoneInfo("Europe/Moscow")

    def message(self, mid, text, *, actor="a", day=(2026, 1, 2), spoken="", status=None):
        return Message(
            key=MessageKey("acct", "chat", mid),
            actor_id=actor,
            actor_name=actor.upper(),
            chat_type="personal",
            timestamp=datetime(*day, 12, tzinfo=self.zone),
            timestamp_precision="second",
            message_type="text",
            written_text=text,
            spoken_text=spoken,
            asr_status=status,
        )

    def results(self, messages, *, mode="written", options=None, chat_coverage=None):
        return compute_lexical(
            AnalysisContext.from_messages(messages, AnalysisConfig(mode=mode, chat_coverage=chat_coverage or {})), options
        )

    def test_unicode_tokenization_excludes_url_and_handle_and_preserves_yo_option(self):
        tokens = tokenize("Ёлка ёлка https://example.test/a @someone 👨‍👩‍👧‍👦 café")
        self.assertEqual([token.normalized for token in tokens], ["елка", "елка", "café"])
        self.assertEqual([token.surface for token in tokens], ["Ёлка", "ёлка", "café"])

    def test_decomposed_unicode_is_nfc_equivalent_for_tokenization(self):
        composed = tokenize("caf\u00e9 \u0451\u043b\u043a\u0430")
        decomposed = tokenize("cafe\u0301 \u0435\u0308\u043b\u043a\u0430")
        self.assertEqual([token.normalized for token in decomposed], [token.normalized for token in composed])
        self.assertEqual([token.surface for token in decomposed], ["caf\u00e9", "\u0451\u043b\u043a\u0430"])

    def test_lexical_normalize_yo_option_changes_frequencies_consistently(self):
        rows = [self.message(1, "\u0451\u043b\u043a\u0430 \u0435\u043b\u043a\u0430")]
        merged = self.results(rows, options=LexicalOptions(normalize_yo=True, min_count=1, stopwords=frozenset()))
        separate = self.results(rows, options=LexicalOptions(normalize_yo=False, min_count=1, stopwords=frozenset()))
        self.assertEqual(merged["f1"].value[0]["count"], 2)
        self.assertEqual(len(separate["f1"].value), 2)
        self.assertEqual(separate["f7"].value["written"]["unique_normalized_forms"], 2)

    def test_f1_f2_f7_and_f20_have_explicit_counts(self):
        rows = [self.message(1, "кот кот мир", actor="a"), self.message(2, "кот дом", actor="b")]
        result = self.results(rows, options=LexicalOptions(min_count=1, stopwords=frozenset()))
        self.assertEqual(result["f1"].value[0]["term"], "кот")
        self.assertEqual(result["f1"].value[0]["count"], 3)
        self.assertEqual(result["f2"].value["a"][0]["count"], 2)
        self.assertEqual(result["f7"].value["written"]["unique_normalized_forms"], 3)
        self.assertEqual(result["f20"].value["overall"], result["f1"].value)
        self.assertEqual(result["f1"].status, "partial")

    def test_computed_lexical_metrics_downgrade_when_period_coverage_is_not_complete(self):
        row = self.message(1, "hello friend")
        start = datetime(2025, 12, 1, tzinfo=self.zone)
        end = datetime(2027, 1, 1, tzinfo=self.zone)
        incomplete = self.results(
            [row], chat_coverage={"chat": CoverageWindow(start, end, "synthetic", False)}
        )["f17"]
        self.assertEqual(incomplete.status.value, "partial")
        self.assertTrue(any("coverage" in warning.lower() for warning in incomplete.warnings))

        complete = self.results(
            [row], chat_coverage={"chat": CoverageWindow(start, end, "synthetic", True)}
        )["f17"]
        self.assertEqual(complete.status.value, "computed")

    def test_f2_rates_examples_f7_channels_and_f20_word_cloud_breakdowns(self):
        rows = [
            self.message(1, "cat cat house", actor="a", spoken="dog", status="completed"),
            self.message(2, "cat house house", actor="b"),
        ]
        result = self.results(rows, mode="combined", options=LexicalOptions(min_count=1, stopwords=frozenset()))

        self.assertEqual(result["f2"].value["a"][0]["term"], "cat")
        self.assertEqual(result["f2"].value["a"][0]["count"], 2)
        self.assertAlmostEqual(result["f2"].value["a"][0]["per_1000_words"], 500)
        self.assertEqual(result["f2"].value["a"][0]["examples"], [rows[0].key])
        self.assertEqual(result["f7"].value["written"]["unique_normalized_forms"], 2)
        self.assertEqual(result["f7"].value["spoken"]["unique_normalized_forms"], 1)
        self.assertEqual(result["f7"].value["combined"]["unique_normalized_forms"], 3)
        written = self.results(rows, mode="written")["f7"].value
        self.assertEqual(written["combined"]["unique_normalized_forms"], 3)
        self.assertEqual(result["f20"].value["overall"][0], {"term": "cat", "count": 3, "surface_forms": {"cat": 3}})
        self.assertEqual(result["f20"].value["by_actor"]["a"][0]["count"], 2)
        self.assertEqual(result["f20"].value["by_channel"]["spoken"][0]["term"], "dog")

    def test_f3_computes_smoothed_rates_when_both_samples_meet_minimum(self):
        rows = [self.message(1, "кот " * 2 + "дом " * 498, actor="a"),
                self.message(2, "кот " + "дом " * 499, actor="b")]
        result = self.results(rows, options=LexicalOptions(min_count=1, min_comparison_words=500, stopwords=frozenset()))
        cat = next(row for row in result["f3"].value if row["term"] == "кот")
        self.assertAlmostEqual(cat["rate_per_1000_by_actor"]["a"], 4.990019960079841)
        self.assertAlmostEqual(cat["rate_per_1000_by_actor"]["b"], 2.9940119760479043)
        self.assertEqual(cat["count_by_actor"], {"a": 2, "b": 1})
        self.assertEqual(cat["leading_actor"], "a")

    def test_f3_rejects_comparisons_below_minimum_sample(self):
        rows = [self.message(1, "кот кот мир", actor="a"), self.message(2, "кот дом", actor="b")]
        result = self.results(rows, options=LexicalOptions(min_count=1, min_comparison_words=500, stopwords=frozenset()))
        self.assertEqual(result["f3"].value, [])
        self.assertIn("sample", " ".join(result["f3"].warnings).lower())

    def test_f5_ngrams_stay_inside_one_sentence_and_one_message(self):
        rows = [self.message(1, "красный шар. синий шар"), self.message(2, "красный")]
        result = self.results(rows, options=LexicalOptions(min_count=1, stopwords=frozenset()))
        bigrams = result["f5"].value[2]
        self.assertIn({"phrase": "красный шар", "count": 1}, bigrams)
        self.assertNotIn("шар синий", [row["phrase"] for row in bigrams])
        self.assertNotIn("красный красный", [row["phrase"] for row in bigrams])

    def test_combined_phrases_do_not_join_written_and_spoken_channels(self):
        rows = [self.message(1, "alpha", spoken="beta", status="completed"),
                self.message(2, "alpha", spoken="beta", status="completed")]
        result = self.results(rows, mode="combined", options=LexicalOptions(min_count=1, stopwords=frozenset()))

        self.assertNotIn("alpha beta", [row["phrase"] for row in result["f5"].value[2]])
        self.assertNotIn("alpha beta", [row["phrase"] for row in result["f17"].value])
        self.assertEqual(result["f17"].details["by_channel"]["written"]["alpha"], 2)
        self.assertEqual(result["f17"].details["by_channel"]["spoken"]["beta"], 2)
        self.assertNotIn("beta", result["f17"].details["by_channel"]["written"])
        self.assertNotIn("alpha", result["f17"].details["by_channel"]["spoken"])

    def test_f5_has_exact_counts_for_ngram_widths_two_through_five(self):
        rows = [self.message(1, "red blue green gold silver")]
        result = self.results(rows, options=LexicalOptions(min_count=1, stopwords=frozenset()))["f5"].value
        self.assertEqual(result[2], [
            {"phrase": "red blue", "count": 1}, {"phrase": "blue green", "count": 1},
            {"phrase": "green gold", "count": 1}, {"phrase": "gold silver", "count": 1},
        ])
        self.assertEqual(result[3], [
            {"phrase": "red blue green", "count": 1}, {"phrase": "blue green gold", "count": 1},
            {"phrase": "green gold silver", "count": 1},
        ])
        self.assertEqual(result[4], [{"phrase": "red blue green gold", "count": 1}, {"phrase": "blue green gold silver", "count": 1}])
        self.assertEqual(result[5], [{"phrase": "red blue green gold silver", "count": 1}])

    def test_f8_marks_ordered_month_growth_as_candidate_not_causality(self):
        rows = [
            self.message(1, "\u0438\u0441\u043a\u0440\u0430 " + "\u0434\u043e\u043c " * 99, actor="a", day=(2026, 1, 2)),
            self.message(2, "искра дом дом", actor="b", day=(2026, 2, 2)),
            self.message(3, "искра искра искра", actor="b", day=(2026, 3, 2)),
        ]
        coverage = {"chat": CoverageWindow(datetime(2026, 1, 1, tzinfo=self.zone), datetime(2026, 4, 1, tzinfo=self.zone), complete=True)}
        result = self.results(rows, options=LexicalOptions(min_count=1, f8_min_month_words=1, stopwords=frozenset()), chat_coverage=coverage)
        candidate = next(item for item in result["f8"].value if item["term"] == "искра")
        self.assertEqual(candidate["earlier_actor"], "a")
        self.assertEqual(candidate["later_actor"], "b")
        self.assertEqual(candidate["earlier_rate"], 0.01)
        self.assertEqual(candidate["later_months"], ["2026-02", "2026-03"])
        self.assertAlmostEqual(candidate["later_rates"][0], 1 / 3)
        self.assertEqual(candidate["later_rates"][1], 1.0)
        self.assertIn("not proof", candidate["interpretation"])

    def test_f8_reports_zero_use_in_covered_months(self):
        rows = [self.message(1, "искра " + "слово " * 99, actor="a", day=(2026, 1, 2)),
                self.message(2, "слово " * 100, actor="b", day=(2026, 2, 2)),
                self.message(3, "искра " * 2 + "слово " * 98, actor="b", day=(2026, 3, 2)),
                self.message(4, "искра " * 3 + "слово " * 97, actor="b", day=(2026, 4, 2))]
        coverage = {"chat": CoverageWindow(datetime(2026, 1, 1, tzinfo=self.zone), datetime(2026, 5, 1, tzinfo=self.zone), complete=True)}
        result = self.results(rows, options=LexicalOptions(min_count=1, f8_min_month_words=1, stopwords=frozenset()), chat_coverage=coverage)
        candidate = next(item for item in result["f8"].value if item["term"] == "искра")
        self.assertEqual(candidate["observed_months"][0], {"month": "2026-02", "count": 0, "words": 100, "rate": 0.0})
        self.assertEqual(candidate["later_months"], ["2026-03", "2026-04"])

    def test_f8_requires_confirmed_month_coverage(self):
        rows = [self.message(1, "искра " + "слово " * 99, actor="a", day=(2026, 1, 2)),
                self.message(2, "искра " * 2 + "слово " * 98, actor="b", day=(2026, 2, 2)),
                self.message(3, "искра " * 3 + "слово " * 97, actor="b", day=(2026, 3, 2))]
        result = self.results(rows, options=LexicalOptions(min_count=1, f8_min_month_words=1, stopwords=frozenset()))
        self.assertIsNone(result["f8"].value)
        self.assertEqual(result["f8"].status, "unavailable")

    def test_f8_does_not_use_messages_outside_confirmed_months(self):
        rows = [self.message(1, "искра " + "слово " * 99, actor="a", day=(2026, 1, 2)),
                self.message(2, "искра " * 2 + "слово " * 98, actor="b", day=(2026, 3, 2)),
                self.message(3, "искра " * 3 + "слово " * 97, actor="b", day=(2026, 4, 2))]
        coverage = {"chat": CoverageWindow(datetime(2026, 1, 1, tzinfo=self.zone), datetime(2026, 2, 1, tzinfo=self.zone), complete=True),
                    "other": CoverageWindow(datetime(2026, 3, 1, tzinfo=self.zone), datetime(2026, 5, 1, tzinfo=self.zone), complete=True)}
        result = self.results(rows, options=LexicalOptions(min_count=1, f8_min_month_words=1, stopwords=frozenset()), chat_coverage=coverage)
        self.assertEqual(result["f8"].value, [])
        self.assertEqual(result["f8"].status, "partial")

    def test_f11_checks_vocative_boundary_in_selected_spoken_channel(self):
        row = self.message(1, "", spoken="привет, солнышко", status="completed")
        result = self.results([row], mode="spoken", options=LexicalOptions(vocative_terms={"солнышко": "солнышко"}))
        self.assertEqual(result["f11"].value[0]["count"], 1)

    def test_f9_and_f15_return_surface_evidence_and_exact_length(self):
        row = self.message(10, "дом ааааа https://x.test/longer")
        result = self.results([row], options=LexicalOptions(stopwords=frozenset()))
        self.assertEqual(result["f9"].value["token"], "ааааа")
        self.assertEqual(result["f9"].value["letter_count"], 5)
        self.assertEqual(result["f15"].value[0]["max_repeat_run"], 5)
        self.assertEqual(result["f15"].value[0]["message_key"], row.key)

    def test_f10_i9_i10_only_match_a_supplied_alias_lexicon(self):
        row = self.message(1, "Москва и Мария гуляли в Москве")
        options = LexicalOptions(
            person_aliases={"мария": "Мария"},
            place_aliases={"москва": "Москва"},
        )
        result = self.results([row], options=options)
        self.assertEqual(result["f10"].value[0]["entity"], "Мария")
        self.assertEqual(result["f10"].value[0]["count"], 1)
        self.assertEqual(result["i9"].value[0]["entity"], "Мария")
        self.assertEqual(result["i9"].value[0]["count"], 1)
        self.assertEqual(result["i10"].value[0]["count"], 2)
        self.assertEqual(self.results([row])["i9"].status, "unavailable")

    def test_f11_f12_f16_use_dictionary_candidates_and_keep_channel_separation(self):
        row = self.message(1, "солнышко, типа awesome", spoken="ну awesome", status="completed")
        options = LexicalOptions(
            vocative_terms={"солнышко": "солнышко"},
            english_words=frozenset({"awesome"}),
        )
        written = self.results([row], options=options)
        spoken = self.results([row], mode="spoken", options=options)
        self.assertEqual(written["f11"].value[0]["count"], 1)
        self.assertEqual(written["f12"].value[0]["term"], "типа")
        self.assertEqual(written["f16"].value["confirmed_english_count"], 1)
        self.assertEqual(spoken["f16"].value["confirmed_english_count"], 1)
        self.assertEqual(written["f16"].value["latin_token_count"], 1)

    def test_f12_reports_dictionary_matches_per_thousand_selected_words(self):
        row = self.message(1, "ну дом ну", actor="a")
        result = self.results([row], options=LexicalOptions(filler_terms=frozenset({"ну"}), stopwords=frozenset()))["f12"]
        self.assertEqual(result.value, [{"term": "ну", "count": 2, "per_1000_words": 2000 / 3}])

    def test_f17_counts_repeated_short_sentences_without_crossing_messages(self):
        rows = [self.message(1, "давай домой. привет"), self.message(2, "давай домой")]
        result = self.results(rows, options=LexicalOptions(min_count=2))
        self.assertEqual(result["f17"].value[0]["phrase"], "давай домой")
        self.assertEqual(result["f17"].value[0]["count"], 2)

    def test_f18_monthly_frequency_has_separate_month_counts(self):
        rows = [self.message(1, "кот кот", day=(2026, 1, 2)), self.message(2, "кот", day=(2026, 2, 2))]
        result = self.results(rows, options=LexicalOptions(min_count=1, stopwords=frozenset()))
        entries = [item for item in result["f18"].value if item["term"] == "кот"]
        self.assertEqual([(item["month"], item["count"]) for item in entries], [("2026-01", 2), ("2026-02", 1)])
        self.assertEqual([item["per_1000_words"] for item in entries], [1000.0, 1000.0])

    def test_g1_g2_g3_g4_g5_use_configured_roots_and_evidence(self):
        rows = [self.message(1, "ругалка ругалка", actor="a"), self.message(2, "обычно", actor="b", day=(2026, 1, 3))]
        opts = LexicalOptions(profanity_terms=frozenset({"ругалка"}), stopwords=frozenset())
        result = self.results(rows, options=opts)
        self.assertEqual(result["g1"].value["total_count"], 2)
        self.assertEqual(result["g2"].value["a"]["count"], 2)
        self.assertEqual(result["g3"].value[0]["term"], "ругалка")
        self.assertEqual(result["g4"].value["date"].isoformat(), "2026-01-02")
        self.assertEqual(result["g5"].value["message_key"], rows[0].key)
        self.assertEqual(result["g5"].evidence, (rows[0].key,))
        self.assertEqual(result["g5"].details["original_text_lookup"], "message_key")
        self.assertEqual(result["g1"].status, "partial")

        self.assertEqual(result["g2"].value["a"], {"count": 2, "per_1000_words": 1000.0})
        self.assertEqual(result["g3"].value, [{"term": "ругалка", "count": 2}])
        self.assertEqual(result["g4"].value["count"], 2)
        self.assertEqual(result["g5"].value["count"], 2)
        self.assertEqual(result["g5"].value["matched_forms"], ["ругалка", "ругалка"])

    def test_profanity_metrics_are_unavailable_without_a_lexicon(self):
        result = self.results([self.message(1, "ругалка ругалка")])
        for metric_id in ("g1", "g2", "g3", "g4", "g5"):
            self.assertEqual(result[metric_id].status.value, "unavailable")
            self.assertIsNone(result[metric_id].value)

    def test_g6_g7_g8_g9_g10_count_textual_laughter_groups(self):
        rows = [
            self.message(1, "ахахаха ну лол", actor="a", day=(2026, 1, 2)),
            self.message(2, "хаха", actor="b", day=(2026, 1, 3), spoken="лол", status="completed"),
        ]
        result = self.results(rows, mode="combined")
        self.assertEqual(result["g6"].value["total_groups"], 4)
        self.assertEqual(result["g6"].value["by_channel"]["written"], 3)
        self.assertEqual(result["g6"].value["by_channel"]["spoken"], 1)
        self.assertEqual(result["g7"].value[0]["marker"], "\u043b\u043e\u043b")
        self.assertEqual(result["g7"].value[0]["count"], 2)
        self.assertEqual(result["g8"].value["length"], 7)
        self.assertEqual(result["g9"].value["a"]["count"], 2)
        self.assertEqual(result["g9"].value["a"]["per_1000_words"], 2000 / 3)
        self.assertEqual(result["g10"].value["date"].isoformat(), "2026-01-03")
        self.assertEqual(len(result["g10"].value["ties"]), 2)

    def test_laughter_metrics_respect_selected_text_mode(self):
        row = self.message(1, "ordinary text", spoken="ахаха", status="completed")
        written = self.results([row], mode="written")
        spoken = self.results([row], mode="spoken")
        self.assertEqual(written["g6"].value["total_groups"], 0)
        self.assertEqual(written["g7"].value, [])
        self.assertEqual(spoken["g6"].value["total_groups"], 1)
        self.assertEqual(spoken["g7"].value[0]["count"], 1)

    def test_g11_g12_g13_g14_use_explicit_phrase_rules(self):
        row = self.message(1, "Спасибо, извини. Доброе утро, красавица")
        result = self.results([row])
        self.assertEqual(result["g11"].value["total_groups"], 1)
        self.assertEqual(result["g12"].value["total_groups"], 1)
        self.assertEqual(result["g13"].value["morning_count"], 1)
        self.assertEqual(result["g14"].value[0]["term"], "красавица")
        self.assertEqual(result["g14"].value[0]["count"], 1)
        self.assertEqual(result["g13"].value["night_count"], 0)
        self.assertEqual(result["g11"].status, "partial")

    def test_g13_requires_whole_phrase_inside_one_selected_channel(self):
        rows = [
            self.message(1, "\u0434\u043e\u0431\u0440\u043e\u0435 \u0443\u0442\u0440\u043e"),
            self.message(2, "\u043d\u0435\u0434\u043e\u0431\u0440\u043e\u0435 \u0443\u0442\u0440\u043e"),
            self.message(3, "\u0434\u043e\u0431\u0440\u043e\u0435 \u0443\u0442\u0440"),
            self.message(4, "\u0434\u043e\u0431\u0440\u043e\u0435", spoken="\u0443\u0442\u0440\u043e", status="completed"),
            self.message(5, "\u0441 \u0434\u043e\u0431\u0440\u044b\u043c \u0443\u0442\u0440\u043e\u043c"),
            self.message(6, "ordinary", spoken="\u0441\u043f\u043e\u043a\u043e\u0439\u043d\u043e\u0439 \u043d\u043e\u0447\u0438", status="completed"),
        ]
        combined = self.results(rows, mode="combined")["g13"].value
        written = self.results(rows, mode="written")["g13"].value
        spoken = self.results(rows, mode="spoken")["g13"].value

        self.assertEqual(combined["morning_count"], 2)
        self.assertEqual(combined["night_count"], 1)
        self.assertEqual(combined["by_channel"], {
            "written": {"morning_count": 2, "night_count": 0},
            "spoken": {"morning_count": 0, "night_count": 1},
        })
        self.assertEqual(written["morning_count"], 2)
        self.assertEqual(written["night_count"], 0)
        self.assertEqual(written["by_channel"]["written"]["morning_count"], 2)
        self.assertEqual(spoken["morning_count"], 0)
        self.assertEqual(spoken["night_count"], 1)
        self.assertEqual(spoken["by_channel"]["spoken"]["night_count"], 1)

    def test_g15_counts_observable_written_style_components_and_zwj_as_one(self):
        row = self.message(1, "ВАУ!!! ааа 👨‍👩‍👧‍👦")
        result = self.results([row])["g15"].value[0]
        self.assertEqual(result["exclamation_count"], 3)
        self.assertEqual(result["caps_token_count"], 1)
        self.assertEqual(result["repeated_letter_groups"], 1)
        self.assertEqual(result["emoji_cluster_count"], 1)
        self.assertEqual(result["score"], 6)

    def test_g15_counts_adjacent_emoji_and_keycap_clusters(self):
        row = self.message(1, "😀😀 1️⃣")
        result = self.results([row])["g15"].value[0]
        self.assertEqual(result["emoji_cluster_count"], 3)

    def test_f4_f6_remain_deferred(self):
        result = self.results([self.message(1, "слово")])
        self.assertEqual(result["f4"].status, "deferred")
        self.assertEqual(result["f6"].status, "deferred")


if __name__ == "__main__":
    unittest.main()
