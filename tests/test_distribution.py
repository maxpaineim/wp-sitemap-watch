"""Distribution gates: source archives must not expose workstation metadata."""
import io
import tarfile
import unittest


class Distribution(unittest.TestCase):
    def test_gate_refuses_owner_metadata_and_internal_files(self):
        from tools.release import audit_source

        for filename, owner in [("README.md", "local"), ("private.sqlite3", "")]:
            with self.subTest(filename=filename):
                raw = io.BytesIO()
                with tarfile.open(fileobj=raw, mode="w:gz") as archive:
                    info = tarfile.TarInfo("sample-1/" + filename)
                    info.uname = owner
                    archive.addfile(info)
                raw.seek(0)
                reason = 'Local ownership metadata' if owner else 'Unexpected source entry'
                with self.assertRaisesRegex(ValueError, reason):
                    audit_source(raw)

    def test_archive_omits_owner_and_extended_metadata(self):
        from tools.release import normalize

        raw = io.BytesIO()
        with tarfile.open(fileobj=raw, mode="w:gz") as archive:
            info = tarfile.TarInfo("sample-1/README.md")
            info.uname, info.gname, info.uid, info.gid = "builder", "staff", 987, 123
            info.pax_headers = {"comment": "workstation"}
            info.size = 2
            archive.addfile(info, io.BytesIO(b"ok"))
        raw.seek(0)
        final = io.BytesIO()
        normalize(raw, final)
        final.seek(0)
        with tarfile.open(fileobj=final, mode="r:gz") as archive:
            item, = archive.getmembers()
            self.assertFalse(any([item.uname, item.gname, item.uid, item.gid, item.pax_headers]))
            self.assertEqual(archive.extractfile(item).read(), b"ok")
