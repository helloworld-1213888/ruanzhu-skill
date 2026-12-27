import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from docx import Document


TOOLS = Path(__file__).resolve().parents[1] / "tools"


class PrivacyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "PRIVATE_DIR"
        self.folder.mkdir()

    def cli(self, tool, *args, success=True):
        result = subprocess.run(
            [sys.executable, "-X", "utf8", TOOLS / (tool + ".py"), *args],
            capture_output=True, encoding="utf-8",
        )
        log = result.stdout + result.stderr
        for marker in ("PRIVATE_", str(TOOLS), str(self.folder.parent), "Traceback"):
            self.assertNotIn(marker, log)
        self.assertEqual(result.returncode == 0, success, log)
        return log

    def test_docx(self):
        src = self.folder / "PRIVATE_src.docx"
        dst = self.folder / "PRIVATE_out.docx"
        doc = Document()
        doc.core_properties.author = "PRIVATE_AUTHOR"
        doc.core_properties.last_modified_by = "PRIVATE_EDITOR"
        doc.add_paragraph("测试 123")
        doc.save(src)
        original = src.read_bytes()
        self.cli("fix_zh_typography", src, dst)
        self.assertEqual(src.read_bytes(), original)
        for _ in range(2):
            output = Document(dst)
            self.assertEqual(output.core_properties.author, "")
            self.assertEqual(output.core_properties.last_modified_by, "")
            self.assertEqual(output.paragraphs[0].text, "测试123")
            with ZipFile(dst) as package:
                self.assertNotIn(b"PRIVATE_", package.read("docProps/core.xml"))
            self.cli("fix_zh_typography", dst)

    def test_text(self):
        src = self.folder / "PRIVATE_doc.txt"
        src.write_text("文字 123", encoding="utf-8")
        self.cli("fix_zh_typography", src)
        self.assertEqual(src.read_text(encoding="utf-8"), "文字123")

    def test_scan_and_strip(self):
        src = self.folder / "PRIVATE_demo.py"
        src.write_text("# sample\nx = 1\n", encoding="utf-8")
        before = src.read_bytes()
        self.assertIn("#1", self.cli("strip_comments", self.folder, "--check"))
        self.assertEqual(src.read_bytes(), before)
        self.cli("strip_comments", src)
        self.assertEqual(src.read_text(encoding="utf-8").strip(), "x = 1")

    def test_errors(self):
        src = self.folder / "PRIVATE_missing.py"
        self.cli("strip_comments", src, success=False)
        bad = self.folder / "PRIVATE_bad.docx"
        bad.write_bytes(b"not a zip")
        self.cli("fix_zh_typography", bad, success=False)
