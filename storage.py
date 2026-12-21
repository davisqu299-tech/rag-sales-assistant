"""SQLite migrations and input handling shared by the web app and development evaluation."""
import base64
import hashlib
import json
from pathlib import Path
from contextlib import contextmanager
import os
import knowledge as kb


@contextmanager
def exclusive_writer(path):
    path.mkdir(parents=True, exist_ok=True)
    with (path / "rag.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise SystemExit("此数据目录已有运行中的 RAG 服务。") from exc
        yield


def migrate(db):
    columns = {r[1] for r in db.execute("PRAGMA table_info(tasks)")}
    additions = {
        "payload": "TEXT",
        "clarification": "TEXT NOT NULL DEFAULT ''",
        "engine": "TEXT",
        "input_hash": "TEXT",
        "billing": "TEXT NOT NULL DEFAULT 'reserved'",
        "quota_sync": "TEXT NOT NULL DEFAULT 'local'",
    }
    for name, spec in additions.items():
        if name not in columns:
            db.execute(f"ALTER TABLE tasks ADD COLUMN {name} {spec}")
    if "billing" not in columns:
        db.execute(
            """UPDATE tasks SET billing=CASE state WHEN 'done' THEN 'committed'
                   WHEN 'review' THEN 'review' WHEN 'failed' THEN 'released' ELSE 'reserved' END"""
        )
    db.executescript(
        """
        CREATE TRIGGER IF NOT EXISTS pending_quota AFTER UPDATE OF billing ON tasks
        WHEN NEW.quota_sync='held' AND NEW.billing IN ('committed','released','review')
        BEGIN UPDATE tasks SET quota_sync='settling' WHERE ws=NEW.ws AND task=NEW.task; END;
        CREATE INDEX IF NOT EXISTS unresolved_request ON tasks(ws,action,input_hash) WHERE state='review';
        CREATE TABLE IF NOT EXISTS sources(ws TEXT,ver INTEGER,raw TEXT NOT NULL,warnings TEXT NOT NULL,
            scope_info TEXT NOT NULL, PRIMARY KEY(ws,ver));
        CREATE TABLE IF NOT EXISTS indexes(ws TEXT,ver INTEGER,model TEXT NOT NULL,docs TEXT NOT NULL,PRIMARY KEY(ws,ver));
        CREATE VIEW IF NOT EXISTS visible_books AS
            SELECT b.* FROM books b WHERE NOT EXISTS (
                SELECT 1 FROM indexes i WHERE i.ws=b.ws AND i.ver=b.ver
                AND json_extract(i.model,'$[0]')='replay:museum-v1');
        CREATE TABLE IF NOT EXISTS steps(ws TEXT,task TEXT,step TEXT,kind TEXT,digest TEXT,state TEXT,result TEXT,
            attempts INTEGER DEFAULT 0,due REAL DEFAULT 0,request_id TEXT DEFAULT '', PRIMARY KEY(ws,task,step));
        CREATE TABLE IF NOT EXISTS embedding_cache(ws TEXT,model TEXT,digest TEXT,vector TEXT,PRIMARY KEY(ws,model,digest));
        CREATE TABLE IF NOT EXISTS vector_batches(ws TEXT,task TEXT,step TEXT,inputs TEXT,PRIMARY KEY(ws,task,step));
    """
    )

    if not any(row[1] == "origin" for row in db.execute("PRAGMA table_info(steps)")):
        db.execute("ALTER TABLE steps ADD COLUMN origin TEXT NOT NULL DEFAULT 'legacy'")


def read_source(store, ws, body):
    kind = body.get("kind")
    if kind == "example":
        return store.sample.name, store.sample_raw, []
    if kind == "current":
        with store.db() as db:
            previous = store.book(db, ws, body["version"])
            src = db.execute(
                "SELECT raw,warnings FROM sources WHERE ws=? AND ver=?", (ws, body["version"])
            ).fetchone()
        return (
            previous["name"],
            json.loads(src["raw"] if src else previous["segments"]),
            json.loads(src["warnings"]) if src else [],
        )
    if kind == "paste":
        if not isinstance(body.get("text"), str):
            raise ValueError("请粘贴手册文字。")
        name, raw = "粘贴的资料", body["text"].encode()
    elif kind in ("pdf", "txt"):
        name = Path(str(body.get("name", "资料"))).name[:180]
        if Path(name).suffix.lower() != "." + kind:
            raise ValueError("文件类型不匹配。")
        raw = base64.b64decode(body.get("data", ""), validate=True)
    else:
        raise ValueError("请粘贴文字或上传 TXT、文字型 PDF。")
    pages = kb.read_pages(kind, raw)
    warnings = [f"第 {i} 页无可提取文字，本版未读取该页图片。" for i, t in enumerate(pages, 1) if not t.strip()]
    segments = kb.segments_from(pages, kind == "pdf", warnings)
    if not segments:
        if warnings:
            raise ValueError(warnings[0])
        raise ValueError("未检测到可用的条款或段落。")
    return name, segments, warnings


def mark_legacy_samples(db, sample_name):
    """Identify prior builds from the removed sample button by their original request digest."""
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='legacy_samples'").fetchone():
        return
    db.execute("CREATE TABLE legacy_samples(ws TEXT, ver INTEGER, PRIMARY KEY(ws,ver))")
    books = db.execute("SELECT ws,ver,scope FROM books WHERE ver>1 AND name=? ORDER BY ws,ver", (sample_name,))
    previous_ws = None
    for ws, ver, scope in books:
        if ws != previous_ws:
            previous_ws = ws
            sample_versions = {1}
            tasks = db.execute("SELECT task,digest FROM tasks WHERE ws=? AND action='index' AND state='done'", (ws,)).fetchall()
        kinds = ("sample", "current") if ver - 1 in sample_versions else ("sample",)
        for task, digest in tasks:
            for kind in kinds:
                request = dict(task=task, version=ver - 1, scope=scope, kind=kind)
                if hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest() == digest:
                    db.execute("INSERT INTO legacy_samples VALUES(?,?)", (ws, ver))
                    sample_versions.add(ver)
                    break
            if ver in sample_versions:
                break
