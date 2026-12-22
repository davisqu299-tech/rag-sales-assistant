"""Create a self-contained x64 archive from the verified runtime and the tracked application allowlist."""
import hashlib, json, os, re, sys, zipfile
from pathlib import Path
from datetime import datetime, timezone

root=Path(__file__).resolve().parent.parent
lock=json.loads((root/'runtime-lock.json').read_text('utf8'))
slug,page=lock['id'],lock['page']
version=sys.argv[1] if len(sys.argv)>1 else '1.0.0-rc.3'
if not re.fullmatch(r'\d+\.\d+\.\d+(-rc\.\d+)?',version):raise ValueError('Invalid version')
dest=Path(os.environ.get('STUDIO_RELEASE_DIR',root/'release'))
dest.mkdir(exist_ok=True,parents=True)
cache=Path(os.environ.get('STUDIO_TEST_ROOT') or Path(os.environ['LOCALAPPDATA'])/'DavisStudio')/slug
def digest(f):
    with f.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()
engine=cache/'engines'/('core-'+digest(root/'runtime-lock.json')[:12].upper())
if not (engine/'basic-v2').exists():raise SystemExit('Run studio.ps1 prepare first')
files={}
def add(f,name):
    if not f.is_file() or f.is_symlink():raise ValueError(str(f.name))
    if name in files:raise ValueError('Duplicate file')
    if any(part in ('.git','.local','__pycache__','.env','node_modules/.cache','logs','downloads') for part in name.split('/')) or f.suffix in ('.pyc','.sqlite','.sqlite3','.pem','.pfx','.db','.key','.log'):
        raise ValueError('Unexpected private or generated file')
    files[name]=f
def tree(path,at,accept):
    for f in sorted(path.rglob('*')):
        if f.is_file() and not f.is_symlink() and accept(f.relative_to(path)):
            add(f,at+f.relative_to(path).as_posix())

for name in ['studio.ps1','runtime-lock.json','启动产品.cmd','停止产品.cmd','检查运行环境.cmd','首次使用说明.html','README.md','THIRD_PARTY.md']:
    add(root/name,name)
tree(root/'docs','docs/',lambda f:f.suffix in ['.md','.png','.html'])
tree(root/'config_ui','app/config_ui/',lambda f:f.suffix in ['.html','.css','.js'])
if '-rc.' not in version:
    if os.getenv('STUDIO_REDISTRIBUTION_APPROVED')!='yes' or not re.fullmatch('[a-f0-9]{40}', os.getenv('GITHUB_SHA','')):
        raise SystemExit('Formal distribution requires a reviewed commit and distribution approval.')
for module in ('bge_runtime environment contracts evidence_rules knowledge local_vectors model model_assets '
               'pipeline retrieval server steps storage studio').split():
    add(root/(module+'.py'),'app/'+module+'.py')
tree(root/'web','app/web/',lambda f:f.suffix in ('.js','.html','.css','.svg'))
add(root/'sample/示例产品手册.pdf','app/sample/示例产品手册.pdf')
tree(root/'licenses','licenses/',lambda f:f.suffix=='.txt')
tree(engine/'runtime','runtime/',lambda f:'__pycache__' not in f.parts and f.suffix!='.pyc')
meta=json.loads((engine/'vectors.json').read_text('ascii'))
libs=engine/meta['folder']
if libs.parent!=engine: raise ValueError('Bad vector runtime folder')
for key,sha in meta['files'].items():
    f=libs/key
    if digest(f)!=sha: raise ValueError('Runtime integrity error')
    add(f,'runtime/vectors/'+key)
for name in ['msvcp140.dll','msvcp140_1.dll','LICENSE']:
    if 'runtime/vectors/vc/'+name not in files: raise ValueError('VC runtime is incomplete')

model_files={}
for item in lock['files']:
    if item['kind']=='model':
        file=engine/'models'/item['file']
        if digest(file)!=item['sha']: raise ValueError('Model integrity error')
        add(file,'models/'+file.name)
        model_files[file.name]=item['sha']
        revision=item['url'].split('/resolve/')[1].split('/')[0]
for k,f in list(files.items()):
    if k.startswith('runtime/') and f.name.lower().startswith(('license','licence','notice','copyright','thirdpartynotices')):
        add(f,'licenses/'+k)
for required in ('app/config_ui/settings.html','app/config_ui/guide.js','启动产品.cmd','licenses/FlagEmbedding-MIT.txt','licenses/tokenizers-Apache-2.0.txt'):
    assert required in files
model={'source':'Xenova/bge-small-zh-v1.5','revision':revision,'dimensions':512,'sha256':model_files}
asset=dest/'rag-bge-small-zh-v1.5-onnx-512.zip'
# Fixed entry metadata and normalized notices make an unchanged model asset reproducible.
with zipfile.ZipFile(asset,'w') as z:
    def put(key,body):
        info=zipfile.ZipInfo('models/'+key,(2024,1,1,0,0,0))
        info.create_system=0
        z.writestr(info,body)
    for key in sorted(model_files):
        put(key,files['models/'+key].read_bytes())
    put('model-manifest.json',json.dumps(model,sort_keys=True,indent=2))
    put('LICENSES/FlagEmbedding-MIT.txt',files['licenses/FlagEmbedding-MIT.txt'].read_bytes().replace(b'\r\n',b'\n'))
    put('LICENSES/SOURCES.txt',('Original: https://huggingface.co/BAAI/bge-small-zh-v1.5\n'
        'ONNX: https://huggingface.co/Xenova/bge-small-zh-v1.5/tree/'+revision+'\n'))
asset.with_suffix('.zip.sha256').write_text(digest(asset)+'  '+asset.name+'\n',encoding='ascii')
build={'name':slug,'version':version,'commit':os.environ.get('GITHUB_SHA','local-candidate'),
       'target':'windows-x64','builtAt':datetime.now(timezone.utc).isoformat(),
       'python':'3.12.10','model':model,'dependencies':[i['file'] for i in lock['files'] if i['kind'] in ('vc','wheel')],
       'modelArchiveSHA256':digest(asset),
       'files':{name:digest(f) for name,f in sorted(files.items())}}
out=dest/f'{slug}-v{version}-windows-x64.zip'
with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED,compresslevel=3) as z:
    for name,f in sorted(files.items()):z.write(f,name)
    z.writestr('manifest.json',json.dumps(build,ensure_ascii=False,indent=2))
with zipfile.ZipFile(out) as z:
    assert z.testzip() is None
    assert len(z.namelist())==len(files)+1
out.with_suffix('.zip.sha256').write_text(digest(out)+'  '+out.name+'\n',encoding='ascii')
print(out.name,len(files),out.stat().st_size)
