"""Optional, pinned CPU retrieval. No model or native imports on the HTTP path."""
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zlib
import urllib.error
import urllib.request
import zipfile

import bge_runtime
from local_vectors import FILES, LocalVectors, REVISION, matches
import studio

APP = Path(__file__).resolve().parent
ROOT = APP.parent if APP.name == 'app' and (APP.parent / 'manifest.json').is_file() else APP
LOCK = json.loads((ROOT / 'runtime-lock.json').read_text('utf-8-sig'))
SIGNATURE = hashlib.sha256((ROOT / 'runtime-lock.json').read_bytes()).hexdigest()[:12].upper()
MODELS = {Path(name).name: sha for name, sha in FILES.items()}
ARCHIVE = 'rag-bge-small-zh-v1.5-onnx-512.zip'
RELEASE = 'https://github.com/davisqu299-tech/rag-sales-assistant/releases'
ASSET = RELEASE + '/download/bge-' + REVISION[:12] + '/' + ARCHIVE
LIMIT = 112 * 1024 * 1024
READY = '本地 BGE 已就绪 · CPU · 512 维 · 语义检索通过'


class Corrupt(ValueError):
    pass


class Cancelled(Exception):
    pass


class SecureRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith('https://'):
            raise OSError('HTTPS required')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def stream_file(url, target, progress, stop):
    """Resume only a matching range. Never append a full response to partial bytes."""
    if os.environ.get('STUDIO_OFFLINE') == '1':
        raise ConnectionError()
    opener = urllib.request.build_opener(SecureRedirect)
    offset = target.stat().st_size if target.is_file() else 0
    headers = {'Range': 'bytes=%s-' % offset} if offset else {}
    try:
        response = opener.open(urllib.request.Request(url, headers=headers), timeout=15)
    except urllib.error.HTTPError as e:
        if e.code != 416 or not offset:
            raise
        target.unlink()
        return stream_file(url, target, progress, stop)
    with response:
        if response.status == 200:
            offset = 0
        elif response.status != 206 or not response.headers.get('Content-Range', '').startswith(f'bytes {offset}-'):
            raise OSError('Range')
        length = int(response.headers.get('Content-Length') or 0)
        total = offset + length if length else None
        if response.status == 206:
            size = response.headers['Content-Range'].split('/')[-1]
            total = int(size) if size.isdigit() else None
        received = offset
        def report():
            progress(min(100, received * 100 // total) if total else None, received, total)
        report()
        since = time.monotonic()
        checkpoint = received
        with target.open('ab' if offset else 'wb') as f:
            while True:
                stop()
                block = response.read1(128 * 1024)
                if not block:
                    break
                received += len(block)
                if received > LIMIT:
                    raise Corrupt()
                f.write(block)
                report()
                if time.monotonic() - since >= 90:
                    if received - checkpoint < 1024:
                        raise TimeoutError()
                    since, checkpoint = time.monotonic(), received
        if total and received != total:
            raise ConnectionError()


def unpack_model(source, dest):
    # Never extract arbitrary entries, paths, links, or manifest-supplied checksums.
    try:
        with zipfile.ZipFile(source) as archive:
            for name, sha in MODELS.items():
                key = 'models/' + name
                if archive.namelist().count(key) != 1 or archive.getinfo(key).file_size > LIMIT:
                    raise Corrupt()
                with archive.open(key) as inp, (dest / name).open('wb') as out:
                    shutil.copyfileobj(inp, out)
                if not matches(dest / name, sha):
                    raise Corrupt()
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, zlib.error) as exc:
        raise Corrupt() from exc


def inference_worker(directory):
    # A broken native runtime or DLL must not terminate the web server.
    if os.name == 'nt':
        import ctypes
        vc = Path(sys.argv[2]) / 'vc'
        dll_dir = os.add_dll_directory(str(vc))
        runtimes = [ctypes.WinDLL(str(vc / name)) for name in ('msvcp140.dll', 'msvcp140_1.dll')]
    vectors = LocalVectors(Path(directory))
    good, bad, q = vectors.embeddings(['退款申请请前往售后中心。', '今天天气晴朗。',
                                       vectors.QUERY_PREFIX + '退货在哪里办理？'])
    if not all(map(bge_runtime.valid, (good, bad, q))) or vectors.np.dot(q, good) <= vectors.np.dot(q, bad):
        raise RuntimeError('semantic check')
    print('ready', flush=True)
    for line in sys.stdin:
        print(json.dumps(vectors.embeddings(json.loads(line)), allow_nan=False), flush=True)


class Worker:
    LOCAL, URL, EMBED = True, LocalVectors.URL, LocalVectors.EMBED

    def __init__(self, libs, directory):
        self.lock = threading.Lock()
        code = ("import sys;sys.path[:0]=sys.argv[1:3];from model_assets import inference_worker;"
                "inference_worker(sys.argv[3])")
        self.proc = subprocess.Popen([sys.executable, '-B', '-c', code, str(APP), str(libs), str(directory)],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     encoding='utf8', creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        watchdog = threading.Timer(60, self.proc.kill)
        watchdog.start()
        try:
            if self.proc.stdout.readline().strip() != 'ready':
                self.close()
                raise RuntimeError('inference')
        finally:
            watchdog.cancel()

    def embeddings(self, texts):
        with self.lock:
            self.proc.stdin.write(json.dumps(texts) + '\n')
            self.proc.stdin.flush()
            return json.loads(self.proc.stdout.readline())

    def close(self):
        with self.lock:
            self.proc.stdin.close()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
            self.proc.stdout.close()


def complete(folder):
    return all(matches(folder / name, sha) for name, sha in MODELS.items())


class Manager:
    def __init__(self, home, on_change=None):
        self.cache = home / 'downloads'
        self.engine = home / 'engines' / ('core-' + SIGNATURE)
        self.models = self.engine / 'models'
        self.portable = ROOT != APP
        self.active = None
        self.on_change = on_change
        self.lock = threading.RLock()
        self.cancelled = threading.Event()
        self.cloud = False
        self.busy = False
        self.dependencies = ('numpy', 'onnxruntime', 'tokenizers', 'vc')
        self.files = ()
        self.finished = None
        self.reset()
        self.update('missing', '本地模型尚未安装。')

    def reset(self):
        self.components = dict.fromkeys((*self.dependencies, 'vectorRuntime', 'bge', 'tokenizer',
                                         'dimensions', 'semanticSearch'), 'pending')
        self.downloads = {}
        self.checked_files = set()
        self.source = None
        self.current = None
        self.checked = None
        self.installed = False

    def mark(self, state, *names):
        with self.lock:
            self.components.update(dict.fromkeys(names, state))

    def remember_files(self, directory, libs):
        paths = [directory / name for name in MODELS]
        paths.extend(libs / 'vc' / name for name in ('msvcp140.dll', 'msvcp140_1.dll'))
        paths.extend(libs / name / '__init__.py' for name in self.dependencies[:3])
        self.files = [(p, p.stat().st_size, p.stat().st_mtime_ns) for p in paths]

    def intact(self):
        try:
            for path, size, mtime in self.files:
                st = path.stat()
                if (st.st_size, st.st_mtime_ns) != (size, mtime):
                    return False
            return bool(self.files)
        except OSError:
            return False

    def update(self, state, message, percent=None, download=None):
        with self.lock:
            self.info = dict(state=state, message=message, progress=percent, download=download)

    def status(self):
        with self.lock:
            if self.cloud:
                return dict(state='cloud', message='当前使用云端向量服务。', busy=False, ready=False,
                            download=None, components=dict.fromkeys(self.components, 'skipped'))
            if not self.busy and self.info['state'] == 'ready':
                if not self.active or self.active.proc.poll() is not None:
                    self.mark('failed', 'semanticSearch', 'vectorRuntime')
                    self.update('runtime', '本机推理服务已中断，请重新自检。')
                elif not self.intact():
                    self.mark('failed', 'bge', 'semanticSearch')
                    self.update('corrupt', '本地模型或推理组件已变化，请重新检查或修复。')
            return dict(self.info, busy=self.busy, ready=not self.busy and self.info['state'] == 'ready',
                        components=self.components.copy(), downloads=list(self.downloads.values()),
                        verifiedFiles=sorted(self.checked_files),
                        source=self.source, file=self.current, checkedAt=self.checked,
                        installed=self.installed)

    def stop_if_cancelled(self):
        if self.cancelled.is_set():
            raise Cancelled()

    def fetch(self, name, url, sha=None):
        self.stop_if_cancelled()
        file = self.cache / name
        part = file.with_suffix(file.suffix + '.partial')
        if sha and matches(file, sha):
            return file
        key = 'bge' if name in (ARCHIVE, 'model.onnx') else 'tokenizer' if name in MODELS else 'vectorRuntime'
        self.current = name
        if not sha or not matches(part, sha):
            source = ('GitHub' if url == ASSET else 'Hugging Face' if name in MODELS else 'PyPI')
            self.mark('downloading', key)
            def progress(pct, received=0, total=None):
                detail = dict(file=name, receivedBytes=received, totalBytes=total, percent=pct,
                              source=source, attempt=attempt+1, component=key)
                with self.lock:
                    self.downloads[name] = detail
                    self.update('download', '正在下载 ' + name, pct, detail)
            for attempt in range(2):
                progress(None, part.stat().st_size if part.exists() else 0)
                try:
                    stream_file(url, part, progress, self.stop_if_cancelled)
                    break
                except (OSError, http.client.HTTPException) as error:
                    self.stop_if_cancelled()
                    if attempt or not sha or getattr(error, 'code', None) in (403,404):
                        raise ConnectionError() from None
        self.stop_if_cancelled()
        self.mark('verifying', key)
        self.update('verify', '正在校验 ' + name)
        if sha and not matches(part, sha):
            part.unlink()
            raise Corrupt()
        if not sha:
            return part
        part.replace(file)
        with self.lock:
            self.checked_files.add(name)
        return file

    def libraries(self, check, repair):
        if self.portable and not repair:
            libs = ROOT / 'runtime/vectors'
            entries = json.loads((ROOT / 'manifest.json').read_text('utf8'))['files']
            pinned = [(key, sha) for key, sha in entries.items() if key.startswith('runtime/vectors/')]
            if pinned and all(matches(ROOT / key, sha) for key, sha in pinned):
                return libs
        marker = self.engine / 'vectors.json'
        if marker.exists() and not repair:
            try:
                meta = json.loads(marker.read_text())
                libs = self.engine / meta['folder']
                if libs.parent == self.engine and meta['files'] and all(
                        matches(libs / key, digest) for key, digest in meta['files'].items()):
                    return libs
            except (KeyError, ValueError, OSError):
                pass
        if check:
            self.mark('missing', *self.dependencies)
            raise RuntimeError('runtime')
        self.mark('missing', 'vectorRuntime', *self.dependencies)
        vc = next(item for item in LOCK['files'] if item['kind'] == 'vc')
        redist = self.fetch(vc['file'], vc['url'], vc['sha'])
        wheels = [self.fetch(item['file'], item['url'], item['sha']) for item in LOCK['files']
                  if item['kind'] == 'wheel' and not item['file'].startswith('pypdf-')]
        self.current = None
        self.installed = True
        self.mark('installing', 'vectorRuntime', *self.dependencies)
        self.update('verify', '正在安装 CPU 推理组件…')
        libs = Path(tempfile.mkdtemp(prefix='vectors-', dir=self.engine))
        try:
            (libs / 'vc').mkdir()
            with zipfile.ZipFile(redist) as binary:
                for name in ['msvcp140.dll', 'msvcp140_1.dll', 'LICENSE']:
                    key, = [k for k in binary.namelist() if k.endswith('/' + name) and '/Scripts/' not in k]
                    (libs / 'vc' / name).write_bytes(binary.read(key))
            for wheel in wheels:
                self.stop_if_cancelled()
                with zipfile.ZipFile(wheel) as z:
                    z.extractall(libs, [n for n in z.namelist() if not {'test','tests'} & set(n.split('/'))])
            files = {f.relative_to(libs).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest()
                     for f in libs.rglob('*') if f.is_file()}
            tmp = marker.with_suffix('.tmp')
            tmp.write_text(json.dumps(dict(folder=libs.name, files=files)), encoding='ascii')
            tmp.replace(marker)
        except Exception:
            shutil.rmtree(libs, ignore_errors=True)
            raise
        return libs

    def obtain(self, folder, upload, split):
        self.source = '手动导入'
        if upload is not None:
            self.mark('verifying', 'bge', 'tokenizer')
            if split:
                if not 0 < split < len(upload):
                    raise Corrupt()
                (folder / 'model.onnx').write_bytes(memoryview(upload)[:split])
                (folder / 'tokenizer.json').write_bytes(memoryview(upload)[split:])
            else:
                unpack_model(io.BytesIO(upload), folder)
        elif complete(self.cache):
            self.source = "下载缓存"
            for name in MODELS:
                shutil.copyfile(self.cache / name, folder / name)
        elif any(matches(self.models / name, sha) or matches(self.cache / name, sha)
                 for name, sha in MODELS.items()):
            # A partial local pair only needs the absent file.
            self.source = '本机缓存'
            for item in LOCK['files']:
                if item['kind'] == 'model':
                    name = item['file']
                    valid = next((p/name for p in (self.models,self.cache) if matches(p/name,MODELS[name])),None)
                    if not valid:
                        self.source = 'Hugging Face'
                        valid = self.fetch(name, item['url'], MODELS[name])
                    shutil.copyfile(valid, folder / name)
        else:
            try:
                self.source = "GitHub"
                part = self.fetch(ARCHIVE, ASSET)
                try:
                    unpack_model(part, folder)
                    with self.lock:
                        self.checked_files.add(ARCHIVE)
                finally:
                    part.unlink(missing_ok=True)
            except (OSError, ValueError, EOFError, RuntimeError) as error:
                self.stop_if_cancelled()
                try:
                    self.source = 'Hugging Face'
                    for item in LOCK['files']:
                        if item['kind'] == 'model':
                            name = item['file']
                            shutil.copyfile(self.fetch(name, item['url'], MODELS[name]), folder / name)
                except OSError:
                    if isinstance(error, Corrupt):
                        raise error
                    raise
        self.mark('verifying', 'bge', 'tokenizer')
        self.update('verify', '正在检查模型和分词文件…')
        for name, sha in MODELS.items():
            if not matches(folder / name, sha):
                self.current = name
                raise Corrupt()
        self.current = None
        self.mark('ready', 'bge', 'tokenizer')

    def run(self, action, upload=None, split=0):
        new = None
        try:
            self.engine.mkdir(parents=True, exist_ok=True)
            self.cache.mkdir(exist_ok=True)
            self.mark('checking', 'vectorRuntime', *self.dependencies, 'bge', 'tokenizer')
            paths = ([ROOT / 'models'] if self.portable else []) + [self.models]
            directory = next((p for p in paths if complete(p)), None)
            if directory:
                self.source = '内置' if directory != self.models else '本机缓存'
                self.mark('reused', 'bge', 'tokenizer')
            else:
                for name, sha in MODELS.items():
                    key = 'bge' if name == 'model.onnx' else 'tokenizer'
                    self.mark('reused' if any(matches(p/name, sha) for p in paths) else 'missing', key)
            with tempfile.TemporaryDirectory(dir=self.engine) as tmp:
                stage = Path(tmp)
                if upload is not None:
                    self.obtain(stage, upload, split)
                    directory = stage
                libs = self.libraries(action == 'check', action == 'repair')
                self.mark('ready' if self.installed else 'reused', 'vectorRuntime', *self.dependencies)
                if directory is None:
                    if action == 'check':
                        self.current = 'model.onnx' if self.components['bge']=='missing' else 'tokenizer.json'
                        raise Corrupt()
                    self.obtain(stage, upload, split)
                    directory = stage
                self.stop_if_cancelled()
                self.current = None
                self.mark('testing', 'semanticSearch', 'dimensions')
                self.update('loading', '正在验证 CPU 推理与语义检索…')
                new = Worker(libs, directory)
                self.stop_if_cancelled()
                with studio.LOCK:
                    self.stop_if_cancelled()
                    if directory == stage:
                        # Every accepted pair has the same immutable revision. Never
                        # replace an already valid copy that another worker may use.
                        self.models.mkdir(exist_ok=True)
                        for name, sha in MODELS.items():
                            if not matches(self.models / name, sha):
                                (stage / name).replace(self.models / name)
                    self.remember_files(self.models if directory == stage else directory, libs)
                    if self.on_change:
                        self.on_change(new)
                    previous, self.active = self.active, new
                new = None
                self.mark('ready', 'semanticSearch', 'dimensions')
                self.update('ready', READY)
                if previous:
                    previous.close()
        except Cancelled:
            self.update('cancelled', '已取消。重新下载时会尝试续传。')
        except (Corrupt, zipfile.BadZipFile):
            self.update('corrupt', (self.current + ' ' if self.current else '') + '文件缺失、损坏或版本不符。请重新下载或导入本项目指定的两个文件。')
        except OSError as e:
            if getattr(e, 'errno', None) == 28:
                self.update('disk', '磁盘空间不足，清理后请重试。')
            elif self.info['state'] == 'download':
                self.update('network', '下载服务暂时无法连接。请重试、导入模型或选用云端向量。')
            else:
                self.update('runtime', '请检查文件权限和运行组件，再尝试修复。')
        except Exception:
            self.update('runtime', '本机推理组件加载失败。请修复运行环境，并检查 Windows x64 运行库。')
        finally:
            if new:
                new.close()
            with self.lock:
                self.checked = time.time()
                state = self.info['state']
                if state == 'runtime' and self.components['dimensions'] == 'testing':
                    self.mark('failed', *self.dependencies)
                if state != 'ready':
                    label = 'cancelled' if state == 'cancelled' else 'failed'
                    for name, value in self.components.items():
                        if value not in ('ready', 'reused', 'missing', 'pending'):
                            self.components[name] = label
                    if state == 'runtime':
                        self.mark(label, 'vectorRuntime')
                    if state == 'corrupt':
                        self.mark(label, 'tokenizer' if self.current == 'tokenizer.json' else 'bge')
                self.busy = False
            if self.finished:
                self.finished()

    def start(self, action='install', upload=None, split=0):
        with self.lock:
            if self.cloud or self.busy:
                raise ValueError('当前使用云端向量或已有任务正在准备。')
            self.reset()
            self.busy = True
            self.cancelled.clear()
            self.update('verify', '正在检查本机文件…')
            self.thread = threading.Thread(target=self.run, args=(action, upload, split), daemon=True)
            self.thread.start()


def prepare(check=False):
    manager = Manager(studio.HOME)
    manager.run('check' if check else 'install')
    print(manager.status()['message'])
    if manager.active:
        manager.active.close()
    elif not check:
        raise SystemExit(1)
