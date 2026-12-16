"""Built-in delivery templates shared by the Workbench UI and export tools."""
from copy import deepcopy


DOCX_TEMPLATES = [
    {
        "id": "classic",
        "name": "商务经典",
        "kind": "docx",
        "description": "克制的商务文档版式，适合方案、报告与正式交付。",
        "tag": "通用",
    },
    {
        "id": "editorial",
        "name": "编辑专题",
        "kind": "docx",
        "description": "留白更充足、标题更有层次，适合文章、访谈与研究整理。",
        "tag": "内容",
    },
    {
        "id": "brief",
        "name": "紧凑简报",
        "kind": "docx",
        "description": "信息密度更高，适合周报、会议纪要和快速决策材料。",
        "tag": "效率",
    },
]

PPT_TEMPLATES = [
    {
        "id": "dark",
        "name": "深色演示",
        "kind": "pptx",
        "description": "深蓝背景与紫色强调，适合理念发布和产品介绍。",
        "tag": "演示",
    },
    {
        "id": "tech",
        "name": "技术蓝图",
        "kind": "pptx",
        "description": "高对比技术风格，适合项目汇报、架构说明和开发复盘。",
        "tag": "技术",
    },
    {
        "id": "warm",
        "name": "暖色简报",
        "kind": "pptx",
        "description": "明亮背景与暖色强调，适合运营复盘、品牌和日常分享。",
        "tag": "分享",
    },
]

DOCX_TEMPLATE_IDS = {item["id"] for item in DOCX_TEMPLATES}


def normalize_docx_template(template_id: str | None) -> str:
    normalized = str(template_id or "").strip().lower()
    return normalized if normalized in DOCX_TEMPLATE_IDS else "classic"


def get_delivery_templates() -> list[dict]:
    return deepcopy(DOCX_TEMPLATES + PPT_TEMPLATES)
