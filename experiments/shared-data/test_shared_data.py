# BEGIN: jeraldinekr-max | shared archive integrity tests
import io
import json
from pathlib import Path
import tempfile
import unittest
from botocore.exceptions import ClientError
import shared_data as archive

class Store:
    def __init__(self):
        self.objects={}
        self.calls=[]
    def put_object(self,**kwargs):
        self.calls.append(kwargs)
        if kwargs["Key"] in self.objects:
            raise ClientError({"Error":{"Code":"PreconditionFailed"}},"PutObject")
        self.objects[kwargs["Key"]]=kwargs["Body"]
    def get_object(self,**kwargs):
        return {"Body":io.BytesIO(self.objects[kwargs["Key"]])}

class IntegrityTests(unittest.TestCase):
    def test_repeat_import_preserves_objects(self):
        store=Store()
        self.assertEqual(archive.create_once(store,"bucket","raw/item",b"first","text/plain"),"created")
        self.assertEqual(archive.create_once(store,"bucket","raw/item",b"first","text/plain"),"already_present_verified")
        self.assertTrue(all(c["IfNoneMatch"]=="*" for c in store.calls))
    def test_conflicting_remote_bytes_are_rejected(self):
        store=Store()
        archive.create_once(store,"bucket","raw/item",b"first","text/plain")
        with self.assertRaises(ValueError):
            archive.create_once(store,"bucket","raw/item",b"changed","text/plain")
        self.assertEqual(store.objects["raw/item"],b"first")
    def test_real_staged_data_is_byte_exact(self):
        root=Path("shared-data-staging")
        catalog=json.loads((root/"catalog.json").read_text(encoding="utf-8"))
        self.assertEqual(len(catalog["objects"]),6)
        for row in catalog["objects"]:
            data=(root/row["object_key"]).read_bytes()
            self.assertEqual(archive.digest(data),row["sha256"])
            manifest=next(m for m in archive.MANIFEST if m[1]==row["filename"])
            source=list((Path("imported")/manifest[5]).rglob(row["filename"]))[0]
            self.assertEqual(data,source.read_bytes())
    def test_tampered_local_sample_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            key="raw/item"
            (root/"raw").mkdir()
            (root/key).write_bytes(b"tampered")
            (root/"catalog.json").write_text(json.dumps({"objects":[{"object_key":key,"sha256":archive.digest(b"original"),"bytes":8,"content_type":"text/plain"}]}))
            with self.assertRaises(ValueError):
                archive.publish(Store(),"bucket",root)
    def test_repeat_publish_uses_same_snapshot(self):
        store=Store()
        first=archive.publish(store,"bucket",Path("shared-data-staging"))
        count=len(store.objects)
        second=archive.publish(store,"bucket",Path("shared-data-staging"))
        self.assertEqual(first["catalog_key"],second["catalog_key"])
        self.assertEqual(len(store.objects),count)
        self.assertTrue(all(x["status"]=="already_present_verified" for x in second["objects"]))

if __name__=="__main__":
    unittest.main()
# END: jeraldinekr-max | shared archive integrity tests
