import json
import re
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from models import CapabilityAsset, UserCapabilityState
from services.mcp_client import get_mcp_catalog
from services.prompt_builder import get_prompt_catalog, get_skill_catalog
from services.capability_document import (
    normalize_capability_category,
    suggest_tool_mappings,
)


SKILL_CATEGORIES = {
    "content-writer": "内容创作",
    "feishu-article": "内容创作",
    "whitepaper": "内容创作",
    "article-humanizer": "写作规范",
    "researcher": "研究与检索",
    "multi-search": "研究与检索",
    "rag-kb": "研究与检索",
    "summarize": "研究与检索",
    "mindmap": "生成与交付",
    "weekly-report": "生成与交付",
    "export": "生成与交付",
    "proactive": "助手与运营",
    "reader-helper": "助手与运营",
}

PROMPT_CATEGORIES = {
    "core": "系统规则",
    "tools-reference": "系统规则",
    "privacy": "系统规则",
    "citation": "写作规范",
    "natural-voice": "写作规范",
    "search-guide": "研究与检索",
    "mindmap-guide": "生成与交付",
    "ppt-guide": "生成与交付",
    "blog-features": "站点知识",
}

CATEGORY_ORDER = [
    "全部",
    "内容创作",
    "研究与检索",
    "生成与交付",
    "助手与运营",
    "系统规则",
    "写作规范",
    "站点知识",
    "外部连接",
    "自定义",
]


def _as_list(value) -> list:
    if isinstance(value, list):
        return value
    if not value:
        return []
    return [str(value)]


def capability_state_map(db: Session, user_id: int) -> dict[str, bool]:
    return {
        row.capability_id: bool(row.enabled)
        for row in db.query(UserCapabilityState)
        .filter(UserCapabilityState.user_id == user_id)
        .all()
    }


def is_capability_enabled(db: Session, user_id: int, capability_id: str) -> bool:
    row = (
        db.query(UserCapabilityState)
        .filter(
            UserCapabilityState.user_id == user_id,
            UserCapabilityState.capability_id == capability_id,
        )
        .first()
    )
    return True if row is None else bool(row.enabled)


def set_capability_enabled(db: Session, user_id: int, capability_id: str, enabled: bool) -> None:
    row = (
        db.query(UserCapabilityState)
        .filter(
            UserCapabilityState.user_id == user_id,
            UserCapabilityState.capability_id == capability_id,
        )
        .first()
    )
    if row is None:
        row = UserCapabilityState(user_id=user_id, capability_id=capability_id)
        db.add(row)
    row.enabled = 1 if enabled else 0
    db.commit()


def filter_enabled_mcp_tools(tools: list[dict], disabled_ids: set[str]) -> list[dict]:
    enabled = []
    for tool in tools:
        name = tool.get("function", {}).get("name", "")
        if not name.startswith("mcp_"):
            enabled.append(tool)
            continue
        server_name = name.split("__", 1)[0].replace("mcp_", "", 1)
        if f"mcp:{server_name}" not in disabled_ids:
            enabled.append(tool)
    return enabled


def _builtin_skills(db: Session, user_id: int) -> list[dict]:
    from services.capability_override_service import effective_override_map

    overrides = effective_override_map(db, user_id, "skill")
    assets = []
    for skill in get_skill_catalog():
        category = normalize_capability_category(
            skill.get("category") or SKILL_CATEGORIES.get(skill["stem"], "自定义")
        )
        override = overrides.get(skill["stem"])
        override_config = {}
        if override:
            try:
                override_config = json.loads(override.config_json or "{}")
            except json.JSONDecodeError:
                override_config = {}
        assets.append({
            "id": f"skill:{skill['stem']}",
            "kind": "skill",
            "name": skill["name"],
            "category": category,
            "description": skill.get("description") or "未填写技能说明",
            "source": "builtin",
            "status": "active",
            "triggers": _as_list(skill.get("triggers")),
            "tools": _as_list(skill.get("tools")),
            "links": _as_list(skill.get("links")),
            "content": override.content if override else skill.get("body", ""),
            "config": override_config,
            "metadata": {
                "slug": skill["stem"],
                "has_override": bool(override),
                "override_scope": override.scope if override else "",
            },
        })
    return assets


def _builtin_prompts(db: Session, user_id: int) -> list[dict]:
    from services.capability_override_service import effective_override_map

    overrides = effective_override_map(db, user_id, "prompt")
    assets = []
    for prompt in get_prompt_catalog():
        stem = prompt["name"]
        always = bool(prompt.get("always"))
        override = overrides.get(stem)
        override_config = {}
        if override:
            try:
                override_config = json.loads(override.config_json or "{}")
            except json.JSONDecodeError:
                override_config = {}
        assets.append({
            "id": f"prompt:{stem}",
            "kind": "prompt",
            "name": stem,
            "category": PROMPT_CATEGORIES.get(stem, "自定义"),
            "description": prompt.get("description") or ("常驻系统提示词" if always else "按触发词加载的提示词"),
            "source": "builtin",
            "status": "always" if always else "active",
            "triggers": _as_list(prompt.get("triggers")),
            "tools": _as_list(prompt.get("tools")),
            "links": _as_list(prompt.get("links")),
            "content": override.content if override else prompt.get("body", ""),
            "config": override_config,
            "metadata": {
                "slug": stem,
                "always": always,
                "version": prompt.get("version", 1),
                "has_override": bool(override),
                "override_scope": override.scope if override else "",
            },
        })
    return assets


def _connected_mcp_assets() -> list[dict]:
    assets = []
    for server in get_mcp_catalog():
        tools = server.get("tools", [])
        assets.append({
            "id": f"mcp:{server['name']}",
            "kind": "mcp",
            "name": server["name"],
            "category": "外部连接",
            "description": f"已连接 · {len(tools)} 个工具 · {server.get('transport', 'unknown').upper()} 传输",
            "source": "runtime",
            "status": "connected",
            "triggers": [],
            "tools": [tool["name"] for tool in tools],
            "links": [],
            "content": "",
            "config": {
                "transport": server.get("transport"),
                "tools": tools,
            },
            "metadata": {"connected": True},
        })
    return assets


def _imported_assets(db: Session, user_id: int, connected_mcp_names: set[str] | None = None) -> list[dict]:
    backfill_imported_capability_metadata(db, user_id)
    assets = []
    connected_mcp_names = connected_mcp_names or set()
    rows = (
        db.query(CapabilityAsset)
        .filter(CapabilityAsset.user_id == user_id, CapabilityAsset.status > 0)
        .order_by(CapabilityAsset.updated_at.desc())
        .all()
    )
    for row in rows:
        try:
            config = json.loads(row.config_json or "{}")
        except json.JSONDecodeError:
            config = {}
        public_config = config
        aliases = _capability_aliases(row.name, config)
        if row.kind == "mcp":
            parsed = urlparse(str(config.get("url", ""))) if config.get("url") else None
            public_config = {
                "transport": "http" if config.get("url") else "stdio",
                "endpoint": parsed.hostname if parsed else "",
                "command": config.get("command", ""),
                "args_count": len(config.get("args", [])) if isinstance(config.get("args"), list) else 0,
            }
        assets.append({
            "id": f"capability:{row.id}",
            "kind": row.kind,
            "name": row.name,
            "category": normalize_capability_category(row.category or "自定义"),
            "aliases": aliases,
            "description": row.description or "用户导入的能力资产",
            "source": "imported",
            "status": (
                "review" if row.status == 2
                else "connected" if row.kind == "mcp" and row.name in connected_mcp_names
                else "pending" if row.kind == "mcp"
                else "active"
            ),
            "enabled": row.status != 2 and row.kind != "mcp",
            "triggers": _as_list(public_config.get("triggers")),
            "tools": _as_list(public_config.get("tools")),
            "links": _as_list(public_config.get("links")),
            "mapping_suggestions": {
                "tools": suggest_tool_mappings(
                    row.content or "",
                    _known_tool_names(),
                ),
            },
            "mapping_warning": (
                "该能力尚未配置工具或触发词，建议补全映射。"
                if not (
                    public_config.get("tools")
                    or public_config.get("triggers")
                    or public_config.get("links")
                )
                else (
                    "工具映射由正文中的明确工具引用自动补全，请审核确认。"
                    if public_config.get("mapping_source") == "inferred_exact_tools"
                    else ""
                )
            ),
            "content": row.content or "",
            "config": public_config,
            "metadata": {
                "created_at": row.created_at.isoformat() if row.created_at else "",
                "updated_at": row.updated_at.isoformat() if row.updated_at else "",
                "aliases": aliases,
            },
        })
    return assets


def _capability_aliases(name: str, config: dict) -> list[str]:
    metadata = config.get("metadata") if isinstance(config.get("metadata"), dict) else {}
    values = [name, config.get("aliases"), metadata.get("aliases"), metadata.get("name")]
    result = []
    seen = set()
    for value in values:
        for alias in _as_list(value):
            key = alias.casefold()
            if key and key not in seen:
                seen.add(key)
                result.append(alias)
    return result


def _known_tool_names() -> list[str]:
    from services.agent_service import TOOLS_SCHEMA
    return [tool["function"]["name"] for tool in TOOLS_SCHEMA]


def backfill_imported_capability_metadata(
    db: Session,
    user_id: int | None = None,
) -> int:
    query = db.query(CapabilityAsset).filter(
        CapabilityAsset.status > 0,
        CapabilityAsset.kind.in_(["skill", "prompt"]),
    )
    if user_id is not None:
        query = query.filter(CapabilityAsset.user_id == user_id)
    changed = 0
    known_tools = _known_tool_names()
    for row in query.all():
        try:
            config = json.loads(row.config_json or "{}")
        except json.JSONDecodeError:
            config = {}
        normalized_category = normalize_capability_category(row.category or "自定义")
        update = normalized_category != row.category
        row.category = normalized_category
        if not (config.get("tools") or config.get("triggers") or config.get("links")):
            inferred = []
            for name in known_tools:
                pattern = rf"`{re.escape(name)}`|(?<![\w-]){re.escape(name)}\s*:"
                if len(re.findall(pattern, row.content or "", flags=re.IGNORECASE)) >= 2:
                    inferred.append(name)
            if inferred:
                config["tools"] = inferred
                config["mapping_source"] = "inferred_exact_tools"
                config["mapping_needs_review"] = True
                update = True
        if update:
            row.config_json = json.dumps(config, ensure_ascii=False)
            changed += 1
    if changed:
        db.commit()
    return changed


def _imported_rows(db: Session, user_id: int, kind: str) -> list[CapabilityAsset]:
    return (
        db.query(CapabilityAsset)
        .filter(
            CapabilityAsset.user_id == user_id,
            CapabilityAsset.kind == kind,
            CapabilityAsset.status == 1,
        )
        .order_by(CapabilityAsset.updated_at.desc())
        .all()
    )


def imported_skill_index(db: Session, user_id: int) -> str:
    rows = [
        row for row in _imported_rows(db, user_id, "skill")
        if is_capability_enabled(db, user_id, f"capability:{row.id}")
    ]
    if not rows:
        return ""
    lines = [
        "## 用户导入的技能",
        "需要时像内置技能一样调用 `use_skill` 加载完整流程。",
    ]
    for row in rows:
        try:
            config = json.loads(row.config_json or "{}")
        except json.JSONDecodeError:
            config = {}
        aliases = [alias for alias in _capability_aliases(row.name, config) if alias != row.name]
        alias_label = f"（别名：{', '.join(aliases)}）" if aliases else ""
        lines.append(f"- **{row.name}**{alias_label} — {row.description or row.category}")
    return "\n".join(lines)


def imported_prompt_context(db: Session, user_id: int, match_text: str) -> str:
    bodies = []
    for row in _imported_rows(db, user_id, "prompt"):
        if not is_capability_enabled(db, user_id, f"capability:{row.id}"):
            continue
        try:
            config = json.loads(row.config_json or "{}")
        except json.JSONDecodeError:
            config = {}
        triggers = [str(trigger).lower() for trigger in _as_list(config.get("triggers"))]
        if config.get("always") or any(trigger and trigger in match_text for trigger in triggers):
            bodies.append(row.content or "")
    return "\n\n".join(body for body in bodies if body)


def imported_skill_body(db: Session, user_id: int, name: str) -> str | None:
    key = (name or "").strip().lower()
    if not key:
        return None
    for row in _imported_rows(db, user_id, "skill"):
        row_id = f"capability:{row.id}"
        if not is_capability_enabled(db, user_id, row_id):
            continue
        try:
            config = json.loads(row.config_json or "{}")
        except json.JSONDecodeError:
            config = {}
        aliases = _capability_aliases(row.name, config)
        if any(alias.casefold() == key for alias in aliases):
            return row.content
    return None


def list_assets(db: Session, user_id: int) -> dict:
    from services.mcp_access_service import list_mcp_access
    from services.capability_override_service import user_can_edit_asset

    connected_mcp = _connected_mcp_assets()
    assets = (
        _builtin_skills(db, user_id)
        + _builtin_prompts(db, user_id)
        + connected_mcp
        + _imported_assets(db, user_id, {server["name"] for server in connected_mcp})
    )
    states = capability_state_map(db, user_id)
    mcp_access = {item["name"]: item for item in list_mcp_access(db, user_id)}
    for asset in assets:
        asset["can_edit"], _ = user_can_edit_asset(db, user_id, asset["id"])
        if asset["kind"] == "mcp":
            access = mcp_access.get(asset["name"], {})
            asset["enabled"] = bool(states.get(asset["id"], access.get("allowed", False)))
            asset["access_scope"] = "admin" if access.get("inherited") else "granted"
        else:
            asset["enabled"] = states.get(asset["id"], asset.get("enabled", True))
    kind_counts = {"skill": 0, "mcp": 0, "prompt": 0}
    category_counts = {category: 0 for category in CATEGORY_ORDER[1:]}
    for asset in assets:
        kind_counts[asset["kind"]] = kind_counts.get(asset["kind"], 0) + 1
        category = normalize_capability_category(asset["category"])
        asset["category"] = category
        category_counts[category] = category_counts.get(category, 0) + 1
    ordered_categories = [
        category
        for category in CATEGORY_ORDER
        if category != "全部"
    ]
    ordered_categories.extend(sorted(
        category
        for category in category_counts
        if category not in ordered_categories
    ))
    return {
        "items": assets,
        "kinds": [
            {"key": "all", "label": "全部", "count": len(assets)},
            {"key": "skill", "label": "Skill", "count": kind_counts["skill"]},
            {"key": "mcp", "label": "MCP", "count": kind_counts["mcp"]},
            {"key": "prompt", "label": "Prompt", "count": kind_counts["prompt"]},
        ],
        "categories": [
            {"name": "全部", "count": len(assets)},
            *[
                {"name": category, "count": category_counts.get(category, 0)}
                for category in ordered_categories
                if category_counts.get(category, 0)
            ],
        ],
    }
