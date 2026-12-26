import importlib.util
from pathlib import Path
import tempfile, unittest, xml.etree.ElementTree as ET
s=importlib.util.spec_from_file_location("metadata",Path(__file__).parents[1]/"scripts"/"metadata.py");m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
class MetadataTests(unittest.TestCase):
    def test_metadata(self):
        r=m.guess(Path("Clip_1080p.mp4"),{"title":"Example","studio":"Example Studio","actor":"Ari Lane; Finn Vale","creation_time":"2022-01-01","date":"2021-04-02","synopsis":"Provided summary"},{"actors":{},"studios":{}})
        self.assertEqual(r["actors"],["Ari Lane","Finn Vale"]);self.assertEqual(r["released"],"2021-04-02");self.assertEqual(r["plot"],"Provided summary")
    def test_no_creation_release_or_folder_cast(self):
        r=m.guess(Path("Ari Lane/123.mp4"),{"creation_time":"2020-01-01"},{"actors":{"arilane":"Ari Lane"}})
        self.assertEqual(r["actors"],[]);self.assertEqual(r["year"],"")
    def test_alias_and_studio(self):
        r=m.guess(Path("ExampleStudio - AriLane & Finn Vale_1080p.mp4"),{},{"studios":{"examplestudio":"Example Studio"},"actors":{"arilane":"Ari Lane"}})
        self.assertEqual(r["studio"],"Example Studio");self.assertEqual(r["actors"],["Ari Lane","Finn Vale"])
    def test_xml_and_no_replace(self):
        raw,d=m.xml_bytes(Path("Clip.mp4"),{"format":{"duration":"21","tags":{"title":"A & B"}},"streams":[{"codec_type":"video","width":640,"height":480}]},{},None)
        self.assertEqual(ET.fromstring(raw).findtext("title"),"A & B")
        with tempfile.TemporaryDirectory(dir=Path(__file__).parents[2]/".runtime/tmp") as x:
            p=Path(x)/"clip.nfo";m.exclusive_publish(p,raw);self.assertEqual(p.read_bytes(),raw)
            with self.assertRaises(FileExistsError):m.exclusive_publish(p,b"other")
            self.assertEqual(p.read_bytes(),raw)
    def test_inventory_asks_nothing_per_file(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory(dir=Path(__file__).parents[2]/".runtime/tmp") as x:
            root=Path(x);inner=root/"inner";inner.mkdir();(root/".hidden").mkdir();(root/".hidden/z.mp4").touch()
            for n in ("a.mp4","a.nfo","b.mp4"):(inner/n).touch()
            (root/"link.mp4").symlink_to(inner/"b.mp4");(root/"folder").symlink_to(inner,target_is_directory=True)
            with patch.object(Path,"lstat",side_effect=AssertionError("asked")),patch.object(Path,"stat",side_effect=AssertionError("asked")):
                self.assertEqual(m.inventory(root),([inner/"b.mp4"],2,1,0,[]))
    def test_inventory(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parents[2]/".runtime/tmp") as x:
            p=Path(x)
            for n in ("a.mp4","A.NFO","b.mp4","b.mkv","c.mp4"): (p/n).touch()
            f,t,e,c,errors=m.inventory(p)
            self.assertEqual((t,e,c,len(f)),(4,1,2,1))
if __name__=="__main__":unittest.main()
