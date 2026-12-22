"""Fail closed for local artifacts and known secret formats. No credential values printed."""
from pathlib import Path
import re,sys,zipfile,json,hashlib
root=Path(__file__).resolve().parents[1]
bad=[]
def audit(name,read):
    if re.search(r'(?i)(^|/)(?:\.git/|\.env(?:\.|$)|\.local/|\.venv/|downloads/|logs/)|\.(?:sqlite\d*|db|pfx|key|pem|dpapi|log|pyc)$',name):
        bad.append(name)
    if name.startswith(('runtime/','licenses/','app/node_modules/')):return
    if Path(name).suffix in ('.js','.jsx','.py','.mjs','.ps1','.cmd','.md','.json','.html','.yml','.txt','.css'):
        content=read()
        if re.search(rb'(?i)-----BEGIN (?:RSA |EC )?PRIVATE KEY-----|(?:sk-|gh[pousr]_)[a-zA-Z0-9_-]{28,}|github_pat_[a-zA-Z0-9_]{20,}|[A-Z]:[\\/]Users[\\/][^\\/]+\x5c|\.ngrok-free\.dev|/internal/(?:rag|video|outreach)/|X-Work[b]ench-Ticket',content):
            bad.append(name)
if len(sys.argv)>1:
    with zipfile.ZipFile(sys.argv[1]) as z:
        index=json.loads(z.read('manifest.json'))['files']
        assert set(index)|{'manifest.json'}==set(z.namelist()) and len(index)+1==len(z.namelist())
        assert all(key in index for key in ('runtime/python.exe','runtime/vectors/vc/msvcp140_1.dll',
                   'models/model.onnx','models/tokenizer.json','app/server.py','app/model_assets.py',
                   'licenses/tokenizers-Apache-2.0.txt','licenses/FlagEmbedding-MIT.txt'))
        for name,digest in index.items():
            assert not name.startswith('/') and '..' not in name.split('/') and '\\' not in name and ':' not in name
            assert hashlib.sha256(z.read(name)).hexdigest()==digest
            if name.startswith('app/') or not name.startswith(('runtime/','licenses/','models/')):
                assert (root/name.removeprefix('app/')).read_bytes()==z.read(name)
            audit(name,lambda:z.read(name))
else:
    import os
    for folder,sub,files in os.walk(root):
        sub[:]=[s for s in sub if s not in ('.git','.venv','__pycache__','node_modules','dist','release')]
        for n in files:
            f=Path(folder)/n
            audit(f.relative_to(root).as_posix(),f.read_bytes)
if bad:raise SystemExit('Review these files: '+', '.join(bad))
print('Scope and secret patterns OK')
