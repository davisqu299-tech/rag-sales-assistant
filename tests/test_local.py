import base64
import hashlib
import io
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import replay
import model
import storage
from server import Store, Problem, SAMPLE


class LocalApp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(Path(self.tmp.name))
        self.addCleanup(self.store.pool.shutdown)
        self.ws = self.store.space(None)
        config = patch.multiple(model, URL="http://localhost/v1", NAME="fixture", EMBED="fixture-vec", KEY="")
        config.start()
        self.addCleanup(config.stop)
        self.real_chat, self.real_embeddings = model.chat, model.embeddings
        mock_chat = patch.object(model, "chat", side_effect=self.script)
        mock_vectors = patch.object(model, "embeddings", side_effect=replay.embeddings)
        self.text = mock_chat.start()
        self.vectors = mock_vectors.start()
        self.addCleanup(mock_chat.stop)
        self.addCleanup(mock_vectors.stop)
        self.questions = {}
        self.serial = 0

    def script(self, kind, data):
        # Fixture responses only. The application processes both the PDF and the uploaded sources.
        if kind == "outline":
            return {"topics": ["授权", "套餐", "退款", "保修"]}
        if kind == "scope":
            return dict(include=data["goal"], exclude="", clarify="")
        if kind == "evidence":
            goal = data["scope"]["include"]
            items = []
            for row in data["segments"]:
                if goal in ("保修", "退款") and goal not in row["quote"] + row["question"]:
                    continue
                items.append(dict(source=row["source"], quote=row["quote"]))
                self.questions[row["quote"]] = row["question"] or row["quote"]
            return dict(items=items)
        if kind == "qa":
            return dict(items=[dict(q=self.questions[r["quote"]], answer=r["quote"], refs=[r])
                               for r in data["evidence"]][:60])
        if kind == "understand":
            return dict(query=data["pending"] + data["question"],
                        outside=data["scope"]["include"] == "保修" and "退款" in data["question"])
        if kind == "assess":
            q = data["query"]
            if q == "这个套餐能商用吗？":
                return dict(kind="clarify", refs=[], gap="请问是标准版还是团队版？")
            if "海外信用卡" in q:
                return dict(kind="missing", refs=[], gap="资料没有说明到账日期。")
            targets = {"商用": "团队版可用于", "申请退费": "申请退", "蓝莓": "蓝莓", "有效期": "有效期"}
            need = next((v for word, v in targets.items() if word in q), "")
            refs = [r for r in data["evidence"] if need in r["quote"]]
            return dict(kind="answer", refs=refs[:1], gap="")
        if kind == "rewrite":
            return dict(query=data["query"] + " 到账日期")
        return replay.chat(kind, data)

    def submit(self, action, **values):
        self.serial += 1
        current = self.store.state(self.ws, None)["active"]
        task = f"test-task-{self.serial}"
        self.store.submit(self.ws, action, dict(task=task, version=current, **values))
        for _ in range(150):
            with self.store.db() as db:
                row = db.execute(
                    "SELECT state,message FROM tasks WHERE ws=? AND task=?", (self.ws, task)
                ).fetchone()
            if row["state"] != "running":
                return dict(row)
            time.sleep(0.02)
        self.fail("task timed out")

    def ask(self, q):
        self.assertEqual(self.submit("ask", question=q)["state"], "done")
        return self.store.state(self.ws, None)["history"][-1]["result"]

    def test_demo_and_page_references(self):
        self.assertEqual(self.submit("index", kind="example")["state"], "done")
        self.assertTrue(self.store.state(self.ws, None)["isSample"])
        self.assertIn("evidence", [call.args[0] for call in self.text.call_args_list])
        self.vectors.assert_called()
        self.assertEqual(self.ask("这个套餐能商用吗？")["kind"], "clarify")
        out = self.ask("团队版。")
        self.assertEqual(out["text"], "团队版可用于商业项目。")
        seg = self.store.state(self.ws, None)["segments"][out["refs"][0] - 1]
        self.assertEqual(seg["location"], "第 4 页")
        self.assertIn("订单详情", self.ask("哪里能申请退费？")["text"])
        self.assertEqual(self.ask("海外信用卡退款几天到账？")["kind"], "missing")
        self.assertEqual(self.ask("给我找产品海报")["kind"], "outside")

    def test_version_and_scope_and_failed_build(self):
        self.assertEqual(self.submit("index", kind="example")["state"], "done")
        self.ask("标准套餐的授权有效期有多久？")
        txt = "问：保修期多久？\n答：自购买日起保修两年。\n问：如何申请退款？\n答：请在自助服务中心申请退费。"
        self.assertEqual(self.submit("index", kind="paste", text=txt, scope="保修")["state"], "done")
        st = self.store.state(self.ws, None)
        self.assertEqual([q["q"] for q in st["qas"]], ["保修期多久？"])
        self.assertIn("两年", self.ask("质保期有多久？")["text"])
        self.assertEqual(self.ask("如何申请退款？")["kind"], "outside")
        self.assertEqual(self.submit("index", kind="current", scope="退款")["state"], "done")
        self.assertIn("自助服务中心", self.ask("如何申请退费？")["text"])
        self.assertEqual(self.submit("index", kind="paste", text="", scope="退款")["state"], "failed")
        self.assertEqual(self.store.state(self.ws, None)["version"], 4)
        self.assertTrue(self.store.state(self.ws, 2)["history"][0]["result"]["refs"])

    def test_uploads_and_original_lines(self):
        raw = "手册\n\n问：退款从哪里提交？\n答：退款请到客户中心提交。".encode("gb18030")
        self.assertEqual(
            self.submit("index", kind="txt", name="测试.txt", data=base64.b64encode(raw).decode(), scope="退款")[
                "state"
            ],
            "done",
        )
        st = self.store.state(self.ws, None)
        self.assertEqual(st["segments"][st["qas"][0]["source"] - 1]["location"], "第 4 行")
        self.assertEqual(
            self.submit(
                "index",
                kind="pdf",
                name="样例.pdf",
                data=base64.b64encode(SAMPLE.read_bytes()).decode(),
                scope="授权",
            )["state"],
            "done",
        )
        self.assertEqual(
            self.submit("index", kind="pdf", name="损坏.pdf", data="YWFh", scope="全部")["state"],
            "failed",
        )

    def test_no_key_is_browse_only_and_sample_requires_explicit_build(self):
        with patch.multiple(model, URL="https://api.openai.com/v1", KEY=""):
            state = self.store.state(self.ws, None)
            self.assertTrue(state["configurationError"])
            self.assertTrue(state["isSample"] and state["needsRebuild"])
            self.assertEqual(state["qas"], [])
            self.assertEqual(state["segments"], [])  # PDF is available, no published evidence yet.
            for action, body in (("index", dict(kind="example")), ("ask", dict(question="退款？"))):
                with self.assertRaises(Problem) as err:
                    self.submit(action, **body)
                self.assertEqual(err.exception.status, 503)
            self.text.assert_not_called()
            self.vectors.assert_not_called()
        with self.assertRaises(Problem) as err:
            self.ask("退款？")
        self.assertEqual(err.exception.status, 409)
        for kind in ("sample", "museum", "current"):
            with self.assertRaises(Problem) as err:
                self.submit("index", kind=kind, scope="全部")
            self.assertEqual(err.exception.status, 400)
        self.assertEqual(self.store.state(self.ws, None)["latestTask"], None)
        self.submit("index", kind="paste", text="问：如何退款？\n答：请在门店申请退款。", scope="退款")
        with self.assertRaises(Problem) as err:
            self.store.submit(self.ws, "ask", dict(task="sample-question", version=1, question="退款？"))
        self.assertEqual(err.exception.status, 409)
        self.assertEqual(self.store.state(self.ws, 2)["history"], [])

    def test_old_versions_keep_history_and_can_rebuild_from_raw(self):
        self.submit("index", kind="paste", text="问：如何退款？\n答：请在门店申请退款。", scope="退款")
        before = self.ask("退款？")
        with self.store.db() as db:
            db.execute("DELETE FROM indexes WHERE ws=? AND ver=2", (self.ws,))
        old = self.store.state(self.ws, None)
        self.assertEqual(old["history"][-1]["result"], before)
        self.assertTrue(old["needsRebuild"])
        with self.assertRaises(Problem) as err:
            self.ask("退款？")
        self.assertEqual(err.exception.status, 409)
        self.assertEqual(self.submit("index", kind="current", scope="退款")["state"], "done")
        self.assertEqual(self.store.state(self.ws, 2)["history"], old["history"])
        self.assertFalse(self.store.state(self.ws, None)["needsRebuild"])
        with patch.object(model, "EMBED", "changed"):
            self.assertTrue(self.store.state(self.ws, None)["needsRebuild"])
            with self.assertRaises(Problem):
                self.ask("退款？")

    def test_retired_demo_versions_do_not_block_uploads(self):
        with self.store.db() as db:
            db.execute("INSERT INTO books SELECT ws,2,name,scope,segments,qas FROM books WHERE ws=?", (self.ws,))
            db.execute("INSERT INTO indexes VALUES(?,2,?,?)", (self.ws, '["replay:museum-v1","fixture"]', "[]"))
        self.assertEqual(self.store.state(self.ws, None)["active"], 1)
        with self.assertRaises(Problem):
            self.store.state(self.ws, 2)
        self.assertEqual(self.submit("index", kind="paste", text="退款请到门店申请。", scope="退款")["state"], "done")
        self.assertEqual([b["ver"] for b in self.store.state(self.ws, None)["versions"]], [3, 1])

    def test_legacy_sample_button_and_same_named_upload_are_distinct(self):
        scope = "退款"
        upload = dict(kind="pdf", name=SAMPLE.name, data=base64.b64encode(SAMPLE.read_bytes()).decode(), scope=scope)
        self.submit("index", **upload)
        self.submit("index", **upload)
        with self.store.db() as db:
            db.execute("DROP TABLE legacy_samples")
            legacy = dict(task="test-task-1", version=1, kind="sample", scope=scope)
            digest = hashlib.sha256(json.dumps(legacy, sort_keys=True).encode()).hexdigest()
            db.execute("UPDATE tasks SET digest=? WHERE ws=? AND task=?", (digest, self.ws, legacy["task"]))
            storage.mark_legacy_samples(db, SAMPLE.name)
        self.assertTrue(self.store.state(self.ws, 2)["isSample"])
        self.assertFalse(self.store.state(self.ws, 3)["isSample"])

    def test_workspace_limits_and_retries(self):
        self.assertEqual(self.submit("index", kind="example")["state"], "done")
        self.store.limits["ask"] = 1
        req = {"task": "stable-task", "version": 2, "question": "标准套餐的授权有效期有多久？"}
        with ThreadPoolExecutor(max_workers=2) as pool:
            result = list(pool.map(lambda _: self.store.submit(self.ws, "ask", req), range(2)))
        self.assertEqual(result, ["stable-task", "stable-task"])
        self.store.pool.shutdown()
        self.assertEqual(len(self.store.state(self.ws, None)["history"]), 1)
        for code, changes in [(409, {"question": "不同问题"}), (429, {"task": "another-task"})]:
            with self.assertRaises(Problem) as err:
                self.store.submit(self.ws, "ask", {**req, **changes})
            self.assertEqual(err.exception.status, code)
        other = self.store.space(None)
        self.assertEqual(self.store.state(other, None)["history"], [])
        self.store.readonly = True
        with self.assertRaises(Problem) as err:
            self.store.submit(other, "ask", req)
        self.assertEqual(err.exception.status, 403)

    def test_model_cannot_invent_reference(self):
        import pipeline

        with self.assertRaises(ValueError):
            pipeline.check_refs([{"source": 999, "quote": "原文"}], {1: ["原文"]})
        with self.assertRaises(ValueError):
            pipeline.check_refs([{"source": 1, "quote": "凭空添加的数字"}], {1: ["原文"]})

    def test_model_wire_format_and_cited_answer(self):
        from contracts import DEFINITIONS

        def local_provider(request, timeout):
            body = json.loads(request.data)
            if request.full_url.endswith("/embeddings"):
                return io.BytesIO(
                    json.dumps(
                        {
                            "data": [
                                {"index": i, "embedding": v}
                                for i, v in enumerate(replay.embeddings(body["input"]))
                            ]
                        }
                    ).encode()
                )
            payload = json.loads(body["messages"][1]["content"])
            kind = next(
                k
                for k, v in DEFINITIONS.items()
                if body["messages"][0]["content"].startswith(v["instructions"])
            )
            result = replay.chat(kind, payload)
            return io.BytesIO(
                json.dumps({"choices": [{"message": {"content": json.dumps(result)}}]}).encode()
            )

        with patch.multiple(
            model, chat=self.real_chat, embeddings=self.real_embeddings
        ), patch("model.open_request", side_effect=local_provider) as upstream:
            result = self.submit(
                "index", kind="paste", text=replay.FILE.read_text(encoding="utf-8"), scope="只整理展品借出"
            )
            self.assertEqual(result["state"], "done", result)
            self.assertIn("照片", self.ask("EX-17 需要什么附件？")["text"])
            self.assertGreater(upstream.call_count, 2)

    def test_unlisted_fact_in_raw_segments(self):
        lines = [f"问：配件 A{i} 的型号是什么？\n答：配件 A{i} 的型号为 B{i}。" for i in range(62)]
        lines.append("问：蓝莓版保修多久？\n答：蓝莓版的质保期为三年。")
        self.assertEqual(
            self.submit("index", kind="paste", text="\n".join(lines), scope="全部")["state"], "done"
        )
        self.assertFalse(any("蓝莓" in q["q"] for q in self.store.state(self.ws, None)["qas"]))
        self.assertEqual(self.ask("蓝莓版质保期有多久？")["text"], "蓝莓版的质保期为三年。")
