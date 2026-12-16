"""Read-only local file access for explicitly authorized directories."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path


MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_LIST_ENTRIES = 500
MAX_READ_CHARS = 30000
MAX_ROOTS = 12


class LocalFileAccessError(ValueError):
    pass


def normalize_authorized_roots(values: object) -> list[str]:
    if not isinstance(values, list):
        return []
    roots: list[str] = []
    for value in values[:MAX_ROOTS]:
        if not isinstance(value, str) or not value.strip():
            continue
        try:
            root = Path(value).expanduser().resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        if not root.is_dir():
            continue
        normalized = str(root)
        if normalized not in roots:
            roots.append(normalized)
    return roots


def _resolve_authorized_path(requested_path: str, roots: list[str]) -> Path:
    if not roots:
        raise LocalFileAccessError("当前任务没有获得任何本地目录授权")
    if not requested_path:
        if len(roots) == 1:
            return Path(roots[0])
        raise LocalFileAccessError("存在多个授权目录，请指定绝对路径")
    candidate_input = Path(str(requested_path)).expanduser()
    if not candidate_input.is_absolute():
        raise LocalFileAccessError("请使用目录列表中返回的绝对路径")
    try:
        candidate = candidate_input.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise LocalFileAccessError("文件或目录不存在") from exc
    for root_text in roots:
        root = Path(root_text).resolve()
        if candidate == root or candidate.is_relative_to(root):
            return candidate
    raise LocalFileAccessError("该路径不在用户授权的目录范围内")


def _iso_time(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat()


def _entry_payload(path: Path, root: Path) -> dict:
    info = path.stat()
    return {
        "name": path.name,
        "path": str(path),
        "relative_path": str(path.relative_to(root)),
        "type": "directory" if path.is_dir() else "file",
        "size": info.st_size if path.is_file() else 0,
        "modified_at": _iso_time(info.st_mtime),
    }


def list_authorized_files(
    roots: list[str],
    requested_path: str = "",
    *,
    recursive: bool = False,
    query: str = "",
    limit: int = 200,
) -> dict:
    if not roots:
        raise LocalFileAccessError("当前任务没有获得任何本地目录授权")
    safe_limit = min(max(int(limit or 200), 1), MAX_LIST_ENTRIES)
    query_text = str(query or "").strip().lower()

    if not requested_path and len(roots) > 1:
        entries = []
        for root_text in roots:
            root = Path(root_text)
            entries.append(_entry_payload(root, root))
        return {
            "roots": roots,
            "requested_path": "",
            "recursive": False,
            "count": len(entries),
            "truncated": False,
            "entries": entries,
        }

    target = _resolve_authorized_path(str(requested_path or ""), roots)
    containing_root = next(
        Path(root) for root in roots
        if target == Path(root) or target.is_relative_to(Path(root))
    )
    if not target.is_dir():
        raise LocalFileAccessError("列出文件时路径必须是目录")

    entries: list[dict] = []
    truncated = False
    if recursive:
        for current, dirnames, filenames in os.walk(target, followlinks=False):
            current_path = Path(current)
            if len(current_path.relative_to(target).parts) >= 5:
                dirnames.clear()
            dirnames[:] = [
                name for name in dirnames
                if not name.startswith('.') and name not in {'$Recycle.Bin', 'System Volume Information'}
            ]
            candidates = [current_path / name for name in dirnames + filenames]
            for item in candidates:
                if query_text and query_text not in item.name.lower():
                    continue
                try:
                    entries.append(_entry_payload(item, containing_root))
                except (OSError, ValueError):
                    continue
                if len(entries) >= safe_limit:
                    truncated = True
                    break
            if truncated:
                break
    else:
        for item in target.iterdir():
            if item.name.startswith('.') or item.name in {'$Recycle.Bin', 'System Volume Information'}:
                continue
            if query_text and query_text not in item.name.lower():
                continue
            try:
                entries.append(_entry_payload(item, containing_root))
            except (OSError, ValueError):
                continue
            if len(entries) >= safe_limit:
                truncated = True
                break

    entries.sort(key=lambda item: (item["type"] != "directory", item["name"].lower()))
    return {
        "roots": roots,
        "requested_path": str(target),
        "recursive": recursive,
        "count": len(entries),
        "truncated": truncated,
        "entries": entries,
    }


def _docx_run_markdown(run) -> str:
    text = str(run.text or "")
    if not text:
        return ""
    leading = text[:len(text) - len(text.lstrip())]
    trailing = text[len(text.rstrip()):]
    core = text.strip()
    if not core:
        return text
    if run.bold:
        core = f"**{core}**"
    if run.italic:
        core = f"*{core}*"
    return f"{leading}{core}{trailing}"


def _docx_table_markdown(table) -> str:
    rows = []
    for row in table.rows:
        values = []
        for cell in row.cells:
            value = " ".join(
                paragraph.text.strip()
                for paragraph in cell.paragraphs
                if paragraph.text.strip()
            )
            values.append(value.replace("|", "\\|"))
        rows.append(values)
    if not rows:
        return ""
    width = max(len(row) for row in rows)
    normalized = [row + [""] * (width - len(row)) for row in rows]
    header = "| " + " | ".join(normalized[0]) + " |"
    divider = "| " + " | ".join("---" for _ in range(width)) + " |"
    body = [
        "| " + " | ".join(row) + " |"
        for row in normalized[1:]
    ]
    return "\n".join([header, divider, *body])


def docx_bytes_to_markdown(source) -> str:
    """Extract DOCX content while retaining headings, formatting and tables."""
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    document = Document(source)
    parts = []
    for child in document.element.body.iterchildren():
        if child.tag.endswith("}p"):
            paragraph = Paragraph(child, document)
            text = "".join(_docx_run_markdown(run) for run in paragraph.runs).strip()
            has_image = bool(
                child.xpath(".//a:blip")
                or child.xpath(".//*[local-name()='imagedata']")
            )
            if has_image:
                text = f"{text}\n\n[图片]".strip()
            if not text:
                continue
            style = (paragraph.style.name if paragraph.style else "").lower()
            heading = re.match(r"heading\s*([1-6])", style)
            if heading:
                parts.append(f"{'#' * int(heading.group(1))} {text}")
                continue
            if style in {"title", "subtitle"}:
                parts.append(f"# {text}")
                continue
            has_numbering = bool(
                paragraph._p.pPr is not None
                and paragraph._p.pPr.numPr is not None
            )
            if style.startswith("list") or has_numbering:
                parts.append(f"- {text}")
            else:
                parts.append(text)
        elif child.tag.endswith("}tbl"):
            table = Table(child, document)
            rendered = _docx_table_markdown(table)
            if rendered:
                parts.append(rendered)
    return "\n\n".join(part for part in parts if part.strip())


def _extract_text(path: Path) -> str:
    extension = path.suffix.lower()
    if extension == ".pdf":
        from PyPDF2 import PdfReader

        reader = PdfReader(str(path))
        return "\n".join((page.extract_text() or "") for page in reader.pages[:30])
    if extension == ".docx":
        return docx_bytes_to_markdown(str(path))
    if extension == ".pptx":
        from pptx import Presentation

        parts = []
        for index, slide in enumerate(Presentation(str(path)).slides[:30], start=1):
            parts.append(f"--- Slide {index} ---")
            for shape in slide.shapes:
                if shape.has_text_frame and shape.text_frame.text.strip():
                    parts.append(shape.text_frame.text)
        return "\n".join(parts)
    if extension in {".xlsx", ".xlsm", ".xltx", ".xltm", ".xls"}:
        from services.spreadsheet_service import spreadsheet_bytes_to_markdown

        return spreadsheet_bytes_to_markdown(path, path.name)
    if extension in {
        ".txt", ".md", ".markdown", ".json", ".yaml", ".yml", ".csv", ".tsv",
        ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".vue", ".html",
        ".css", ".scss", ".xml", ".ini", ".toml", ".log", ".sql", ".bat", ".ps1",
    }:
        raw = path.read_bytes()
        try:
            return raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            return raw.decode("gb18030", errors="replace")
    return ""


def read_authorized_file(
    roots: list[str],
    requested_path: str,
    *,
    offset: int = 0,
    max_chars: int = 20000,
) -> dict:
    target = _resolve_authorized_path(str(requested_path or ""), roots)
    if not target.is_file():
        raise LocalFileAccessError("读取路径必须是文件")
    size = target.stat().st_size
    if size > MAX_FILE_BYTES:
        raise LocalFileAccessError("文件超过 20 MB 读取上限")

    text = _extract_text(target)
    if not text.strip():
        return {
            "path": str(target),
            "name": target.name,
            "size": size,
            "supported": False,
            "message": "该文件没有可直接提取的文本内容；可返回文件位置，但当前工具不解析此格式。",
        }

    start = max(int(offset or 0), 0)
    safe_max = min(max(int(max_chars or 20000), 1000), MAX_READ_CHARS)
    end = min(len(text), start + safe_max)
    return {
        "path": str(target),
        "name": target.name,
        "size": size,
        "supported": True,
        "content": text[start:end],
        "content_offset": start,
        "content_length": len(text),
        "next_offset": end if end < len(text) else None,
        "has_more": end < len(text),
        "truncated": end < len(text),
    }


def local_file_tool_result(function, *args, **kwargs) -> str:
    try:
        return json.dumps(function(*args, **kwargs), ensure_ascii=False)
    except (LocalFileAccessError, OSError, ValueError) as exc:
        return json.dumps({"error": str(exc)}, ensure_ascii=False)
