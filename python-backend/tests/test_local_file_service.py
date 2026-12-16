import tempfile
import unittest
from pathlib import Path

from services.local_file_service import (
    LocalFileAccessError,
    list_authorized_files,
    normalize_authorized_roots,
    read_authorized_file,
)


class LocalFileServiceTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name).resolve()
        (self.root / "notes").mkdir()
        (self.root / "notes" / "memo.md").write_text("# 本地笔记", encoding="utf-8")
        (self.root / "report.txt").write_text("report body", encoding="utf-8")
        self.outside = self.root.parent / f"{self.root.name}-outside.txt"
        self.outside.write_text("outside", encoding="utf-8")

    def tearDown(self):
        self.outside.unlink(missing_ok=True)
        self.temp_dir.cleanup()

    def test_lists_and_reads_only_authorized_directories(self):
        roots = normalize_authorized_roots([str(self.root)])
        listing = list_authorized_files(roots)

        self.assertEqual(listing["count"], 2)
        self.assertEqual(listing["entries"][0]["name"], "notes")
        content = read_authorized_file(roots, str(self.root / "notes" / "memo.md"))
        self.assertIn("本地笔记", content["content"])

    def test_rejects_paths_outside_authorized_roots(self):
        roots = normalize_authorized_roots([str(self.root)])

        with self.assertRaises(LocalFileAccessError):
            read_authorized_file(roots, str(self.outside))

    def test_recursive_query_filters_filenames(self):
        roots = normalize_authorized_roots([str(self.root)])
        listing = list_authorized_files(roots, str(self.root), recursive=True, query="memo")

        self.assertEqual([entry["name"] for entry in listing["entries"]], ["memo.md"])
        self.assertEqual(listing["entries"][0]["relative_path"], str(Path("notes") / "memo.md"))

    def test_docx_read_preserves_headings_bold_text_and_tables(self):
        from docx import Document

        path = self.root / "commands.docx"
        document = Document()
        document.add_heading("Linux 基础命令", level=1)
        paragraph = document.add_paragraph()
        paragraph.add_run("pwd").bold = True
        paragraph.add_run(" 查看当前目录")
        table = document.add_table(rows=2, cols=2)
        table.cell(0, 0).text = "命令"
        table.cell(0, 1).text = "作用"
        table.cell(1, 0).text = "cd"
        table.cell(1, 1).text = "切换目录"
        document.save(path)

        roots = normalize_authorized_roots([str(self.root)])
        content = read_authorized_file(roots, str(path))["content"]

        self.assertIn("# Linux 基础命令", content)
        self.assertIn("**pwd** 查看当前目录", content)
        self.assertIn("| 命令 | 作用 |", content)
        self.assertIn("| cd | 切换目录 |", content)


if __name__ == "__main__":
    unittest.main()
