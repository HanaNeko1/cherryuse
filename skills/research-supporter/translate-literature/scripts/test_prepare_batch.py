#!/usr/bin/env python3

import importlib.util
import io
import json
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path


MODULE_PATH = Path(__file__).with_name("prepare_batch.py")
SPEC = importlib.util.spec_from_file_location("prepare_batch", MODULE_PATH)
batch = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(batch)


def minimal_pdf(text: bytes = b"BT sample ET") -> bytes:
    return b"%PDF-1.4\n" + text + b"\n%%EOF\n"


class PrepareBatchTests(unittest.TestCase):
    def test_zip_rejects_path_traversal(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / "unsafe.zip"
            with zipfile.ZipFile(archive, "w") as target:
                target.writestr("../escape.pdf", minimal_pdf())
            with self.assertRaises(batch.ArchiveSafetyError):
                batch.safe_extract_zip(archive, root / "out")
            self.assertFalse((root / "escape.pdf").exists())

    def test_tar_rejects_symbolic_link(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / "unsafe.tar"
            with tarfile.open(archive, "w") as target:
                member = tarfile.TarInfo("linked.pdf")
                member.type = tarfile.SYMTYPE
                member.linkname = "/etc/passwd"
                target.addfile(member)
            with self.assertRaises(batch.ArchiveSafetyError):
                batch.safe_extract_tar(archive, root / "out")

    def test_nested_paths_duplicate_and_unreadable_continue(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            sources = root / "sources"
            (sources / "one").mkdir(parents=True)
            (sources / "two").mkdir(parents=True)
            content = minimal_pdf()
            (sources / "one" / "paper.pdf").write_bytes(content)
            (sources / "two" / "paper.pdf").write_bytes(content)
            (sources / "two" / "broken.pdf").write_bytes(b"not a pdf")
            items = batch.discover_documents(sources, root / "batch_manifest.json", "1")
            self.assertEqual(len(items), 3)
            by_path = {item["relative_path"]: item for item in items}
            self.assertEqual(by_path["two/paper.pdf"]["status"], "重复文件")
            self.assertEqual(by_path["two/paper.pdf"]["duplicate_of"], by_path["one/paper.pdf"]["id"])
            self.assertEqual(by_path["two/broken.pdf"]["status"], "无法读取")
            self.assertEqual(by_path["one/paper.pdf"]["selected_mode"], "1")

    def test_valid_zip_and_tar_preserve_nested_directories(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            zip_path = root / "papers.zip"
            with zipfile.ZipFile(zip_path, "w") as target:
                target.writestr("group/a.pdf", minimal_pdf())
            zip_out = root / "zip_out"
            zip_out.mkdir()
            batch.safe_extract_zip(zip_path, zip_out)
            self.assertTrue((zip_out / "group" / "a.pdf").is_file())

            tar_path = root / "papers.tar.gz"
            payload = minimal_pdf()
            with tarfile.open(tar_path, "w:gz") as target:
                member = tarfile.TarInfo("group/b.pdf")
                member.size = len(payload)
                target.addfile(member, io.BytesIO(payload))
            tar_out = root / "tar_out"
            tar_out.mkdir()
            batch.safe_extract_tar(tar_path, tar_out)
            self.assertTrue((tar_out / "group" / "b.pdf").is_file())

    def test_docx_validation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            valid = root / "valid.docx"
            with zipfile.ZipFile(valid, "w") as target:
                target.writestr("word/document.xml", "<document/>")
            invalid = root / "invalid.docx"
            invalid.write_bytes(b"broken")
            self.assertEqual(batch.validate_document(valid)[0], "待处理")
            self.assertEqual(batch.validate_document(invalid)[0], "无法读取")

    def test_resume_preserves_completed_item_when_output_exists(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            sources = root / "sources"
            sources.mkdir()
            paper = sources / "paper.pdf"
            paper.write_bytes(minimal_pdf())
            output = root / "translated" / "paper.docx"
            output.parent.mkdir()
            output.write_bytes(b"result")
            digest = batch.sha256_file(paper)
            manifest = root / "batch_manifest.json"
            manifest.write_text(json.dumps({
                "items": [{
                    "sha256": digest,
                    "status": "已完成",
                    "output": "translated/paper.docx",
                    "selected_mode": "2",
                    "reason": "",
                }]
            }, ensure_ascii=False), encoding="utf-8")
            item = batch.discover_documents(sources, manifest, None)[0]
            self.assertEqual(item["status"], "已完成")
            self.assertEqual(item["selected_mode"], "2")

    def test_prepare_command_is_idempotent_and_records_nested_archive(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            submitted = root / "submitted"
            (submitted / "nested").mkdir(parents=True)
            (submitted / "nested" / "paper.pdf").write_bytes(minimal_pdf())
            (submitted / "inside.zip").write_bytes(b"nested archive placeholder")
            work = root / "work"
            arguments = type("Arguments", (), {
                "input": [str(submitted)],
                "work_dir": str(work),
                "default_mode": "3",
            })()
            self.assertEqual(batch.command_prepare(arguments), 0)
            first = json.loads((work / "batch_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(len(first["items"]), 2)
            self.assertEqual(batch.command_prepare(arguments), 0)
            second = json.loads((work / "batch_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(len(second["items"]), 2)
            statuses = {item["status"] for item in second["items"]}
            self.assertIn("待处理", statuses)
            self.assertIn("需要用户补充文件", statuses)

    def test_mark_completed_requires_existing_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            manifest = root / "batch_manifest.json"
            manifest.write_text(json.dumps({
                "items": [{
                    "id": 1,
                    "duplicate_of": None,
                    "selected_mode": "1",
                    "status": "待处理",
                    "output": "",
                }]
            }, ensure_ascii=False), encoding="utf-8")
            arguments = type("Arguments", (), {
                "manifest": str(manifest),
                "id": 1,
                "status": "completed",
                "output": "translated/missing.docx",
                "reason": None,
                "mode": None,
            })()
            with self.assertRaises(SystemExit):
                batch.command_mark(arguments)


if __name__ == "__main__":
    unittest.main()
