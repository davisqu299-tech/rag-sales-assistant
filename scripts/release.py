"""Windows CI only. Compare to a published release, never just the last push."""
from pathlib import Path
import hashlib
import json
import os
import re
import subprocess
import sys
import zipfile

REPO = 'davisqu299-tech/rag-sales-assistant'
ASSET = 'rag-bge-small-zh-v1.5-onnx-512.zip'
STABLE = re.compile(r'v(\d+)\.(\d+)\.(\d+)$')


def run(*args):
    return subprocess.check_output(args, encoding='utf8').strip()


def api(path):
    return json.loads(run('gh', 'api', 'repos/' + REPO + '/' + path))


def releases():
    pages = json.loads(run('gh', 'api', '--paginate', '--slurp', f'repos/{REPO}/releases?per_page=100'))
    return {r['tag_name']: r for page in pages for r in page}


def number(tag):
    return tuple(map(int, STABLE.fullmatch(tag).groups()))


def stable_tag(records):
    return max((k for k, r in records.items() if STABLE.fullmatch(k) and not r['draft']
                and not r['prerelease']), key=number, default=None)


def choose(stable, changes, selected, approved, run_number):
    if not selected and stable and all(f in ('README.md', 'AGENTS.md') for f in changes):
        return None
    major, minor, patch = number(stable) if stable else (1, 0, -1)
    version = f'{major}.{minor}.{patch+1}'
    if not approved:
        return version + '-rc.' + str(run_number)
    version = selected or version
    if not re.fullmatch(r'\d+\.\d+\.\d+(?:-rc\.\d+)?', version):
        raise ValueError('Invalid version')
    if stable and number('v'+version.split('-')[0]) <= number(stable):
        raise ValueError('Version must increase')
    return version


def plan(sha):
    pr = os.environ['GITHUB_EVENT_NAME'] == 'pull_request'
    stable = None if pr else stable_tag(releases())
    changes = run('git','diff','--name-only',stable,sha).splitlines() if stable else []
    approved = not pr and os.getenv('APPROVED') == 'yes'
    version = choose(stable, changes, os.getenv('SELECTED'), approved, os.environ['GITHUB_RUN_NUMBER'])
    with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf8') as f:
        print('version='+(version or ''), file=f)


def digest(file):
    with file.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def guard(sha):
    if api('commits/main')['sha'] != sha:
        raise RuntimeError('Newer main exists, leaving the stable release unchanged')


def verify_remote(record, files):
    for f in files:
        asset, = [a for a in record['assets'] if a['name'] == f.name]
        if (asset['state'] != 'uploaded' or asset['size'] != f.stat().st_size or
                asset.get('digest') != 'sha256:'+digest(f)):
            raise ValueError('Uploaded asset mismatch: '+f.name)


def stage(sha, tag, archive, kind):
    files = [archive, archive.with_suffix('.zip.sha256')]
    if files[1].read_text('ascii').strip() != digest(archive)+'  '+archive.name:
        raise ValueError('Local checksum mismatch')
    existing = releases().get(tag)
    if existing and not existing['draft']:
        if kind != 'model':
            raise ValueError('Already published')
        verify_remote(existing, files)
        return
    guard(sha)
    if existing:
        if existing['target_commitish'] != sha or existing['name'] != tag:
            raise ValueError('Review conflicting draft before retry')
        run('gh','release','upload',tag, *map(str, files), '--clobber')
    else:
        notes = ('Pinned BGE model for import. See model-manifest.json and LICENSES.' if kind=='model'
                 else 'Windows x64 · 解压完整 ZIP，双击「启动产品.cmd」。源码归档需联网初始化。')
        run('gh','release','create',tag,*map(str,files),'--draft','--target',sha,
            '--title',tag,'--notes',notes + '\n\nCommit '+sha+'\n\nSHA-256 '+digest(archive))
    draft = releases()[tag]
    if not draft['draft'] or draft['target_commitish'] != sha or len(draft['assets']) != 2:
        raise ValueError('Unexpected draft metadata')
    verify_remote(draft, files)
    guard(sha)
    # Publish in a single PATCH only after both uploaded files were verified.
    payload = dict(draft=False, prerelease=kind!='stable', make_latest='true' if kind=='stable' else 'false')
    subprocess.run(['gh','api','--method','PATCH',f'repos/{REPO}/releases/{draft["id"]}',
                    '--input','-','--silent'],input=json.dumps(payload).encode(),check=True)
    verify_remote(api('releases/tags/'+tag), files)


def publish(sha, version):
    if (os.environ['GITHUB_REF'] != 'refs/heads/main' or os.environ['GITHUB_REPOSITORY'] != REPO or
            os.environ['GITHUB_EVENT_NAME'] not in ('push','workflow_dispatch') or os.getenv('APPROVED') != 'yes'):
        raise PermissionError('Release gate closed')
    tag = 'v'+version
    stable = stable_tag(releases())
    if stable and number(stable) >= number(tag.split('-')[0]):
        raise ValueError('Stale version')
    folder = Path('release')
    archive = folder / f'rag-sales-assistant-{tag}-windows-x64.zip'
    with zipfile.ZipFile(archive) as z:
        manifest = json.loads(z.read('manifest.json'))
    if manifest['commit'] != sha or manifest['version'] != version or digest(folder/ASSET) != manifest['modelArchiveSHA256']:
        raise ValueError('Wrong commit or model')
    if '-rc.' not in version:
        stage(sha, 'bge-'+manifest['model']['revision'][:12], folder/ASSET, 'model')
    stage(sha, tag, archive, 'candidate' if '-rc.' in version else 'stable')
    if '-rc.' not in version and api('releases/latest')['tag_name'] != tag:
        raise ValueError('Unexpected latest release')


if __name__ == '__main__':
    head = os.environ['GITHUB_SHA']
    if sys.argv[1] == 'plan':
        plan(head)
    elif sys.argv[1] == 'publish':
        publish(head, os.environ['VERSION'])
    else:
        raise ValueError('Unknown operation')
