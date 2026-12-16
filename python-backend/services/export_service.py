"""Export content to PDF / DOCX / TXT — save to uploads/export/ and return URL."""
import os, re, uuid
from datetime import datetime
from html.parser import HTMLParser

from services.delivery_templates import normalize_docx_template

EXPORT_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "uploads", "export")
os.makedirs(EXPORT_DIR, exist_ok=True)


def _sanitize_filename(name: str) -> str:
    """移除文件名中的非法字符和空格"""
    name = re.sub(r'\s+', '-', name)  # 空格→连字符
    return re.sub(r'[\\/:*?"<>|]', '_', name)[:50]


def _html_to_text(html: str) -> str:
    """Strip HTML tags for plain text formatting"""
    t = re.sub(r'<br\s*/?>', '\n', html, flags=re.IGNORECASE)
    t = re.sub(r'</p>', '\n', t, flags=re.IGNORECASE)
    t = re.sub(r'</h[1-6]>', '\n\n', t, flags=re.IGNORECASE)
    t = re.sub(r'</li>', '\n', t, flags=re.IGNORECASE)
    t = re.sub(r'<[^>]+>', '', t)
    t = re.sub(r'\n{3,}', '\n\n', t)
    return t.strip()


class _DocumentBlockParser(HTMLParser):
    """Extract a small, safe subset of HTML without adding a parser dependency."""

    BLOCK_TAGS = {
        "h1", "h2", "h3", "h4", "h5", "h6",
        "p", "li", "blockquote", "pre", "td", "th",
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks: list[dict] = []
        self._tag_stack: list[str] = []
        self._buffer: list[str] = []
        self._current: str | None = None
        self._list_type: str | None = None
        self._table: list[list[str]] | None = None
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def _flush_block(self):
        if not self._current:
            return
        text = re.sub(r"[ \t]+", " ", "".join(self._buffer))
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        if text:
            self.blocks.append({
                "type": self._current,
                "text": text,
                "list_type": self._list_type,
            })
        self._buffer = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in {"ul", "ol"}:
            self._list_type = tag
            return
        if tag == "table":
            self._table = []
            return
        if tag == "tr":
            self._row = []
            return
        if tag in {"td", "th"}:
            self._cell = []
            return
        if tag in self.BLOCK_TAGS:
            self._flush_block()
            self._current = tag
            self._buffer = []
        elif tag in {"br", "div"}:
            self._buffer.append("\n")

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in {"td", "th"} and self._cell is not None:
            value = re.sub(r"\s+", " ", "".join(self._cell)).strip()
            if self._row is not None:
                self._row.append(value)
            self._cell = None
            return
        if tag == "tr" and self._row is not None:
            if self._table is not None and any(self._row):
                self._table.append(self._row)
            self._row = None
            return
        if tag == "table":
            if self._table:
                self.blocks.append({"type": "table", "rows": self._table})
            self._table = None
            return
        if tag in self.BLOCK_TAGS:
            self._flush_block()
            self._current = None
        elif tag in {"ul", "ol"}:
            self._list_type = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)
        elif self._current:
            self._buffer.append(data)


def _parse_document_blocks(content: str) -> list[dict]:
    parser = _DocumentBlockParser()
    try:
        parser.feed(content or "")
    except Exception:
        return [{"type": "p", "text": _html_to_text(content or "")}]
    return parser.blocks


def _set_cell_shading(cell, color: str) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    tc_pr = cell._tc.get_or_add_tcPr()
    shading = OxmlElement("w:shd")
    shading.set(qn("w:fill"), color)
    tc_pr.append(shading)


def _set_docx_font(run, name: str, size: int, bold: bool = False, color: str | None = None):
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    run.font.name = name
    run._element.rPr.rFonts.set(qn("w:eastAsia"), name)
    run.font.size = Pt(size)
    run.bold = bold
    if color:
        run.font.color.rgb = RGBColor.from_string(color)


def _configure_docx_template(doc, template_id: str):
    """Apply native Word typography so every export remains fully editable."""
    from docx.enum.text import WD_LINE_SPACING
    from docx.shared import Inches, Pt, RGBColor

    template_id = normalize_docx_template(template_id)
    settings = {
        "classic": {
            "font": "Microsoft YaHei",
            "body": 10.5,
            "title": 24,
            "heading": (15, 12.5, 11),
            "color": "1F3358",
            "accent": "2E5B9A",
            "margins": (1.0, 1.0, 1.0, 1.0),
            "spacing": 1.35,
        },
        "editorial": {
            "font": "Microsoft YaHei",
            "body": 11,
            "title": 28,
            "heading": (18, 14, 12),
            "color": "2C241F",
            "accent": "A24D33",
            "margins": (1.15, 1.2, 1.15, 1.2),
            "spacing": 1.55,
        },
        "brief": {
            "font": "Microsoft YaHei",
            "body": 9.5,
            "title": 20,
            "heading": (13, 11, 10),
            "color": "1B2A30",
            "accent": "17806D",
            "margins": (0.75, 0.85, 0.75, 0.85),
            "spacing": 1.18,
        },
    }[template_id]

    top, right, bottom, left = settings["margins"]
    section = doc.sections[0]
    section.top_margin = Inches(top)
    section.right_margin = Inches(right)
    section.bottom_margin = Inches(bottom)
    section.left_margin = Inches(left)

    normal = doc.styles["Normal"]
    normal.font.name = settings["font"]
    normal.font.size = Pt(settings["body"])
    normal.font.color.rgb = RGBColor.from_string("333A45")
    normal.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
    normal.paragraph_format.line_spacing = settings["spacing"]
    normal.paragraph_format.space_after = Pt(5)

    for level, size in enumerate(settings["heading"], start=1):
        style = doc.styles[f"Heading {level}"]
        style.font.name = settings["font"]
        style.font.size = Pt(size)
        style.font.bold = True
        style.font.color.rgb = RGBColor.from_string(settings["color"])
        style.paragraph_format.space_before = Pt(12 if level == 1 else 9)
        style.paragraph_format.space_after = Pt(5)

    title = doc.styles["Title"]
    title.font.name = settings["font"]
    title.font.size = Pt(settings["title"])
    title.font.bold = True
    title.font.color.rgb = RGBColor.from_string(settings["color"])
    return settings


def export_pdf(title: str, content: str) -> dict:
    """Generate PDF, return {url, filename}"""
    from fpdf import FPDF

    # fpdf2 不支持 HTML，先转为纯文本
    content = _html_to_text(content)

    filename = f"{_sanitize_filename(title)}_{uuid.uuid4().hex[:6]}.pdf"
    filepath = os.path.join(EXPORT_DIR, filename)

    pdf = FPDF()
    pdf.add_page()
    # 注册中文字体（如果存在）
    font_paths = [
        os.path.join(os.path.dirname(__file__), "..", "fonts", "NotoSansSC-Regular.ttf"),
        "C:/Windows/Fonts/simhei.ttf",
        "C:/Windows/Fonts/msyh.ttf",
    ]
    font_loaded = False
    for fp in font_paths:
        if os.path.exists(fp):
            pdf.add_font("CJK", "", fp, uni=True)
            pdf.add_font("CJK", "B", fp, uni=True)
            font_loaded = True
            break

    # Title
    if font_loaded:
        pdf.set_font("CJK", "B", 18)
    else:
        pdf.set_font("Helvetica", "B", 18)
    pdf.cell(0, 14, title, ln=True)
    pdf.ln(6)

    # Date
    if font_loaded:
        pdf.set_font("CJK", "", 10)
    else:
        pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(128, 128, 128)
    pdf.cell(0, 8, f"导出时间: {datetime.now().strftime('%Y-%m-%d %H:%M')}", ln=True)
    pdf.ln(6)
    pdf.set_text_color(0, 0, 0)

    # Content
    text = _html_to_text(content)
    if font_loaded:
        pdf.set_font("CJK", "", 11)
    else:
        pdf.set_font("Helvetica", "", 11)

    for line in text.split('\n'):
        line = line.strip()
        if not line:
            pdf.ln(4)
            continue
        if line.startswith('# ') or line.startswith('## ') or line.startswith('### '):
            pdf.ln(4)
            if font_loaded:
                pdf.set_font("CJK", "B", 13 if line.startswith('# ') else 12)
            pdf.cell(0, 8, line.lstrip('# '), ln=True)
            if font_loaded:
                pdf.set_font("CJK", "", 11)
            else:
                pdf.set_font("Helvetica", "", 11)
            pdf.ln(2)
        else:
            pdf.multi_cell(0, 6, line)
            pdf.ln(1)

    pdf.output(filepath)
    return {"filename": filename, "url": f"/uploads/export/{filename}", "type": "pdf"}


def export_docx(title: str, content: str, template: str = "classic") -> dict:
    """Generate DOCX, return {url, filename}"""
    from docx import Document
    from docx.shared import Pt, RGBColor

    template_id = normalize_docx_template(template)
    filename = f"{_sanitize_filename(title)}_{uuid.uuid4().hex[:6]}.docx"
    filepath = os.path.join(EXPORT_DIR, filename)

    doc = Document()
    settings = _configure_docx_template(doc, template_id)

    title_paragraph = doc.add_paragraph(style="Title")
    title_run = title_paragraph.add_run(title or "未命名文档")
    _set_docx_font(title_run, settings["font"], settings["title"], bold=True, color=settings["color"])

    meta = doc.add_paragraph()
    meta_run = meta.add_run(f"Ray Workbench · {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    _set_docx_font(meta_run, settings["font"], 8.5, color="7B8494")
    meta.paragraph_format.space_after = Pt(12)

    blocks = _parse_document_blocks(content)
    for block in blocks:
        block_type = block["type"]
        text = block.get("text", "")
        if block_type in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            level = min(int(block_type[1]), 3)
            paragraph = doc.add_paragraph(style=f"Heading {level}")
            run = paragraph.add_run(text)
            _set_docx_font(
                run,
                settings["font"],
                settings["heading"][level - 1],
                bold=True,
                color=settings["color"],
            )
        elif block_type == "li":
            style = "List Number" if block.get("list_type") == "ol" else "List Bullet"
            paragraph = doc.add_paragraph(style=style)
            paragraph.add_run(text)
        elif block_type == "blockquote":
            paragraph = doc.add_paragraph()
            paragraph.paragraph_format.left_indent = Pt(18)
            paragraph.paragraph_format.right_indent = Pt(8)
            run = paragraph.add_run(text)
            _set_docx_font(run, settings["font"], 10, color="667085")
            run.italic = True
        elif block_type == "pre":
            paragraph = doc.add_paragraph()
            run = paragraph.add_run(text)
            _set_docx_font(run, "Consolas", 8.5, color="25344D")
        elif block_type == "table":
            rows = block.get("rows", [])
            if rows:
                width = max(len(row) for row in rows)
                table = doc.add_table(rows=len(rows), cols=width)
                table.style = "Table Grid"
                for row_index, row in enumerate(rows):
                    for column_index in range(width):
                        cell = table.cell(row_index, column_index)
                        cell.text = row[column_index] if column_index < len(row) else ""
                        if row_index == 0:
                            _set_cell_shading(cell, "EAF0F8")
                            for run in cell.paragraphs[0].runs:
                                run.bold = True
                doc.add_paragraph()
        else:
            for paragraph_text in re.split(r"\n{2,}", text):
                paragraph_text = paragraph_text.strip()
                if paragraph_text:
                    paragraph = doc.add_paragraph()
                    paragraph.add_run(paragraph_text)

    doc.save(filepath)
    return {
        "filename": filename,
        "url": f"/uploads/export/{filename}",
        "type": "docx",
        "template": template_id,
    }


def export_html(title: str, content: str) -> dict:
    """保存原始 HTML 文件"""
    filename = f"{_sanitize_filename(title)}_{uuid.uuid4().hex[:6]}.html"
    filepath = os.path.join(EXPORT_DIR, filename)
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(content)
    return {"filename": filename, "url": f"/uploads/export/{filename}", "type": "html"}


def export_txt(title: str, content: str) -> dict:
    """Generate TXT, return {url, filename}"""
    filename = f"{_sanitize_filename(title)}_{uuid.uuid4().hex[:6]}.txt"
    filepath = os.path.join(EXPORT_DIR, filename)
    text = _html_to_text(content)
    text = f"{title}\n{'='*len(title)}\n导出时间: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n\n{text}"
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(text)
    return {"filename": filename, "url": f"/uploads/export/{filename}", "type": "txt"}
