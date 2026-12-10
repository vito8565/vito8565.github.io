import io
import os
import unittest
from PIL import Image
from one_post import ACCOUNT, TARGET, execute
from pathlib import Path

class OnePostTest(unittest.TestCase):
    def setUp(self):
        f=io.BytesIO()
        Image.new("RGB",(1080,1350),"ivory").save(f,"JPEG")
        self.jpg=f.getvalue()
        self.cfg={"VESTNIK_ASSET_COMMIT":"a"*40,"GITHUB_REF":"refs/heads/main",
                  "GITHUB_RUN_ATTEMPT":"1","VESTNIK_ENABLE_MANUAL_PUBLISH":"true","IG_ACCESS_TOKEN":"mock"}
        self.caption="Прогноз: https://open-meteo.com/\nНовость: https://example.org/story"
        self.calls=[]
    def fetch(self, url, **kw):
        self.calls.append(url)
        return self.jpg if url.endswith(".jpg") else self.caption.encode()
    def test_preview_does_not_call_meta(self):
        result=execute("preview", self.cfg, self.fetch, api=lambda *a, **kw:self.fail("Meta called"))
        self.assertEqual(result["status"],"preview")
        self.assertEqual(len(self.calls),2)
    def test_wrong_digest_stops(self):
        with self.assertRaisesRegex(RuntimeError,"Контрольный код"):
            execute("publish",self.cfg,self.fetch,api=lambda *a, **kw:self.fail("Meta called"))
    def test_default_off(self):
        self.cfg.pop("VESTNIK_ENABLE_MANUAL_PUBLISH")
        with self.assertRaisesRegex(RuntimeError,"не включена"):
            execute("publish",self.cfg,self.fetch)
        self.assertEqual(self.calls,[])
    def test_single_publish(self):
        self.cfg["VESTNIK_APPROVED_DIGEST"]=execute("preview",self.cfg,self.fetch)["digest"]
        meta=[]
        def api(path, params=None, form=None):
            meta.append((path,form))
            return {
              TARGET:{"id":TARGET,"username":ACCOUNT},
              f"{TARGET}/media":{"data":[]} if form is None else {"id":"11"},
              "11":{"status_code":"FINISHED"},
              f"{TARGET}/media_publish":{"id":"12"},
              "12":{"id":"12","permalink":"https://www.instagram.com/p/example/"}
            }[path]
        self.assertEqual(execute("publish",self.cfg,self.fetch,api)["id"],"12")
        self.assertEqual([path for path,form in meta if form is not None],
                         [f"{TARGET}/media",f"{TARGET}/media_publish"])
    def test_existing_caption_is_blocked(self):
        self.cfg["VESTNIK_APPROVED_DIGEST"]=execute("preview",self.cfg,self.fetch)["digest"]
        def api(path, params=None, form=None):
            self.assertIsNone(form)
            return {"id":TARGET,"username":ACCOUNT} if path==TARGET else {"data":[{"caption":self.caption}]}
        with self.assertRaisesRegex(RuntimeError,"повтор"):
            execute("publish",self.cfg,self.fetch,api)
    def test_actual_control_post_if_present(self):
        img=os.environ.get("VESTNIK_TEST_JPEG")
        if not img:
            self.skipTest("control asset is intentionally not in the repository")
        self.jpg=Path(img).read_bytes()
        if os.environ.get("VESTNIK_TEST_CAPTION"):
            self.caption=Path(os.environ["VESTNIK_TEST_CAPTION"]).read_text(encoding="utf-8")
        self.assertEqual(execute("preview",self.cfg,self.fetch)["status"],"preview")
if __name__=="__main__":
    unittest.main()
