"""Spreadsheet-to-Markdown extraction for Workbench Agent tools."""

from __future__ import annotations

import datetime as dt
import io
from decimal import Decimal
from pathlib import Path


MAX_EXCEL_ROWS = 1000
MAX_EXCEL_COLUMNS = 80
MAX_EXCEL_CELLS = 40_000
MAX_CELL_CHARS = 5_000


def _plain_cell(value, cached=None) -> str:
    if value is None:
        return ""
    if isinstance(value, (dt.datetime, dt.date, dt.time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value, "f")
    text = str(value)
    if text.startswith("="):
        if cached is not None and str(cached) != "":
            return f"{text}（缓存值：{cached}）"
        return text
    return text


def _markdown_cell(value: str) -> str:
    return (
        value[:MAX_CELL_CHARS]
        .replace("\\", "\\\\")
        .replace("|", "\\|")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("\n", "<br>")
    )


def _column_name(index: int) -> str:
    value = index + 1
    result = ""
    while value:
        value, remainder = divmod(value - 1, 26)
        result = chr(65 + remainder) + result
    return result


def _xlsx_to_markdown(source) -> str:
    from openpyxl import load_workbook
    from openpyxl.utils import get_column_letter

    if isinstance(source, (bytes, bytearray)):
        data = bytes(source)
        workbook_source = io.BytesIO(data)
        cached_source = io.BytesIO(data)
    elif hasattr(source, "getvalue"):
        data = source.getvalue()
        workbook_source = io.BytesIO(data)
        cached_source = io.BytesIO(data)
    else:
        workbook_source = str(source)
        cached_source = str(source)
    compatibility_mode = False
    try:
        workbook = load_workbook(workbook_source, data_only=False, read_only=False)
        cached_workbook = load_workbook(cached_source, data_only=True, read_only=False)
    except Exception:
        compatibility_mode = True
        workbook = load_workbook(
            workbook_source,
            data_only=False,
            read_only=True,
            keep_links=False,
        )
        cached_workbook = load_workbook(
            cached_source,
            data_only=True,
            read_only=True,
            keep_links=False,
        )
    sections = [
        "# Excel 工作簿",
        "",
        f"- 工作表数量：{len(workbook.worksheets)}",
    ]
    try:
        if workbook.defined_names:
            sections.append(f"- 已定义名称：{', '.join(workbook.defined_names.keys())}")
    except Exception:
        pass
    if compatibility_mode:
        sections.extend([
            "- 兼容模式：绘图元数据异常，已改用只读单元格解析。",
            "- 兼容模式下不提取合并区域、图片、图表和批注。",
        ])
    sections.append("")

    total_cells = 0
    for worksheet in workbook.worksheets:
        cached_sheet = cached_workbook[worksheet.title]
        state = "［隐藏］" if worksheet.sheet_state != "visible" else ""
        sections.extend([f"## 工作表：{worksheet.title}{state}", ""])
        if not compatibility_mode and worksheet.merged_cells.ranges:
            merged = ", ".join(str(item) for item in worksheet.merged_cells.ranges)
            sections.extend([f"合并单元格：{merged}", ""])
        if not compatibility_mode and (
            getattr(worksheet, "_images", []) or getattr(worksheet, "_charts", [])
        ):
            sections.extend([
                "> 该工作表还包含图片或图表；以下内容仅提取可读单元格。",
                "",
            ])

        max_row = min(worksheet.max_row or 0, MAX_EXCEL_ROWS)
        max_column = min(worksheet.max_column or 0, MAX_EXCEL_COLUMNS)
        headers = ["行"] + [
            get_column_letter(index)
            for index in range(1, max_column + 1)
        ]
        lines = [
            "| " + " | ".join(headers) + " |",
            "| " + " | ".join("---" for _ in headers) + " |",
        ]
        cached_rows = cached_sheet.iter_rows(
            min_row=1,
            max_row=max_row,
            max_col=max_column,
        )
        rows_written = 0
        truncated = False
        comments = []
        for row_index, row in enumerate(
            worksheet.iter_rows(min_row=1, max_row=max_row, max_col=max_column),
            start=1,
        ):
            cached_row = next(cached_rows)
            if compatibility_mode:
                values = [
                    _plain_cell(cell_value, cached_row[column_index])
                    for column_index, cell_value in enumerate(row)
                ]
            else:
                values = [
                    _plain_cell(cell.value, cached_row[column_index].value)
                    for column_index, cell in enumerate(row)
                ]
                for cell in row:
                    if cell.comment and cell.comment.text:
                        comments.append(f"- {cell.coordinate}: {cell.comment.text[:500]}")
            if not any(value for value in values):
                continue
            total_cells += len(values)
            if total_cells > MAX_EXCEL_CELLS:
                truncated = True
                break
            lines.append(
                "| "
                + " | ".join([str(row_index), *[_markdown_cell(value) for value in values]])
                + " |"
            )
            rows_written += 1
        if rows_written:
            sections.extend(lines)
        else:
            sections.append("（该工作表没有可读单元格）")
        if truncated or (worksheet.max_row or 0) > MAX_EXCEL_ROWS or (worksheet.max_column or 0) > MAX_EXCEL_COLUMNS:
            sections.extend([
                "",
                f"> 输出已截断：最多 {MAX_EXCEL_ROWS} 行、{MAX_EXCEL_COLUMNS} 列、{MAX_EXCEL_CELLS} 个单元格。",
            ])
        if comments:
            sections.extend(["", "### 单元格批注", "", *comments[:100]])
        sections.append("")
    return "\n".join(sections).strip()


def _xls_to_markdown(source) -> str:
    import xlrd

    data = bytes(source) if isinstance(source, (bytes, bytearray)) else Path(source).read_bytes()
    workbook = xlrd.open_workbook(file_contents=data)
    sections = [
        "# Excel 工作簿（旧版 .xls）",
        "",
        f"- 工作表数量：{workbook.nsheets}",
        "",
    ]
    total_cells = 0
    for sheet in workbook.sheets():
        sections.extend([f"## 工作表：{sheet.name}", ""])
        max_row = min(sheet.nrows, MAX_EXCEL_ROWS)
        max_column = min(sheet.ncols, MAX_EXCEL_COLUMNS)
        headers = ["行"] + [_column_name(index) for index in range(max_column)]
        lines = [
            "| " + " | ".join(headers) + " |",
            "| " + " | ".join("---" for _ in headers) + " |",
        ]
        truncated = sheet.nrows > max_row or sheet.ncols > max_column
        rows_written = 0
        for row_index in range(max_row):
            values = []
            for column_index in range(max_column):
                cell = sheet.cell(row_index, column_index)
                if cell.ctype == xlrd.XL_CELL_DATE:
                    try:
                        value = xlrd.xldate_as_datetime(cell.value, workbook.datemode).isoformat()
                    except (ValueError, OverflowError):
                        value = str(cell.value)
                else:
                    value = _plain_cell(cell.value)
                values.append(value)
            if not any(values):
                continue
            total_cells += len(values)
            if total_cells > MAX_EXCEL_CELLS:
                truncated = True
                break
            lines.append(
                "| "
                + " | ".join([str(row_index + 1), *[_markdown_cell(value) for value in values]])
                + " |"
            )
            rows_written += 1
        if rows_written:
            sections.extend(lines)
        else:
            sections.append("（该工作表没有可读单元格）")
        if truncated:
            sections.extend([
                "",
                f"> 输出已截断：最多 {MAX_EXCEL_ROWS} 行、{MAX_EXCEL_COLUMNS} 列、{MAX_EXCEL_CELLS} 个单元格。",
            ])
        sections.append("")
    return "\n".join(sections).strip()


def spreadsheet_bytes_to_markdown(source, filename: str = "") -> str:
    extension = Path(filename or getattr(source, "name", "")).suffix.lower()
    if extension in {".xlsx", ".xlsm", ".xltx", ".xltm"}:
        return _xlsx_to_markdown(source)
    if extension == ".xls":
        return _xls_to_markdown(source)
    raise ValueError(f"不支持的 Excel 格式：{extension or 'unknown'}")
