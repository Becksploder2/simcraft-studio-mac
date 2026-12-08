import unittest,tempfile,json
from pathlib import Path
import providers,catalog,sorter,modwatch
class Extended(unittest.TestCase):
    def test_cf_selection(self):
        m={"project":"10","version":"100","asset":r"Example-[0-9]+[.]zip"}
        old={"modId":10,"id":100,"fileName":"Example-1.zip","fileDate":"2026-01-01T00:00:00Z"}
        f={"modId":10,"id":101,"fileName":"Example-2.zip","releaseType":1,"isAvailable":True,"fileDate":"2026-02-01T00:00:00Z","downloadUrl":"https://mediafilez.forgecdn.net/files/1/Example-2.zip","hashes":[{"algo":1,"value":"a"*40}]}
        p={"id":10,"allowModDistribution":True}
        self.assertEqual(providers.cf_select(m,p,old,[f])["checksum"],"a"*40)
        p["allowModDistribution"]=False
        self.assertIn("restricted",providers.cf_select(m,p,old,[f])["reason"])
    def test_cf_beta_skipped(self):
        m={"project":"10","version":"100","asset":r"Example.*"}
        old={"modId":10,"id":100,"fileName":"Example-1.zip","fileDate":"2026-01-01"}
        f={"modId":10,"id":101,"fileName":"Example-2.zip","releaseType":2,"isAvailable":True,"fileDate":"2026-02-01"}
        self.assertEqual(providers.cf_select(m,{"id":10},old,[f])["tag"],"100")
    def test_cdn_allowlist(self):
        self.assertTrue(providers.cf_cdn("https://media.forgecdn.net/a"))
        self.assertFalse(providers.cf_cdn("https://forgecdn.net.evil.example/a"))
    def test_catalog_and_sort_interlock(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)/"Mods";root.mkdir()
            f=root/"Hair.package";f.write_bytes(b"DBPF foo")
            h=modwatch.sha(f)
            entry={"name":"Example","version":"1","files":{"Hair.package":h}}
            result=catalog.match_catalog(root,["Hair.package"],[entry],modwatch.sha,set())
            self.assertEqual(len(result),1)
            modwatch.save(root,[{"hashes":{"Hair.package":h}}])
            rows,_=sorter.scan(root)
            self.assertEqual(rows[0].category,sorter.KEEP)
    def test_patch_status(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)/"Mods";root.mkdir()
            (root.parent/"GameVersion.txt").write_text("1.130.10.1020",encoding="utf-16")
            self.assertEqual(catalog.patch(root),"1.130.10.1020")
            m={"url":"https://example.com/mod"}
            csv=root.parent/"reports.csv";csv.write_text("source_url,game_version,status\nhttps://example.com/mod,1.130.10.1020,broken\n")
            self.assertEqual(catalog.import_compatibility([m],csv,catalog.patch(root)),1)
            self.assertEqual(catalog.compatibility(m,"1.130.10.1020"),"Broken")
            self.assertEqual(catalog.compatibility(m,"1.131.0.1020"),"Unknown")
    def test_source_types(self):
        self.assertEqual(providers.source_type("https://www.patreon.com/posts/1"),"Patreon")
        self.assertEqual(providers.source_type("https://modthesims.info/d/2"),"Mod The Sims")
if __name__=="__main__":unittest.main()
