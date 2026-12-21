import json,os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import server,studio,model,test_local,replay
from contracts import DEFINITIONS

class ProductFlow(unittest.TestCase):
    script=test_local.LocalApp.script
    ask=test_local.LocalApp.ask
    submit=test_local.LocalApp.submit
    def connect(self,c,path,body):
        if path=='/embeddings':
            return dict(data=[dict(index=i,embedding=vec) for i,vec in enumerate(replay.embeddings(body['input']))])
        messages=body.get("messages") or body["input"]
        kind=next(k for k in DEFINITIONS if model.text_messages(k,{})[0]==messages[0])
        obj=self.script(kind,json.loads(messages[1]["content"]))
        return dict(output_text=json.dumps(obj))
    def test_own_model(self):
        self.questions={}
        self.serial=0
        doc={'text':dict(enabled=True,base="https://example.invalid/v1",model="test",key="fixture",protocol="responses",timeout=5),
             'vector':dict(enabled=True,base="https://vec.invalid/v1",model="embedding",key="fixture",protocol="embeddings",timeout=5)}
        with tempfile.TemporaryDirectory() as tmp,patch('studio.request',side_effect=self.connect):
            t,v=server.profiles(doc)
            self.store=server.Store(Path(tmp),text_provider=t,vector_provider=v)
            try:
                self.ws=self.store.space(None)
                result=self.submit("index",kind="example")
                self.assertEqual(result["state"],"done",result)
                self.assertEqual(self.ask("这个套餐能商用吗？")["kind"],"clarify")
                self.assertEqual(self.ask("团队版。")["text"],"团队版可用于商业项目。")
                v.EMBED="different"
                self.assertTrue(self.store.state(self.ws,None)["needsRebuild"])
                self.assertEqual(len(self.store.state(self.ws,None)["history"]),2)
            finally:self.store.close()
