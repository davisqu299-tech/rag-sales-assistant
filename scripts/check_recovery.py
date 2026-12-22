"""Run only against the isolated offline server created by verify.ps1."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import sys
import time
import zipfile


def check(port, directory):
    if not os.environ.get('STUDIO_TEST_ROOT') or os.environ.get('STUDIO_OFFLINE') != '1':
        raise RuntimeError('Isolated test profile required')
    origin = 'http://127.0.0.1:'+str(port)
    base = 'local-model'

    def request(route, body=None, expected=200, **headers):
        conn = http.client.HTTPConnection('127.0.0.1',port,timeout=90)
        try:
            conn.request('POST' if body is not None else 'GET','/rag/api/'+route,body,headers)
            reply = conn.getresponse()
            doc = json.loads(reply.read())
            assert reply.status == expected, (route,reply.status)
            return doc
        finally:
            conn.close()

    def expect(state):
        for _ in range(240):
            result = request(base)
            if not result['busy']:
                assert result['state'] == state, result['state']
                return
            time.sleep(.5)
        raise AssertionError('Asset preparation timed out')

    headers = {'Origin':origin,'X-Studio':request('settings')['token'],'Content-Type':'application/octet-stream'}
    initial = request('environment')
    assert initial['status']=='limited' and not initial['localEnvironmentReady']
    assert initial['sampleAvailable'] and initial['stage']==4 and not initial['models']['textConfigured']
    request('environment', expected=403, Origin='https://example.invalid')
    request('environment/check', b'', 403, Origin=origin)
    request('environment/check', b'', 403, **{**headers,'Origin':'https://example.invalid'})
    request(base+'/install', b'', 403, Origin=origin)
    request(base+'/import', b'wrong', 403, **{**headers,'Origin':'https://example.invalid'})
    request(base+'/import', b'wrong', 202, **headers)
    expect('corrupt')
    archive = directory / 'rag-bge-small-zh-v1.5-onnx-512.zip'
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == archive.with_suffix('.zip.sha256').read_text().split()[0]
    request(base+'/import', archive.read_bytes(), 202, **headers)
    expect('ready')
    with zipfile.ZipFile(archive) as z:
        onnx = z.read('models/model.onnx')
        pair = onnx + z.read('models/tokenizer.json')
    request(base+'/import', pair, 202, **headers, **{'X-Onnx-Length':str(len(onnx))})
    expect('ready')
    request(base+'/check', b'', 202, **headers)
    expect('ready')
    request('environment/check', b'', 202, **headers)
    expect('ready')
    final = request('environment')
    assert final['lastCheck'] and final['components']['dimensions']=='ready'
    assert final['status']=='ready' and final['components']['semanticSearch']=='ready'
    print('Local scope, invalid upload, ZIP, pair and inference OK')


if __name__ == '__main__':
    check(int(sys.argv[1]),Path(sys.argv[2]))
