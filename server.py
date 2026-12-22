"""Shared RAG task service with a loopback-only web entry point."""
import argparse
import os
import bge_runtime
import model_assets
import binascii
import errno
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
import socket
import sqlite3
import threading
from urllib.parse import urlsplit, parse_qs

import knowledge as kb
import model
import pipeline
import retrieval
import studio
import storage
from steps import StepRunner, NeedClarification, AwaitingText, encode

ROOT = Path(__file__).resolve().parent
SAMPLE = ROOT / "sample" / "示例产品手册.pdf"
DEFAULT_DATA = studio.HOME / 'data'
STATIC = {
    "/rag/": ("index.html", "text/html; charset=utf-8"),
    "/rag/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/rag/style.css": ("style.css", "text/css; charset=utf-8"),
}
STATIC["/rag/book.svg"] = ("book.svg", "image/svg+xml")
SCHEMA = """
CREATE TABLE IF NOT EXISTS spaces(id TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS books(ws TEXT, ver INTEGER, name TEXT, scope TEXT, segments TEXT, qas TEXT, PRIMARY KEY(ws,ver));
CREATE TABLE IF NOT EXISTS turns(id INTEGER PRIMARY KEY, ws TEXT, ver INTEGER, question TEXT, result TEXT);
CREATE INDEX IF NOT EXISTS thread ON turns(ws,ver,id);
CREATE TABLE IF NOT EXISTS tasks(ws TEXT, task TEXT, action TEXT, digest TEXT, state TEXT, message TEXT DEFAULT '', remote INTEGER DEFAULT 0, PRIMARY KEY(ws,task));
"""


def dump(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


class Problem(Exception):
    def __init__(self, status, text):
        self.status, self.text = status, text


class Store:
    def __init__(self, path, readonly=False, index_limit=-1, ask_limit=-1, *, exchange=None, vector_provider=None, text_provider=None):
        path.mkdir(parents=True, exist_ok=True)
        # Only the offline CLI injects an exchange. Its tasks cannot reach a visitor database.
        self.exchange = exchange
        self.text_provider = text_provider if text_provider is not None else model
        self.bge_web = text_provider is not None
        self.embedding_provider = vector_provider if vector_provider is not None else model
        self.local_vectors = getattr(self.embedding_provider, "LOCAL", False)
        filename = "evaluation.sqlite" if exchange is not None else "rag.sqlite"
        self.file = path / ("evaluation-local.sqlite" if self.local_vectors else filename)
        if self.bge_web:
            self.file = path / "knowledge.sqlite"
        self.readonly = readonly
        self.limits = {"index": index_limit, "ask": ask_limit}
        self.pool = ThreadPoolExecutor(max_workers=3)
        self.sample = SAMPLE
        self.sample_raw = kb.segments_from(kb.read_pages("pdf", SAMPLE.read_bytes()), True)
        with self.db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
            storage.migrate(db)
            storage.mark_legacy_samples(db, SAMPLE.name)
            db.execute(
                """UPDATE tasks SET state=CASE remote WHEN 1 THEN 'review' ELSE 'failed' END,
                   billing=CASE remote WHEN 1 THEN 'review' ELSE 'released' END,payload=NULL,
                   message='旧版任务已停用，请按现有资料重新建库。'
                   WHERE state IN ('running','clarify','reserve_wait','awaiting_text') AND
                   (engine IN ('museum-replay','local') OR (action='index' AND json_extract(payload,'$.kind')='sample')
                    OR (action='index' AND json_extract(payload,'$.kind')='current'
                        AND json_extract(payload,'$.version')=1))"""
            )
            db.execute(
                """UPDATE tasks SET state=CASE remote WHEN 1 THEN 'review' ELSE 'failed' END,
                       billing=CASE remote WHEN 1 THEN 'review' ELSE 'released' END,
                       message='旧任务执行中断，请核对结果。' WHERE state='running' AND payload IS NULL"""
            )
            # Never silently resubmit an interrupted paid request on startup.
            if self.bge_web:
                db.execute("""UPDATE tasks SET state=CASE remote WHEN 1 THEN 'review' ELSE 'failed' END,
                            billing=CASE remote WHEN 1 THEN 'review' ELSE 'released' END,
                            message='上次任务被中断，请核对结果后再操作。' WHERE state='running'""")
            pending = db.execute(
                "SELECT ws,task FROM tasks WHERE state='running' AND payload IS NOT NULL"
            ).fetchall()
        for row in pending:
            self.pool.submit(self.run, row["ws"], row["task"])
    def engine(self):
        if self.exchange is not None:
            return encode([self.embedding_provider.URL, self.exchange.name, self.embedding_provider.EMBED, "packets"])
        if self.bge_web:
            PROMPTS = "local-v1"
            client = self.text_provider
            return encode([client.provider, client.URL, client.NAME, PROMPTS, self.index_model()])
        return encode([model.URL, model.NAME, model.EMBED])

    def configuration_error(self):
        try:
            self.check_models()
        except model.ProviderError as exc:
            return str(exc)
        return ""

    def check_models(self):
        # Local providers validate their files and load before opening the store.
        if self.bge_web:
            self.text_provider.ready()
            if not self.local_vectors:
                self.embedding_provider.ready()
            if isinstance(self.embedding_provider, bge_runtime.Unavailable) or (
                    isinstance(self.embedding_provider, model_assets.Worker) and self.embedding_provider.proc.poll() is not None):
                raise model.ProviderError("rejected", "本机向量服务未就绪，可查看历史记录。")
        elif not self.local_vectors:
            self.embedding_provider.ready(text=self.exchange is None)

    def index_model(self):
        identity = [self.embedding_provider.URL, self.embedding_provider.EMBED]
        if self.bge_web and self.local_vectors:
            identity.append(bge_runtime.POLICY)
        return encode(identity)

    def compatible(self, index):
        if not self.bge_web or not self.local_vectors:
            return index is not None and index["model"] == self.index_model()
        # The prior package used the same immutable BGE revision/encoding in
        # its two-field identity. Each index already belongs to (ws, ver).
        legacy = encode([self.embedding_provider.URL, self.embedding_provider.EMBED])
        if not index or index["model"] not in (self.index_model(), legacy):
            return False
        try:
            docs = json.loads(index["docs"])
            return (isinstance(docs, list) and bool(docs)
                    and all(isinstance(d, dict) and bge_runtime.valid(d.get("vec")) for d in docs))
        except (TypeError, ValueError, RecursionError):
            return False

    def close(self):
        self.pool.shutdown()

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.file, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def space(self, cookie):
        with self.db() as db:
            if cookie and db.execute("SELECT 1 FROM spaces WHERE id=?", (cookie,)).fetchone():
                return cookie
            ws = secrets.token_urlsafe(28)
            self.initialize(db, ws)
            return ws

    def initialize(self, db, ws):
        if db.execute("INSERT OR IGNORE INTO spaces VALUES(?)", (ws,)).rowcount:
            db.execute(
                "INSERT INTO books VALUES(?,1,?,?,?,?)",
                (ws, SAMPLE.name, kb.DEFAULT_SCOPE, "[]", "[]"),
            )
            db.execute(
                "INSERT INTO sources VALUES(?,1,?,?,?)",
                (
                    ws,
                    dump(self.sample_raw),
                    "[]",
                    "null",
                ),
            )

    def book(self, db, ws, ver=None):
        if ver is None:
            row = db.execute("SELECT * FROM visible_books WHERE ws=? ORDER BY ver DESC LIMIT 1", (ws,)).fetchone()
        else:
            row = db.execute("SELECT * FROM visible_books WHERE ws=? AND ver=?", (ws, ver)).fetchone()
        if not row:
            raise Problem(404, "找不到此资料版本。")
        return row

    def history(self, db, ws, ver):
        return [
            {"question": r["question"], "result": json.loads(r["result"])}
            for r in db.execute(
                "SELECT question,result FROM turns WHERE ws=? AND ver=? ORDER BY id", (ws, ver)
            )
        ]

    def state(self, ws, ver):
        with self.db() as db:
            b = self.book(db, ws, ver)
            versions = [
                dict(r) for r in db.execute("SELECT ver,name FROM visible_books WHERE ws=? ORDER BY ver DESC", (ws,))
            ]
            segments = json.loads(b["segments"])
            qas = json.loads(b["qas"])
            history = self.history(db, ws, b["ver"])
            used = {
                r["action"]: r["n"]
                for r in db.execute(
                    "SELECT action,count(*) n FROM tasks WHERE ws=? AND billing!='released' GROUP BY action",
                    (ws,),
                )
            }
            task = db.execute(
                "SELECT task,action,json_extract(payload,'$.version') version FROM tasks WHERE ws=? AND state IN ('running','clarify','reserve_wait','awaiting_text')",
                (ws,),
            ).fetchone()
            meta = db.execute(
                "SELECT scope_info,warnings FROM sources WHERE ws=? AND ver=?", (ws, b["ver"])
            ).fetchone()
            index = db.execute("SELECT model,docs FROM indexes WHERE ws=? AND ver=?", (ws, b["ver"])).fetchone()
            sample = self.is_sample(db, ws, b["ver"])
            last_task = db.execute(
                "SELECT task,action,state,message FROM tasks WHERE ws=? ORDER BY rowid DESC LIMIT 1", (ws,)
            ).fetchone()
        error = self.configuration_error()
        needs_rebuild = not self.compatible(index)
        picks = []
        if not needs_rebuild:
            if history:
                picks = history[-1]["result"].get("suggestions", [])
            else:
                picks = retrieval.suggestions(retrieval.documents([], qas), [])
        return {
            "scopeInfo": json.loads(meta["scope_info"]) if meta else None,
            "warnings": json.loads(meta["warnings"]) if meta else [],
            "isSample": sample,
            "needsRebuild": needs_rebuild,
            "configurationError": error,
            "embeddingModel": self.embedding_provider.EMBED,
            "indexModel": json.loads(index["model"])[1] if index else "",
            "latestTask": dict(last_task) if last_task else None,
            "version": b["ver"],
            "active": versions[0]["ver"],
            "name": b["name"],
            "scope": b["scope"],
            "segments": self.sample_raw if self.bge_web and b["ver"]==1 else segments,
            "qas": qas,
            "history": history,
            "versions": versions,
            "suggestions": picks,
            "readonly": self.readonly,
            "model": self.exchange.name if self.exchange is not None else self.text_provider.NAME,
            "localVectors": self.local_vectors,
            "textProvider": self.text_provider.provider if self.bge_web and not error else "",
            "remaining": {
                k: None if lim < 0 else max(0, lim - used.get(k, 0)) for k, lim in self.limits.items()
            },
            "running": dict(task) if task else None,
        }

    @staticmethod
    def is_sample(db, ws, version):
        return version == 1 or bool(db.execute("SELECT 1 FROM legacy_samples WHERE ws=? AND ver=?", (ws, version)).fetchone())

    def submit(self, ws, action, body):
        if self.readonly:
            raise Problem(403, "当前预览为只读模式。")
        task = body.get("task", "")
        if not isinstance(task, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{8,100}", task):
            raise Problem(400, "缺少有效任务号。")
        digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
        input_hash = hashlib.sha256(
            encode({k: v for k, v in body.items() if k != "task"}).encode()
        ).hexdigest()
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT action,digest FROM tasks WHERE ws=? AND task=?", (ws, task)).fetchone()
            if old:
                if old["digest"] != digest or old["action"] != action:
                    raise Problem(409, "相同任务号对应了不同内容。")
                return task
            prior = db.execute(
                "SELECT task FROM tasks WHERE ws=? AND action=? AND input_hash=? AND state='review'",
                (ws, action, input_hash),
            ).fetchone()
            if prior:
                return prior["task"]
            version = body.get("version")
            if type(version) is not int or version < 1:
                raise Problem(400, "请选择有效的资料版本。")
            if self.book(db, ws)["ver"] != version:
                raise Problem(409, "知识库已更新，请刷新后再提交。")
            if action == "index":
                if body.get("kind") not in ("current", "paste", "pdf", "txt", "example"):
                    raise Problem(400, "请选择可用的资料。")
                if body["kind"] == "current" and self.is_sample(db, ws, version):
                    raise Problem(400, "请使用样例建库入口。")
            elif action != "ask":
                raise Problem(400, "无法识别的操作。")
            error = self.configuration_error()
            if error:
                raise Problem(503, error)
            if action == "ask":
                index = db.execute("SELECT model,docs FROM indexes WHERE ws=? AND ver=?", (ws, version)).fetchone()
                if not self.compatible(index):
                    raise Problem(409, "请先使用当前向量模型重新建库。")
            used = db.execute(
                "SELECT count(*) FROM tasks WHERE ws=? AND action=? AND billing!='released'",
                (ws, action),
            ).fetchone()[0]
            if 0 <= self.limits[action] <= used:
                raise Problem(429, "该动作的本地体验次数已用完，已有结果仍可查看。")
            if db.execute(
                "SELECT 1 FROM tasks WHERE ws=? AND state IN ('running','clarify','reserve_wait','awaiting_text')", (ws,)
            ).fetchone():
                raise Problem(409, "工作区有任务正在处理，请稍候。")
            engine = self.engine()
            db.execute(
                "INSERT INTO tasks(ws,task,action,digest,state,payload,engine,quota_sync,input_hash) VALUES(?,?,?,?,'running',?,?,?,?)",
                (
                    ws,
                    task,
                    action,
                    digest,
                    dump(body),
                    engine,
                    "local",
                    input_hash,
                ),
            )
        self.pool.submit(self.run, ws, task)
        return task

    def status(self, ws, task):
        with self.db() as db:
            row = db.execute(
                "SELECT task,action,state,message,billing,quota_sync FROM tasks WHERE ws=? AND task=?",
                (ws, task),
            ).fetchone()
            if not row:
                raise Problem(404, "找不到此任务。")
            last = db.execute(
                "SELECT step,kind,state,origin FROM steps WHERE ws=? AND task=? ORDER BY rowid DESC LIMIT 1",
                (ws, task),
            ).fetchone()
            done = db.execute(
                "SELECT count(*) FROM steps WHERE ws=? AND task=? AND state='done'", (ws, task)
            ).fetchone()[0]
            return dict(row, step=dict(last) if last else None, completed=done)

    def clarify(self, ws, task, answer):
        if self.readonly:
            raise Problem(403, "当前预览为只读模式。")
        if not isinstance(answer, str) or not 1 <= len(answer.strip()) <= 500:
            raise Problem(400, "补充说明需要 1–500 字。")
        answer = answer.strip()
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT state,clarification,engine FROM tasks WHERE ws=? AND task=?", (ws, task)
            ).fetchone()
            if not row:
                raise Problem(404, "找不到此任务。")
            if row["clarification"] == answer:
                return task
            error = self.configuration_error()
            if error:
                raise Problem(503, error)
            if row["state"] != "clarify":
                raise Problem(409, "任务未等待范围补充，或已收到其他回答。")
            if row["engine"] != self.engine():
                raise Problem(409, "模型配置已更改，请恢复建库时的配置后再补充。")
            db.execute(
                "UPDATE tasks SET state='running',clarification=?,message='' WHERE ws=? AND task=?",
                (answer, ws, task),
            )
        self.pool.submit(self.run, ws, task)
        return task

    def run(self, ws, task):
        try:
            with self.db() as db:
                record = db.execute("SELECT * FROM tasks WHERE ws=? AND task=?", (ws, task)).fetchone()
                body = json.loads(record["payload"])
            self.check_models()
            if record["engine"] != self.engine():
                raise ValueError("模型配置已更改，请核对任务使用的模型版本。")
            runner = StepRunner(self, ws, task)
            ver = body["version"]
            if record["action"] == "index":
                sample = body["kind"] == "example"
                goal = kb.DEFAULT_SCOPE if sample else body.get("scope", "")
                if not isinstance(goal, str) or not 1 <= len(goal.strip()) <= 500:
                    raise ValueError("请填写 1–500 字的知识范围。")
                if body["kind"] in ("pdf", "txt") and not isinstance(body.get("data"), str):
                    raise ValueError("文件内容格式错误。")
                name, raw, warnings = storage.read_source(self, ws, body)
            else:
                q = body.get("question", "")
                if not isinstance(q, str) or not 1 <= len(q.strip()) <= 1000:
                    raise ValueError("请填写 1–1000 字的问题。")
            if record["action"] == "index":
                scope, segments, qas, docs = pipeline.build(runner, raw, goal, record["clarification"])
                if self.bge_web and self.local_vectors and (not docs or not all(bge_runtime.valid(doc.get("vec")) for doc in docs)):
                    raise ValueError("本机向量校验失败，请核对模型。")
                with self.db() as db:
                    db.execute("BEGIN IMMEDIATE")
                    next_ver = db.execute("SELECT MAX(ver)+1 FROM books WHERE ws=?", (ws,)).fetchone()[0]
                    db.execute(
                        "INSERT INTO books VALUES(?,?,?,?,?,?)",
                        (ws, next_ver, name, goal, dump(segments), dump(qas)),
                    )
                    db.execute(
                        "INSERT INTO sources VALUES(?,?,?,?,?)",
                        (ws, next_ver, dump(raw), dump(warnings), dump(scope)),
                    )
                    db.execute(
                        "INSERT INTO indexes VALUES(?,?,?,?)",
                        (ws, next_ver, self.index_model(), dump(docs)),
                    )
                    if sample:
                        db.execute("INSERT INTO legacy_samples VALUES(?,?)", (ws, next_ver))
                    self.finish(db, ws, task)
            else:
                q = q.strip()
                with self.db() as db:
                    book = self.book(db, ws, ver)
                    history = self.history(db, ws, ver)
                    index = db.execute(
                        "SELECT model,docs FROM indexes WHERE ws=? AND ver=?", (ws, ver)
                    ).fetchone()
                    meta = db.execute(
                        "SELECT scope_info FROM sources WHERE ws=? AND ver=?", (ws, ver)
                    ).fetchone()
                if not self.compatible(index):
                    raise ValueError("当前资料缺少匹配的模型索引，请重新建库。")
                docs = json.loads(index["docs"])
                result, vector = pipeline.question(
                    runner, q, json.loads(meta["scope_info"]), json.loads(book["segments"]), docs, history
                )
                result["suggestions"] = retrieval.suggestions(
                    docs, history + [dict(question=q, result=result)], vector
                )
                with self.db() as db:
                    db.execute(
                        "INSERT INTO turns(ws,ver,question,result) VALUES(?,?,?,?)",
                        (ws, ver, q, dump(result)),
                    )
                    self.finish(db, ws, task)
        except (NeedClarification, AwaitingText) as exc:
            with self.db() as db:
                db.execute(
                    "UPDATE tasks SET state=?,message=? WHERE ws=? AND task=?",
                    ("clarify" if isinstance(exc, NeedClarification) else "awaiting_text", str(exc), ws, task),
                )
        except Exception as exc:
            known = isinstance(exc, (ValueError, binascii.Error, model.ProviderError))
            uncertain = not known or isinstance(exc, model.ProviderError) and exc.kind == "unknown"
            message = str(exc) if known else "执行中断，请核对已完成的步骤。"
            with self.db() as db:
                if self.bge_web:
                    # A paid step or a process crash between dispatch and receipt
                    # cannot be treated as a successful delivery or a free retry.
                    paid_or_pending = db.execute(
                        """SELECT remote OR EXISTS (SELECT 1 FROM steps WHERE ws=? AND task=?
                           AND origin='api' AND state IN ('calling','unknown','invalid'))
                           FROM tasks WHERE ws=? AND task=?""", (ws, task, ws, task),
                    ).fetchone()[0]
                    uncertain = uncertain or bool(paid_or_pending)
                    if uncertain:
                        message = "任务未完整交付，已保留进度待核对。"
                db.execute(
                    """UPDATE tasks SET state=?,message=?,billing=CASE WHEN ? THEN 'review'
                           WHEN remote=1 THEN 'committed' ELSE 'released' END WHERE ws=? AND task=?""",
                    ("review" if uncertain else "failed", message, uncertain, ws, task),
                )

    @staticmethod
    def finish(db, ws, task):
        db.execute(
            "UPDATE tasks SET state='done',billing='committed',message='',payload=NULL WHERE ws=? AND task=?",
            (ws, task),
        )


class Handler(BaseHTTPRequestHandler):
    server_version = "SalesDesk/1"

    def log_message(self, *args):
        pass

    def reply(self, status, data, mime="application/json; charset=utf-8", cookie=None):
        body = data if isinstance(data, bytes) else dump(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'",
        )
        if cookie:
            self.send_header(
                "Set-Cookie",
                f"{self.cookie_name()}={cookie}; Path=/rag/; Max-Age=31536000; HttpOnly; SameSite=Strict",
            )
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def cookie_name(self):
        return "rag_manual" if getattr(self.server, "manual", False) else "rag_local"

    def dispatch(self):
        path = urlsplit(self.path)
        store = self.server.store
        port = self.server.server_port
        hosts = (f"127.0.0.1:{port}", f"localhost:{port}")
        if self.headers.get("Host") not in hosts:
            raise Problem(403, "此服务仅供本机访问。")
        if studio.handle(self,path.path,'/rag/',self.reply): return
        if self.command in ("GET", "HEAD"):
            if path.path == "/rag/health":
                return self.reply(200, {"status": "ok", "mode": "local-rag", "apiVersion": 4, "pid": os.getpid()})
            if path.path == "/rag/sample.pdf":
                return self.reply(200, SAMPLE.read_bytes(), "application/pdf")
            if path.path in STATIC:
                file, mime = STATIC[path.path]
                return self.reply(200, (ROOT / "web" / file).read_bytes(), mime)
        jar = SimpleCookie()
        jar.load(self.headers.get("Cookie", ""))
        cookie = jar.get(self.cookie_name())
        ws = cookie.value if cookie else ""
        if self.command == "POST":
            if (
                self.headers.get("Origin") not in tuple("http://" + h for h in hosts)
                or self.headers.get_content_type() != "application/json"
            ):
                raise Problem(403, "请求来源无效。请从本机页面操作。")
            if path.path == "/rag/api/session":
                with studio.LOCK,store.db() as conn:
                    row=conn.execute("SELECT id FROM spaces LIMIT 1").fetchone()
                    return self.reply(200, {"ok": True}, cookie=row[0] if row else store.space(ws))
        with store.db() as db:
            if not db.execute("SELECT 1 FROM spaces WHERE id=?", (ws,)).fetchone():
                raise Problem(403, "请先打开本机工作区。")
        if self.command in ("GET", "HEAD"):
            if path.path == "/rag/api/state":
                return self.reply(200, store.state(ws, parse_qs(path.query).get("version", [None])[0]))
            if path.path.startswith("/rag/api/tasks/"):
                return self.reply(200, store.status(ws, path.path.rsplit("/", 1)[-1]))
        clarification = re.fullmatch(r"/rag/api/tasks/([a-zA-Z0-9_-]{8,100})/clarification", path.path)
        if self.command == "POST" and (path.path in ("/rag/api/index", "/rag/api/ask") or clarification):
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 15 * 1024 * 1024:
                raise Problem(413, "提交内容过大或为空。")
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError()
            with studio.LOCK:
                task = store.clarify(ws, clarification[1], body.get("answer")) if clarification else store.submit(ws,path.path.rsplit("/",1)[-1],body)
            return self.reply(202, {"task": task})
        raise Problem(404, "找不到此内容。")

    def handle_call(self):
        try:
            self.dispatch()
        except Problem as exc:
            self.reply(exc.status, {"error": exc.text})
        except (ValueError, UnicodeError):
            self.reply(400, {"error": "请求格式不正确。"})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            self.reply(500, {"error": "本地服务暂不可用。"})

    do_GET = do_POST = do_HEAD = handle_call


MANUAL_PORT = 4611

class LoopbackServer(ThreadingHTTPServer):
    def server_bind(self):
        # On Windows SO_REUSEADDR could allow two listeners to share the same port.
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.allow_reuse_address = False
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def bind_server(port, *, manual):
    if port is None:
        port = MANUAL_PORT if manual else 4611
    if not 0 <= port <= 65535:
        raise SystemExit("端口应在 0 到 65535 之间。")
    for candidate in (port, 0):
        try:
            # Keep the bound socket. A separate port probe would race with other processes.
            return LoopbackServer(("127.0.0.1", candidate), Handler)
        except OSError as exc:
            unavailable = (exc.errno in (errno.EADDRINUSE, errno.EACCES, 10013, 10048)
                           or getattr(exc, "winerror", None) in (10013, 10048))
            if not (candidate and unavailable):
                raise SystemExit(f"无法启动本机服务（端口 {candidate}）。{exc}") from None
            print(f"端口 {candidate} 不可用，正在让系统分配空闲端口。", flush=True)



def profiles(doc):
    t=model.Service(doc['text'])
    v=model.Service(doc['vector']) if doc['vector']['enabled'] else bge_runtime.load(os.environ,t)
    return t,v

def attach(server, doc):
    import environment
    import time
    store = server.store

    def activate(worker):
        with studio.LOCK:
            if not manager.cloud:
                store.embedding_provider = worker

    manager = server.assets = model_assets.Manager(studio.HOME, activate)
    manager.cloud = doc['vector']['enabled']
    manager.profile_checked = time.time()
    def finish():
        try:
            environment.record(environment.inspect(server))
        except (sqlite3.Error, OSError, ValueError):
            pass
    manager.finished = finish
    if manager.cloud:
        finish()

    def apply(settings):
        with store.db() as db:
            if db.execute("SELECT 1 FROM tasks WHERE state IN ('running','clarify')").fetchone():
                raise ValueError('请先完成当前任务。')
        cloud = settings['vector']['enabled']
        studio.save(settings)
        store.text_provider = model.Service(settings['text'])
        manager.cloud = cloud
        manager.profile_checked = time.time()
        store.local_vectors = not cloud
        if cloud:
            manager.cancelled.set()
            store.embedding_provider = model.Service(settings['vector'])
            finish()
        else:
            store.embedding_provider = manager.active or bge_runtime.Unavailable()
            if (not manager.active or manager.active.proc.poll() is not None) and not manager.busy:
                manager.start()

    server.apply_settings = apply
    server.local_status = lambda: manager.status()['message']
    if not manager.cloud:
        manager.start('check' if manager.portable else 'install')


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int)
    p.add_argument("--data-dir", type=Path)
    p.add_argument("--open-browser", action="store_true")
    p.add_argument("--readonly", action="store_true")
    p.add_argument("--index-limit", type=int, default=-1)
    p.add_argument("--ask-limit", type=int, default=-1)
    args = p.parse_args()
    data=args.data_dir or DEFAULT_DATA
    with bind_server(args.port,manual=False) as server, storage.exclusive_writer(data):
        doc = studio.load()
        t = model.Service(doc['text'])
        v = model.Service(doc['vector']) if doc['vector']['enabled'] else bge_runtime.Unavailable()
        server.store=Store(data,args.readonly,args.index_limit,args.ask_limit,text_provider=t,vector_provider=v)
        attach(server, doc)
        url = f"http://127.0.0.1:{server.server_port}/rag/"
        print(f"本次访问地址  {url}", flush=True)
        print("请保持此窗口打开，按 Ctrl+C 停止服务。", flush=True)
        try:
            if args.open_browser:
                import webbrowser
                try:
                    opened = webbrowser.open(url)
                except (OSError, webbrowser.Error):
                    opened = False
                if not opened:
                    print("请复制上方地址到浏览器打开。", flush=True)
            studio.monitor(server)
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.assets.cancelled.set()
            thread = getattr(server.assets, 'thread', None)
            if thread:
                thread.join(18)
            server.store.close()
            if server.assets.active:
                server.assets.active.close()


if __name__ == "__main__":
    main()
