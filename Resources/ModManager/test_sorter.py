import tempfile, unittest
from pathlib import Path
from sorter import scan, plan, apply, undo, history, guess, KEEP, UNKNOWN
class SortTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)/"Mods"; self.root.mkdir()
    def tearDown(self): self.tmp.cleanup()
    def put(self,rel,content=b"DBPF test"):
        p=self.root/rel; p.parent.mkdir(parents=True,exist_ok=True); p.write_bytes(content); return p
    def preview(self,alphabet=False): return plan(self.root,scan(self.root)[0],alphabet)
    def test_sort_and_restore(self):
        a=self.put("Creator/ZebraHair.package"); b=self.put("old/SummerDress.package")
        unknown=self.put("unknown_123.package"); cfg=self.put("Resource.cfg")
        zipfile=self.put("download.zip")
        rows=self.preview(True); self.assertEqual(2,sum(r.status=="Ready" for r in rows))
        self.assertTrue(a.exists())
        log,count,errors=apply(self.root,rows)
        self.assertEqual((count,errors),(2,[])); self.assertFalse(a.exists()); self.assertFalse(b.exists())
        self.assertTrue((self.root/"CAS - Hair/Z/ZebraHair.package").is_file()); self.assertTrue(unknown.exists()); self.assertTrue(cfg.exists()); self.assertTrue(zipfile.exists())
        self.assertEqual(undo(self.root,log),(2,[])); self.assertTrue(a.exists()); self.assertTrue(b.exists()); self.assertEqual(a.read_bytes(),b"DBPF test")
        self.assertEqual(undo(self.root,log),(0,[]))
    def test_script_groups(self):
        self.put("Gameplay/Mod.ts4script"); self.put("Gameplay/sub/Hair.package"); self.put("Unrelated/Hair.package")
        rows=self.preview(); self.assertEqual(2,sum(r.category==KEEP for r in rows)); self.assertEqual(1,sum(r.status=="Ready" for r in rows))
    def test_root_scripts(self):
        self.put("Mod.ts4script");self.put("Hair.package")
        self.assertTrue(all(r.category==KEEP for r in self.preview()))
    def test_case_collision(self):
        self.put("One/Hair.package"); self.put("Two/hair.package")
        rows=self.preview(); self.assertEqual(1,sum(r.status.startswith("Name collision") for r in rows))
        self.assertEqual(1,apply(self.root,rows)[1])
        self.assertEqual(2,len(list(self.root.rglob("*.package"))))
    def test_existing_destination(self):
        self.put("One/Hair.package"); dest=self.put("CAS - Hair/Hair.package",b"existing")
        rows=self.preview(); self.assertEqual(0,sum(r.status=="Ready" for r in rows)); self.assertEqual(dest.read_bytes(),b"existing")
    def test_modified_file_undo(self):
        self.put("Hair.package"); log,count,err=apply(self.root,self.preview())
        dest=self.root/"CAS - Hair/Hair.package"; dest.write_bytes(b"changed")
        count,err=undo(self.root,log); self.assertEqual(0,count); self.assertTrue(err); self.assertEqual(dest.read_bytes(),b"changed")
    def test_collision_after_preview(self):
        orig=self.put("Hair.package"); rows=self.preview(); dest=self.put("CAS - Hair/Hair.package",b"another")
        _,count,errs=apply(self.root,rows); self.assertEqual(0,count); self.assertTrue(errs); self.assertTrue(orig.exists()); self.assertEqual(dest.read_bytes(),b"another")
    def test_changed_since_scan(self):
        orig=self.put("Hair.package"); rows=self.preview(); orig.write_bytes(b"changed")
        _,count,errs=apply(self.root,rows); self.assertEqual(0,count); self.assertTrue(errs)
    def test_unknown_and_ambiguous(self):
        for f in ["Merged Hair.package","Hair Dress.package","Random748.package"]:
            self.assertEqual(UNKNOWN,guess(Path(f))[0])
    def test_symlinks(self):
        outside=Path(self.tmp.name)/"external"; outside.mkdir(); (outside/"Hair.package").write_bytes(b"outside")
        try: (self.root/"Linked").symlink_to(outside,target_is_directory=True)
        except OSError: self.skipTest("Symlinks not available on this filesystem")
        self.assertEqual([],self.preview())
    def test_destination_script_protected(self):
        self.put("CAS - Hair/Mod.ts4script"); self.put("Other/Hair.package")
        self.assertEqual(0,sum(r.status=="Ready" for r in self.preview()))
if __name__=="__main__": unittest.main()
