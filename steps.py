"""Durable, validated model calls. A primary dispatch without a receipt is never replayed."""
import hashlib
import json
import time
import model
from contracts import DEFINITIONS, validate


def encode(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


class NeedClarification(Exception):
    pass


class AwaitingText(Exception):
    """A local evaluator must supply the next text response."""


class StepRunner:
    def __init__(self, store, ws, task, provider=model):
        self.store, self.ws, self.task = store, ws, task
        self.provider = store.text_provider if provider is model else provider
        self.embedding_provider = store.embedding_provider if provider is model else provider

    def update(self, step, state, *, value=None, paid=False, rid=""):
        with self.store.db() as db:
            db.execute(
                """UPDATE steps SET state=?,result=?,request_id=CASE WHEN ?='' THEN request_id ELSE ? END,
                       origin=CASE WHEN ?='backup' THEN 'fallback' ELSE origin END
                       WHERE ws=? AND task=? AND step=?""",
                (state, encode(value) if value is not None else None, rid, rid, state, self.ws, self.task, step),
            )
            if paid:
                db.execute("UPDATE tasks SET remote=1 WHERE ws=? AND task=?", (self.ws, self.task))

    def text(self, step, kind, payload, verify=None):
        definition = DEFINITIONS[kind]
        validate(definition["inputSchema"], payload)

        def check(value):
            validate(definition["outputSchema"], value)
            if verify:
                verify(value)
            return value

        return self.call(step, kind, payload, check)

    def vectors(self, prefix, texts, dimension=None):
        # Cache hits are scoped to this workspace and exact model/endpoint/encoding.
        encoder = self.embedding_provider
        model_key = encode([encoder.URL, encoder.EMBED, "unit-v1"])
        if self.store.bge_web:
            model_key = encode([self.store.index_model(), "unit-v1"])
            if self.store.local_vectors: dimension = dimension or 512
        if prefix.startswith("embed.ask.") and getattr(encoder, "QUERY_PREFIX", ""):
            texts = [encoder.QUERY_PREFIX + t for t in texts]
        unique = list(dict.fromkeys(texts))
        keys = {t: hashlib.sha256(t.encode()).hexdigest() for t in unique}
        by_digest = {digest: text for text, digest in keys.items()}
        found = {}
        with self.store.db() as db:
            for start in range(0, len(unique), 200):
                digests = [keys[t] for t in unique[start : start + 200]]
                marks = ",".join("?" for _ in digests)
                rows = db.execute(
                    "SELECT digest,vector FROM embedding_cache WHERE ws=? AND model=? "
                    f"AND digest IN ({marks})",
                    (self.ws, model_key, *digests),
                )
                for digest, vector in rows:
                    found[by_digest[digest]] = json.loads(vector)
        if dimension is None and found:
            dimension = len(next(iter(found.values())))
        # Batch boundaries depend on original inputs, never on the current cache hit count.
        for start in range(0, len(unique), 32):
            group = unique[start : start + 32]
            batch_key = prefix + "." + str(start // 32)
            if all(t in found for t in group):
                continue
            # Save the miss list before dispatch, so concurrent cache fills cannot change a step's input.
            with self.store.db() as db:
                db.execute(
                    "INSERT OR IGNORE INTO vector_batches VALUES(?,?,?,?)",
                    (self.ws, self.task, batch_key, encode([t for t in group if t not in found])),
                )
                missing = json.loads(
                    db.execute(
                        "SELECT inputs FROM vector_batches WHERE ws=? AND task=? AND step=?",
                        (self.ws, self.task, batch_key),
                    ).fetchone()[0]
                )
            values = self.call(batch_key, "embedding", {"texts": missing}, lambda v: v)
            with self.store.db() as db:
                for t, v in zip(missing, values, strict=True):
                    dimension = dimension or len(v)
                    if len(v) != dimension:
                        raise ValueError("模型返回的向量维度与资料版本不一致。")
                    db.execute(
                        "INSERT OR IGNORE INTO embedding_cache VALUES(?,?,?,?)",
                        (self.ws, model_key, keys[t], encode(v)),
                    )
                    found[t] = v
        result = [found[t] for t in texts]
        if dimension and any(len(v) != dimension for v in result):
            raise ValueError("当前向量维度与资料版本不一致。")
        return result

    def call(self, step, kind, payload, check):
        contract = DEFINITIONS.get(kind, {"encoding": "unit-v1"})
        exchange = self.store.exchange if kind != "embedding" else None
        provider = self.embedding_provider if kind == "embedding" else self.provider
        name = provider.EMBED if kind == "embedding" else provider.NAME
        local = kind == "embedding" and getattr(provider, "LOCAL", False)
        origin = "codex" if exchange is not None else ("local" if local else "api")
        key = (self.ws, self.task, step)
        if exchange is not None:
            # Bind each independent reply to this run, including the exact messages it received.
            material = [contract, self.store.engine(), key, self.provider.text_messages(kind, payload)]
        else:
            material = [contract, provider.URL, name, payload]
        digest = hashlib.sha256(encode(material).encode()).hexdigest()
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM steps WHERE ws=? AND task=? AND step=?", key).fetchone()
            if row:
                if row["digest"] != digest:
                    raise model.ProviderError("unknown", "步骤配置或输入已变化，请核对既有进度。")
                if row["state"] == "done":
                    return json.loads(row["result"])
                if row["state"] not in ("backup", "ready", "retry") and not (
                    (exchange is not None and row["state"] in ("waiting", "returned"))
                    or (local and row["state"] == "calling")
                ):
                    raise model.ProviderError("unknown", "上次主调用结果待核对，已保留进度。")
            else:
                db.execute(
                    "INSERT INTO steps(ws,task,step,kind,digest,state,origin) VALUES(?,?,?,?,?,'ready',?)",
                    (*key, kind, digest, origin),
                )
            state = row["state"] if row else "ready"
            attempts = row["attempts"] if row else 0
            due = row["due"] if row else 0
        checked = False
        receipt = ""
        guard = getattr(self.store, "authorize_step", None)
        try:
            if self.store.bge_web and state == "backup":
                raise model.ProviderError("unknown", "旧步骤需要核对。")
            if exchange is not None:
                result = exchange.receive(self, step, kind, payload, digest, row)
            elif local:
                # Local inference is safe to repeat after interruption and never uses a remote fallback.
                if guard:
                    guard(self.ws, self.task)
                result = provider.embeddings(payload["texts"])
            elif state != "backup":
                while True:
                    if due > time.time():
                        time.sleep(max(0, due - time.time()))
                    if guard:
                        guard(self.ws, self.task)
                    with self.store.db() as db:
                        db.execute(
                            "UPDATE steps SET state='calling',attempts=attempts+1 WHERE ws=? AND task=? AND step=?",
                            key,
                        )
                    attempts += 1
                    try:
                        if kind == "embedding":
                            result = provider.embeddings(payload["texts"])
                        else:
                            result = self.provider.chat(kind, payload)
                        break
                    except model.ProviderError as exc:
                        if exc.kind == "rate" and attempts < 3 and exc.wait <= 60:
                            due = time.time() + max(exc.wait, min(2 ** (attempts - 1), 4))
                            with self.store.db() as db:
                                db.execute(
                                    "UPDATE steps SET state='retry',due=?,request_id=? WHERE ws=? AND task=? AND step=?",
                                    (due, exc.request_id, *key),
                                )
                            continue
                        raise
            try:
                if not checked:
                    result = check(result)
            except (ValueError, KeyError, TypeError, IndexError) as exc:
                if exchange is not None:
                    exchange.request(self, step, kind, payload, digest, str(exc))
                raise model.ProviderError("invalid", "步骤结果未通过结构或原文引用校验。") from exc
            self.update(step, "done", value=result, paid=origin == "api" and (provider is model or checked), rid=receipt)
            return result
        except model.ProviderError as exc:
            self.update(
                step,
                "backup_unknown" if state == "backup" and exc.kind == "unknown" else exc.kind,
                paid=origin == "api" and exc.kind == "invalid",
                rid=exc.request_id,
            )
            raise
