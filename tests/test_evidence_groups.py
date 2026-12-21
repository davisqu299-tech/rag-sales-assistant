"""Offline tests for split conditions, missing terms and context budgets."""
import unittest

import retrieval


def row(n, group, text):
    return dict(id=n, original=n, quote=group + "\n" + text, group=group)


class ConditionTests(unittest.TestCase):
    def test_compare_lists_keeps_each_start_and_price_rule(self):
        rows = [row(i, "Notes", "Background information") for i in range(1, 7)]
        for i, name in [(7, "Basic"), (9, "Plus"), (11, "Super-Plus")]:
            rows.extend([row(i, name, "Change on condition (i) same site;"),
                         row(i+1, name, "(ii) pay any difference.")])
        checks = {}
        ids = retrieval.context_ids([7, 1, 2, 11, 3, 4, 5, 9], rows, original="Basic 和 Plus 比较",
                                    retained=[1, 2], checks=checks)
        self.assertEqual(len(set(ids)), 8)
        self.assertTrue({1, 2, 7, 8, 9, 10}.issubset(ids))
        self.assertEqual(set(checks), {7, 8, 9, 10})
        self.assertNotIn(12, ids)
        # The first part can be missing on the second search.
        again = retrieval.context_ids([8, 1, 2, 3, 4, 5, 6, 10], rows,
                                      query="Basic Plus", retained=[1, 2, 3, 4])
        self.assertEqual(set(again), {1, 2, 3, 4, 7, 8, 9, 10})

    def test_lists_do_not_cross_gaps_headings_or_unrelated_numbers(self):
        start = row(1, "Alpha", "条件（1）同一渠道；")
        end = row(2, "Alpha", "（2）费用不退")
        for wrong in [row(2, "Beta", "（2）费用不退"), row(3, "Alpha", "（2）费用不退"),
                      row(2, "Alpha", "（3）费用不退"), row(2, "Alpha", "(ii) unrelated")]:
            self.assertEqual(retrieval.context_ids([1], [start, wrong]), [1])
        self.assertEqual(retrieval.context_ids([1], [start, end]), [1, 2])
        self.assertEqual(retrieval.context_ids([1], [start]), [1])

    def test_opaque_numeric_group_step_list_and_numbered_alternatives(self):
        rows = [dict(id=1, group=27, quote="Steps: 1. prepare 2. export"),
                dict(id=2, group=27, quote="3. copy 4. confirm")]
        self.assertEqual(retrieval.context_ids([1], rows), [1, 2])
        rows[0]["quote"] = "Alternatives: 1. collect 2. mail"
        self.assertEqual(retrieval.context_ids([1], rows), [1])
        rows[0]["quote"] = "Instructions: 1. use release 2.5"
        self.assertEqual(retrieval.context_ids([1], rows), [1])

    def test_legacy_and_bounded_aspect_lines(self):
        self.assertEqual(retrieval.split_query("single\nline"), ("single\nline", []))
        main, parts = retrieval.split_query("main\r\n- A topic\n- a topic\n- main\n- 二\n- " + "x"*120 + "\n- extra")
        self.assertEqual(main, "main")
        self.assertEqual(parts, ["A topic", "二", "x"*90])

    def test_independent_aspects_recover_distant_evidence_in_unrelated_domains(self):
        for topics in [("dyeing cotton", "bleaching silk"), ("indoor courts", "outdoor tracks"),
                       ("星图观测", "天气限制"), ("展品预订", "办理续期")]:
            with self.subTest(topics=topics):
                rows = [row(i, "Background", "same material") for i in range(1, 9)]
                rows.extend([row(9, topics[0], "a"), row(10, topics[1], "b")])
                ids = retrieval.context_ids(range(1, 9), rows, retained=[1, 2, 3, 4],
                                            protected=[7], aspects=topics)
                self.assertEqual(len(set(ids)), 8)
                self.assertTrue({1, 2, 3, 4, 7, 9, 10}.issubset(ids))
                self.assertNotIn(10, retrieval.context_ids(range(1, 9), rows[:-1], aspects=topics))

    def test_weak_hints_do_not_override_constraints_or_unique_query_terms(self):
        rows = [row(n, "Shared", "word"+str(n)) for n in range(1, 10)]
        order = list(range(1, 9))
        self.assertEqual(retrieval.context_ids(order, rows, aspects=["shared", "not in text"]), order)
        query = " ".join("word"+str(n) for n in order)
        self.assertEqual(retrieval.context_ids(order, rows, query=query, aspects=["word9"]), order)

    def test_dated_updates_need_explicit_intent_and_real_dates(self):
        rows = [row(1, "2024-02-29", "old"), row(2, "2025-02-29", "invalid"),
                row(3, "2025-01-01", "new"), row(4, "2025-01-01", "same date")]
        self.assertEqual(retrieval.context_ids([], rows, original="最近有什么更新"), [3, 4])
        self.assertEqual(retrieval.context_ids([], rows, original="介绍作者"), [])


class RecommendationTests(unittest.TestCase):
    def test_bound_matches_subject_direction_and_unit_in_suggestions(self):
        qas = [
            dict(q="样品纯度的下限？", answer="样品纯度至少 95%。", source=1),
            dict(q="样品纯度的上限？", answer="样品纯度至多 95%。", source=2),
            dict(q="样品重量呢？", answer="样品重量至少 95 克。", source=3),
            dict(q="不同批次的样品纯度呢？", answer="两批样品纯度至少 95% 和 98%。", source=4),
        ]
        history = [dict(question="纯度有什么要求", result=dict(
            kind="answer", refs=[5], text="样品纯度必须至少95％。"))]
        docs = retrieval.documents([], qas)
        self.assertFalse(any("95" in row["tokens"] for row in docs))
        expected = [qa["q"] for qa in qas[1:]]
        self.assertCountEqual(retrieval.suggestions(docs, history), expected)
        # Existing indexes without answer metadata keep the old fallback.
        self.assertIn(qas[0]["q"], retrieval.suggestions([dict(text=qas[0]["q"], alias=True, source=1)], history))
        history[0]["result"]["kind"] = "clarify"
        self.assertEqual(retrieval.suggestions(retrieval.documents([], qas[:1]), history), [qas[0]["q"]])
