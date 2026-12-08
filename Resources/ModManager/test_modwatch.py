import unittest, tempfile, zipfile, hashlib, shutil, json
from pathlib import Path
from modwatch import *
class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.base=Path(self.tmp.name);self.root=self.base/"Mods"; self.root.mkdir()
        self.path=self.root/"Creator"/"Example.package"; self.path.parent.mkdir(); self.path.write_bytes(b"DBPF original")
        self.mod={"id":"test","name":"Example","version":"1.0","repo":"creator/example","asset":r"Example.*[.]zip","auto":True,"hashes":{"Creator/Example.package":sha(self.path)}}
        self.archive=self.base/"new.zip"; self.make_zip([("release/Example.package",b"DBPF updated")])
    def tearDown(self):self.tmp.cleanup()
    def make_zip(self,files):
        with zipfile.ZipFile(self.archive,"w") as z:
            for name,data in files:z.writestr(name,data)
    def release(self):
        return {"tag":"v2.0","url":"https://github.com/creator/example/releases/download/v2.0/Example.zip","asset":"Example.zip","sha":sha(self.archive)}
    def fetcher(self,url,out):shutil.copyfile(self.archive,out)
    def test_versions(self):
        self.assertEqual(compare("1.9","1.10"),"Update available")
        self.assertEqual(compare("v1.0","1"),"Up to date")
        self.assertEqual(compare("1.2-beta","1.2"),"Version review")
        self.assertEqual(compare("3","2"),"Installed newer")
    def test_update_undo(self):
        folder=install(self.root,self.mod,self.release(),self.fetcher)
        self.assertEqual(self.path.read_bytes(),b"DBPF updated")
        self.assertEqual(self.mod["version"],"v2.0")
        undo(self.root,self.mod,folder)
        self.assertEqual(self.path.read_bytes(),b"DBPF original")
        self.assertEqual(self.mod["version"],"1.0")
    def test_bad_hash(self):
        r=self.release();r["sha"]="0"*64
        with self.assertRaisesRegex(ValueError,"checksum"):install(self.root,self.mod,r,self.fetcher)
        self.assertEqual(self.path.read_bytes(),b"DBPF original")
    def test_traversal(self):
        self.make_zip([("../Example.package",b"DBPF malicious")])
        with self.assertRaisesRegex(ValueError,"Unsafe"):install(self.root,self.mod,self.release(),self.fetcher)
        self.assertEqual(self.path.read_bytes(),b"DBPF original")
    def test_new_component(self):
        self.make_zip([("Example.package",b"DBPF good"),("Unexpected.package",b"DBPF other")])
        with self.assertRaisesRegex(ValueError,"New, renamed"):install(self.root,self.mod,self.release(),self.fetcher)
    def test_bad_package(self):
        self.make_zip([("Example.package",b"not a package")])
        with self.assertRaisesRegex(ValueError,"Invalid package"):install(self.root,self.mod,self.release(),self.fetcher)
    def test_local_mod_changed(self):
        self.path.write_bytes(b"DBPF edited")
        with self.assertRaisesRegex(ValueError,"changed"):install(self.root,self.mod,self.release(),self.fetcher)
        self.assertEqual(self.path.read_bytes(),b"DBPF edited")
    def test_undo_modified(self):
        folder=install(self.root,self.mod,self.release(),self.fetcher)
        self.path.write_bytes(b"DBPF edited")
        with self.assertRaisesRegex(ValueError,"changed"):undo(self.root,self.mod,folder)
    def test_github_asset(self):
        r={"tag_name":"v2.0","assets":[{"name":"Example.zip","browser_download_url":self.release()["url"],"digest":"sha256:"+sha(self.archive)}]}
        self.assertEqual(inspect_release(self.mod["repo"],self.mod["asset"],r)["sha"],sha(self.archive))
        r["assets"][0]["digest"]=None
        self.assertIn("reason",inspect_release(self.mod["repo"],self.mod["asset"],r))
    def test_github_repository_mismatch(self):
        r={"tag_name":"2","assets":[{"name":"Example.zip","browser_download_url":"https://github.com/other/example/releases/download/v2/Example.zip","digest":"sha256:"+sha(self.archive)}]}
        with self.assertRaisesRegex(ValueError,"different repository"):inspect_release(self.mod["repo"],self.mod["asset"],r)
    def test_multi_component(self):
        a=self.root/"Creator/Companion.package";a.write_bytes(b"DBPF companion")
        self.mod["hashes"]["Creator/Companion.package"]=sha(a)
        self.make_zip([("Example.package",b"DBPF updated"),("Companion.package",b"DBPF updated companion")])
        folder=install(self.root,self.mod,self.release(),self.fetcher)
        self.assertEqual(a.read_bytes(),b"DBPF updated companion")
        undo(self.root,self.mod,folder);self.assertEqual(a.read_bytes(),b"DBPF companion")
    def test_missing_component(self):
        a=self.root/"Creator/Companion.package";a.write_bytes(b"DBPF companion")
        self.mod["hashes"]["Creator/Companion.package"]=sha(a)
        with self.assertRaisesRegex(ValueError,"every tracked"):install(self.root,self.mod,self.release(),self.fetcher)
    def test_config(self):
        save(self.root,[self.mod]);self.assertEqual(load(self.root),[self.mod]);self.assertEqual([Path(x).as_posix() for x in inventory(self.root)],["Creator/Example.package"])
if __name__=="__main__":unittest.main()
