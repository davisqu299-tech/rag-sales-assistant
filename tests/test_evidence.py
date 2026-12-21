"""Offline assertions for evidence selection and claim boundaries. No provider calls."""
import base64
import io
import unittest

import evidence_rules
import knowledge
import pipeline
import retrieval
import storage


class ReaderTests(unittest.TestCase):
    material = ("索引 | 值\n3 | 小时\n4 | 分钟\n\nOPTIONS\n-u\n--include-untracked\n"
                "--no-include-untracked\nAlso stash untracked files.\n日期信息如下。\n索引\n值\n3\n小时\n4\n分钟")

    def check_material(self, body):
        _, rows, warnings = storage.read_source(None, None, body)
        quotes = [s["quote"] for s in rows]
        self.assertIn("索引 | 值\n3 | 小时", quotes)
        self.assertIn("索引 | 值\n4 | 分钟", quotes)
        self.assertIn("-u\n--include-untracked\n--no-include-untracked\nAlso stash untracked files.", quotes)
        self.assertNotIn("分钟", quotes)
        self.assertIn("无法核对", warnings[0])

    def test_paste_txt(self):
        self.check_material(dict(kind="paste", text=self.material))
        self.check_material(dict(kind="txt", name="manual.txt", data=base64.b64encode(self.material.encode()).decode()))

    def test_pdf(self):
        try:
            from reportlab.pdfgen.canvas import Canvas
            from reportlab.pdfbase import pdfmetrics
            from reportlab.pdfbase.cidfonts import UnicodeCIDFont
        except ImportError:
            self.skipTest("Optional reportlab for in-memory PDF fixture")
        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
        raw = io.BytesIO()
        c = Canvas(raw)
        c.setFont("STSong-Light", 12)
        for i, line in enumerate(self.material.splitlines()):
            c.drawString(50, 750 - i * 20, line)
        c.save()
        self.check_material(dict(kind="pdf", name="manual.pdf", data=base64.b64encode(raw.getvalue()).decode()))

    def test_unsupported_rows_warn_without_inventing_missing_columns(self):
        warnings = []
        rows = knowledge.segments_from(["| 索引 | 值 |\n| --- | --- |\n| 3 | 小时 |\n| 4 | 分钟 | extra |"], False, warnings)
        self.assertEqual(len(rows), 1)
        self.assertNotIn("分钟", rows[0]["quote"])
        self.assertEqual(len(warnings), 1)
        with self.assertRaisesRegex(ValueError, "下标"):
            storage.read_source(None, None, dict(kind="paste", text="索引\n值\n3\n小时\n4\n分钟"))

    def test_html_groups_and_locations(self):
        try:
            from handbook_html import parse_html
        except ImportError:
            self.skipTest("Optional bs4 for offline HTML fixture conversion")
        rows = parse_html('<div id="main"><dl><dt id="on">--on</dt><dt>--no-on</dt>'
                          '<dd><p>Enabled.</p></dd></dl><table><tr><th>索引</th><th>值</th></tr>'
                          '<tr><td><p>3</p></td><td><p>小时</p></td></tr>'
                          '<tr><td colspan="2">4</td></tr></table></div>', 1)
        self.assertEqual(rows[0]["h"], "--on / --no-on")
        self.assertEqual(rows[0]["anchor"], "on")
        self.assertEqual(rows[2]["text"], "索引：3 | 值：小时")
        self.assertEqual(rows[2]["original_ids"], [3, 4])
        self.assertIn("warning", rows[3])


class RetrievalTests(unittest.TestCase):
    @staticmethod
    def related_rows(*additional):
        snippets = ["To restore content, use restorecopy or replace.", "other entry"] + ["note"] * 6
        rows = [dict(id=i, original=i, quote=t) for i, t in enumerate(snippets, 1)]
        for i, (group, text) in enumerate(additional, 9):
            rows.append(dict(id=i, original=i, quote=text, group=group))
        return rows

    def test_reference_to_preserving_operation_requires_retention_intent(self):
        rows = self.related_rows((10, "Other / cancel [item]\nDoes not remove the copy."),
                                 (11, "Commands / restorecopy [item]\nDo not remove the original."))
        self.assertIn(10, retrieval.context_ids(range(1, 9), rows, query="restore and keep the backup"))
        self.assertIn(10, retrieval.context_ids(range(1, 9), rows, query="restore", original="我还要留个备份"))
        self.assertNotIn(10, retrieval.context_ids(range(1, 9), rows, query="昨天的备份重名"))
        self.assertNotIn(9, retrieval.context_ids(range(1, 9), rows, query="restore and keep the backup"))

    def test_recover_a_declared_parameter_and_matching_example(self):
        rows = self.related_rows((2, "parse(sample, patterns=None)\nReturns a format."),
                                 (3, "example\nresult = tools.parse(block)\nstream.seek(0)"))
        ids = retrieval.context_ids(range(1, 9), rows, query="detect pattern")
        self.assertEqual(ids, [1, 2, 3, 4, 5, 6, 9, 10])
        self.assertNotIn(9, retrieval.context_ids(range(1, 9), rows[:-1], query="detect pattern"))
        self.assertNotIn(10, retrieval.context_ids(range(1, 9), rows, query="detect encoding"))

    def test_cited_read_write_rule_and_referenced_type_conversion(self):
        rows = self.related_rows((3, "reader uses MIXED_ENCODING for all other values"),
                                 (4, "MIXED_ENCODING converts digits to integers"),
                                 (5, "reader uses a different format"))
        rows[0].update(group=3, quote="writer follows MIXED_ENCODING unless empty")
        ids = retrieval.context_ids(range(1, 9), rows, query="区分空值")
        self.assertEqual(set(ids) - set(range(1, 9)), {9, 10})
        self.assertNotIn(10, retrieval.context_ids(range(1, 9), rows[:9], query="区分空值"))

    def test_callable_return_type_is_bound_to_its_own_definition(self):
        rows = self.related_rows((1, "上传以文件对象作为输入。"), (2, "读取函数返回文件型对象。"),
                                 (2, "该文件型对象为只读。"))
        ids = retrieval.context_ids(range(1, 9), rows, query="可读文件对象")
        self.assertEqual(set(ids) - set(range(1, 9)), {10, 11})
        self.assertEqual(len(ids), 8)
        protected = retrieval.context_ids(range(1, 9), rows, query="readable file object", protected=[7, 8])
        self.assertEqual(protected, list(range(1, 9)))

    def test_dual_lexical_with_aliases_and_pending(self):
        docs = retrieval.documents([dict(id=1, quote="同步"), dict(id=2, quote="backup"),
                                    dict(id=3, quote="restore")],
                                   [dict(source=1, q="预演", refs=[dict(source=2)])])
        self.assertEqual(set(retrieval.rank("restore", None, docs, original="预演")), {1, 2, 3})
        self.assertEqual(set(retrieval.rank("restore", None, docs, original="2", pending="backup")), {2, 3})

    def test_only_admitted_neighbours_and_protected_sources(self):
        rows = [dict(id=i, original=i, quote="option", group=1) for i in range(1, 9)]
        rows.extend([dict(id=9, original=2, quote="run=True", group=2),
                     dict(id=10, original=3, quote="run=False", group=1)])
        ids = retrieval.context_ids([99, *range(1, 9)], rows, query="option", protected=[8])
        self.assertEqual(ids, [1, 2, 3, 4, 5, 6, 8, 10])
        self.assertEqual(retrieval.context_ids([3, 2, 3], [dict(id=2, quote="old")]), [2])

    def test_explicit_table_parameter_over_distance(self):
        rows = [dict(id=i, quote="设置", original=i, group=1) for i in range(1, 9)]
        rows[0]["quote"] = "除非关键字参数 reset 被设为 True。"
        rows.append(dict(id=20, original=35, group=1, quote="选项 | 效果\nreset | 清空旧值"))
        rows.append(dict(id=21, original=40, group=2, quote="Option：--end | API 2.5+"))
        self.assertIn(20, retrieval.context_ids(range(1, 9), rows))
        self.assertIn(21, retrieval.context_ids(range(1, 9), rows, query="--end"))
        self.assertNotIn(21, retrieval.context_ids(range(1, 9), rows, query="--endpoint"))

    def test_suggestions_keep_different_question_in_same_paragraph(self):
        qas = [dict(q="团队版如何退款", source=1), dict(q="团队版如何续费", source=1),
               dict(q="海外团队版如何退款", source=2)]
        history = [dict(question="团队版如何退款？", result=dict(kind="answer", refs=[1], text="提交工单"))]
        picks = retrieval.suggestions(retrieval.documents([], qas), history)
        self.assertCountEqual(picks, [qas[1]["q"], qas[2]["q"]])
        docs = retrieval.documents([], [dict(q="退款步骤", source=1, refs=[dict(source=4)])])
        self.assertNotIn("退款步骤", retrieval.suggestions(docs, history))


class ServiceEvidenceTests(unittest.TestCase):
    def select(self, intent, extra, **options):
        rows = [dict(id=n, quote="Visitor policy", original=n, group=n) for n in range(1, 9)]
        rows.extend(dict(id=n, quote=text, original=n, group=n) for n, text in enumerate(extra, 9))
        ids = retrieval.context_ids(range(1, 9), rows, query=intent, **options)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertLessEqual(len(ids), 8)
        return ids

    def test_variant_only_expands_prose_constraints(self):
        for query, rule in [
            ("small tripod", "Tripods are not permitted without approval."),
            ("camping lantern", "Lanterns must be switched off."),
            ("delivery pickup", "Pick-up times vary by region."),
            ("delivery pick-up", "Pickup times vary by region."),
            ("returned batteries", "A battery must be packed separately."),
        ]:
            with self.subTest(query=query):
                self.assertIn(9, self.select(query, [rule]))
                self.assertNotIn(9, self.select(query, ["Tripods and lanterns for sale."]))
        self.assertNotIn(9, self.select("newlines", ["The writer must use newline='' here."]))
        self.assertNotIn(9, self.select("--headers", ["The header must be provided."]))
        self.assertEqual(retrieval.context_ids([], [], query="tripod"), [])

    def test_cross_section_limits_keep_source_and_budget(self):
        for query, rule in [
            ("家人能共用会员卡吗", "會員卡不可轉讓。"),
            ("DSLR photography", "Oversize camera equipment is prohibited."),
            ("断网还能看吗", "Offline access requires a valid session."),
        ]:
            with self.subTest(query=query):
                chosen = self.select(query, [rule], retained=[1, 2, 3, 4], aliases=[5, 6], protected=[8])
                self.assertEqual(chosen, [1, 2, 3, 4, 5, 6, 8, 9])
                self.assertNotIn(9, self.select(query, []))
        self.assertNotIn(9, self.select("给家人办一张会员卡", ["會員卡不可轉讓。"]))
        self.assertNotIn(9, self.select("两个设备共用插座", ["會員卡不可轉讓。"]))

    def test_eligibility_survives_weak_neighbour(self):
        rows = [dict(id=n, quote="booking", original=n, group=n) for n in range(1, 9)]
        rows[-1]["quote"] = "Selected routes only. Subject to availability."
        rows.append(dict(id=9, quote="Other customers do not need it.", original=3, group=2))
        self.assertEqual(retrieval.context_ids(range(1, 9), rows, query="booking"), list(range(1, 9)))

    def test_contiguous_steps_do_not_cross_sections(self):
        rows = [
            dict(id=1, original=1, group=10, quote="单击选项卡。"),
            dict(id=2, original=2, group=10, quote="选中检查框。"),
            dict(id=3, original=3, group=11, quote="单击其他设置。"),
            dict(id=4, original=30, group=10, quote="单击结束。"),
        ]
        self.assertEqual(retrieval.context_ids([1], rows, query="选项卡"), [1, 2])
        # The other section can still qualify independently on a missing term.
        self.assertIn(3, retrieval.context_ids([1], rows, query="设置"))

    def test_outside_suppresses_recommendations_on_both_paths_only_for_current_turn(self):
        qas = [dict(q="如何订票", source=1)]
        docs = retrieval.documents([], qas)
        history = [dict(question="代买其他商品", result=dict(kind="outside", text="超出范围", refs=[]))]
        self.assertEqual(retrieval.suggestions(docs, history), [])
        history.append(dict(question="当地天气", result=dict(kind="clarify", text="哪个城市？", refs=[])))
        self.assertEqual(retrieval.suggestions(docs, history), ["如何订票"])


class ConstraintTests(unittest.TestCase):
    def test_date_binding_uses_inclusive_ranges_across_new_year(self):
        rows = [dict(id=1, quote="抵达 | 开放\n12月20日至1月9日 | 10月5日"),
                dict(id=2, quote="Arrival | Release\nJanuary 10 through February 5 | November 2")]
        for query, selected in [("12 月 20 日", [1]), ("January 9th", [1]),
                                ("1月10号", [2]), ("二月", []), ("2月30日", []), ("6月1日", [])]:
            with self.subTest(query=query):
                self.assertEqual(evidence_rules.date_rows(query, rows), selected)

    def test_table_guard_checks_actual_quote_not_whole_page(self):
        rows = [dict(id=1, quote="Arrival | Release\nApril 10 to May 9 | February 2"),
                dict(id=2, quote="Arrival | Release\nMay 10 to June 9 | March 2")]
        def check(day, n, text, question="5月3日预订"):
            return evidence_rules.dates_supported(question, dict(text=day, refs=[dict(source=n, quote=text)]), rows)
        self.assertTrue(check("2月2日", 1, rows[0]["quote"]))
        self.assertFalse(check("2月2日", 1, "February 2"))
        self.assertFalse(check("3月2日", 2, rows[1]["quote"]))
        self.assertFalse(check("3月2日", 1, rows[0]["quote"]))
        self.assertFalse(check("3月2日", 2, rows[1]["quote"], "7月3日预订"))
        self.assertTrue(check("暂不确定", 1, "April 10"))

    def test_relative_months_alone_do_not_prove_a_release_date(self):
        ref = dict(source=1, quote="每月15日提前五个月放号。")
        claim = dict(text="3月15日放号", refs=[ref])
        self.assertFalse(evidence_rules.dates_supported("8月20日的预订", claim, [dict(id=1, quote=ref["quote"])]))

    def test_recover_only_applicable_date_row_without_dropping_pinned_evidence(self):
        rows = [dict(id=n, quote="Dates") for n in range(1, 9)]
        rows += [dict(id=9, quote="April 10 through May 9 | March 2"),
                 dict(id=10, quote="March 10 through April 9 | February 2")]
        checks = {}
        ids = retrieval.context_ids(range(1, 9), rows, original="4月10日预订",
                                    retained=[1, 2, 3, 4], aliases=[5, 6], protected=[8], checks=checks)
        self.assertEqual(ids, [1, 2, 3, 4, 5, 6, 8, 9])
        self.assertEqual(set(checks), {9})
        self.assertEqual(retrieval.context_ids(range(1, 9), rows, query="4月30日", protected=range(1, 9)),
                         list(range(1, 9)))

    def test_notice_and_proof_only_for_relevant_question(self):
        rows = [dict(id=n, quote="Service desk") for n in range(1, 9)]
        rows += [dict(id=9, quote="Changes require 72 hours' notice."),
                 dict(id=10, quote="Only original documents accepted.")]
        for query, expected in [("能当天办理吗", {9}), ("需要哪种身份证明", {10}),
                                ("当天办理需要什么证件", {9, 10}), ("服务时间", set())]:
            with self.subTest(query=query):
                ids = retrieval.context_ids(range(1, 9), rows, query=query)
                self.assertEqual(set(ids) - set(range(1, 9)), expected)

    def test_multi_source_question_and_distinct_next_action(self):
        qas = [dict(source=2, refs=[dict(source=2), dict(source=7)], q="如何预约发送"),
               dict(source=4, q="如何取消发送")]
        history = [dict(question="想明天寄出", result=dict(kind="answer", refs=[7], text="已说明"))]
        self.assertEqual(retrieval.suggestions(retrieval.documents([], qas), history), ["如何取消发送"])

    def test_limit_in_different_source_keeps_more_specific_conditions(self):
        qas = [dict(source=2, q="一个订单能用几个折扣码？"), dict(source=3, q="海外订单能用几个折扣码？")]
        history = [dict(question="订单里几个优惠码能一起用", result=dict(kind="answer", refs=[7], text="最多用 3 个"))]
        self.assertEqual(retrieval.suggestions(retrieval.documents([], qas), history), [qas[1]["q"]])
        history[0]["result"].update(kind="clarify", text="请问是哪一类？")
        self.assertEqual(len(retrieval.suggestions(retrieval.documents([], qas), history)), 2)


class TextSteps:
    """Exercise routing and inspect actual verification inputs without producing vectors."""
    def __init__(self, responses):
        self.responses = responses
        self.calls = {}
        self.embedded = []

    def text(self, step, kind, payload, check=None):
        self.calls[step] = payload
        value = self.responses[step]
        if check:
            check(value)
        return value

    def vectors(self, step, texts, dimension):
        self.embedded.extend(texts)
        return [None]


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.rows = [dict(id=1, quote="开发依赖跳过安装。依赖声明仍保留。"),
                     dict(id=2, quote="日志格式 fmt"), dict(id=3, quote="订单记录")]
        self.docs = retrieval.documents(self.rows, [])
        self.ref = dict(source=1, quote="开发依赖跳过安装。")
        self.steps = {"understand": dict(query="开发依赖", outside=False),
                      "assess.0": dict(kind="answer", gap="", refs=[self.ref]),
                      "answer": dict(claims=[dict(text="依赖声明仍保留。", refs=[self.ref])]),
                      "verify": dict(supported=False)}
        self.runner = TextSteps(self.steps)

    def ask(self, question="线上怎么装？", history=()):
        return pipeline.question(self.runner, question, {}, self.rows, self.docs, history)[0]

    def test_verify_only_sees_the_actual_citation(self):
        with self.assertRaisesRegex(ValueError, "证据审查"):
            self.ask()
        self.assertEqual(self.runner.calls["verify"]["claims"][0]["refs"], [self.ref])
        self.assertEqual(self.runner.embedded, ["开发依赖"])

    def test_search_aspects_are_neither_embeddings_nor_evidence(self):
        self.steps["understand"]["query"] = "开发依赖\n- 日志格式\n- 未提供信息"
        self.steps["verify"]["supported"] = True
        self.assertEqual(self.ask()["refs"], [1])
        self.assertEqual(self.runner.embedded, ["开发依赖"])
        assessment = self.runner.calls["assess.0"]
        self.assertIn(2, [r["source"] for r in assessment["evidence"]])
        self.assertNotIn("未提供信息", str(assessment["evidence"]))
        self.assertNotIn("未提供信息", str(self.runner.calls["answer"]))
        self.assertNotIn("assess.1", self.runner.calls)

    def test_missing_condition_reassesses_once_without_new_embedding(self):
        self.rows = [dict(id=1, quote="改约可在服务台提交。"), dict(id=2, quote="改约应提前48小时申请。")]
        self.docs = retrieval.documents(self.rows, [])
        refs = [dict(source=s["id"], quote=s["quote"]) for s in self.rows]
        self.steps["understand"]["query"] = "当天改约"
        self.steps["assess.1"] = dict(kind="answer", gap="", refs=refs)
        self.steps["answer"] = dict(claims=[dict(text=r["quote"], refs=[r]) for r in refs])
        for kind in ("answer", "clarify"):
            with self.subTest(kind=kind):
                self.runner = TextSteps(self.steps)
                self.steps["assess.0"] = dict(kind=kind, gap="请问哪天？" if kind == "clarify" else "", refs=refs[:1])
                self.assertEqual(self.ask("能当天改约吗？")["refs"], [1, 2])
                self.assertIn("办理提前量", self.runner.calls["assess.1"]["query"])
                self.assertNotIn("rewrite", self.runner.calls)
                self.assertEqual(self.runner.embedded, ["当天改约"])
        self.runner = TextSteps(self.steps)
        self.steps["assess.0"] = dict(kind="clarify", gap="请问要改什么时间？", refs=[])
        self.assertEqual(self.ask("能当天改约吗？")["kind"], "clarify")
        self.assertNotIn("assess.1", self.runner.calls)

    def test_gapped_answer_does_not_skip_rewrite(self):
        self.steps["assess.0"].update(gap="缺少适用版本")
        self.steps["rewrite"] = dict(query="")
        self.steps["verify"] = dict(supported=True)
        self.steps["answer"]["claims"][0]["text"] = "跳过开发依赖。"
        answer = self.ask()
        self.assertEqual(answer["kind"], "partial")
        self.assertEqual(self.runner.calls["rewrite"]["gap"], "缺少适用版本")

    def test_wrong_month_blocked_before_semantic_verification(self):
        row = dict(id=1, quote="预订表\n6月1日至6月30日 | 4月12日")
        self.rows, self.docs = [row], retrieval.documents([row], [])
        self.steps["understand"]["query"] = "预订表 6月18日"
        ref = dict(source=1, quote=row["quote"])
        self.steps["assess.0"]["refs"] = [ref]
        self.steps["answer"] = dict(claims=[dict(text="3月12日开放", refs=[ref])])
        with self.assertRaisesRegex(ValueError, "原表"):
            self.ask("6月18日预订")
        self.assertNotIn("verify", self.runner.calls)
        self.steps["verify"] = dict(supported=True)
        self.steps["answer"]["claims"][0]["text"] = "4月12日开放"
        self.assertEqual(self.ask("6月18日预订")["refs"], [1])

    def test_empty_partial_is_only_a_hint_and_cannot_publish_claims(self):
        self.steps["assess.0"] = dict(kind="partial", gap="无依据的承诺", refs=[])
        self.steps["rewrite"] = dict(query="")
        result = self.ask()
        self.assertEqual(result["kind"], "missing")
        self.assertEqual(result["refs"], [])
        self.assertNotIn("无依据的承诺", result["text"])
        self.assertNotIn("answer", self.runner.calls)
        self.assertEqual(len(self.runner.embedded), 1)

    def test_partial_with_wrong_quote_is_still_rejected(self):
        self.steps["assess.0"] = dict(kind="partial", gap="缺条件", refs=[dict(source=1, quote="免费")])
        with self.assertRaisesRegex(ValueError, "引文"):
            self.ask()

    def test_empty_partial_can_recover_with_real_evidence_on_retry(self):
        self.steps["assess.0"] = dict(kind="partial", gap="没有格式细节", refs=[])
        self.steps["rewrite"] = dict(query="日志格式")
        ref = dict(source=2, quote=self.rows[1]["quote"])
        self.steps["assess.1"] = dict(kind="answer", refs=[ref], gap="")
        self.steps["answer"] = dict(claims=[dict(text=ref["quote"], refs=[ref])])
        answer = self.ask()
        self.assertEqual(answer["refs"], [2])
        self.assertEqual(answer["text"], ref["quote"])
        self.assertEqual(self.runner.calls["rewrite"]["gap"], "没有格式细节")

    def test_rewrite_with_no_new_sources_skips_second_assessment(self):
        self.steps["assess.0"] = dict(kind="missing", gap="缺价格", refs=[])
        self.steps["rewrite"] = dict(query="开发依赖 价格")
        self.assertEqual(self.ask()["kind"], "missing")
        self.assertNotIn("assess.1", self.runner.calls)

    def test_rewrite_with_same_tokens_skips_embedding(self):
        self.steps["assess.0"] = dict(kind="missing", gap="缺价格", refs=[])
        self.steps["rewrite"] = dict(query="开发依赖？")
        self.assertEqual(self.ask()["kind"], "missing")
        self.assertEqual(len(self.runner.embedded), 1)

    def test_cannot_expand_approved_excerpt(self):
        self.steps["answer"]["claims"][0]["refs"] = [dict(source=1, quote="依赖声明仍保留。")]
        with self.assertRaisesRegex(ValueError, "引文"):
            self.ask()

    def test_pure_question_has_no_unrelated_refs(self):
        self.steps["understand"]["query"] = "日志格式"
        self.steps["assess.0"] = dict(kind="clarify", gap="请补充报错、时间和上下文。", refs=[])
        self.assertEqual(self.ask()["refs"], [])
        self.assertNotIn("verify.clarify", self.runner.calls)
        self.steps["assess.0"]["refs"] = [dict(source=2, quote="日志格式 fmt")]
        self.steps["verify.clarify"] = dict(supported=False)
        response = self.ask()
        self.assertEqual(response["refs"], [])
        self.assertIn("报错、时间和上下文", response["text"])
        self.assertIn("verify.clarify", self.runner.calls)

    def test_clarification_omits_unverified_diagnosis(self):
        self.steps["assess.0"] = dict(kind="clarify", gap="肯定是支付通道故障。请提供报错、时间和上下文。", refs=[])
        self.assertEqual(self.ask()["text"], "请提供报错、时间和上下文。")

    def test_retry_retains_supported_content_pending_and_qa(self):
        self.docs.append(dict(source=3, alias=True, text="线上怎么装", tokens=retrieval.words("线上怎么装")))
        self.steps["assess.0"].update(kind="partial", gap="缺金额")
        self.steps["rewrite"] = dict(query="日志格式")
        self.steps["assess.1"] = dict(kind="missing", gap="未知", refs=[])
        self.steps["answer"]["claims"][0]["text"] = "开发依赖跳过安装。"
        self.steps["verify"] = dict(supported=True)
        history = [dict(question="如何安装？", result=dict(text="什么环境？", pending="仅限线上"))]
        self.assertEqual(self.ask(history=history)["kind"], "partial")
        self.assertEqual(self.runner.embedded, ["开发依赖", "日志格式"])
        self.assertIn("仅限线上", self.runner.calls["assess.1"]["query"])
        self.assertEqual({r["source"] for r in self.runner.calls["assess.1"]["evidence"]}, {1, 2, 3})

    def test_retry_must_add_evidence_to_close_a_gap(self):
        self.steps["assess.0"].update(kind="partial", gap="缺后续影响")
        self.steps["rewrite"] = dict(query="日志格式")
        self.steps["verify"] = dict(supported=True)
        self.steps["answer"]["claims"][0]["text"] = "开发依赖跳过安装。"
        for quote, expected in [("跳过安装", "partial"), ("开发依赖跳过安装。", "partial"),
                                ("开发依赖跳过安装。依赖声明仍保留。", "answer")]:
            with self.subTest(quote=quote):
                self.steps["assess.1"] = dict(kind="answer", gap="", refs=[dict(source=1, quote=quote)])
                self.runner = TextSteps(self.steps)
                self.assertEqual(self.ask()["kind"], expected)
                self.assertIn("缺后续影响", self.runner.calls["assess.1"]["query"])

    def test_empty_rewrite_stops_even_with_a_displaced_alias(self):
        self.rows = [dict(id=i, quote="进度") for i in range(1, 10)]
        self.docs = retrieval.documents(self.rows, [dict(source=9, q="进度 是否可以查询审批结果")])
        self.steps["understand"]["query"] = "进度"
        self.steps["assess.0"] = dict(kind="missing", gap="本库无个人进度记录", refs=[])
        self.steps["rewrite"] = dict(query="  ")
        result = self.ask("进度")
        self.assertEqual(result["kind"], "missing")
        self.assertNotIn(9, [r["source"] for r in self.runner.calls["assess.0"]["evidence"]])
        self.assertNotIn("assess.1", self.runner.calls)
        self.assertEqual(self.runner.embedded, ["进度"])

    def test_retry_can_promote_a_displaced_alias_without_embedding_twice(self):
        self.rows = [dict(id=i, quote="部署") for i in range(1, 10)]
        self.rows.append(dict(id=10, quote="可在发布前执行预演操作。"))
        self.docs = retrieval.documents(self.rows, [dict(source=10, q="部署 之前要如何检查变动并且不实际写入文件")])
        self.steps["understand"]["query"] = "部署"
        self.steps["assess.0"] = dict(kind="missing", gap="缺检查方式", refs=[])
        self.steps["rewrite"] = dict(query="部署")
        ref = dict(source=10, quote=self.rows[-1]["quote"])
        self.steps["assess.1"] = dict(kind="answer", gap="", refs=[ref])
        self.steps["answer"] = dict(claims=[dict(text=ref["quote"], refs=[ref])])
        result = self.ask("部署")
        self.assertEqual(self.runner.embedded, ["部署"])
        before, after = (self.runner.calls[f"assess.{i}"]["evidence"] for i in range(2))
        self.assertNotIn(ref, before)
        self.assertIn(ref, after)
        self.assertEqual((len(before), len(after)), (8, 8))
        self.assertEqual(result["refs"], [10])

    def test_outside_without_support_returns_only_the_library_boundary(self):
        self.steps["assess.0"] = dict(kind="outside", gap="远程仓库一定能恢复。", refs=[self.ref])
        self.steps["verify.outside"] = dict(supported=False)
        scope = dict(include="本地暂存管理")
        response, _ = pipeline.question(self.runner, "能从远程仓库恢复吗？", scope, self.rows, self.docs, [])
        self.assertEqual(response["kind"], "outside")
        self.assertNotIn("一定", response["text"])
        self.assertIn(scope["include"], response["text"])
        self.assertEqual(response["refs"], [])
