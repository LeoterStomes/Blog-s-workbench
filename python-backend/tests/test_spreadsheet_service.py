import datetime as dt
import asyncio
import io
import json
import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook

from services.agent_service import TOOLS_SCHEMA
from services.agent_service import _read_document
from services.local_file_service import read_authorized_file
from services.spreadsheet_service import spreadsheet_bytes_to_markdown


def workbook_bytes():
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "命令清单"
    sheet.merge_cells("A1:C1")
    sheet["A1"] = "Linux 命令"
    sheet.append(["命令", "用途", "次数"])
    sheet.append(["pwd", "查看当前目录", 2])
    sheet.append(["ls", "列出目录", 3])
    sheet["C4"] = "=SUM(C2:C3)"
    sheet["D2"] = dt.datetime(2026, 12, 5, 9, 30)
    sheet["A2"].comment = None
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


class SpreadsheetServiceTest(unittest.TestCase):
    def test_xlsx_is_converted_with_sheets_formulas_dates_and_merges(self):
        markdown = spreadsheet_bytes_to_markdown(workbook_bytes(), "commands.xlsx")
        self.assertIn("## 工作表：命令清单", markdown)
        self.assertIn("A1:C1", markdown)
        self.assertIn("| 2 | 命令 | 用途 | 次数", markdown)
        self.assertIn("pwd", markdown)
        self.assertIn("=SUM(C2:C3)", markdown)
        self.assertIn("2026-12-05T09:30:00", markdown)

    def test_local_file_service_reads_xlsx_and_chunks_long_output(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir).resolve()
            path = root / "commands.xlsx"
            path.write_bytes(workbook_bytes())
            first = read_authorized_file(
                [str(root)],
                str(path),
                offset=0,
                max_chars=1000,
            )
            self.assertTrue(first["supported"])
            self.assertIn("命令清单", first["content"])
            self.assertGreater(first["content_length"], 0)

    def test_unknown_spreadsheet_extension_is_rejected(self):
        with self.assertRaises(ValueError):
            spreadsheet_bytes_to_markdown(b"not excel", "file.xlsx.exe")

    def test_agent_tools_advertise_excel_and_chunked_document_reads(self):
        read_document = next(
            tool for tool in TOOLS_SCHEMA
            if tool["function"]["name"] == "read_document"
        )
        self.assertIn("XLSX", read_document["function"]["description"])
        self.assertIn(
            "offset",
            read_document["function"]["parameters"]["properties"],
        )
        read_local = next(
            tool for tool in TOOLS_SCHEMA
            if tool["function"]["name"] == "read_local_file"
        )
        self.assertIn("XLSM", read_local["function"]["description"])

    def test_read_document_url_path_parses_xlsx(self):
        payload = workbook_bytes()

        class FakeResponse:
            status_code = 200
            content = payload
            headers = {
                "content-type": (
                    "application/vnd.openxmlformats-officedocument."
                    "spreadsheetml.sheet"
                ),
            }

        class FakeClient:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return False

            async def get(self, *_args, **_kwargs):
                return FakeResponse()

        from unittest.mock import patch

        with patch("services.agent_service.httpx.AsyncClient", return_value=FakeClient()):
            result = json.loads(asyncio.run(_read_document(
                "https://example.com/commands.xlsx"
            )))
        self.assertIn("命令清单", result["content"])
        self.assertFalse(result["has_more"])


if __name__ == "__main__":
    unittest.main()
