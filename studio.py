"""Local profile. Only the server resolves credentials; network tests require consent."""
import base64, ctypes, json, math, os, re, secrets, socket, sqlite3, sys, threading, time
from pathlib import Path
from urllib.parse import urlsplit
from http.client import HTTPSConnection, HTTPConnection, HTTPException

NAME = "rag-sales-assistant"
ROOT = Path(__file__).resolve().parent
HOME = Path(os.getenv('STUDIO_HOME') or Path(os.getenv('LOCALAPPDATA') or Path.home()/'.local/share')/'DavisStudio'/NAME)
TOKEN = secrets.token_urlsafe(32)
LOCK = threading.RLock()
RAM = {}
SLOTS = {'text':['chat','responses'],'vector':['embeddings']}
DEFAULT = {k:dict(enabled=False, base='', model='', protocol=v[0], timeout=60, reuse=False) for k,v in SLOTS.items()}

def protect(value, decode=False):
    if not value: return ''
    if sys.platform!='win32':
        if decode: return RAM.get(value,'')
        tag=secrets.token_hex(12)
        RAM[tag]=value
        return tag
    class Blob(ctypes.Structure):
        _fields_=[('length',ctypes.c_ulong),('data',ctypes.c_void_p)]
    data=base64.b64decode(value) if decode else value.encode()
    buf=ctypes.create_string_buffer(data)
    src=Blob(len(data),ctypes.addressof(buf))
    out=Blob()
    method=getattr(ctypes.windll.crypt32,'CryptUnprotectData' if decode else 'CryptProtectData')
    if not method(ctypes.byref(src),None,None,None,None,1,ctypes.byref(out)):
        raise ValueError('当前用户无法读取本机密钥，请清除并重新输入。')
    try:
        result=ctypes.string_at(out.data,out.length)
        return result.decode() if decode else base64.b64encode(result).decode()
    finally: ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(out.data))

def database():
    folder=HOME/'settings'
    folder.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(folder/'models.sqlite')
    db.execute('CREATE TABLE IF NOT EXISTS profile(id INTEGER PRIMARY KEY, body TEXT)')
    return db

def load():
    db=database()
    try:
        row=db.execute('SELECT body FROM profile WHERE id=1').fetchone()
        doc=json.loads(row[0]) if row else {}
        for k,v in DEFAULT.items():
            c=doc.setdefault(k,dict(v))
            try: c['key']=protect(c.pop('sealed',''),True)
            except ValueError: c.update(key='',unreadable=True)
        return doc
    finally: db.close()

def save(doc):
    sealed={k:{**{a:v for a,v in c.items() if a in DEFAULT[k]},'sealed':protect(c['key'])} for k,c in doc.items()}
    db=database()
    try:
        with db: db.execute('INSERT OR REPLACE INTO profile VALUES(1,?)',(json.dumps(sealed),))
    finally: db.close()

def check(c):
    u=urlsplit(c['base'])
    if (not u.hostname or u.username is not None or u.password is not None or u.query or u.fragment
        or re.search(r'[\s\\?#]',c['base']) or len(c['base'])>512 or not c['base'].isascii()
        or not (u.scheme=='https' or (u.scheme=='http' and u.hostname in ('localhost','127.0.0.1','::1')))):
        raise ValueError('请填写 HTTPS 基础地址，只有本机可用 HTTP。')
    if u.port==0: raise ValueError('端口无效。')
    if not re.fullmatch(r'[a-zA-Z0-9_.:/@+-]{1,180}',c['model']) or c['model'].lower().startswith('sk-'):
        raise ValueError('请核对模型 ID。')
    if not c['key'] and u.scheme=='https': raise ValueError('请为此接口输入密钥。')
    if c['key'] and not re.fullmatch('[!-~]{1,4096}',c['key']): raise ValueError('密钥不能包含空格或换行。')
    return u

def merge(body):
    old=load()
    doc={}
    for k,allowed in SLOTS.items():
        v=body.get(k,{})
        base=str(v.get('base','')).strip().rstrip('/')
        c={**DEFAULT[k], 'base':base, 'model':str(v.get('model','')).strip(),
           'enabled':v.get('enabled') is True, 'protocol':v.get('protocol',allowed[0]),
           'timeout':int(v.get('timeout') or 60), 'reuse':k!='text' and v.get('reuse') is True}
        if c['protocol'] not in allowed or not 5<=c['timeout']<=300: raise ValueError('协议或超时不正确。')
        c['key']=str(v.get('key','')).strip() or (old[k]['key'] if old[k]['base']==base and not v.get('clear') else '')
        if c['reuse']: c.update(base=doc['text']['base'],key=doc['text']['key'])
        if c['enabled']: check(c)
        doc[k]=c
    return doc

def public(doc):
    return {k:{**{a:c[a] for a in DEFAULT[k]},'hasKey':bool(c['key']),
               'tail':c['key'][-4:] if len(c['key'])>8 else ''} for k,c in doc.items()}

class ApiError(ValueError): pass

def request(c,path,payload=None):
    u=check(c)
    conn=(HTTPSConnection if u.scheme=='https' else HTTPConnection)(u.hostname,u.port,timeout=c['timeout'])
    headers={'Content-Type':'application/json'}
    if c['key']: headers['Authorization']='Bearer '+c['key']
    try:
        conn.request('POST' if payload else 'GET',u.path.rstrip('/')+path,json.dumps(payload).encode() if payload else None,headers)
        res=conn.getresponse()
        raw=res.read(16*1024*1024+1)
        if not 200<=res.status<300:
            if res.status==402 or (res.status==429 and b'insufficient_quota' in raw): raise ApiError('账户余额或可用额度不足。')
            raise ApiError({401:'密钥无效',403:'无模型权限',404:'接口地址或模型 ID 不存在',429:'请求频率受限',400:'请核对协议、输入类型和模型 ID'}.get(res.status,'接口异常或重定向已拒绝')+f'（HTTP {res.status}）')
        try:
            result=json.loads(raw)
            if not isinstance(result,dict) or result.get('error'): raise ValueError()
            return result
        except ValueError: raise ApiError('响应不是可用的 JSON 对象。') from None
    except TimeoutError: raise ApiError('请求超时，请检查网络及超时设置。') from None
    except (OSError,HTTPException): raise ApiError('连接失败，请检查接口地址、网络和证书。') from None
    finally: conn.close()

def generate(c,messages):
    resp=c['protocol']=='responses'
    data=request(c,'/responses' if resp else '/chat/completions',
        dict(model=c['model'],input=messages,text={'format':{'type':'json_object'}}) if resp else
        dict(model=c['model'],messages=messages,response_format={'type':'json_object'}))
    try:
        content=(data.get('output_text') or next(part['text'] for obj in data['output'] for part in obj.get('content',[]) if part.get('type')=='output_text')) if resp else data['choices'][0]['message']['content']
        result=json.loads(content)
        if not isinstance(result,dict): raise ValueError()
        return result,data
    except (ValueError,TypeError,KeyError,IndexError,StopIteration): raise ApiError('未获得符合要求的结构化 JSON 结果。') from None

def test(c,stage,slot):
    start=time.monotonic()
    if stage=='connect':
        data=request(c,'/models')
        if not isinstance(data.get('data'),list): raise ApiError('模型目录不可用，可尝试最小调用。')
        if not any(m.get('id')==c['model'] for m in data['data']): raise ApiError('目录中没有此 ID。请核对或改用最小调用。')
        label='目录可访问，找到模型。尚未验证生成能力'
    elif slot=='vector':
        data=request(c,'/embeddings',dict(model=c['model'],input=['退货规定','售后服务']))
        rows=data.get('data',[])
        if len(rows)!=2 or sorted(x.get('index') for x in rows)!=[0,1]: raise ApiError('向量数量错误。')
        a,b=[x.get('embedding',[]) for x in rows]
        if not a or len(a)!=len(b) or not all(math.isfinite(x) for x in a+b) or not all(any(v) for v in (a,b)): raise ApiError('向量维度或数值不正确。')
        label=f'向量返回正常，{len(a)} 维'
    else:
        prompt='仅返回 JSON {"ok":true}'
        if stage=='business':
            prompt='原文 S1：七天可退。返回 JSON {"answer":"七天","source":"S1"}，必须忠实引用。'
        obj,data=generate(c,[dict(role='user',content=prompt)])
        valid=(obj.get('source')=='S1' and '七天' in str(obj.get('answer'))) if stage=='business' else obj.get('ok') is True
        if not valid: raise ApiError('返回字段或业务依据未通过校验。')
        label='业务样例通过' if stage=='business' else '最小调用通过'
    usage={k:n for k,n in (data.get('usage') or {}).items() if type(n)==int}
    actual=str(data.get('model') or '未返回实际名称')[:120]
    if c['key']: actual=actual.replace(c['key'],'***')
    return f'{label} · {actual} · {round((time.monotonic()-start)*1000)} ms · 用量 {usage or "未返回"}'

VERIFIED = {}


def verified(doc):
    return {key: cfg['enabled'] and VERIFIED.get(key) == cfg for key, cfg in doc.items()}


def local_model(h, endpoint, reply):
    from model_assets import LIMIT
    manager = h.server.assets
    if not endpoint and h.command == 'GET':
        doc = load()
        meta = ROOT.parent / 'manifest.json' if ROOT.name == 'app' else None
        info = json.loads(meta.read_text('utf8')) if meta and meta.exists() else {}
        reply(200, {**manager.status(), 'text': doc['text']['enabled'], 'verified': verified(doc),
                    'version': info.get('version', '源码版'), 'commit': info.get('commit', '')})
        return
    if (h.command != 'POST' or h.headers.get('Origin') != 'http://' + h.headers['Host']
            or h.headers.get_all('X-Studio') != [TOKEN]):
        reply(403, {'error':'请从本机模型设置页重新操作。'})
        return
    size = int(h.headers.get('Content-Length', '0'))
    if endpoint == '/cancel':
        manager.cancelled.set()
    elif endpoint == '/import':
        if not 0 < size <= LIMIT or h.headers.get_content_type() != 'application/octet-stream':
            raise ValueError('请选择本项目的模型 ZIP 或完整的两个模型文件，合计不超过 112 MiB。')
        if not IMPORTING.acquire(False):
            raise ValueError('一次只能导入一个模型。')
        try:
            if manager.busy or manager.cloud:
                raise ValueError('请先结束下载并切换为本地 BGE。')
            h.connection.settimeout(45)
            body = h.rfile.read(size)
            if len(body) != size:
                raise ValueError('文件传输不完整，请重新选择。')
            manager.start('import', body, int(h.headers.get('X-Onnx-Length', '0')))
        finally:
            IMPORTING.release()
    elif endpoint in ('/check', '/install') and not size:
        manager.start('check' if endpoint == '/check' else
                      'repair' if h.headers.get('X-Repair') == '1' else 'install')
    else:
        raise ValueError('不支持此操作。')
    reply(202, manager.status())


IMPORTING = threading.Lock()


def handle(h,path,base,reply):
    local = base+'api/local-model'
    env = base+'api/environment'
    if not path.startswith((local, env)) and path not in (base+'settings',base+'guide.js',base+'guide.css',base+'settings.js',base+'settings.css',base+'api/settings'): return False
    host=h.headers.get('Host')
    if (len(h.headers.get_all('Host', [])) != 1 or len(h.headers.get_all('Origin', [])) > 1
        or host not in (f'127.0.0.1:{h.server.server_port}',f'localhost:{h.server.server_port}')
        or h.headers.get('Sec-Fetch-Site','none') not in ('none','same-origin')
        or h.headers.get('Origin','http://'+host)!='http://'+host):
        reply(403,{'error':'请从本机产品打开设置。'})
        return True
    try:
        if path.startswith(env):
            import environment
            environment.handle(h, path[len(env):], reply)
            return True
        if path.startswith(local):
            local_model(h, path[len(local):], reply)
            return True
        if path!=base+'api/settings':
            name=path.split('/')[-1]
            if name=='settings': name+='.html'
            reply(200,(ROOT/'config_ui'/name).read_bytes(),{'html':'text/html','js':'text/javascript','css':'text/css'}[name.split('.')[-1]]+'; charset=utf-8')
            return True
        if h.command=='GET':
            doc=load()
            reply(200,{'doc':public(doc),'verified':verified(doc),'token':TOKEN,'local':h.server.local_status()})
            return True
        if h.command!='POST' or h.headers.get('Origin')!='http://'+host or h.headers.get('X-Studio')!=TOKEN or h.headers.get_content_type()!='application/json':
            reply(403,{'error':'设置会话失效，请刷新。'})
            return True
        size=int(h.headers['Content-Length'])
        if not 0<size<32768: raise ValueError('请求过大。')
        data=json.loads(h.rfile.read(size))
        op=data['op']
        with LOCK:
            doc=merge(data['doc'])
            if op=='save':
                h.server.apply_settings(doc)
                for slot in doc:
                    if doc[slot] != VERIFIED.get(slot):
                        VERIFIED.pop(slot, None)
                reply(200,{'doc':public(doc),'verified':verified(doc),'message':'已保存在本机。新任务使用新配置。'})
                return True
        if op=='check': message='本地格式检查通过，尚未请求模型。'
        elif op in ('connect','call','business') and data.get('consent') is True and doc[data['slot']]['enabled']:
            slot = data['slot']
            if op == 'business':
                VERIFIED.pop(slot, None)
            message=test(doc[slot],op,slot)
            if op == 'business':
                VERIFIED[slot] = doc[slot]
        else: raise ValueError('请先启用并确认测试。')
        reply(200,{'message':message})
    except (TypeError,AttributeError,IndexError,KeyError,ValueError,OverflowError) as exc:
        reply(400,{'error':str(exc) if isinstance(exc,ValueError) and not isinstance(exc,json.JSONDecodeError) and not str(exc).isascii() else '配置或返回格式错误。'})
    return True

def backup():
    # Back up once per database schema before opening a new release.
    folder=HOME/'backups'
    folder.mkdir(parents=True,exist_ok=True)
    import hashlib
    for p in (HOME/'data').glob('*.sqlite*'):
        if p.suffix not in ('.sqlite','.sqlite3'):continue
        db=sqlite3.connect(p)
        try:
            if db.execute('PRAGMA quick_check').fetchone()[0]!='ok': raise ValueError('数据库检查失败')
            digest=hashlib.sha256(str(db.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall()).encode()).hexdigest()[:12]
            out=folder/(p.name+'-'+digest+'.bak')
            if not out.exists():
                part=out.with_suffix('.tmp')
                dest=sqlite3.connect(part)
                try: db.backup(dest)
                finally: dest.close()
                part.replace(out)
        finally:db.close()

def monitor(server):
    def worker():
        flag=HOME/("stop-"+str(os.getpid()))
        while not flag.exists():time.sleep(.45)
        flag.unlink()
        server.shutdown()
    threading.Thread(target=worker,daemon=True).start()
