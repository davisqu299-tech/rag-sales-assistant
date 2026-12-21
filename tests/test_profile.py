import json, tempfile, unittest, sys
from pathlib import Path
from unittest.mock import patch
import studio

class Profile(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p=patch.object(studio,'HOME',Path(tmp.name))
        p.start()
        self.addCleanup(p.stop)
        self.cfg=dict(base="https://sample.invalid/v1",model="trial",key="local-only-test-1234",enabled=True,protocol="chat")

    def test_secure_profile(self):
        with patch('studio.request',side_effect=AssertionError()):
            doc=studio.merge({'text':self.cfg})
            studio.save(doc)
            self.assertEqual(studio.load()['text']['key'],self.cfg['key'])
            self.assertNotIn(self.cfg['key'],json.dumps(studio.public(doc)))
            self.assertNotIn(self.cfg['key'].encode(),(studio.HOME/'settings/models.sqlite').read_bytes())
            old=studio.public(doc)
            old['text']['base']='https://other.invalid'
            with self.assertRaises(ValueError):studio.merge(old)
            old['text'].update(clear=True,enabled=False)
            studio.save(studio.merge(old))
            self.assertFalse(studio.load()['text']['key'])
    def test_address(self):
        for bad in ('http://example.invalid','https://name:pass@example.invalid/','https://example.invalid/?key=x','file:///a'):
            with self.assertRaises(ValueError):studio.merge({'text':dict(self.cfg,base=bad)})
        self.assertEqual(studio.merge({'text':dict(self.cfg,base="http://127.0.0.1:9981",key="")})['text']['key'],'')
    def test_protocols(self):
        for proto,path,wire in [('chat','/chat/completions',dict(choices=[dict(message=dict(content='{"ok":true}'))])),('responses','/responses',dict(output=[dict(content=[dict(type='output_text',text='{"ok":true}')])]))]:
            c=dict(self.cfg,protocol=proto)
            with patch('studio.request',return_value=wire) as mock:
                self.assertTrue(studio.generate(c,[])[0]['ok'])
                self.assertEqual(mock.call_args.args[1],path)
            with patch('studio.request',return_value={'foo':1}):
                with self.assertRaises(studio.ApiError):studio.generate(c,[])
