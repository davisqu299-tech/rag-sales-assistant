import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
from scripts import release


class ReleaseTests(unittest.TestCase):
    def test_release_scope(self):
        choose = release.choose
        self.assertEqual(choose(None, [], '', True, 1), '1.0.0')
        self.assertEqual(choose(None, [], '', False, 2), '1.0.0-rc.2')
        self.assertIsNone(choose('v1.0.1', ['README.md'], '', True, 3))
        for change in ['docs/guide.md','server.py','web/style.css','runtime-lock.json','studio.ps1']:
            self.assertEqual(choose('v1.0.1',[change,'README.md'],'',True,4), '1.0.2')
        self.assertEqual(choose('v1.0.1', [], '1.1.0', True, 5), '1.1.0')
        with self.assertRaises(ValueError):
            choose('v1.1.0', [], '1.0.1', True, 6)

    def test_latest_is_published_product_only(self):
        versions={tag:dict(draft=tag=='v2.0.0',prerelease='-rc.' in tag)
                  for tag in ['bge-model','v1.0.0','v1.0.9','v1.0.10','v2.0.0','v3.0.0-rc.1']}
        self.assertEqual(release.stable_tag(versions),'v1.0.10')
        with patch.object(release,'api',return_value={'sha':'new'}), self.assertRaises(RuntimeError):
            release.guard('old')

    def test_fail_closed(self):
        with tempfile.TemporaryDirectory() as td:
            f=Path(td,'asset')
            f.write_bytes(b'fixture')
            item=dict(name='asset',size=7,state='uploaded',digest='sha256:'+release.digest(f))
            release.verify_remote({'assets':[item]},[f])
            item['digest']='wrong'
            with self.assertRaises(ValueError):
                release.verify_remote({'assets':[item]},[f])
