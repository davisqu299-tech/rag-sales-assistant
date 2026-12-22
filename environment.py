"""One local snapshot for the Windows launcher, diagnostics and product UI."""
from contextlib import closing
from datetime import datetime
import json
import os
from pathlib import Path
import platform
import sqlite3
import subprocess
import sys
import ssl
import threading
import time

import pypdf

import model_assets as assets
import studio

INFO = json.loads((assets.ROOT / 'manifest.json').read_text('utf8')) if assets.ROOT != assets.APP else {}
VERSION = INFO.get('version', '源码版 V1.4')
BUILD = os.getenv('STUDIO_BUILD_ID', 'development')
REPORT_LOCK = threading.Lock()
VERSIONS = dict(python=platform.python_version(), sqlite=sqlite3.sqlite_version,
                pdf=pypdf.__version__, ssl=ssl.OPENSSL_VERSION, model=assets.REVISION,
                runtime=assets.SIGNATURE)
for item in assets.LOCK['files']:
    if item['kind'] in ('wheel', 'vc'):
        package, version = item['file'].split('-')[:2]
        if package in ('numpy', 'onnxruntime', 'tokenizers', 'msvc_runtime'):
            VERSIONS['vc' if item['kind'] == 'vc' else package] = version


def model_config(doc):
    def enabled(key):
        if not doc[key]['enabled']:
            return False
        try:
            studio.check(doc[key])
            return True
        except ValueError:
            return False
    verified = studio.verified(doc)
    return dict(textConfigured=enabled('text'), textVerified=verified['text'],
                textInvalid=doc['text']['enabled'] and not enabled('text'),
                vectorMode='cloud' if doc['vector']['enabled'] else 'local',
                vectorConfigured=enabled('vector'), vectorVerified=verified['vector'])


def read_database(path, full=False):
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=2)) as con:
        con.execute('SELECT 1 FROM sqlite_master LIMIT 1').fetchone()
        if full and con.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
            raise ValueError('数据库完整性检查未通过，请保留原数据并查看备份。')


def snapshot(manager, database, doc, *, running=True):
    data = manager.status()
    cloud = data['state'] == 'cloud'
    stage = 4 if data['busy'] and data['state'] != 'loading' else 5
    if not cloud and not data['busy'] and data['components']['dimensions'] == 'pending':
        stage = 4
    models = model_config(doc)
    ok = data['ready'] or (cloud and models['vectorConfigured'])
    status = 'preparing' if data['busy'] else 'ready' if ok else 'limited'
    base = dict(python='ready', sqlite='ready', ssl='ready', pdf='ready',
                database=database, web='ready' if running else 'skipped')
    components = {**base, **data['components']}
    finished = data.get('checkedAt') or getattr(manager, 'profile_checked', None)
    return dict(**{**data, 'components': components}, status=status, stage=stage, totalStages=5,
                webReady=running, sampleAvailable=running, localEnvironmentReady=ok,
                models=models, versions=VERSIONS, version=VERSION, build=BUILD, pid=os.getpid(),
                commit=INFO.get('commit', ''), text=models['textConfigured'], verified=studio.verified(doc),
                lastCheck=datetime.fromtimestamp(finished).isoformat(timespec='seconds') if finished else None,
                actions=[] if cloud else ['cancel'] if data['busy'] else
                ['check'] if ok else ['install', 'import', 'check'])


def record(data):
    if data['busy']:
        return
    summary = {k: data[k] for k in ('status','stage','versions','version','components','lastCheck',
                                   'state','build','models')}
    summary['source'] = data.get('source')
    summary['transfers'] = [{k: d[k] for k in ('file','receivedBytes','source')}
                            for d in data.get('downloads', [])]
    # No paths, provider addresses, user text, API secrets or exception strings.
    with REPORT_LOCK:
        try:
            logs = studio.HOME / 'logs'
            logs.mkdir(exist_ok=True, parents=True)
            for name in ['environment'] + (['last-success'] if data['status']=='ready' else []):
                tmp = logs / (name+'.tmp')
                tmp.write_text(json.dumps(summary, ensure_ascii=False, indent=2), 'utf8')
                tmp.replace(logs / (name+'.json'))
        except OSError:
            pass  # diagnostics must never interrupt startup


def inspect(server, full=False):
    read_database(server.store.file, full)
    if full:
        server.assets.profile_checked = time.time()
    return snapshot(server.assets, 'ready', studio.load())


def handle(handler, endpoint, reply):
    server = handler.server
    manager = server.assets
    try:
        if endpoint == '' and handler.command == 'GET':
            reply(200, inspect(server))
        elif endpoint == '/check' and handler.command == 'POST':
            headers = handler.headers
            if (headers.get_all('Origin') != ['http://' + headers['Host']] or
                    headers.get_all('X-Studio') != [studio.TOKEN] or
                    headers.get('Content-Length', '0') != '0'):
                reply(403, {'error': '请从本机产品重新检查。'})
                return
            with studio.LOCK:
                report = inspect(server, True)
                if manager.cloud:
                    record(report)
                elif not manager.busy:
                    manager.start('check')
                    report = inspect(server)
            reply(202, report)
        else:
            reply(405, {'error':'不支持此操作。'})
    except (sqlite3.Error, OSError, ValueError):
        reply(503, {'error': '工作区或本机配置读取失败，请保留原始数据并检查运行环境。'})


def spawn(port):
    # Embedded Python ignores the working directory by default. The launcher
    # has already selected the application's code folder.
    cmd = [sys.executable, '-B', '-c', "import sys;sys.path.insert(0,'.');import server;server.main()",
           '--port', str(port)]
    with open(studio.HOME / 'logs' / 'service.txt', 'w', encoding='utf8') as out:
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.DEVNULL,
                                close_fds=True, creationflags=subprocess.CREATE_NO_WINDOW)
        print(proc.pid)


def offline():
    """No profile creation, download, browser, or request to a provider."""
    try:
        db = studio.HOME / 'data' / 'knowledge.sqlite'
        if db.exists():
            read_database(db, True)
        profile = studio.HOME / 'settings' / 'models.sqlite'
        if profile.exists():
            read_database(profile, True)
            doc = studio.load()
        else:
            doc = {k: dict(v, key='') for k, v in studio.DEFAULT.items()}
        manager = assets.Manager(studio.HOME)
        manager.cloud = doc['vector']['enabled']
        manager.profile_checked = time.time()
        if not manager.cloud:
            manager.run('check')
        try:
            data = snapshot(manager, 'ready' if db.exists() else 'pending', doc, running=False)
            record(data)
            print(json.dumps(data))
        finally:
            if manager.active:
                manager.active.close()
    except (sqlite3.Error, OSError, ValueError):
        raise SystemExit(2) from None
