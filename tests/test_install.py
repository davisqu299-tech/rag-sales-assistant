"""No network access or user credentials. Run under the isolated bootstrap."""
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import model_assets as assets
import studio


class Downloads(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.home = Path(root.name)
        self.manager = assets.Manager(self.home)
        self.manager.cache.mkdir()
        self.manager.engine.mkdir(parents=True)

    def test_resume_and_restart(self):
        target = self.home / 'a.partial'
        target.write_bytes(b'abc')

        class Reply(io.BytesIO):
            headers = {'Content-Length':'3', 'Content-Range':'bytes 3-5/6'}
            status = 206

        with patch.dict(os.environ, STUDIO_OFFLINE='0'), patch('urllib.request.build_opener') as create:
            get = create.return_value.open
            get.return_value = Reply(b'def')
            assets.stream_file('https://example.invalid/', target, lambda *args:None, lambda:None)
            self.assertEqual(get.call_args.args[0].headers['Range'], 'bytes=3-')
            self.assertEqual(target.read_bytes(), b'abcdef')
            get.return_value = Reply(b'xyz')
            get.return_value.status = 200
            assets.stream_file('https://example.invalid/', target, lambda *args:None, lambda:None)
            self.assertEqual(target.read_bytes(), b'xyz')

    def test_cancel_preserves_bytes(self):
        def partial(url, file, progress, stop):
            file.write_bytes(b'ab')
            progress(42)
            self.assertEqual(self.manager.status()['progress'], 42)
            self.manager.cancelled.set()
            stop()

        with patch('model_assets.stream_file', partial):
            with self.assertRaises(assets.Cancelled):
                self.manager.fetch('sample','https://example.invalid/')
        self.assertEqual((self.manager.cache / 'sample.partial').read_bytes(), b'ab')

    def test_no_network_when_cloud_selected(self):
        self.manager.cloud = True
        with patch('model_assets.stream_file') as download, self.assertRaises(ValueError):
            self.manager.start()
        download.assert_not_called()
        self.assertEqual(self.manager.status()['state'], 'cloud')

    def test_corrupt_and_untrusted_names(self):
        raw = io.BytesIO()
        with zipfile.ZipFile(raw, 'w') as z:
            z.writestr('../untrusted', b'bad')
            z.writestr('models/model.onnx', b'wrong')
        with self.assertRaises(assets.Corrupt):
            assets.unpack_model(raw, self.manager.cache)
        self.assertFalse((self.home / 'untrusted').exists())
        with self.assertRaises(assets.Corrupt):
            self.manager.obtain(self.manager.cache, b'wrong', 2)

    def test_both_sources_down_and_no_parallel_task(self):
        m = self.manager
        m.busy = True
        with self.assertRaises(ValueError):
            m.start()
        with patch.object(m, 'libraries'), patch('model_assets.stream_file', side_effect=TimeoutError()) as get:
            m.run('install')
            self.assertEqual(m.status()['state'], 'network')
            urls = [c.args[0] for c in get.call_args_list]
            self.assertEqual(urls[0], assets.ASSET)
            self.assertTrue(urls[-1].startswith('https://huggingface.co/'))

    def test_native_failure(self):
        with patch.object(self.manager,'libraries',side_effect=RuntimeError()):
            self.manager.run('install')
        self.assertEqual(self.manager.status()['state'], 'runtime')
        self.assertFalse(self.manager.status()['ready'])

    def test_cached_github_and_imports(self):
        source = Path(os.environ.get('RAG_BGE_DIR', 'missing'))
        if not assets.complete(source):
            self.skipTest('Run the full Windows bootstrap to exercise the pinned fixture')
        model = (source / 'model.onnx').read_bytes()
        tokens = (source / 'tokenizer.json').read_bytes()
        raw = io.BytesIO()
        with zipfile.ZipFile(raw, 'w') as z:
            z.writestr('models/model.onnx', model)
            z.writestr('models/tokenizer.json', tokens)
        with patch.object(self.manager, 'fetch', return_value=self.home/'resource.zip') as fetch:
            (self.home/'resource.zip').write_bytes(raw.getvalue())
            self.manager.obtain(self.manager.cache, None, 0)
            fetch.assert_called_once_with(assets.ARCHIVE, assets.ASSET)
        self.manager.obtain(self.manager.cache, model+tokens, len(model))
        self.manager.obtain(self.manager.cache, raw.getvalue(), 0)
        self.assertTrue(assets.complete(self.manager.cache))

    def test_secret_lifecycle_and_host_change(self):
        with patch.object(studio, 'HOME', self.home), patch('studio.request') as request:
            profile = {'text':dict(enabled=True,base='https://example.invalid/v1',model='fake',
                                   key='sample-credential-for-test')}
            studio.save(studio.merge(profile))
            stored = studio.load()
            self.assertNotIn(profile['text']['key'],json.dumps(studio.public(stored)))
            self.assertEqual(stored['text']['key'],profile['text']['key'])
            profile['text'].update(base='https://another.invalid', key='')
            with self.assertRaises(ValueError):
                studio.merge(profile)
            profile['text'].update(key='new-test-secret')
            studio.save(studio.merge(profile))
            self.assertEqual(studio.load()['text']['key'], 'new-test-secret')
            profile['text'].update(enabled=False,key='',clear=True)
            studio.save(studio.merge(profile))
            self.assertFalse(studio.load()['text']['key'])
            request.assert_not_called()
