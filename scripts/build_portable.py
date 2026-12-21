"""Create a self-contained x64 archive from the verified runtime and the tracked application allowlist."""
import hashlib, json, os, re, sys, zipfile
from pathlib import Path

root=Path(__file__).resolve().parent.parent
lock=json.loads((root/'runtime-lock.json').read_text('utf8'))
slug,page=lock['id'],lock['page']
version=sys.argv[1] if len(sys.argv)>1 else '1.0.0-rc.1'
if not re.fullmatch(r'\d+\.\d+\.\d+(-rc\.\d+)?',version):raise ValueError('Invalid version')
dest=Path(os.environ.get('STUDIO_RELEASE_DIR',root/'release'))
dest.mkdir(exist_ok=True,parents=True)
cache=Path(os.environ.get('STUDIO_TEST_ROOT') or Path(os.environ['LOCALAPPDATA'])/'DavisStudio')/slug
def digest(f):
    with f.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()
engine=cache/'engines'/digest(root/'runtime-lock.json')[:12].upper()
if not (engine/'ready').exists():raise SystemExit('Run studio.ps1 prepare first')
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
if page=='video':
    for name in ['server','shared','dist','media']:
        tree(root/name,'app/'+name+'/',lambda f:f.suffix in ('.mjs','.css','.js','.jpg','.mp4'))
    for name in ['ui/index.html','package.json','package-lock.json']:add(root/name,'app/'+name)
    modules=root/'node_modules'
    prod={k[len('node_modules/'):].split('/node_modules/')[0] for k,d in json.loads((root/'package-lock.json').read_text('utf8'))['packages'].items() if k and not d.get('dev')}
    for dep in sorted(prod):
        path=modules/dep
        if path.exists():
            tree(path,'app/node_modules/'+dep+'/',lambda f: not any(x in f.parts for x in ['test','tests','benchmarks','example','examples','.github','.git','__tests__','.bin']) and f.suffix not in ('.pem','.pfx','.key','.crt','.map','.ts'))
    for name in ['node.exe','LICENSE']:
        relative='runtime/node-v24.14.0-win-x64/'+name
        add(engine/relative,relative)
    for name in ['bin/ffmpeg.exe','bin/ffprobe.exe','LICENSE','README.txt']:
        relative='runtime/ffmpeg-8.1.2-essentials_build/'+name
        add(engine/relative,relative)
    if not '-rc.' in version and os.getenv('STUDIO_REDISTRIBUTION_APPROVED')!='yes':
        raise SystemExit('Distribution review required for video tools and sample media.')
else:
    for f in sorted(root.glob('*.py')):
        if not f.name.startswith('test'):add(f,'app/'+f.name)
    tree(engine/'runtime','runtime/',lambda f: '__pycache__' not in f.parts and f.suffix!='.pyc' and 'tests' not in f.parts and 'test' not in f.parts)
    if page=='rag':
        tree(root/'web','app/web/',lambda f:f.suffix in ('.js','.html','.css','.svg'))
        add(root/'sample/示例产品手册.pdf','app/sample/示例产品手册.pdf')
        for item in lock['files']:
            if item['kind']=='model':
                file=engine/'models'/item['file']
                if digest(file)!=item['sha']:raise ValueError('Model integrity error')
                add(file,'models/'+file.name)
    else:
        add(root/'catalog.py.in','app/catalog.py.in')
        add(root/'.outreach-artwork.json','app/.outreach-artwork.json')
        tree(root/'artwork','app/artwork/',lambda f:f.suffix=='.webp')
        tree(root/'ui','app/ui/',lambda f:f.suffix in ('.html','.css','.js','.webp'))
for k,f in list(files.items()):
    if k.startswith(('runtime/','app/node_modules/')) and f.name.lower().startswith(('license','licence','notice','copyright')):
        add(f,'licenses/'+k)
for required in ('app/config_ui/settings.html','app/config_ui/guide.js','启动产品.cmd'):
    assert required in files
build={'name':slug,'version':version,'commit':os.environ.get('GITHUB_SHA','local-candidate'),'target':'windows-x64',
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
