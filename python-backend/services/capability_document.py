from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml


_CATEGORY_ALIASES = {
    "content": "内容创作",
    "writing": "内容创作",
    "writer": "内容创作",
    "content-writing": "内容创作",
    "content_creation": "内容创作",
    "search": "研究与检索",
    "research": "研究与检索",
    "retrieval": "研究与检索",
    "web-search": "研究与检索",
    "web_search": "研究与检索",
    "generation": "生成与交付",
    "delivery": "生成与交付",
    "media": "生成与交付",
    "assistant": "助手与运营",
    "operations": "助手与运营",
    "operator": "助手与运营",
    "system": "系统规则",
    "rules": "系统规则",
    "writing-style": "写作规范",
    "style": "写作规范",
    "citation": "写作规范",
    "site": "站点知识",
    "site-knowledge": "站点知识",
    "external": "外部连接",
    "mcp": "外部连接",
}
_CANONICAL_CATEGORIES = {
    "内容创作", "研究与检索", "生成与交付", "助手与运营",
    "系统规则", "写作规范", "站点知识", "外部连接", "自定义",
}


def normalize_capability_category(value: Any) -> str:
    category = str(value or "").strip()
    if not category:
        return "自定义"
    if category in _CANONICAL_CATEGORIES:
        return category
    alias_key = re.sub(r"\s+", "-", category.casefold())
    return _CATEGORY_ALIASES.get(alias_key, category[:80])


def suggest_tool_mappings(content: str, known_tool_names) -> list[str]:
    suggestions = []
    for name in known_tool_names:
        pattern = rf"`{re.escape(str(name))}`|(?<![\w-]){re.escape(str(name))}\s*:"
        if re.search(pattern, content or "", flags=re.IGNORECASE):
            suggestions.append(str(name))
    return suggestions


def extract_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """Return YAML metadata and the Markdown body without the metadata header."""
    source = (text or "").lstrip("\ufeff")
    match = re.match(r"^---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)", source, re.S)
    if not match:
        return {}, source.strip()
    try:
        meta = yaml.safe_load(match.group(1)) or {}
    except yaml.YAMLError:
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    return meta, source[match.end():].strip()


def _string_list(value: Any) -> list[str]:
    if isinstance(value, (list, tuple, set)):
        values = [str(item).strip() for item in value]
    elif value is None:
        values = []
    else:
        values = [
            item.strip()
            for item in re.split(r"[、,，/\n]+", str(value))
        ]
    cleaned = [
        re.sub(r"^[-*]\s+", "", item.strip()).strip("`").strip()
        for item in values
    ]
    return [item for item in cleaned if item]


def _unique_strings(values) -> list[str]:
    result = []
    seen = set()
    for value in values:
        for item in _string_list(value):
            key = item.casefold()
            if key not in seen:
                seen.add(key)
                result.append(item)
    return result


def merge_capability_metadata(
    existing: dict[str, Any] | None,
    parsed: dict[str, Any] | None,
    *extra_aliases: str,
) -> dict[str, Any]:
    merged = dict(existing or {})
    parsed_metadata = dict(parsed or {})
    merged.update(parsed_metadata)
    aliases = _unique_strings((
        (existing or {}).get("aliases"),
        parsed_metadata.get("aliases"),
        *extra_aliases,
    ))
    if aliases:
        merged["aliases"] = aliases
    return merged


def _section(text: str, name: str) -> str:
    match = re.search(
        rf"^##\s*{re.escape(name)}\s*\r?\n(.*?)(?=^##\s|\Z)",
        text,
        re.M | re.S,
    )
    return match.group(1).strip() if match else ""


def _section_any(text: str, names: tuple[str, ...]) -> str:
    for name in names:
        value = _section(text, name)
        if value:
            return value
    return ""


def _meta_value(meta: dict[str, Any], metadata: dict[str, Any], names: tuple[str, ...]):
    for source in (meta, metadata):
        for name in names:
            if name in source and source[name] is not None:
                return source[name]
    return None


def _parse_legacy_skill(text: str, stem: str) -> dict[str, Any]:
    heading = re.search(r"^#\s+(.+)$", text, re.M)
    tools_section = _section_any(text, ("tools", "tool mapping", "工具映射", "工具"))
    links_section = _section_any(text, ("links", "linked files", "关联文档", "关联资源"))
    triggers_section = _section_any(text, ("trigger", "triggers", "触发词", "触发"))
    description_section = _section_any(text, ("description", "说明"))
    category_section = _section_any(text, ("category", "分类"))
    return {
        "name": heading.group(1).strip() if heading else stem,
        "description": description_section,
        "triggers": _string_list(triggers_section),
        "tools": _string_list(re.findall(r"`([^`]+)`", tools_section) or tools_section),
        "links": _string_list(links_section),
        "category": category_section,
    }


def parse_capability_document(content: str, kind: str, stem: str = "") -> dict[str, Any]:
    """Parse standard YAML Skill documents and the workbench's legacy section format."""
    raw = (content or "").strip()
    meta, body = extract_frontmatter(raw)
    metadata = dict(meta.get("metadata")) if isinstance(meta.get("metadata"), dict) else {}
    legacy = _parse_legacy_skill(body, stem or "capability")

    name = str(meta.get("name") or metadata.get("name") or legacy["name"] or stem).strip()
    aliases = _unique_strings((
        meta.get("aliases"),
        metadata.get("aliases"),
        meta.get("name"),
        metadata.get("name"),
        legacy["name"],
        stem,
    ))
    if aliases:
        metadata["aliases"] = aliases
    description = re.sub(r"\s+", " ", str(
        meta.get("description")
        or metadata.get("description")
        or legacy["description"]
        or ""
    )).strip()
    category = normalize_capability_category(
        _meta_value(
            meta,
            metadata,
            ("category", "type", "group"),
        )
        or legacy["category"]
    )
    triggers = _string_list(
        _meta_value(
            meta,
            metadata,
            ("triggers", "trigger", "when-to-use", "when_to_use"),
        )
        if _meta_value(
            meta,
            metadata,
            ("triggers", "trigger", "when-to-use", "when_to_use"),
        ) is not None
        else legacy["triggers"]
    )
    tools = _string_list(
        _meta_value(
            meta,
            metadata,
            ("tools", "tool", "allowed-tools", "allowed_tools"),
        )
        if _meta_value(
            meta,
            metadata,
            ("tools", "tool", "allowed-tools", "allowed_tools"),
        ) is not None
        else legacy["tools"]
    )
    links = _string_list(
        _meta_value(
            meta,
            metadata,
            ("links", "link", "linked-files", "linked_files", "resources"),
        )
        if _meta_value(
            meta,
            metadata,
            ("links", "link", "linked-files", "linked_files", "resources"),
        ) is not None
        else legacy["links"]
    )
    return {
        "kind": kind,
        "stem": stem,
        "name": name,
        "description": description,
        "category": category,
        "aliases": aliases,
        "triggers": triggers,
        "tools": tools,
        "links": links,
        "always": bool(meta.get("always", metadata.get("always", False))),
        "version": str(meta.get("version") or metadata.get("version") or "1"),
        "license": str(meta.get("license") or metadata.get("license") or ""),
        "metadata": metadata,
        "body": body,
        "has_frontmatter": bool(meta),
    }


def detect_capability_kind(filename: str, content: str, requested: str = "auto") -> str:
    if requested in {"skill", "prompt", "mcp"}:
        return requested
    suffix = Path(filename or "").suffix.lower()
    if suffix == ".json":
        return "mcp"
    if suffix == ".skill" or Path(filename or "").name.lower() == "skill.md":
        return "skill"
    if content.lstrip().startswith("{") and '"mcpServers"' in content:
        return "mcp"
    return "prompt"
