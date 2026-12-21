"""Regression coverage for structured evidence and version-local recommendations."""
import unittest

import retrieval


def row(n, text, *, group=1, line=1, page=1, original=None):
    return dict(id=n, original=original or n, group=group, line=line, page=page, quote=text)


def turn(q, *shown):
    return dict(question=q, result=dict(kind="answer", refs=[], text="", suggestions=list(shown)))


class StructuredEvidence(unittest.TestCase):
    def test_named_fields_complete_a_comparison_without_borrowing_another_group(self):
        rows = [row(1, "普通版：可以导出图片。"), row(2, "高级版：可以导出视频。", line=2),
                row(3, "高级版：按年购买。", group=2)]
        self.assertEqual(retrieval.context_ids([1], rows, query="普通版和高级版"), [1, 2])
        self.assertEqual(retrieval.context_ids([1], rows, query="普通版"), [1])

    def test_parallel_rule_requires_contiguous_approved_evidence(self):
        lead = row(1, "积分兑换规则：优先兑换活动积分；")
        text = "同批积分先兑换月底失效的积分。"
        for opts in ({}, {"group": 2}, {"line": 2}, {"page": 2}, {"original": 3}):
            with self.subTest(opts=opts):
                ids = retrieval.context_ids([1], [lead, row(2, text, **opts)], query="积分兑换")
                self.assertEqual(ids, [1] if opts else [1, 2])
        self.assertEqual(retrieval.context_ids([1], [lead, row(2, "优惠到月底。")], query="积分兑换"), [1])

    def test_distinguishes_compound_states_from_negated_labels(self):
        rows = [row(1, "申请进度为“审核通过”才能邮寄。"),
                row(2, "“审核通过，已寄出”表示已交接。", line=2),
                row(3, "“未审核通过”表示需要重新申请。", line=2),
                row(4, "“审核通过”表示已完成复核。", group=5)]
        self.assertEqual(retrieval.context_ids([1], rows, query="申请进度"), [1, 2])

    def test_note_must_refer_to_a_requested_control(self):
        rows = [row(1, "打印：选择当前文档。"), row(2, "注意：打印出错时请检查连接。", line=2),
                row(3, "注意：清除缓存会退出账号。", line=3)]
        self.assertEqual(retrieval.context_ids([1], rows, query="打印失败"), [1, 2])
        self.assertEqual(retrieval.context_ids([1], rows, query="选择文档"), [1])

    def test_procedure_completes_start_and_end_under_a_fixed_budget(self):
        rows = [row(1, "点击“导入”。"), row(2, "挑选照片。", line=2),
                row(3, "选择“相册”。", line=3), row(4, "填写名称。", line=3),
                row(5, "点击“确认”。", line=3), row(6, "点击“移除”。", group=2)]
        rows += [row(n, "附录", group=3) for n in range(7, 13)]
        ids = retrieval.context_ids([2, 3, 4, 7, 8, 9, 10, 11], rows, query="导入照片", retained=[7])
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(ids), 8)
        self.assertLessEqual({1, 2, 3, 4, 5, 7}, set(ids))
        self.assertNotIn(6, ids)
        locked = retrieval.context_ids([2, 3, 4, 7, 8, 9, 10, 11], rows, protected=range(7, 12))
        self.assertEqual(locked, [2, 3, 4, 7, 8, 9, 10, 11])

    def test_retry_finds_an_explicit_field_without_losing_the_claim(self):
        rows = [row(n, "可配送商品。") for n in range(1, 9)]
        rows.append(row(9, "服务区域： 夜间：只到前台。", group=4))
        ids = retrieval.context_ids(range(1, 9), rows, query="配送 夜间", previous_query="配送",
                                    retained=[8], protected=[7])
        self.assertEqual(len(ids), 8)
        self.assertLessEqual({7, 8, 9}, set(ids))


class Recommendations(unittest.TestCase):
    def test_cooldown_expires_and_does_not_affect_other_versions(self):
        docs = retrieval.documents([], [dict(q="如何换票？", source=1, refs=[dict(source=3)]),
                                         dict(q="怎样改签", source=2)])
        history = [turn("上一轮", "如何换票?"), turn("二"), turn("三"), turn("四")]
        self.assertEqual(retrieval.suggestions(docs, history), ["怎样改签"])
        history.append(turn("五"))
        self.assertIn("如何换票？", retrieval.suggestions(docs, history))
        self.assertEqual(retrieval.suggestions(docs, []), ["如何换票？", "怎样改签"])
        self.assertEqual(retrieval.suggestions(docs, [turn("如何换票")]), ["怎样改签"])
