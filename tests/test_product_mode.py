import json,os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import server,studio,model,test_local,replay
from contracts import DEFINITIONS

class ProductFlow(unittest.TestCase):
    def test_local_bge_with_simulated_text(self):
        import model_assets
        directory = Path(os.environ.get('RAG_BGE_DIR', 'missing'))
        if not model_assets.complete(directory) or 'VECTOR_LIBS' not in os.environ:
            self.skipTest('Requires isolated bootstrap')
        provider = model_assets.Worker(Path(os.environ['VECTOR_LIBS']),directory)
        self.addCleanup(provider.close)
        self.questions, self.serial = {}, 0
        text = model.Service(dict(enabled=True,base="https://example.invalid/v1",model="test",
                                  key="fixture",protocol="responses",timeout=5))
        with tempfile.TemporaryDirectory() as tmp, patch('studio.request',side_effect=self.connect):
            self.store=server.Store(Path(tmp),text_provider=text,vector_provider=provider)
            try:
                self.ws=self.store.space(None)
                result=self.submit("index",kind="example")
                self.assertEqual(result["state"],"done",result)
                self.assertEqual(self.ask("这个套餐能商用吗？")["kind"],"clarify")
                self.assertEqual(self.ask("团队版。")["text"],"团队版可用于商业项目。")
            finally:
                self.store.close()
            self.store=server.Store(Path(tmp),text_provider=text,vector_provider=provider)
            try:
                state=self.store.state(self.ws,None)
                self.assertEqual(len(state["history"]),2)
                self.assertFalse(state["needsRebuild"])
            finally:
                self.store.close()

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
