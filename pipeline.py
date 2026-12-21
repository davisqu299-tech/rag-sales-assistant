"""Build a scoped evidence library, then answer against its published version."""
import re

import evidence_rules
from knowledge import MATERIAL
import retrieval
from steps import NeedClarification, encode


def batches(rows, limit=7000):
    batch, size = [], 0
    for row in rows:
        n = len(encode(row))
        if batch and size + n > limit:
            yield batch
            batch, size = [], 0
        batch.append(row)
        size += n
    if batch:
        yield batch


def ref_map(refs):
    result = {}
    for ref in refs:
        result.setdefault(ref["source"], []).append(ref["quote"])
    return result


def extends_evidence(previous, current):
    """A repeated or shortened quotation is not new support for a previously open gap."""
    prior = ref_map(previous)
    return any(
        not any(ref["quote"].strip() in quote for quote in prior.get(ref["source"], ()))
        for ref in current
    )


def check_refs(refs, allowed, required=True):
    if required and not refs:
        raise ValueError("缺少引用。")
    for ref in refs:
        if not ref["quote"].strip() or not any(ref["quote"] in s for s in allowed.get(ref["source"], [])):
            raise ValueError("引文与本次提供的原文不符。")


def unique_refs(refs):
    seen = set()
    result = []
    for ref in refs:
        key = (ref["source"], ref["quote"])
        if key not in seen:
            seen.add(key)
            result.append(ref)
    return result


def check_scope(value):
    if not (value["include"].strip() or value["clarify"].strip()):
        raise ValueError("范围为空。")


def build(runner, segments, goal, clarification):
    raw = [
        {"source": s["id"], "quote": s["quote"], "title": s["title"], "question": s["question"]}
        for s in segments
    ]
    topics = list(dict.fromkeys(s["title"] for s in raw if s["title"]))
    if not topics or len(encode(topics)) > 4000 or any(not s["title"] for s in raw):
        topics = []
        for i, batch in enumerate(batches(raw)):
            out = runner.text(f"outline.{i}", "outline", {"goal": goal, "segments": batch})
            topics.extend(t.strip()[:120] for t in out["topics"] if t.strip())
        topics = list(dict.fromkeys(topics))
    scope = runner.text(
        "scope.confirmed" if clarification else "scope",
        "scope",
        {"goal": goal, "topics": topics, "clarification": clarification},
        check_scope,
    )
    if scope["clarify"].strip():
        if clarification:
            raise ValueError("补充后的范围仍不明确，请用明确主题重新建库。")
        raise NeedClarification(scope["clarify"])

    original = {s["id"]: s for s in segments}
    groups = {}
    last = None
    for s in segments:
        label = (s["page"], s.get("title", ""))
        if label != last:
            group = s["id"]
            last = label
        groups[s["id"]] = group if label[1] else None
    selected = []
    for i, batch in enumerate(batches(raw)):
        allowed = ref_map(batch)
        result = runner.text(
            f"evidence.{i}",
            "evidence",
            {"scope": scope, "segments": batch},
            lambda v: check_refs(v["items"], allowed, False),
        )
        originals = {s["source"]: s["quote"] for s in batch}
        trimmed = [
            {"original": originals[r["source"]], "quote": r["quote"]}
            for r in result["items"]
            if r["quote"] != originals[r["source"]]
        ]
        if (
            trimmed
            and not runner.text(f"excerpt.{i}", "excerpt", dict(scope=scope, pairs=trimmed))["supported"]
        ):
            raise ValueError("摘录缺少原句条件或超出范围，已保留旧版本。")
        selected.extend(result["items"])
    evidence = []
    for ref in unique_refs(selected):
        s = original[ref["source"]]
        evidence.append(
            dict(
                id=len(evidence) + 1,
                original=s["id"],
                group=groups[s["id"]],
                quote=ref["quote"],
                title="",
                question="",
                page=s["page"],
                line=s["line"],
                location=s["location"],
            )
        )
    if not evidence:
        raise ValueError("当前范围没有可核对的原文，已保留旧版本。")

    qas, seen = [], set()
    refs = [{"source": s["id"], "quote": s["quote"]} for s in evidence]
    for i, batch in enumerate(batches(refs)):
        allowed = ref_map(batch)

        def check_qas(result):
            for item in result["items"]:
                if not item["q"].strip() or not item["answer"].strip():
                    raise ValueError("问答为空。")
                check_refs(item["refs"], allowed)

        result = runner.text(f"qa.{i}", "qa", {"scope": scope, "evidence": batch}, check_qas)
        for item in result["items"]:
            key = (item["q"].strip(), tuple(r["quote"] for r in item["refs"]))
            if key in seen or len(qas) >= 60:
                continue
            seen.add(key)
            quotes = list(dict.fromkeys(s for r in item["refs"] for s in allowed[r["source"]]))
            answer = "\n".join(quotes)
            qas.append(dict(q=key[0], answer=answer, source=item["refs"][0]["source"], refs=item["refs"]))
    docs = retrieval.documents(evidence, qas)
    for doc, vec in zip(docs, runner.vectors("embed.book", [d["text"] for d in docs]), strict=True):
        doc["vec"] = vec
    return scope, evidence, qas, docs


def outcome(kind, text, refs=(), pending="", **fields):
    return dict(kind=kind, text=text, refs=list(refs), pending=pending, **fields)


def scope_boundary(scope):
    return "这个问题超出当前知识范围，无法根据本库确认。当前范围为「" + scope["include"].rstrip("。") + "」。"


def clarification_only(text, fallback):
    """Keep explicit requests, dropping extra uncited diagnosis or assurances."""
    requests = []
    for sentence in re.split(r"(?<=[。！？!?])|\n", text):
        sentence = sentence.strip()
        if sentence.endswith(("？", "?")) or sentence.startswith(("请", "麻烦", "能否", "请问")):
            requests.append(sentence)
    return "".join(requests) or fallback


def question(runner, question_text, scope, segments, docs, history):
    if MATERIAL.search(question_text):
        return outcome("outside", "物料搜索超出本库范围。当前范围为「" + scope["include"] + "」。"), None
    previous = history[-1]["result"] if history else {}
    turns = history[-3:] if previous.get("pending") or len(question_text) < 24 else []
    recent = [{"question": h["question"], "answer": h["result"]["text"][:500]} for h in turns]
    base = runner.text(
        "understand",
        "understand",
        dict(question=question_text, scope=scope, recent=recent, pending=previous.get("pending", "")),
    )
    query, aspects = retrieval.split_query(base["query"])
    if not query:
        raise ValueError("提问理解未返回检索句。")
    if base["outside"]:
        return outcome("outside", scope_boundary(scope)), None

    by_id = {s["id"]: s for s in segments}
    original_query = query
    pending = previous.get("pending", "")
    request = question_text if query == question_text else f"{question_text}\n检索意图：{original_query}"
    if pending:
        request = f"待补问题：{pending}\n本轮：{request}"
    retained = []
    matched = retrieval.matching_aliases(question_text, docs)
    dimension = len(docs[0]["vec"]) if docs and "vec" in docs[0] else None
    first_partial = None
    seen_sources = set()
    review = {}
    vector = None
    for attempt in range(2):
        if not attempt or query != original_query:
            vector = runner.vectors(f"embed.ask.{attempt}", [query], dimension)[0]
        if not attempt:
            question_vector = vector
        ranked = retrieval.rank(query, vector, docs, original=question_text, pending=pending)
        checks = {}
        promoted = list(dict.fromkeys([*review, *matched])) if attempt else ()
        ids = retrieval.context_ids(ranked, segments, query=query, original=question_text, retained=retained,
                                    aspects=aspects, previous_query=original_query if query != original_query else "",
                                    aliases=promoted, protected=matched, checks=checks)
        if attempt and not review and seen_sources.issuperset(ids):
            # No new evidence. Keep the already validated first assessment.
            break
        seen_sources.update(ids)
        refs = [{"source": i, "quote": by_id[i]["quote"]} for i in ids]

        def check_decision(value):
            kind = value["kind"]
            # An unsupported partial can only supply a search hint, never
            # an answer. Nonempty citations must still pass exact validation.
            check_refs(value["refs"], ref_map(refs), kind in ("answer", "conflict"))
            if kind in ("clarify", "partial", "conflict") and not value["gap"].strip():
                raise ValueError("缺少澄清条件或资料缺口。")
            if kind == "conflict" and len(unique_refs(value["refs"])) < 2:
                raise ValueError("冲突需要两条不同的依据。")

        assessment = request
        if aspects:
            assessment += "\n逐项核对下列检索线索是否满足访客原问，不把线索当作事实或新增要求。\n" + "\n".join(aspects)
        if first_partial:
            assessment += (
                "\n上轮未解决的问题：" + first_partial["gap"].strip()
                + "\n只有新增的具体引文能填补该缺口时才能判为完整可答，否则保留仍适用的条件与缺口。"
            )
        if review:
            # A different task from running the same search twice: explicitly
            # check the overlooked conditions, even if already in the window.
            focus = "、".join(f"段{n}的{label}" for n, label in review.items() if n in ids)
            assessment += f"\n请复核{focus}与本题是否相关。仅在适用时引用，缺条件时保留澄清。"
        decision = runner.text(
            f"assess.{attempt}",
            "assess",
            dict(query=assessment, scope=scope, evidence=refs),
            check_decision,
        )
        kind, gap = decision["kind"], decision["gap"].strip()
        if kind == "answer" and gap:
            # An explicit unresolved part must not bypass the existing retry.
            kind = "partial"
            decision = dict(decision, kind=kind)
        hint = gap
        if kind == "partial" and not decision["refs"]:
            kind, gap = "missing", ""
        if first_partial and (
            kind == "missing" or
            (kind == "answer" and not extends_evidence(first_partial["refs"], decision["refs"]))
        ):
            decision = first_partial
            kind, gap = decision["kind"], decision["gap"].strip()
        if attempt:
            break
        retained = list(dict.fromkeys(r["source"] for r in decision["refs"]))[:4]
        if kind in ("answer", "clarify") and retained:
            cited = {r["source"] for r in decision["refs"]}
            overlooked = [src for src in checks if src not in cited][:2]
            if overlooked:
                # Reuse the original embedding. Never convert a pure question
                # or an out-of-scope request into a search for supporting text.
                review = {src: checks[src] for src in overlooked}
                continue
        if kind not in ("missing", "partial"):
            break
        if kind == "partial":
            first_partial = decision
        rewrite = runner.text("rewrite", "rewrite", dict(query=request, gap=hint))["query"].strip()
        # Empty is the contract's stop signal (e.g. private records). A
        # nonempty paraphrase can still rescue a displaced matching alias.
        if not retrieval.words(rewrite):
            break
        if retrieval.words(rewrite) == retrieval.words(query):
            if all(src in ids for src in matched):
                break
            rewrite = query  # promote the displaced alias with the existing vector
        query = rewrite
    approved = unique_refs(decision["refs"])
    ids = list(dict.fromkeys(r["source"] for r in approved))
    if kind in ("clarify", "missing", "outside"):
        if kind == "outside":
            fallback = scope_boundary(scope)
        elif kind == "clarify":
            fallback = "请补充本题涉及的具体对象、使用条件或现场记录，以便核对适用条款。"
        else:
            fallback = "当前资料中没有找到足够依据。"
        text = gap or fallback
        if approved and gap:
            claim = dict(text=gap, refs=approved)
            if not runner.text(f"verify.{kind}", "verify", dict(claims=[claim]))["supported"]:
                # A request can stand on its own. Never display unsupported diagnostic advice.
                text = clarification_only(gap, fallback) if kind == "clarify" else fallback
                ids = []
        elif kind == "clarify":
            text = clarification_only(gap, fallback)
        elif not gap:
            ids = []
        return outcome(kind, text, ids, original_query if kind == "clarify" else ""), question_vector
    if kind == "conflict":
        return outcome(kind, "条款之间存在冲突。" + gap + "\n" + "\n".join(r["quote"] for r in approved), ids), question_vector

    def check_answer(value):
        if not value["claims"]:
            raise ValueError("缺少带引用的结论。")
        for claim in value["claims"]:
            if not claim["text"].strip():
                raise ValueError("结论为空。")
            check_refs(claim["refs"], ref_map(approved))
            if not evidence_rules.dates_supported(question_text, claim, segments):
                raise ValueError("日期结论缺少适用区间的原表引用，未发布该回答。")

    claims = runner.text(
        "answer", "answer", dict(query=request, kind=kind, evidence=approved, gap=gap), check_answer
    )["claims"]
    paraphrases = [c for c in claims if not all(
        c["text"] == r["quote"] == by_id[r["source"]]["quote"] for r in c["refs"]
    )]
    if paraphrases and not runner.text("verify", "verify", dict(claims=paraphrases))["supported"]:
        raise ValueError("生成的结论未通过证据审查，未发布该回答。")
    text = "\n".join(c["text"] for c in claims)
    if kind == "partial":
        text += "\n资料缺口：" + gap
    ids = list(dict.fromkeys(r["source"] for c in claims for r in c["refs"]))
    return outcome(kind, text, ids, claims=claims), question_vector
