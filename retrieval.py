"""Small version-local BM25 and dense retrieval over evidence and QA aliases."""
from collections import Counter
from datetime import date
import math
import re
import unicodedata

import evidence_rules


def words(text):
    out = []
    for part in re.findall(
        r"[a-z0-9]+(?:[-_.][a-z0-9]+)*|[\u3400-\u9fff]+", unicodedata.normalize("NFKC", text).lower()
    ):
        if part.isascii() or len(part) == 1:
            out.append(part)
        else:
            out.extend(part[i : i + 2] for i in range(len(part) - 1))
    return out


def split_query(value):
    """Keep one embedding input. Extra lexical searches are optional and bounded."""
    lines = re.split(r"\r?\n[ \t]*-[ \t]+", value.strip())
    query = lines[0].strip()
    distinct = []
    seen = {tuple(words(query))}
    for line in lines[1:]:
        text = line.strip()[:90]
        key = tuple(words(text))
        if key and key not in seen:
            seen.add(key)
            distinct.append(text)
        if len(distinct) == 3:
            break
    return query, distinct


def dot(a, b):
    if len(a) != len(b):
        raise ValueError("问句与当前版本的向量维度不同，请使用建库时的模型。")
    return sum(x * y for x, y in zip(a, b))


def qa_sources(qas):
    """Enumerate the same aliases for existing local libraries and new indexes."""
    for qa in qas:
        sources = dict.fromkeys([qa["source"], *(r["source"] for r in qa.get("refs", []))])
        for src in sources:
            yield src, qa["q"]


def documents(segments, qas):
    rows = [
        dict(source=s["id"], text=s["quote"], alias=False, tokens=words(s["quote"])) for s in segments
    ]
    # Answer text is metadata for follow-up deduplication, never a searchable passage.
    for qa in qas:
        for src, q in qa_sources([qa]):
            rows.append(dict(source=src, text=q, alias=True, tokens=words(q), answer=qa.get("answer", "")))
    return rows


def bm25(query, docs):
    terms = set(words(query))
    freqs = [Counter(d["tokens"]) for d in docs]
    df = Counter(term for counts in freqs for term in terms.intersection(counts))
    avg = sum(len(d["tokens"]) for d in docs) / max(1, len(docs)) or 1
    scores = []
    for doc, counts in zip(docs, freqs):
        length = len(doc["tokens"])
        k = 1.2 * (0.25 + 0.75 * length / avg)
        score = 0
        for t in sorted(terms.intersection(counts)):
            idf = math.log1p((len(docs) - df[t] + 0.5) / (df[t] + 0.5))
            score += idf * counts[t] * 2.2 / (counts[t] + k)
        scores.append(score)
    return scores


def source_order(docs, scores, limit):
    best = {}
    for doc, score in zip(docs, scores):
        if score > 0:
            src = doc["source"]
            best[src] = max(score, best.get(src, 0))
    return sorted(best, key=best.get, reverse=True)[:limit]


def fuse(rankings, limit=8):
    combined = Counter()
    for ranking in rankings:
        for place, src in enumerate(ranking, 1):
            combined[src] += 1 / (60 + place)
    return [src for src, _ in combined.most_common(limit)]


def rank(query, vector, docs, *, original="", pending=""):
    queries = list(dict.fromkeys(q for q in (original, query) if q))
    limit = 20 if len(queries) == 1 and vector is not None else 8
    lexical = [source_order(docs, bm25(q, docs), limit) for q in queries]
    if pending and original:
        lexical.append(source_order(docs, bm25(pending + " " + original, docs), 8))
    ranked = fuse(lexical, limit)
    if vector is None:
        return ranked[:8]
    dense = source_order(docs, [dot(vector, d["vec"]) for d in docs], 20)
    return fuse([dense, ranked])


def table_definition(query, lead, segments, chosen):
    """Find a named option's table entry, even if it is far from the prose."""
    options = set(re.findall(r"--[\w-]+", query))
    names = set(re.findall(r"(?:关键字参数|keyword argument)\s+[‘'`]?([a-zA-Z_]\w*)", lead["quote"], re.I))
    if not options and not names:
        return None
    candidates = {}
    for row in segments:
        if row["id"] in chosen:
            continue
        # Both the normalized HTML row and the importer's header + row
        # put the option name in the first column of the final line.
        line = row["quote"].splitlines()[-1]
        cols = re.split(r"[|\t]", line)
        if len(cols) < 2:
            continue
        field = re.split(r"[：:]", cols[0])[-1].strip()
        direct = options.intersection(re.findall(r"--[\w-]+", field))
        if not direct and not (field in names and lead.get("group") == row.get("group")):
            continue
        versioned = bool(re.search(r"\d+\.\d+\+|至少|以上|minimum version|requires?", line, re.I))
        candidates[row["id"]] = (versioned, bool(direct))
    return max(candidates, key=candidates.get, default=None)


def _definition_example(terms, segments):
    """A parameter in a signature can connect a question to a separate usage example."""
    parameters = {t.removesuffix("s") for t in terms if t.isascii() and len(t) >= 5}
    if not parameters:
        return []
    signatures, examples = {}, []
    for s in segments:
        body = s["quote"].removeprefix(str(s.get("group")) + "\n")
        if re.search(r"(?m)^\s*\w+\s*=\s*\w+\.", body):
            examples.append((s, body))
        line = s["quote"].split("\n", 1)[0]
        match = re.search(r"(\w+)\s*\(([^()]*)\)", line)
        if not match:
            continue
        name, args = match.groups()
        shared = parameters.intersection(t.removesuffix("s") for t in words(args))
        if shared:
            signatures.setdefault(name, (s, len(shared)))
    pairs = {}
    for name, (definition, matches) in signatures.items():
        call = re.compile(r"\b" + re.escape(name) + r"\s*\(")
        for example, body in examples:
            distance = abs(definition.get("original", definition["id"]) - example.get("original", example["id"]))
            if not 0 < distance <= 15:
                continue
            if call.search(body):
                pairs[definition["id"], example["id"]] = (matches, -distance)
    return list(max(pairs, key=pairs.get, default=()))


def _format_rules(anchors, segments):
    """Complete the read/write pair and follow a shared reference to a conversion rule."""
    writers = [s for s in anchors if s.get("group") and re.search(r"\bwriter\b|写入器", s["quote"], re.I)]
    groups = {s["group"] for s in writers}
    if not groups:
        return []
    readers = [s for s in segments if s.get("group") in groups and re.search(r"\breader\b|读取器", s["quote"], re.I)]
    selected = {s["id"] for s in anchors}
    constants = re.compile(r"\b[A-Z][A-Z0-9]+_[A-Z0-9_]+\b")
    referenced = set()
    for writer in writers:
        for reader in readers:
            if reader["group"] != writer["group"] or reader["id"] == writer["id"]:
                continue
            text = reader["quote"].removeprefix(str(reader["group"]) + "\n")
            referenced.update(set(constants.findall(text)) & set(constants.findall(writer["quote"])))
    rules = [s["id"] for s in segments if referenced.intersection(constants.findall(s["quote"]))
             and re.search(r"转换为|强制转换|convert(?:s|ed)?\b", s["quote"], re.I)]
    return rules[:1] + [s["id"] for s in readers if s["id"] not in selected][:1]


def linked_evidence(query, terms, anchors, segments):
    """Find explicitly related definitions within this version's approved evidence."""
    links = []
    if re.search(r"保留|留.{0,3}备份|留存|\b(?:keep|preserve|retain|without removing)\b", query, re.I):
        # Cross-reference a named operation, rather than expanding to every
        # mention of a backup (including operations that delete it).
        for s in segments:
            if not re.search(r"不(?:会)?(?:删除|移除)|\b(?:do|does|will) not (?:remove|delete|drop)\b", s["quote"], re.I):
                continue
            title = s["quote"].split("\n", 1)[0].split(" / ")[-1]
            name = re.match(r"([a-zA-Z][\w-]+)\s*(?:\[|<|\()", title)
            if name and any(name[1].lower() in words(a["quote"]) for a in anchors):
                links.append(s["id"])
                break
    if re.search(r"探测|猜|推断|从头|\b(?:guess|detect|rewind|infer)\b", query, re.I):
        links.extend(_definition_example(terms, segments))
    if re.search(r"区分|辨别|读回|\b(?:distinguish|roundtrip|decode)\b", query, re.I):
        links.extend(_format_rules(anchors, segments))
    readable = re.compile(r"只读|可读|\b(?:readable|read[- ]only)\b", re.I)
    if readable.search(query):
        # A file-like return value and an input path may share the word "file".
        # Prefer the capability statement, then the definition in its own section.
        types = set(re.findall(r"[\u3400-\u9fff]{2}(?=型?对象)", query))
        file_object = re.compile(r"\bfile(?:-like)? object\b|文件型?对象", re.I)
        if file_object.search(query):
            types.update(("文件", "file"))
        if types:
            related = [s for s in segments if ("file" in types and file_object.search(s["quote"]))
                       or any(t + "型对象" in s["quote"] or t + "对象" in s["quote"] for t in types)]
            for s in related:
                if readable.search(s["quote"]):
                    links.append(s["id"])
                    if s.get("group"):
                        links.append(next(r["id"] for r in related if r.get("group") == s["group"]))
                    break
    return list(dict.fromkeys(links))


_ELIGIBILITY = re.compile(
    r"\b(?:subject to|selected \w+ only|only available|available only|valid only|"
    r"limited to|var(?:y|ies) by)\b|仅限|僅限|仅适用|只适用|因.{1,8}而异", re.I
)
_LIMIT = re.compile(r"\b(?:not allowed|not permitted|prohibited|unless|must|need to)\b|"
                    r"不得|不可|禁止|须经|須經|除非|必须", re.I)

# A small vocabulary for cross-section references. The right side identifies
# evidence to read, never a conclusion. Fold only for matching, not citation.
_FOLD = str.maketrans("證書圖館還續轉讓與應機動攝離線贈禮領備載帳號務條開關給張門憑員單網無幾",
                      "证书图馆还续转让与应机动摄离线赠礼领备载帐号务条开关给张门凭员单网无几")
_RELATED = (
    (r"^(?=.*(?:证|卡|账户|账号|会员|门票|通行|\b(?:card|pass|account)\b)).*(?:共用|借给|转借|借用|共享|\bshar(?:e|ing)\b)",
     r"(?:证|卡|账号|账户|会员|通行|门票|凭证).{0,20}(?:借予|转让|转借|本人|共用)|\bnon[- ]transferable\b"),
    (r"单反|微单|相机|摄影器材|\b(?:dslr|mirrorless|camera)\b",
     r"摄影器材|相机设备|\b(?:camera|photographic) equipment\b"),
    (r"离线|断网|没网|无网络|\boffline\b",
     r"离线|无网络|\boffline\b"),
    (r"登机箱|拉杆箱|旅行箱|\bsuitcases?\b",
     r"行李|\bluggage\b"),
    (r"手机|移动端|\bmobile\b", r"流动应用程式|移动应用|手机应用|\bmobile app\b"),
    (r"赠送|送我的|别人送|\bgifts?\b", r"礼物|赠品|赠礼"),
    (r"几件|算.{0,3}件|\bcount as\b", r"\d+\s*[^+\n]{1,24}\+\s*\d+\s*[^=\n]{1,24}="),
)


def _word_shape(token):
    # Prose variants only. Preserve option names, versions and identifiers
    # for exact BM25 and table lookup.
    if len(token) < 5 or not re.fullmatch(r"[a-z]+(?:-[a-z]+)*", token):
        return ""
    word = token.replace("-", "")
    if word.endswith("ies"):
        return word[:-3] + "y"
    if word.endswith("s") and not word.endswith(("ss", "is", "us")):
        return word[:-1]
    return word


def _policy_links(intent, tokens, segments, relevant):
    """Recover a specific restriction even when its section title differs."""
    intent = " ".join(intent.lower().translate(_FOLD).split())
    related = [re.compile(target) for trigger, target in _RELATED if re.search(trigger, intent)]
    # Inflections fill vocabulary gaps; don't expand common words already
    # present in the corpus. Hyphenation can vary even within one page.
    prose = re.sub(r"--[\w-]+", " ", intent)
    asked = {t for t in words(prose) if _word_shape(t)}
    if not asked and not related:
        return []
    missing = asked.copy()
    for row_tokens in tokens.values():
        missing.difference_update(row_tokens)
        if not missing:
            break
    forms = {_word_shape(t) for t in missing}
    compounds = {t.replace("-", "") for t in asked if "-" in t}
    best, score = [], ()
    for row in segments:
        src = row["id"]
        text = row["quote"]
        limited = bool(_LIMIT.search(text) or _ELIGIBILITY.search(text))
        # Expand an inflection only on a rule, never every mention of a noun.
        variant = limited and any(
            w in compounds or ("-" in w and w.replace("-", "") in asked) or
            (forms and w not in asked and _word_shape(w) in forms
             and not re.search(r"\b" + re.escape(w) + r"\s*=", text, re.I))
            for w in tokens[src])
        folded = text.lower().translate(_FOLD) if related else ""
        concept = any(pattern.search(folded) for pattern in related)
        if variant or concept:
            priority = (limited, concept, variant, len(relevant[src]))
            if priority > score:
                best, score = [src], priority
    return best


def _procedure_links(anchors, segments):
    """Keep successive UI instructions together within one approved section."""
    groups = {}
    for row in anchors:
        group = row.get("group")
        if len(anchors) >= 8 and group != anchors[0].get("group"):
            continue
        if group and re.search(r"选项卡|单击|复选框|轻点|打开或关闭", row["quote"]):
            groups.setdefault(group, []).append(row.get("original", row["id"]))
    if not groups:
        return []
    selected = {row["id"] for row in anchors}
    links = []
    for row in segments:
        positions = groups.get(row.get("group"))
        if not positions or row["id"] in selected:
            continue
        body = row["quote"].removeprefix(str(row["group"]) + "\n")
        if not re.search(r"选项卡|单击|复选框|检查框|轻点|当你关闭", body):
            continue
        distance = min(abs(pos - row.get("original", row["id"])) for pos in positions)
        if distance in (1, 2) or (distance == 3 and "当你关闭" in body):
            links.append((distance, row["id"]))
    return [src for _, src in sorted(links)[:2]]


_ITEM = re.compile(r"[（(](\d{1,2}|i{1,3}|iv|vi{0,3}|ix|x)[)）]", re.I | re.ASCII)
_STEP = re.compile(r"(?<!\S)(\d{1,2})[.、](?!\d)")
_ROMAN = ("", "i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x")


def _heading(row):
    """A group may be an opaque number. Use only a heading in the approved text."""
    head, sep, _ = row["quote"].partition("\n")
    if sep and row.get("group") and len(head) <= 120 and head.strip():
        return head
    return ""


def _numbered_links(chosen, segments, intent):
    """Keep a split list with its lead-in, in either direction, within one approved section."""
    links = {}
    named = set(words(intent))
    for left, right in zip(segments, segments[1:]):
        group = left.get("group")
        if not group or group != right.get("group"):
            continue
        if right.get("original", right["id"]) != left.get("original", left["id"]) + 1:
            continue
        heading = _heading(left)
        repeated = heading and heading == _heading(right)
        body = left["quote"]
        following = right["quote"].lstrip()
        if repeated:
            body = body.removeprefix(heading + "\n")
            following = following.removeprefix(heading + "\n").lstrip()
        pattern = _ITEM if body.rstrip().endswith((";", "；")) and _ITEM.match(following) else _STEP
        tail = pattern.match(following)
        if not tail:
            continue
        items = pattern.findall(body)
        if not items:
            continue
        a, b = items[-1].lower(), tail[1].lower()
        if a.isdigit() != b.isdigit():
            continue
        if (int(b) - int(a) if a.isdigit() else _ROMAN.index(b) - _ROMAN.index(a)) != 1:
            continue
        first, second = left["id"], right["id"]
        # A run of unrelated numbered alternatives is weaker than an explicit
        # procedure. Require a section match or a leading procedure fragment.
        topic = set(words(heading))
        mentioned = topic and topic <= named
        if pattern is _STEP:
            procedure = re.search(r"\b(?:steps?|instructions?|procedure)\b|步骤|操作流程", body, re.I)
            if not mentioned and not (procedure and first in chosen[:4]):
                continue
        elif not mentioned and chosen[0] not in (first, second):
            continue
        if first in chosen or second in chosen:
            links[first] = "编号条件起始段"
            links[second] = "编号条件续段"
    return links


def _aspect_terms(text):
    # Preserve the original tokens for BM25, including technical identifiers.
    return {_word_shape(t) or t for t in words(text) if len(t) >= 2}


def _dated_updates(intent, segments):
    """Consider the newest explicitly dated section when the request asks for updates."""
    if not re.search(r"近况|最新进展|最近.{0,8}(?:做|忙|动态|更新)|\b(?:latest updates?|recent activities)\b", intent, re.I):
        return []
    dated = {}
    for s in segments:
        stamp = re.match(r"^(\d{4}-\d\d-\d\d)(?:\s|$)", s["quote"])
        if stamp:
            try:
                when = date.fromisoformat(stamp[1])
            except ValueError:
                continue
            dated.setdefault(when, []).append(s["id"])
    return dated[max(dated)][:3] if dated else []


def _aspect_hits(aspects, segments, selected):
    """Cover distinctive terms of each subquestion not already in the window."""
    if not aspects or not segments:
        return []
    groups = {s["id"]: _aspect_terms(_heading(s)) for s in segments}
    terms = {s["id"]: _aspect_terms(s["quote"]) for s in segments}
    df = Counter(t for tokens in terms.values() for t in tokens)
    covered = set().union(*(terms[n] for n in selected))
    total = len(segments)
    best = []
    for aspect in aspects[:3]:
        asked = _aspect_terms(aspect)
        wanted = {t for t in asked if 0 < df[t] <= max(1, total // 2)}
        # Terms scattered across different passages can express a different
        # relation. Prefer an explicit section covering the combination.
        joint = max((len(asked & groups[n]) for n in [*selected, *best]), default=0)
        missing = wanted - covered
        if not wanted:
            continue
        candidates = {}
        for n, tokens in terms.items():
            new = missing & tokens
            match = groups[n] & asked
            strong = len(match) >= max(3, joint + 1) and bool(match & wanted)
            if not new and not strong:
                continue
            # A lone generic word in prose is too weak to move another hit.
            heading = groups[n] & new
            if not strong and not heading and len(wanted & tokens) < 2 and not any(df[t] == 1 and len(t) >= 5 for t in new):
                continue
            candidates[n] = len(match) + math.fsum(
                math.log((total + 1) / df[t]) * (1 + (t in new) + (t in heading))
                for t in tokens & wanted
            )
        if candidates:
            src = max(candidates, key=candidates.get)
            best.append(src)
            covered.update(terms[src])
    return best


_FIELD = re.compile(r"^([\w -]{2,32})[：:]\s*\S")
_ACTION = re.compile(r"^(?:请)?(?:点击|单击|轻点|点按|选择|按下|click\b|tap\b|press\b)\s*[“‘「【\"']", re.I)
_NOTE = re.compile(r"^(?:注意|提醒|提示|警告|note|warning)[：:]", re.I)
_QUOTED = r'[“‘「【"]([^”’」】"\n]{2,32})[”’」】"]'
_MEANING = re.compile(_QUOTED + r"\s*[,，]?\s*(?:表示|指的是|即指|意味着|means\b)", re.I)


def _passage_links(chosen, segments, intent, relevant):
    """Keep tightly related spans together, using approved text and source positions only."""
    anchors = set(chosen)
    groups = {}
    for row in segments:
        if row.get("group") and row.get("line"):
            groups.setdefault((row.get("page"), row["group"]), []).append(row)
    links = {}
    folded = intent.casefold()
    for rows in groups.values():
        hits = [r for r in rows if r["id"] in anchors]
        if not hits:
            continue
        # When the visitor names parallel fields, prefer the definitions to
        # occurrences of the field names in lists and unrelated examples.
        fields = {}
        for r in rows:
            name = _FIELD.match(r["quote"])
            if name and name[1].strip().casefold() in folded:
                fields[r["id"]] = name[1].strip().casefold()
        if len(set(fields.values())) > 1 and anchors.intersection(fields):
            links.update(dict.fromkeys(fields))
            for h in hits:
                if any(v in h["quote"].casefold() for v in fields.values()):
                    links[h["id"]] = None
        # Troubleshooting notes often sit after the control they describe.
        labels = [v for n, v in fields.items() if n in anchors]
        for r in rows:
            text = r["quote"]
            if _NOTE.match(text) and any(v in text.casefold() for v in labels):
                links[r["id"]] = None

        # A quoted state in a rule may be defined separately along with its
        # alternatives. Require an exact label and an explicit definition.
        terms = {t for h in hits if len(relevant[h["id"]]) >= 2
                 for t in re.findall(_QUOTED, h["quote"])}
        for r in rows:
            for label in _MEANING.findall(r["quote"]):
                # A compound state can include a base state. A substring of a
                # label could instead be its negation.
                if label in terms or terms.intersection(re.split(r"\s*[,，、]\s*", label)):
                    links[r["id"]] = None
        procedure = len(hits) >= 3 and any(_ACTION.match(h["quote"]) for h in hits)
        for left, right in zip(rows, rows[1:]):
            if right.get("original", right["id"]) != left.get("original", left["id"]) + 1:
                continue
            a, b = left["id"], right["id"]
            # Don't attach an arbitrary next sentence. Require the same line
            # and a shared subject across the semicolon or parallel clauses.
            if left["line"] == right["line"] and left["quote"].rstrip().endswith((";", "；")):
                shared = set(words(left["quote"])).intersection(words(right["quote"]))
                if (a in anchors and len(shared) >= 2 and len(relevant[a]) >= 2
                        and _FIELD.match(left["quote"]) and not _FIELD.match(right["quote"])):
                    links[a] = links[b] = None
            # A multi-step passage with several independent hits can be
            # missing the short button that starts or completes the action.
            if procedure and b in anchors and _ACTION.match(left["quote"]):
                links[a] = None
        if procedure:
            lines = {h["line"] for h in hits}
            for r in rows:
                if r["line"] in lines and _ACTION.match(r["quote"]):
                    links[r["id"]] = None
    return links


def _retry_field(query, previous_query, segments, relevant):
    """On a gap search, prefer a newly requested field to a passing mention."""
    if not previous_query:
        return []
    previous = previous_query.casefold()
    hints = {t.casefold() for t in re.findall(r"[\w.-]{2,40}", query)
             if t.casefold() not in previous}
    candidates = {}
    for row in segments:
        # Match a complete label, including inline sub-fields in a table.
        labels = re.findall(r"(?:^|(?<=[\n|：:；;]))\s*([\w.-]{2,40})\s*[：:]", row["quote"])
        if any(v.casefold() in hints for v in labels):
            candidates[row["id"]] = len(relevant[row["id"]])
    return [max(candidates, key=candidates.get)] if candidates else []


def context_ids(ranked, segments, *, query="", original="", retained=(), aliases=(), protected=(),
                checks=None, aspects=(), previous_query=""):
    """Reserve room for new hits, supported first-pass claims and an option's adjacent text."""
    by_id = {s["id"]: s for s in segments}
    ordered = list(dict.fromkeys([*retained, *aliases, *ranked]))
    chosen = [src for src in ordered if src in by_id][:8]
    terms = set(words(query))
    tokens = {s["id"]: set(words(s["quote"])) for s in segments}
    relevant = {src: terms & tokens[src] for src in tokens}
    frequency = Counter(t for matches in relevant.values() for t in matches)
    covered = set().union(*(relevant[src] for src in chosen))
    # Recover a specific term that appeared only on the displaced lexical route.
    missing = {t for t in terms - covered if (not t.isascii() or len(t) > 3) and frequency[t] > 0}
    intent = (original + " " + query).strip()
    policy = _policy_links(intent, tokens, segments, relevant)
    support = evidence_rules.supports(intent, segments, relevant)
    if checks is not None:
        checks.update(support)
    recent = _dated_updates(intent, segments)
    if not chosen:
        return list(dict.fromkeys([*support, *policy, *recent, *_aspect_hits(aspects, segments, [])]))[:8]
    definition = table_definition(query, by_id[chosen[0]], segments, chosen)
    extra = [definition] if definition is not None else []
    # An intent such as preserving an original can disappear in a short rewrite.
    primary = [by_id[src] for src in chosen]
    linked = linked_evidence(intent, terms.union(words(original)), primary, segments)
    steps = _procedure_links(primary, segments)
    linked = list(dict.fromkeys(linked + policy + steps))
    extra.extend(src for src in linked if src not in chosen and src != definition)
    protected = set(protected).union(retained, aliases, linked, support)
    spans = _passage_links(chosen, segments, intent, relevant)
    fields = _retry_field(query, previous_query, segments, relevant)
    protected.update(spans)
    protected.update(fields)
    # A requested field already fills the retry's missing-term slot.
    if missing and not any(n not in chosen for n in fields):
        candidates = [s for s in segments if s["id"] not in extra and missing & relevant[s["id"]]]
        if candidates:
            best = max(candidates, key=lambda s: (len(missing & relevant[s["id"]]), len(relevant[s["id"]])))
            extra.append(best["id"])
    # Prioritize examples with concrete parameter values, and explicit exceptions.
    anchors = [by_id[src] for src in extra + chosen if by_id[src].get("group")]
    neighbours = {}
    for s in segments:
        if s["id"] in chosen or s["id"] in extra or not s.get("group"):
            continue
        body = s["quote"].removeprefix(str(s["group"]) + "\n")
        example = re.search(r"\w+\s*=\s*(?:True|False|\d+|['\"])", body)
        constraint = re.search(r"\b(?:True|False|raises?|throws?)\b|抛出|引发", body)
        condition = re.search(r"\b(?:unless|never|otherwise|must|except|not)\b|抛出|引发|否则|除非|必须", body, re.I)
        if not (example or condition):
            continue
        for anchor in anchors:
            if anchor["group"] != s["group"]:
                continue
            distance = abs(s.get("original", s["id"]) - anchor.get("original", anchor["id"]))
            if distance > 3:
                continue
            relevance = math.fsum(1 / frequency[t] for t in relevant[anchor["id"]])
            priority = (anchor["id"] in extra, bool(constraint), bool(example),
                        len(relevant[s["id"]]), relevance, -distance)
            neighbours[s["id"]] = max(neighbours.get(s["id"], ()), priority)
    neighbour = max(neighbours, key=neighbours.get, default=None)
    if neighbour is not None:
        extra.append(neighbour)
    while len(chosen) + len(extra) > 8:
        # Avoid evicting the only hit for a term just to add a neighbouring example.
        counts = Counter(t for src in chosen + extra for t in relevant[src])
        # Leave room for a pair of steps without losing a protected alias.
        start = 4 if len(steps) == 2 and extra[-1] in steps else 6
        drop = None
        for src in reversed(chosen[start:]):
            if src in protected or any(counts[t] == 1 for t in relevant[src]):
                continue
            if _ELIGIBILITY.search(by_id[src]["quote"]):
                # A weak neighbour can't move past a relevant eligibility rule
                # to displace a better hit. Explicit links may use another slot.
                if extra[-1] == neighbour:
                    break
                continue
            drop = src
            break
        if drop is None:
            extra.pop()
        else:
            chosen.remove(drop)
    # Reserve at most three slots for explicit conditions. Protect the leading
    # hits, retained citations, linked definitions and matched QA sources.
    selected = chosen + extra
    if selected:
        # The first clause can itself be a neighbour recovered above.
        continuation = _numbered_links(selected, segments, intent)
        protected.update(continuation)
        support.update(continuation)
        if checks is not None:
            checks.update(continuation)
    # Try to cover all parts without replacing earlier citations or hard constraints.
    # An aspect is a search hint and cannot, by itself, trigger a model retry.
    focus = recent + _aspect_hits(aspects, segments, selected) + list(spans)
    protected.update(focus)
    additions = dict.fromkeys([*support, *fields, *focus])
    for src in [s for s in additions if s not in selected][:3]:
        if len(selected) == 8:
            available = [n for n in selected[3:] if n not in protected and n != definition]
            if not available:
                break
            counts = Counter(t for n in selected + [src] for t in relevant[n])
            def cost(n):
                return (bool(_ELIGIBILITY.search(by_id[n]["quote"])),
                        sum(counts[t] == 1 for t in relevant[n]),
                        len(relevant[n]) if src in focus else 0)

            drop = min(reversed(available), key=cost)
            if src in focus and any(counts[t] == 1 for t in relevant[drop]):
                continue
            selected.remove(drop)
        selected.append(src)
    return selected


def matching_aliases(question, docs):
    aliases = [d for d in docs if d["alias"]]
    scores = bm25(question, aliases)
    return source_order(aliases, scores, 2)


_COUNT = re.compile(r"几个|多少个|几张|多少张|最多|上限")


def _answered_limit(alias, question, answer):
    """Recognize a repeated quantity limit even if another paragraph was cited."""
    if not _COUNT.search(alias) or not _COUNT.search(question):
        return False
    if not re.search(r"(?:最多|上限|限用|至多).{0,10}[\d一二三四五六七八九十]", answer):
        return False
    # Keep distinct conditions such as a region, channel or membership tier.
    def normalize(text):
        return unicodedata.normalize("NFKC", text).replace("优惠码", "折扣码")

    terms = re.sub(r"一个|一笔|每笔|能用|可以用|最多|上限|几个|多少个|几张|多少张", " ", normalize(alias))
    subjects = set(words(terms))
    return len(subjects) >= 2 and subjects <= set(words(normalize(question)))


_BOUND = re.compile(
    r"(?:至少|至多|最多|不低于|不超过|不少于|不得超过|\bat least|\bat most)"
    r"\s*\d+(?:\.\d+)?\s*(?:%|[a-z]+\b|[\u3400-\u9fff]{1,3})", re.I
)


def _answered_bound(item, question, answer):
    """A shared number alone is not enough. Require the same bound, subject and question topic."""
    summary = unicodedata.normalize("NFKC", item.get("answer", "")).lower()
    bounds = list(_BOUND.finditer(summary))
    if len(bounds) != 1 or len(re.findall(r"\d+(?:\.\d+)?", summary)) != 1:
        return False
    text = unicodedata.normalize("NFKC", answer).lower()
    bound = re.sub(r"\s+", "", bounds[0][0])
    if bound not in {re.sub(r"\s+", "", m[0]) for m in _BOUND.finditer(text)}:
        return False
    shared = set(words(item["text"])) & set(words(question))
    # Require a substantive phrase shared by both answers, not just the comparison.
    subject = _BOUND.sub(" ", summary)
    for phrase in re.findall(r"(?=([\u3400-\u9fff]{4}|\b[a-z]{3,} [a-z]{3,}\b))", subject):
        if phrase in text and shared.intersection(words(phrase)):
            return True
    return False


def select_aliases(aliases, history):
    """Use source identity only when one question owns that evidence.

    For a shared source, keep different follow-up actions or conditions.
    Hide all copies of a multi-source question together.
    """
    # A rejected request has no in-scope next action. Both local and indexed
    # suggestions go through this filter, including when no vector is available.
    if history and history[-1]["result"].get("kind") == "outside":
        return []
    by_source = {}
    for item in aliases:
        by_source.setdefault(item["source"], set()).add(item["text"])
    hidden = set()
    for turn in history:
        question = turn["question"]
        hidden.add(question)
        result = turn["result"]
        if result.get("kind") != "answer" and turn is not history[-1]:
            continue
        for source in result["refs"]:
            choices = by_source.get(source, set())
            if len(choices) == 1:
                hidden.update(choices)
            elif choices:
                shared = [(len(set(words(q)) & set(words(question))), q) for q in choices]
                shared.sort(reverse=True)
                if shared[0][0] >= 2 and shared[0][0] > shared[1][0]:
                    hidden.add(shared[0][1])
        if result.get("kind") == "answer":
            asked = set(words(question))
            for item in aliases:
                terms = set(words(item["text"]))
                # New terms may express a different plan, action or restriction.
                if (len(terms) >= 3 and terms <= asked) or _answered_limit(
                    item["text"], question, result.get("text", "")
                ) or _answered_bound(item, question, result.get("text", "")):
                    hidden.add(item["text"])
    return [d for d in aliases if d["text"] not in hidden]


def _title(text):
    # Treat punctuation, spacing and width variants as one recommendation.
    return tuple(words(text)) or (text.strip(),)


def _related(candidates, aliases, history, query_vector, docs):
    """Compare against the whole library, even when few unasked titles remain."""
    titles = {d["text"]: d for d in aliases}
    scores = {q: dot(query_vector, d["vec"]) for q, d in titles.items()}
    mean = math.fsum(scores.values()) / len(scores)
    spread = math.sqrt(math.fsum((v - mean) ** 2 for v in scores.values()) / len(scores))
    # A flat distribution is not a strong semantic signal. Use the same
    # normalized dot products as search, without a model-specific score cutoff.
    margin = max(spread, 0.03)
    question = history[-1]["question"]
    if len(history) > 1:
        question += " " + history[-2]["result"].get("pending", "")
    asked = set(words(question))
    answered = history[-1]["result"].get("kind") == "answer"
    cited = set(history[-1]["result"]["refs"])
    # One common token (e.g. a brand) cannot justify a low-ranked title.
    leaders = sorted(scores, key=scores.get, reverse=True)[:3]
    tokens = {q: {t for t in words(q) if len(t) >= 2} for q in titles}
    counts = Counter(t for terms in tokens.values() for t in terms)
    evidence = {t for d in docs if not d["alias"] and d["source"] in cited for t in d["tokens"]}
    result = []
    for d in candidates:
        score = scores[d["text"]]
        if score <= 0 or (answered and score >= 0.94):
            continue
        topic = tokens[d["text"]]
        shared = topic & asked
        specific = any(counts[t] * 3 <= len(titles) for t in shared)
        # A citation may corroborate an overlap but may not introduce a new topic.
        related = d["source"] in cited or len(shared) >= 2 or (
            specific and len(shared | (topic & evidence)) >= 2
        )
        if (related and score >= mean - 0.5 * margin) or (
            shared and d["text"] in leaders and score >= mean + margin * (0.25 if specific else 0.5)
        ) or (d["text"] == leaders[0] and score >= mean + 1.25 * margin):
            result.append(d)
    return sorted(result, key=lambda d: scores[d["text"]], reverse=True)


def suggestions(docs, history, query_vector=None):
    aliases = [d for d in docs if d["alias"]]
    candidates = select_aliases(aliases, history)
    if not candidates:
        return []
    # The last entry is the current answer. This history belongs to the
    # active workspace and version. Older records may lack suggestions.
    seen = {_title(t["question"]) for t in history}
    for t in history[-4:-1]:
        seen.update(_title(q) for q in t["result"].get("suggestions", []))
    if query_vector and history:
        candidates = _related(candidates, aliases, history, query_vector, docs)
    used_vectors = [d["vec"] for d in aliases if d.get("vec") and _title(d["text"]) in seen]
    used_sources = set()
    result = []
    for d in candidates:
        title = _title(d["text"])
        if title in seen or d["source"] in used_sources:
            continue
        if d.get("vec") and any(dot(d["vec"], v) >= 0.94 for v in used_vectors):
            continue
        result.append(d["text"])
        seen.add(title)
        if d.get("vec"):
            used_vectors.append(d["vec"])
        used_sources.add(d["source"])
        if len(result) == 3:
            break
    return result
