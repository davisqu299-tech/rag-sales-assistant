"""Exercise only local profiles, test streams and fixed data. No API or live downloads."""
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import environment
import model_assets as assets
import studio


class Environments(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.manager = assets.Manager(self.root)
        self.manager.cache.mkdir()
        self.profile = {k:dict(v, key='') for k,v in studio.DEFAULT.items()}

    def download(self, headers, status=200):
        with patch.dict(os.environ, STUDIO_OFFLINE='0'), patch('urllib.request.build_opener') as build:
            received = []
            reply = io.BytesIO(b'efgh')
            reply.headers, reply.status = headers, status
            build.return_value.open.return_value = reply
            assets.stream_file('https://example.invalid/', self.root/'file.partial',
                               lambda *args: received.append(args), lambda:None)
            return received

    def test_progress_range_includes_partial(self):
        (self.root/'file.partial').write_bytes(b'abcd')
        self.assertEqual(self.download({'Content-Range':'bytes 4-7/8', 'Content-Length':'4'},206),
                         [(50,4,8),(100,8,8)])
        self.assertEqual((self.root/'file.partial').read_bytes(), b'abcdefgh')

    def test_unknown_total_does_not_fake_completion(self):
        self.assertEqual(self.download({}), [(None,0,None),(None,4,None)])

    def test_broken_transfer_preserves_progress(self):
        with self.assertRaises(ConnectionError):
            self.download({'Content-Length':'100'})
        self.assertEqual((self.root/'file.partial').read_bytes(), b'efgh')

    def test_reject_wrong_digest(self):
        with patch.dict(os.environ, STUDIO_OFFLINE='0'), patch('urllib.request.build_opener') as build:
            reply = io.BytesIO(b'bad')
            reply.headers, reply.status = {'Content-Length':'3'}, 200
            build.return_value.open.return_value = reply
            with self.assertRaises(assets.Corrupt):
                self.manager.fetch('model.onnx','https://example.invalid/','0'*64)
        self.assertFalse((self.manager.cache/'model.onnx').exists())
        self.assertFalse(self.manager.status()['ready'])

    def test_progress_shared_by_both_views(self):
        def read(url, path, progress, stop):
            progress(68, 68, 100)
            data = environment.snapshot(self.manager, 'ready', self.profile)
            self.assertEqual(data['status'],'preparing')
            self.assertTrue(data['webReady'] and data['sampleAvailable'])
            self.assertEqual(data['download'], self.manager.status()['download'])
            self.assertEqual(data['download']['receivedBytes'],68)
            self.assertEqual(data['download']['source'], 'Hugging Face')
            self.assertFalse(data['localEnvironmentReady'])
            stop()
            raise assets.Cancelled()
        self.manager.busy = True
        with patch('model_assets.stream_file', read), self.assertRaises(assets.Cancelled):
            self.manager.fetch('model.onnx', 'https://example.invalid/', '0'*64)

    def test_cloud_without_requests_no_secrets(self):
        self.profile['vector'].update(enabled=True,base='https://example.invalid',
                                      key='private-test', model='example-vector')
        self.manager.cloud = True
        with patch('studio.HOME', self.root), patch('studio.request') as request:
            data = environment.snapshot(self.manager, 'ready', self.profile)
            self.assertFalse(data['models']['vectorVerified'])
            self.assertTrue(data['localEnvironmentReady'])
            self.assertEqual(data['components']['bge'], 'skipped')
            environment.record(data)
            self.manager.cloud = False
            environment.record(environment.snapshot(self.manager, 'ready', self.profile))
            request.assert_not_called()
        saved = self.root / 'logs' / 'last-success.json'
        self.assertEqual(json.loads(saved.read_text('utf8'))['state'],'cloud')
        self.assertEqual(json.loads((saved.parent/'environment.json').read_text('utf8'))['status'],'limited')
        for secret in ('private-test',str(self.root),'example.invalid','example-vector'):
            self.assertNotIn(secret, saved.read_text('utf8') + json.dumps(data))

    def test_offline_incomplete_does_not_download(self):
        with patch('model_assets.stream_file') as download:
            self.manager.run('check')
            download.assert_not_called()
        self.assertFalse(self.manager.status()['ready'])

    def test_failed_database_not_replaced(self):
        broken = self.root/'bad.sqlite'
        broken.write_bytes(b'not-a-valid-database')
        with self.assertRaises(sqlite3.DatabaseError):
            environment.read_database(broken, True)
        self.assertEqual(broken.read_bytes(), b'not-a-valid-database')

    def test_deleted_files_invalidate_previous_success(self):
        from unittest.mock import Mock
        m = self.manager
        m.active = Mock()
        m.active.proc.poll.return_value = None
        file = self.root/'model.onnx'
        file.write_bytes(b'test')
        m.files = [(file, file.stat().st_size, file.stat().st_mtime_ns)]
        m.update('ready',assets.READY)
        self.assertTrue(m.status()['ready'])
        file.unlink()
        self.assertEqual(m.status()['state'],'corrupt')
        self.assertFalse(m.status()['ready'])
