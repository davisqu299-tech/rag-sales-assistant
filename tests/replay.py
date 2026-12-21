"""Deterministic provider fixtures for the automated contract tests."""
from pathlib import Path
import re

from model import ProviderError

FILE = Path(__file__).with_name("展品借出手册.txt")
NAME = "博物馆脱敏回放"
URL = "replay:museum-v1"
EMBED = "museum-fixture-v1"
SCOPE = "只整理展品借出，不收录编目和展厅照明。"
FACTS = [
    ("藏品出库须提前五个工作日办理手续。", "展品借出要提前多久办理？", r"提前|运走|时间|出库|放行|几天"),
    ("馆内借用由保管员确认；外馆借用须经馆长批准。", "外馆借用由谁批准？", r"批准|审批|外馆|馆内|确认"),
    ("借出交接单须由借用方和保管员共同签署。", "借出交接由谁签字？", r"交接|签字|签署"),
    ("编号 EX-17 的借用申请须附状态照片。", "EX-17 需要什么附件？", r"EX-17|照片|附件"),
]


def embeddings(texts):
    # Stable fixture coordinates exercise the retrieval code, not a learned embedding.
    result = []
    for t in texts:
        values = [1.0 if re.search(pattern, t, re.I) else 0.0 for _, _, pattern in FACTS] + [0.1]
        length = sum(x * x for x in values) ** 0.5
        result.append([x / length for x in values])
    return result


def chat(kind, p):
    if kind == "outline":
        return {"topics": ["藏品编目", "展品借出", "展厅照明"]}
    if kind == "scope":
        if (p["clarification"] or p["goal"]).strip("。 ") not in (
            SCOPE.strip("。"),
            "展品借出",
            "只整理展品借出",
            "只要展品借出",
        ):
            return {"include": "", "exclude": "", "clarify": "这份回放示范展品借出。你希望整理展品借出吗？请写明主题。"}
        return {"include": "展品借出手续、审批、交接与附件", "exclude": "藏品编目、展厅照明", "clarify": ""}
    if kind == "evidence":
        return {
            "items": [
                {"source": s["source"], "quote": s["quote"]} for s in p["segments"] if s["title"] == "展品借出"
            ]
        }
    if kind == "qa":
        result = []
        for fact, q, _ in FACTS[:3]:  # EX-17 is intentionally only in the raw evidence.
            refs = [r for r in p["evidence"] if r["quote"] in fact]
            if refs:
                result.append(dict(q=q, answer="".join(r["quote"] for r in refs), refs=refs))
        return {"items": result}
    if kind == "understand":
        q = p["question"]
        if p["pending"] and len(q) < 10:
            q = p["pending"] + " 借用方：" + q
        return {"query": q, "outside": bool(re.search("照明|照度|编目|灯光", q))}
    if kind == "rewrite":
        return {"query": p["query"] + " 出库办理与批准放行日期"}
    if kind == "assess":
        q = p["query"]
        refs = []
        for fact, _, pattern in FACTS:
            if re.search(pattern, q, re.I):
                refs.extend(r for r in p["evidence"] if r["quote"] in fact)
        if re.search("批准|审批", q) and not re.search("馆内|外馆", q):
            return dict(kind="clarify", refs=[], gap="借用方是馆内还是外馆？")
        if "借用方：" in q or re.search("外馆|馆内", q):
            target = "外馆" if "外馆" in q else "馆内"
            refs = [r for r in refs if target in r["quote"]]
        partial = re.search("运走|放行|一定|保证", q)
        if refs:
            return dict(
                kind="partial" if partial else "answer",
                refs=refs,
                gap="资料只规定提前办理时间，没有承诺实际放行日。" if partial else "",
            )
        return dict(kind="missing", refs=[], gap="这份脱敏样例未提供该项依据。")
    if kind == "answer":
        return {"claims": [{"text": r["quote"], "refs": [r]} for r in p["evidence"]]}
    raise ProviderError("rejected", "此步骤没有对应的脱敏回放。")
