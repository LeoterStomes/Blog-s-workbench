"""Private structured notes and one-way note-to-article provenance."""
import hashlib
import html
import json
import re
import uuid
from datetime import datetime, timezone

from sqlalchemy import or_
from sqlalchemy.orm import Session

from models import Note, NoteArticleLink, NoteFolder, User
from services.article_service import create_article


NOTE_TEMPLATES = [
    {
        "id": "free",
        "name": "自由笔记",
        "description": "空白结构化笔记，适合日常记录与摘录。",
        "accent": "indigo",
        "sections": [
            {"id": "body", "title": "正文"},
        ],
    },
    {
        "id": "research",
        "name": "研究笔记",
        "description": "围绕问题收集证据、判断和后续行动。",
        "accent": "teal",
        "sections": [
            {"id": "summary", "title": "问题与摘要"},
            {"id": "findings", "title": "关键发现"},
            {"id": "evidence", "title": "证据与来源"},
            {"id": "questions", "title": "待核实"},
            {"id": "actions", "title": "下一步"},
        ],
    },
    {
        "id": "meeting",
        "name": "会议纪要",
        "description": "记录议题、结论、异议和行动项。",
        "accent": "amber",
        "sections": [
            {"id": "context", "title": "会议背景"},
            {"id": "decisions", "title": "已达成结论"},
            {"id": "discussion", "title": "讨论与异议"},
            {"id": "actions", "title": "行动项"},
        ],
    },
    {
        "id": "content",
        "name": "内容策划",
        "description": "从选题、受众、结构到发布资料的写作工作区。",
        "accent": "rose",
        "sections": [
            {"id": "idea", "title": "核心想法"},
            {"id": "audience", "title": "读者与目标"},
            {"id": "outline", "title": "文章结构"},
            {"id": "materials", "title": "素材与来源"},
            {"id": "draft", "title": "草稿片段"},
        ],
    },
    {
        "id": "daily",
        "name": "每日笔记",
        "description": "快速记录当天的重要信息、思考和待办。",
        "accent": "blue",
        "sections": [
            {"id": "highlights", "title": "今日重点"},
            {"id": "notes", "title": "记录"},
            {"id": "actions", "title": "待办"},
        ],
    },
]
TEMPLATE_MAP = {item["id"]: item for item in NOTE_TEMPLATES}
BLOCK_TYPES = {
    "notebook", "heading", "paragraph", "callout", "code", "table",
    "list", "quote", "divider", "image",
}
CALLOUT_VARIANTS = {"note", "info", "warning", "success", "danger"}
LIST_STYLES = {"bullet", "number", "todo"}
IMAGE_URL_PREFIXES = ("http://", "https://", "/uploads/")
MAX_CONTENT_CHARS = 600_000
MAX_SECTIONS = 30
MAX_BLOCKS = 300


class NoteNotFoundError(LookupError):
    pass


class NoteConflictError(RuntimeError):
    pass


def _strip_inline_markdown(value: str) -> str:
    text = str(value or "")
    text = re.sub(r"!\[([^\]]*)\]\([^)]+\)", lambda match: match.group(1) or "图片", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"(\*\*|__)(.+?)\1", r"\2", text)
    text = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"\1", text)
    text = re.sub(r"(?<!_)_([^_]+)_(?!_)", r"\1", text)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    return text.strip()


def _table_cells(line: str) -> list[str]:
    value = line.strip()
    if value.startswith("|"):
        value = value[1:]
    if value.endswith("|"):
        value = value[:-1]
    return [_strip_inline_markdown(cell) for cell in re.split(r"(?<!\\)\|", value)]


def _is_table_separator(line: str) -> bool:
    cells = _table_cells(line)
    return len(cells) >= 2 and all(
        re.fullmatch(r":?-{3,}:?", cell.replace(" ", ""))
        for cell in cells
    )


def markdown_to_blocks(markdown: str) -> list[dict]:
    """Convert common Markdown into native Workbench note blocks."""
    lines = str(markdown or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks: list[dict] = []
    index = 0

    while index < len(lines):
        if not lines[index].strip():
            index += 1
            continue

        line = lines[index]
        stripped = line.strip()
        fence = re.match(r"^\s*```([A-Za-z0-9_+#.-]*).*$", line)
        if fence:
            language = fence.group(1) or "text"
            index += 1
            code_lines = []
            while index < len(lines) and not lines[index].strip().startswith("```"):
                code_lines.append(lines[index])
                index += 1
            if index < len(lines):
                index += 1
            blocks.append({
                "type": "code",
                "language": language,
                "filename": "",
                "code": "\n".join(code_lines),
            })
            continue

        heading = re.match(r"^\s*(#{1,6})\s+(.+?)\s*$", line)
        if heading:
            blocks.append({
                "type": "heading",
                "level": len(heading.group(1)),
                "text": _strip_inline_markdown(heading.group(2)),
            })
            index += 1
            continue

        if index + 1 < len(lines) and "|" in line and _is_table_separator(lines[index + 1]):
            columns = _table_cells(line)
            index += 2
            rows = []
            while index < len(lines) and "|" in lines[index] and lines[index].strip():
                values = _table_cells(lines[index])
                rows.append([
                    values[column_index] if column_index < len(values) else ""
                    for column_index in range(len(columns))
                ])
                index += 1
            blocks.append({"type": "table", "columns": columns, "rows": rows})
            continue

        if re.match(r"^\s*>\s?", line):
            quote_lines = []
            while index < len(lines) and re.match(r"^\s*>\s?", lines[index]):
                quote_lines.append(re.sub(r"^\s*>\s?", "", lines[index]))
                index += 1
            first = quote_lines[0].strip() if quote_lines else ""
            callout = re.match(
                r"^\[!(NOTE|INFO|TIP|WARNING|CAUTION|SUCCESS|DANGER|IMPORTANT)\]\s*(.*)$",
                first,
                flags=re.IGNORECASE,
            )
            if callout:
                kind = callout.group(1).lower()
                variant = {
                    "note": "note",
                    "info": "info",
                    "tip": "success",
                    "warning": "warning",
                    "caution": "warning",
                    "success": "success",
                    "danger": "danger",
                    "important": "danger",
                }[kind]
                blocks.append({
                    "type": "callout",
                    "variant": variant,
                    "title": _strip_inline_markdown(callout.group(2)),
                    "text": _strip_inline_markdown("\n".join(quote_lines[1:])),
                })
            else:
                blocks.append({
                    "type": "quote",
                    "text": _strip_inline_markdown("\n".join(quote_lines)),
                    "source": "",
                })
            continue

        list_item = re.match(r"^\s*(?:[-*+]|\d+[.)])\s+(.+?)\s*$", line)
        if list_item:
            items = []
            numbered = bool(re.match(r"^\s*\d+[.)]\s+", line))
            todo = False
            while index < len(lines):
                if not lines[index].strip():
                    lookahead = index
                    while lookahead < len(lines) and not lines[lookahead].strip():
                        lookahead += 1
                    if lookahead < len(lines) and re.match(
                        r"^\s*(?:[-*+]|\d+[.)])\s+",
                        lines[lookahead],
                    ):
                        index = lookahead
                    else:
                        break
                item = re.match(r"^\s*(?:[-*+]|\d+[.)])\s+(.+?)\s*$", lines[index])
                if not item:
                    break
                text = item.group(1).strip()
                task = re.match(r"^\[([ xX])\]\s*(.*)$", text)
                if task:
                    todo = True
                    text = task.group(2)
                items.append({"text": _strip_inline_markdown(text), "done": bool(task and task.group(1).lower() == "x")})
                index += 1
            blocks.append({
                "type": "list",
                "style": "todo" if todo else ("number" if numbered else "bullet"),
                "items": items,
            })
            continue

        image = re.match(r"^\s*!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)\s*$", line)
        if image:
            alt, url = image.group(1).strip(), image.group(2).strip()
            if url.startswith(IMAGE_URL_PREFIXES):
                blocks.append({"type": "image", "url": url, "alt": alt, "caption": ""})
            else:
                blocks.append({"type": "paragraph", "text": f"图片：{alt or url}"})
            index += 1
            continue

        if re.fullmatch(r"\s*(?:-{3,}|\*{3,}|_{3,})\s*", line):
            blocks.append({"type": "divider"})
            index += 1
            continue

        entire_bold = re.fullmatch(r"\s*\*\*(.+?)\*\*\s*", line)
        if entire_bold:
            bold_text = _strip_inline_markdown(entire_bold.group(1))
            looks_like_heading = (
                not blocks
                or bold_text.endswith(("：", ":"))
                or bool(re.match(r"^[\U0001F300-\U0001FAFF]", bold_text))
            ) and not bold_text.startswith("点击") and "[" not in bold_text
            if looks_like_heading:
                blocks.append({
                    "type": "heading",
                    "level": 1 if not blocks else 2,
                    "text": bold_text,
                })
            else:
                blocks.append({"type": "paragraph", "text": bold_text, "bold": True})
            index += 1
            continue

        paragraph_lines = [stripped]
        index += 1
        while index < len(lines):
            candidate = lines[index]
            candidate_stripped = candidate.strip()
            if not candidate_stripped:
                break
            if (
                re.match(r"^\s*(#{1,6})\s+", candidate)
                or re.match(r"^\s*```", candidate)
                or re.match(r"^\s*>\s?", candidate)
                or re.match(r"^\s*(?:[-*+]|\d+[.)])\s+", candidate)
                or re.match(r"^\s*!\[[^\]]*\]\([^)]+\)", candidate)
                or re.fullmatch(r"\s*(?:-{3,}|\*{3,}|_{3,})\s*", candidate)
                or (index + 1 < len(lines) and "|" in candidate and _is_table_separator(lines[index + 1]))
            ):
                break
            paragraph_lines.append(candidate_stripped)
            index += 1
        blocks.append({
            "type": "paragraph",
            "text": _strip_inline_markdown("\n".join(paragraph_lines)),
        })

    return blocks


def _plain(value, limit: int) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _block_id(block_type: str, index: int, text: str) -> str:
    digest = hashlib.sha1(f"{block_type}:{index}:{text}".encode("utf-8")).hexdigest()[:12]
    return f"{block_type}_{digest}"


def _safe_block_id(value, block_type: str, index: int) -> str:
    text = str(value or "").strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{1,80}", text):
        return text
    return _block_id(block_type, index, str(index))


def _format_fields(raw: dict) -> dict:
    result = {}
    if raw.get("fontSize") is not None:
        try:
            result["fontSize"] = min(max(int(raw["fontSize"]), 8), 72)
        except (TypeError, ValueError):
            pass
    color = str(raw.get("color") or "").strip()
    if re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        result["color"] = color
    for key in ("bold", "italic", "underline"):
        if key in raw:
            result[key] = bool(raw[key])
    align = str(raw.get("align") or "").lower()
    if align in {"left", "center", "right"}:
        result["align"] = align
    return result


def _normalize_block(raw: dict, section_index: int, block_index: int) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("笔记块必须是对象")
    block_type = str(raw.get("type") or "").strip().lower()
    if block_type not in BLOCK_TYPES:
        raise ValueError(f"不支持的笔记块类型：{block_type or 'empty'}")
    block_id = _safe_block_id(
        raw.get("id"),
        block_type,
        section_index * 1000 + block_index,
    )
    base = {"id": block_id, "type": block_type}
    if block_type == "heading":
        return {
            **base,
            "text": str(raw.get("text") or "")[:500],
            "level": min(max(int(raw.get("level") or 2), 1), 6),
            **_format_fields(raw),
        }
    if block_type in {"notebook", "paragraph"}:
        return {
            **base,
            "text": str(raw.get("text") or "")[:100_000],
            **_format_fields(raw),
        }
    if block_type == "callout":
        variant = str(raw.get("variant") or "note").lower()
        return {
            **base,
            "variant": variant if variant in CALLOUT_VARIANTS else "note",
            "title": str(raw.get("title") or "")[:200],
            "text": str(raw.get("text") or "")[:50_000],
            **_format_fields(raw),
        }
    if block_type == "code":
        language = re.sub(r"[^A-Za-z0-9_+#.-]", "", str(raw.get("language") or "text"))[:40]
        return {
            **base,
            "language": language or "text",
            "filename": str(raw.get("filename") or "")[:200],
            "code": str(raw.get("code") or "")[:150_000],
        }
    if block_type == "table":
        columns = [
            str(value or "")[:300]
            for value in (raw.get("columns") if isinstance(raw.get("columns"), list) else [])
        ][:20]
        if not columns:
            columns = ["列 1", "列 2"]
        rows = []
        for row in (raw.get("rows") if isinstance(raw.get("rows"), list) else [])[:100]:
            values = row if isinstance(row, list) else []
            rows.append([
                str(values[index] if index < len(values) else "")[:2000]
                for index in range(len(columns))
            ])
        return {**base, "columns": columns, "rows": rows}
    if block_type == "list":
        style = str(raw.get("style") or "bullet").lower()
        items = []
        used_item_ids = set()
        for item_index, item in enumerate(
            (raw.get("items") if isinstance(raw.get("items"), list) else [])[:300]
        ):
            source = item if isinstance(item, dict) else {"text": item}
            item_text = str(source.get("text") or "")[:5000]
            item_id = _safe_block_id(
                source.get("id"),
                "item",
                block_index * 1000 + item_index,
            )
            while item_id in used_item_ids:
                item_id = _block_id(
                    "item",
                    block_index * 1000 + item_index + len(used_item_ids) + 1,
                    item_text,
                )
            used_item_ids.add(item_id)
            items.append({
                "id": item_id,
                "text": item_text,
                "done": bool(source.get("done", False)),
            })
        return {
            **base,
            "style": style if style in LIST_STYLES else "bullet",
            "items": items,
        }
    if block_type == "quote":
        return {
            **base,
            "text": str(raw.get("text") or "")[:50_000],
            "source": str(raw.get("source") or "")[:1000],
            **_format_fields(raw),
        }
    if block_type == "image":
        url = str(raw.get("url") or "").strip()[:2000]
        if url and not url.startswith(IMAGE_URL_PREFIXES):
            raise ValueError("图片地址必须是 HTTP、HTTPS 或 /uploads 地址")
        return {
            **base,
            "url": url,
            "alt": str(raw.get("alt") or "")[:500],
            "caption": str(raw.get("caption") or "")[:1000],
        }
    return base


def normalize_note_content(content: dict) -> dict:
    if not isinstance(content, dict):
        raise ValueError("笔记内容必须是结构化对象")
    sections_raw = content.get("sections")
    if not isinstance(sections_raw, list):
        raise ValueError("笔记内容缺少 sections")
    if len(sections_raw) > MAX_SECTIONS:
        raise ValueError("笔记章节过多")
    sections = []
    used_block_ids: set[str] = set()
    total_blocks = 0
    for section_index, raw_section in enumerate(sections_raw):
        if not isinstance(raw_section, dict):
            raise ValueError("笔记章节必须是对象")
        section_id = re.sub(
            r"[^A-Za-z0-9_-]",
            "-",
            str(raw_section.get("id") or f"section-{section_index}"),
        )[:80]
        blocks_raw = raw_section.get("blocks")
        blocks_raw = blocks_raw if isinstance(blocks_raw, list) else []
        total_blocks += len(blocks_raw)
        if total_blocks > MAX_BLOCKS:
            raise ValueError("笔记块数量过多")
        blocks = []
        for block_index, block in enumerate(blocks_raw):
            normalized_block = _normalize_block(block, section_index, block_index)
            block_id = normalized_block["id"]
            salt = 1
            while block_id in used_block_ids:
                block_id = _block_id(
                    normalized_block["type"],
                    section_index * 10_000 + block_index + salt,
                    str(normalized_block.get("text") or normalized_block.get("code") or ""),
                )
                salt += 1
            normalized_block["id"] = block_id
            used_block_ids.add(block_id)
            blocks.append(normalized_block)
        sections.append({
            "id": section_id or f"section-{section_index}",
            "title": str(raw_section.get("title") or f"章节 {section_index + 1}")[:120],
            "blocks": blocks,
        })
    normalized = {"version": 1, "sections": sections}
    serialized = json.dumps(normalized, ensure_ascii=False)
    if len(serialized) > MAX_CONTENT_CHARS:
        raise ValueError("笔记内容超过大小限制")
    return normalized


def _default_content(template_id: str) -> dict:
    template = TEMPLATE_MAP.get(template_id, TEMPLATE_MAP["free"])
    return normalize_note_content({
        "version": 1,
        "sections": [
            {
                "id": section["id"],
                "title": section["title"],
                "blocks": [{
                    "id": f"paragraph_{section['id']}",
                    "type": "paragraph",
                    "text": "",
                }],
            }
            for section in template["sections"]
        ],
    })


def _block_style(block: dict) -> str:
    styles = []
    font_size = block.get("fontSize")
    if font_size:
        styles.append(f"font-size:{int(font_size)}px")
    color = str(block.get("color") or "")
    if re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        styles.append(f"color:{color}")
    if block.get("bold"):
        styles.append("font-weight:700")
    if block.get("italic"):
        styles.append("font-style:italic")
    if block.get("underline"):
        styles.append("text-decoration:underline")
    align = str(block.get("align") or "")
    if align in {"left", "center", "right"}:
        styles.append(f"text-align:{align}")
    return ";".join(styles)


def _formatted_text(block: dict, tag: str = "div") -> str:
    text = html.escape(str(block.get("text") or "")).replace("\n", "<br>")
    style = _block_style(block)
    return f'<{tag} style="{style}">{text}</{tag}>' if style else text


def _block_markdown(block: dict) -> str:
    block_type = block["type"]
    if block_type == "heading":
        style = _block_style(block)
        if style:
            return (
                f'<h{block["level"]} style="{style}">'
                f'{html.escape(block["text"])}</h{block["level"]}>'
            )
        return f"{'#' * block['level']} {block['text']}"
    if block_type in {"notebook", "paragraph"}:
        return _formatted_text(block)
    if block_type == "callout":
        prefix = f"> [!{block['variant'].upper()}]"
        if block["title"]:
            prefix += f" {block['title']}"
        formatted = _formatted_text(block)
        body = "\n".join(f"> {line}" for line in formatted.splitlines())
        return f"{prefix}\n{body}" if body else prefix
    if block_type == "code":
        label = f"{block['filename']}\n" if block["filename"] else ""
        return f"{label}```{block['language']}\n{block['code']}\n```"
    if block_type == "table":
        columns = block["columns"]
        header = "| " + " | ".join(columns) + " |"
        divider = "| " + " | ".join("---" for _ in columns) + " |"
        rows = [
            "| " + " | ".join(str(value).replace("|", "\\|") for value in row) + " |"
            for row in block["rows"]
        ]
        return "\n".join([header, divider, *rows])
    if block_type == "list":
        lines = []
        for index, item in enumerate(block["items"], start=1):
            if block["style"] == "number":
                prefix = f"{index}."
            elif block["style"] == "todo":
                prefix = f"- [{'x' if item['done'] else ' '}]"
            else:
                prefix = "-"
            lines.append(f"{prefix} {item['text']}")
        return "\n".join(lines)
    if block_type == "quote":
        formatted = _formatted_text(block)
        quote = "\n".join(f"> {line}" for line in formatted.splitlines())
        return f"{quote}\n>\n> — {block['source']}" if block["source"] else quote
    if block_type == "image":
        alt = block["alt"] or block["caption"] or "图片"
        markdown = f"![{alt}]({block['url']})" if block["url"] else ""
        return f"{markdown}\n*{block['caption']}*" if block["caption"] else markdown
    return ""


def note_to_markdown(title: str, content: dict) -> str:
    lines = [f"# {title}", ""]
    for section in content.get("sections", []):
        lines.extend([f"## {section['title']}", ""])
        for block in section.get("blocks", []):
            rendered = _block_markdown(block)
            if rendered:
                lines.extend([rendered, ""])
    return "\n".join(lines).strip()


def _plain_text(content: dict) -> str:
    values = []
    for section in content.get("sections", []):
        values.append(section.get("title", ""))
        for block in section.get("blocks", []):
            for key in ("text", "title", "code", "source", "caption", "alt", "filename"):
                value = block.get(key)
                if value:
                    values.append(str(value))
            values.extend(str(item) for item in block.get("columns", []))
            for row in block.get("rows", []):
                values.extend(str(cell) for cell in row)
            for item in block.get("items", []):
                if isinstance(item, dict):
                    values.append(str(item.get("text") or ""))
    return "\n".join(values).strip()[:MAX_CONTENT_CHARS]


def _serialize(row: Note, include_content: bool = True) -> dict:
    result = {
        "id": row.id,
        "title": row.title,
        "template_id": row.template_id,
        "folder_id": row.folder_id,
        "summary": row.summary or "",
        "tags": [tag for tag in (row.tags or "").split(",") if tag],
        "status": row.status,
        "revision": row.revision,
        "created_at": row.created_at.isoformat() if row.created_at else "",
        "updated_at": row.updated_at.isoformat() if row.updated_at else "",
    }
    if include_content:
        try:
            result["content"] = json.loads(row.content_json or "{}")
        except json.JSONDecodeError:
            result["content"] = {"version": 1, "sections": []}
        result["markdown"] = note_to_markdown(row.title, result["content"])
    return result


def list_note_templates() -> list[dict]:
    return json.loads(json.dumps(NOTE_TEMPLATES, ensure_ascii=False))


def _require_folder(db: Session, user_id: int, folder_id: int | None) -> None:
    if folder_id is None:
        return
    folder = (
        db.query(NoteFolder)
        .filter(
            NoteFolder.id == folder_id,
            NoteFolder.user_id == user_id,
            NoteFolder.status == 1,
        )
        .first()
    )
    if not folder:
        raise ValueError("笔记文件夹不存在")


def list_note_folders(db: Session, user_id: int) -> dict:
    folders = (
        db.query(NoteFolder)
        .filter(NoteFolder.user_id == user_id, NoteFolder.status == 1)
        .order_by(NoteFolder.name.asc())
        .all()
    )
    active_notes = db.query(Note).filter(Note.user_id == user_id, Note.status == 1)
    return {
        "folders": [
            {
                "id": folder.id,
                "name": folder.name,
                "count": active_notes.filter(Note.folder_id == folder.id).count(),
            }
            for folder in folders
        ],
        "total": active_notes.count(),
        "unfiled": active_notes.filter(Note.folder_id.is_(None)).count(),
    }


def create_note_folder(db: Session, user_id: int, name: str) -> dict:
    clean_name = _plain(name, 100)
    if not clean_name:
        raise ValueError("文件夹名称不能为空")
    row = NoteFolder(user_id=user_id, name=clean_name, status=1)
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"id": row.id, "name": row.name, "count": 0}


def rename_note_folder(db: Session, user_id: int, folder_id: int, name: str) -> dict:
    row = (
        db.query(NoteFolder)
        .filter(
            NoteFolder.id == folder_id,
            NoteFolder.user_id == user_id,
            NoteFolder.status == 1,
        )
        .first()
    )
    if not row:
        raise NoteNotFoundError("笔记文件夹不存在")
    clean_name = _plain(name, 100)
    if not clean_name:
        raise ValueError("文件夹名称不能为空")
    row.name = clean_name
    db.commit()
    return {"id": row.id, "name": row.name}


def delete_note_folder(db: Session, user_id: int, folder_id: int) -> None:
    row = (
        db.query(NoteFolder)
        .filter(
            NoteFolder.id == folder_id,
            NoteFolder.user_id == user_id,
            NoteFolder.status == 1,
        )
        .first()
    )
    if not row:
        raise NoteNotFoundError("笔记文件夹不存在")
    db.query(Note).filter(
        Note.user_id == user_id,
        Note.folder_id == folder_id,
        Note.status == 1,
    ).update({"folder_id": None}, synchronize_session=False)
    row.status = 0
    db.commit()


def create_note(
    db: Session,
    user_id: int,
    *,
    title: str,
    template_id: str,
    tags: list[str] | None = None,
    folder_id: int | None = None,
) -> dict:
    template = TEMPLATE_MAP.get(template_id, TEMPLATE_MAP["free"])
    content = _default_content(template["id"])
    _require_folder(db, user_id, folder_id)
    clean_title = _plain(title, 200) or f"未命名{template['name']}"
    row = Note(
        id=str(uuid.uuid4()),
        user_id=user_id,
        folder_id=folder_id,
        title=clean_title,
        template_id=template["id"],
        content_json=json.dumps(content, ensure_ascii=False),
        plain_text=_plain_text(content),
        summary="",
        tags=",".join(_as_tags(tags)),
        revision=1,
        status=1,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _serialize(row)


def _as_tags(tags: list[str] | str | None) -> list[str]:
    values = tags if isinstance(tags, list) else re.split(r"[,，]", str(tags or ""))
    result = []
    for value in values:
        tag = re.sub(r"\s+", " ", str(value or "")).strip()[:40]
        if tag and tag not in result:
            result.append(tag)
        if len(result) >= 16:
            break
    return result


def list_notes(
    db: Session,
    user_id: int,
    *,
    query: str = "",
    limit: int = 30,
    offset: int = 0,
    folder_id: int | None = None,
    unfiled: bool = False,
) -> dict:
    statement = db.query(Note).filter(Note.user_id == user_id, Note.status == 1)
    if unfiled:
        statement = statement.filter(Note.folder_id.is_(None))
    elif folder_id is not None:
        statement = statement.filter(Note.folder_id == folder_id)
    needle = str(query or "").strip()
    if needle:
        pattern = f"%{needle}%"
        statement = statement.filter(or_(
            Note.title.ilike(pattern),
            Note.summary.ilike(pattern),
            Note.tags.ilike(pattern),
            Note.plain_text.ilike(pattern),
        ))
    safe_limit = min(max(int(limit), 1), 100)
    safe_offset = max(int(offset), 0)
    total = statement.count()
    rows = (
        statement
        .order_by(Note.updated_at.desc())
        .offset(safe_offset)
        .limit(safe_limit)
        .all()
    )
    return {
        "items": [_serialize(row, include_content=False) for row in rows],
        "total": total,
        "offset": safe_offset,
        "limit": safe_limit,
        "has_more": safe_offset + len(rows) < total,
    }


def get_note(db: Session, user_id: int, note_id: str) -> dict:
    row = (
        db.query(Note)
        .filter(Note.id == note_id, Note.user_id == user_id, Note.status == 1)
        .first()
    )
    if not row:
        raise NoteNotFoundError("笔记不存在")
    return _serialize(row)


def update_note(
    db: Session,
    user_id: int,
    note_id: str,
    *,
    title: str,
    tags: list[str] | None,
    content: dict,
    expected_revision: int,
    folder_id: int | None = None,
    update_folder: bool = False,
) -> dict:
    row = (
        db.query(Note)
        .filter(Note.id == note_id, Note.user_id == user_id, Note.status == 1)
        .first()
    )
    if not row:
        raise NoteNotFoundError("笔记不存在")
    if int(expected_revision) != int(row.revision or 1):
        raise NoteConflictError("笔记已在其他位置更新，请刷新后再保存")
    normalized = normalize_note_content(content)
    if update_folder:
        _require_folder(db, user_id, folder_id)
        row.folder_id = folder_id
    plain_text = _plain_text(normalized)
    summary = next(
        (
            block.get("text", "").strip()
            for section in normalized["sections"]
            for block in section["blocks"]
            if block["type"] in {"notebook", "paragraph"} and block.get("text", "").strip()
        ),
        "",
    )[:1000]
    row.title = _plain(title, 200) or "未命名笔记"
    row.tags = ",".join(_as_tags(tags))
    row.content_json = json.dumps(normalized, ensure_ascii=False)
    row.plain_text = plain_text
    row.summary = summary
    row.revision = int(row.revision or 1) + 1
    row.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.commit()
    db.refresh(row)
    return _serialize(row)


def patch_note(
    db: Session,
    user_id: int,
    note_id: str,
    *,
    expected_revision: int,
    operations: list[dict],
) -> dict:
    """Apply small, reviewable note edits without rewriting the whole note."""
    note = (
        db.query(Note)
        .filter(Note.id == note_id, Note.user_id == user_id, Note.status == 1)
        .first()
    )
    if not note:
        raise NoteNotFoundError("笔记不存在")
    if int(expected_revision) != int(note.revision or 1):
        raise NoteConflictError("笔记版本已变化，请重新读取后再修改")
    if not isinstance(operations, list) or not operations or len(operations) > 24:
        raise ValueError("笔记修改操作数量无效")
    try:
        content = normalize_note_content(json.loads(note.content_json or "{}"))
    except (json.JSONDecodeError, ValueError):
        content = {"version": 1, "sections": []}
    title = note.title
    tags = [tag for tag in (note.tags or "").split(",") if tag]
    sections = content["sections"]

    for operation in operations:
        if not isinstance(operation, dict):
            raise ValueError("笔记修改操作必须是对象")
        op = str(operation.get("op") or "").strip()
        if op == "set_title":
            title = _plain(operation.get("title"), 200) or title
        elif op == "set_tags":
            tags = _as_tags(operation.get("tags"))
        elif op == "add_section":
            raw_section = operation.get("section")
            if not isinstance(raw_section, dict):
                raise ValueError("新增章节格式无效")
            sections.append(raw_section)
        elif op == "set_section_title":
            section = next(
                (item for item in sections if item.get("id") == operation.get("section_id")),
                None,
            )
            if not section:
                raise ValueError("找不到要修改的章节")
            section["title"] = str(operation.get("title") or "")[:120]
        elif op == "append_block":
            section = next(
                (item for item in sections if item.get("id") == operation.get("section_id")),
                None,
            )
            if not section:
                raise ValueError("找不到要追加内容的章节")
            block = operation.get("block")
            if not isinstance(block, dict):
                raise ValueError("新增内容块格式无效")
            blocks = section.setdefault("blocks", [])
            blocks.append(block)
        elif op == "append_markdown":
            section = next(
                (item for item in sections if item.get("id") == operation.get("section_id")),
                None,
            )
            if not section:
                raise ValueError("找不到要追加内容的章节")
            markdown = str(operation.get("markdown") or "")
            imported = markdown_to_blocks(markdown)
            if not imported:
                raise ValueError("Markdown 内容为空或无法解析")
            section.setdefault("blocks", []).extend(imported)
        elif op == "replace_block":
            block_id = str(operation.get("block_id") or "")
            replacement = operation.get("block")
            if not block_id or not isinstance(replacement, dict):
                raise ValueError("替换内容块格式无效")
            replaced = False
            for section in sections:
                for index, block in enumerate(section.get("blocks", [])):
                    if block.get("id") == block_id:
                        section["blocks"][index] = replacement
                        replaced = True
                        break
                if replaced:
                    break
            if not replaced:
                raise ValueError("找不到要替换的内容块")
        elif op == "replace_block_markdown":
            block_id = str(operation.get("block_id") or "")
            markdown = str(operation.get("markdown") or "")
            imported = markdown_to_blocks(markdown)
            if not block_id or not imported:
                raise ValueError("替换 Markdown 内容无效")
            replaced = False
            for section in sections:
                blocks = section.get("blocks", [])
                for index, block in enumerate(blocks):
                    if block.get("id") == block_id:
                        blocks[index:index + 1] = imported
                        replaced = True
                        break
                if replaced:
                    break
            if not replaced:
                raise ValueError("找不到要替换的内容块")
        elif op == "delete_block":
            block_id = str(operation.get("block_id") or "")
            deleted = False
            for section in sections:
                blocks = section.get("blocks", [])
                for index, block in enumerate(blocks):
                    if block.get("id") == block_id:
                        blocks.pop(index)
                        deleted = True
                        break
                if deleted:
                    break
            if not deleted:
                raise ValueError("找不到要删除的内容块")
        else:
            raise ValueError(f"不支持的笔记修改操作：{op}")

    return update_note(
        db,
        user_id,
        note_id,
        title=title,
        tags=tags,
        content=content,
        expected_revision=expected_revision,
    )


def delete_note(db: Session, user_id: int, note_id: str) -> None:
    row = (
        db.query(Note)
        .filter(Note.id == note_id, Note.user_id == user_id, Note.status == 1)
        .first()
    )
    if not row:
        raise NoteNotFoundError("笔记不存在")
    row.status = 0
    db.commit()


def create_article_from_note(
    db: Session,
    user_id: int,
    *,
    note_id: str,
    title: str,
    content: str,
    summary: str = "",
    tags: str = "",
    category_id: int | None = None,
    cover_image: str | None = None,
    expected_note_revision: int | None = None,
) -> dict:
    user = db.query(User).filter(User.id == user_id).first()
    if not user or user.user_type != 2:
        raise PermissionError("只有管理员可以将笔记生成到博客")
    note = (
        db.query(Note)
        .filter(Note.id == note_id, Note.user_id == user_id, Note.status == 1)
        .first()
    )
    if not note:
        raise NoteNotFoundError("笔记不存在")
    if expected_note_revision is not None and int(expected_note_revision) != note.revision:
        raise NoteConflictError("笔记版本已变化，请重新读取后再生成文章")
    article_id = create_article(db, {
        "title": _plain(title, 200) or note.title,
        "summary": str(summary or "")[:1000],
        "content": str(content or "")[:MAX_CONTENT_CHARS],
        "tags": str(tags or note.tags or "")[:500],
        "categoryId": category_id,
        "coverImage": cover_image,
    }, author_id=user_id)
    db.add(NoteArticleLink(
        user_id=user_id,
        note_id=note.id,
        article_id=article_id,
        note_revision=note.revision,
    ))
    db.commit()
    return {
        "article_id": article_id,
        "note_id": note.id,
        "note_revision": note.revision,
        "status": 0,
    }
