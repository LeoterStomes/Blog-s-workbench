"""Portable, credential-free Workbench preset export and import."""
import json
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from models import CapabilityAsset, User, UserCapabilityState
from services.capability_override_service import (
    effective_override_map,
    save_builtin_override,
    user_can_edit_asset,
)
from services.prompt_builder import get_prompt_catalog, get_skill_catalog


PRESET_FORMAT = "ray.workbench.preset"
PRESET_VERSION = 1
MAX_ITEMS = 120
MAX_CONTENT_CHARS = 100_000
MAX_TOTAL_CONTENT_CHARS = 1_500_000
AGENT_MODES = {"readonly", "plan", "execute"}
TEMPLATE_IDS = {"classic", "editorial", "brief"}
PACKAGE_KEYS = {
    "format", "version", "exported_at", "app_version",
    "prompts", "skills", "capability_states", "preferences",
}
ITEM_KEYS = {
    "kind", "name", "content", "category", "description",
    "triggers", "tools", "links", "always", "source",
}
STATE_KEYS = {"id", "enabled"}
PREFERENCE_KEYS = {"default_agent_mode", "appearance", "delivery_template"}
APPEARANCE_KEYS = {"opacity", "blur", "dark"}


def _is_admin(db: Session, user_id: int) -> bool:
    return bool(
        db.query(User)
        .filter(User.id == user_id, User.user_type == 2)
        .first()
    )


def _clean_string_list(value, max_items: int = 20, max_chars: int = 200) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError("预设中的触发词和工具字段必须是数组")
    result = []
    for entry in value[:max_items]:
        text = str(entry or "").strip()[:max_chars]
        if text and text not in result:
            result.append(text)
    return result


def _clean_preferences(value) -> dict:
    if value is None:
        value = {}
    if not isinstance(value, dict):
        raise ValueError("预设偏好必须是对象")
    unknown = set(value) - PREFERENCE_KEYS
    if unknown:
        raise ValueError("预设偏好包含不支持的字段")
    mode = str(value.get("default_agent_mode") or "plan").lower()
    if mode not in AGENT_MODES:
        mode = "plan"
    template = str(value.get("delivery_template") or "classic").lower()
    if template not in TEMPLATE_IDS:
        template = "classic"
    appearance_in = value.get("appearance")
    appearance = {}
    if isinstance(appearance_in, dict):
        unknown_appearance = set(appearance_in) - APPEARANCE_KEYS
        if unknown_appearance:
            raise ValueError("外观偏好包含不支持的字段")
        if "opacity" in appearance_in:
            try:
                appearance["opacity"] = min(max(float(appearance_in["opacity"]), 0.1), 1)
            except (TypeError, ValueError):
                raise ValueError("面板透明度格式不正确")
        if "blur" in appearance_in:
            try:
                appearance["blur"] = min(max(float(appearance_in["blur"]), 0), 40)
            except (TypeError, ValueError):
                raise ValueError("背景模糊度格式不正确")
        if "dark" in appearance_in:
            if not isinstance(appearance_in["dark"], bool):
                raise ValueError("深色模式偏好必须是布尔值")
            appearance["dark"] = appearance_in["dark"]
    return {
        "default_agent_mode": mode,
        "appearance": appearance,
        "delivery_template": template,
    }


def _override_items(db: Session, user_id: int, kind: str) -> list[dict]:
    items = []
    for name, row in effective_override_map(db, user_id, kind).items():
        if not user_can_edit_asset(db, user_id, f"{kind}:{name}")[0]:
            continue
        try:
            config = json.loads(row.config_json or "{}")
        except json.JSONDecodeError:
            config = {}
        items.append({
            "kind": kind,
            "name": name,
            "content": row.content,
            "category": "系统规则" if kind == "prompt" else "内容创作",
            "description": "",
            "triggers": _clean_string_list(config.get("triggers")),
            "tools": _clean_string_list(config.get("tools")),
            "links": _clean_string_list(config.get("links")),
            "always": bool(config.get("always", False)),
            "source": "builtin",
        })
    return items


def _imported_items(db: Session, user_id: int, kind: str) -> list[dict]:
    rows = (
        db.query(CapabilityAsset)
        .filter(
            CapabilityAsset.user_id == user_id,
            CapabilityAsset.kind == kind,
            CapabilityAsset.status > 0,
        )
        .all()
    )
    items = []
    for row in rows:
        try:
            config = json.loads(row.config_json or "{}")
        except json.JSONDecodeError:
            config = {}
        items.append({
            "kind": kind,
            "name": row.name,
            "content": row.content or "",
            "category": row.category or "自定义",
            "description": row.description or "",
            "triggers": _clean_string_list(config.get("triggers")),
            "tools": _clean_string_list(config.get("tools")),
            "links": _clean_string_list(config.get("links")),
            "always": bool(config.get("always", False)),
            "source": "imported",
        })
    return items


def export_preset(
    db: Session,
    user_id: int,
    *,
    app_version: str = "",
    preferences: dict | None = None,
) -> dict:
    prompts = _override_items(db, user_id, "prompt") + _imported_items(db, user_id, "prompt")
    skills = _override_items(db, user_id, "skill") + _imported_items(db, user_id, "skill")
    states = (
        db.query(UserCapabilityState)
        .filter(
            UserCapabilityState.user_id == user_id,
            UserCapabilityState.capability_id.like("prompt:%")
            | UserCapabilityState.capability_id.like("skill:%"),
        )
        .all()
    )
    return {
        "format": PRESET_FORMAT,
        "version": PRESET_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "app_version": str(app_version or "")[:40],
        "prompts": prompts[:MAX_ITEMS],
        "skills": skills[:MAX_ITEMS],
        "capability_states": [
            {"id": row.capability_id, "enabled": bool(row.enabled)}
            for row in states
        ][:MAX_ITEMS],
        "preferences": _clean_preferences(preferences),
    }


def _validate_item(raw, expected_kind: str) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("预设能力条目格式不正确")
    unknown = set(raw) - ITEM_KEYS
    if unknown:
        raise ValueError("预设能力条目包含不支持的字段")
    kind = str(raw.get("kind") or expected_kind).lower()
    if kind != expected_kind:
        raise ValueError("预设能力类型与所在分组不一致")
    name = str(raw.get("name") or "").strip()
    content = str(raw.get("content") or "").strip()
    source = str(raw.get("source") or "imported").lower()
    if not name or len(name) > 160:
        raise ValueError("预设能力名称无效")
    if len(content) > MAX_CONTENT_CHARS:
        raise ValueError(f"能力「{name}」内容过长")
    if source not in {"builtin", "imported"}:
        raise ValueError("预设能力来源无效")
    if not content:
        raise ValueError(f"能力「{name}」正文不能为空")
    if "always" in raw and not isinstance(raw.get("always"), bool):
        raise ValueError("always 字段必须是布尔值")
    return {
        "kind": kind,
        "name": name,
        "content": content,
        "category": str(raw.get("category") or "自定义").strip()[:80],
        "description": str(raw.get("description") or "").strip()[:600],
        "triggers": _clean_string_list(raw.get("triggers")),
        "tools": _clean_string_list(raw.get("tools")),
        "links": _clean_string_list(raw.get("links")),
        "always": bool(raw.get("always", False)),
        "source": source,
    }


def _validate_package(package) -> dict:
    if not isinstance(package, dict):
        raise ValueError("预设文件必须是 JSON 对象")
    unknown = set(package) - PACKAGE_KEYS
    if unknown:
        raise ValueError("预设包含不支持的字段，可能是无效或包含敏感配置的文件")
    if package.get("format") != PRESET_FORMAT or package.get("version") != PRESET_VERSION:
        raise ValueError("不是兼容的 Ray Workbench 预设")
    prompts_raw = package.get("prompts") or []
    skills_raw = package.get("skills") or []
    states_raw = package.get("capability_states") or []
    if not isinstance(prompts_raw, list) or not isinstance(skills_raw, list) or not isinstance(states_raw, list):
        raise ValueError("预设能力列表格式不正确")
    if len(prompts_raw) + len(skills_raw) > MAX_ITEMS or len(states_raw) > MAX_ITEMS:
        raise ValueError("预设包含过多条目")
    prompts = [_validate_item(item, "prompt") for item in prompts_raw]
    skills = [_validate_item(item, "skill") for item in skills_raw]
    total_chars = sum(len(item["content"]) for item in prompts + skills)
    if total_chars > MAX_TOTAL_CONTENT_CHARS:
        raise ValueError("预设正文总大小过大")
    states = []
    for raw in states_raw:
        if not isinstance(raw, dict) or set(raw) - STATE_KEYS:
            raise ValueError("能力开关条目格式不正确")
        capability_id = str(raw.get("id") or "")
        if not capability_id.startswith(("prompt:", "skill:")) or len(capability_id) > 180:
            raise ValueError("能力开关 ID 无效")
        if not isinstance(raw.get("enabled"), bool):
            raise ValueError("能力开关状态必须是布尔值")
        states.append({"id": capability_id, "enabled": raw["enabled"]})
    return {
        "format": PRESET_FORMAT,
        "version": PRESET_VERSION,
        "exported_at": str(package.get("exported_at") or "")[:80],
        "app_version": str(package.get("app_version") or "")[:40],
        "prompts": prompts,
        "skills": skills,
        "capability_states": states,
        "preferences": _clean_preferences(package.get("preferences")),
    }


def _existing_imported(db: Session, user_id: int, item: dict) -> CapabilityAsset | None:
    return (
        db.query(CapabilityAsset)
        .filter(
            CapabilityAsset.user_id == user_id,
            CapabilityAsset.kind == item["kind"],
            CapabilityAsset.name == item["name"],
            CapabilityAsset.status > 0,
        )
        .first()
    )


def _builtin_config(kind: str, name: str) -> dict:
    if kind == "prompt":
        source = next((item for item in get_prompt_catalog() if item["name"] == name), None)
    else:
        source = next((item for item in get_skill_catalog() if item["stem"] == name), None)
    if not source:
        return {}
    return {
        "triggers": source.get("triggers", []),
        "tools": source.get("tools", []),
        "links": source.get("links", []),
        "always": bool(source.get("always", False)),
        "version": source.get("version", 1),
        "license": "",
        "metadata": {"imported_from_preset": True},
        "source_format": "preset",
    }


def _builtin_exists(kind: str, name: str) -> bool:
    if kind == "prompt":
        return any(item["name"] == name for item in get_prompt_catalog())
    return any(item["stem"] == name for item in get_skill_catalog())


def _plan_items(db: Session, user_id: int, package: dict) -> list[dict]:
    plan = []
    for group_name in ("prompts", "skills"):
        for item in package[group_name]:
            allowed = item["source"] == "builtin" and user_can_edit_asset(
                db, user_id, f"{item['kind']}:{item['name']}"
            )[0] and _builtin_exists(item["kind"], item["name"])
            if item["source"] == "imported":
                allowed = _is_admin(db, user_id)
            if item["source"] == "builtin":
                existing = item["name"] in effective_override_map(db, user_id, item["kind"])
            else:
                existing = _existing_imported(db, user_id, item) is not None
            reason = ""
            if not allowed:
                reason = (
                    "普通用户只能导入可编辑的 Prompt；Skill 由管理员统一管理"
                    if item["kind"] == "skill"
                    else "当前账号无权导入此 Prompt"
                )
            plan.append({
                **item,
                "allowed": allowed,
                "conflict": existing,
                "reason": reason,
            })
    return plan


def preview_preset(db: Session, user_id: int, package) -> dict:
    normalized = _validate_package(package)
    plan = _plan_items(db, user_id, normalized)
    return {
        "format": normalized["format"],
        "version": normalized["version"],
        "app_version": normalized["app_version"],
        "items": [
            {
                "kind": item["kind"],
                "name": item["name"],
                "source": item["source"],
                "allowed": item["allowed"],
                "conflict": item["conflict"],
                "reason": item["reason"],
            }
            for item in plan
        ],
        "counts": {
            "prompts": len(normalized["prompts"]),
            "skills": len(normalized["skills"]),
            "conflicts": sum(1 for item in plan if item["conflict"]),
            "skipped": sum(1 for item in plan if not item["allowed"]),
        },
        "preferences": normalized["preferences"],
    }


def import_preset(
    db: Session,
    user_id: int,
    package,
    *,
    conflict_mode: str = "skip",
) -> dict:
    if conflict_mode not in {"skip", "replace"}:
        raise ValueError("冲突处理方式必须是 skip 或 replace")
    normalized = _validate_package(package)
    plan = _plan_items(db, user_id, normalized)
    imported = 0
    replaced = 0
    skipped = 0
    for item in plan:
        if not item["allowed"]:
            skipped += 1
            continue
        if item["conflict"] and conflict_mode == "skip":
            skipped += 1
            continue
        if item["source"] == "builtin":
            save_builtin_override(
                db,
                user_id,
                item["kind"],
                item["name"],
                item["content"],
                _builtin_config(item["kind"], item["name"]),
            )
        else:
            row = _existing_imported(db, user_id, item)
            if row is None:
                row = CapabilityAsset(user_id=user_id, kind=item["kind"], name=item["name"])
                db.add(row)
            row.category = item["category"]
            row.description = item["description"] or item["content"][:180]
            row.content = item["content"]
            row.config_json = json.dumps({
                "triggers": item["triggers"],
                "tools": item["tools"],
                "links": item["links"],
                "always": item["always"],
                "source_format": "preset",
            }, ensure_ascii=False)
            row.status = 1
            db.commit()
        if item["conflict"]:
            replaced += 1
        else:
            imported += 1

    allowed_state_ids = {
        f"{item['kind']}:{item['name']}"
        for item in plan
        if item["allowed"] and item["source"] == "builtin"
    }
    applied_states = 0
    for state in normalized["capability_states"]:
        if state["id"] not in allowed_state_ids:
            continue
        row = (
            db.query(UserCapabilityState)
            .filter(
                UserCapabilityState.user_id == user_id,
                UserCapabilityState.capability_id == state["id"],
            )
            .first()
        )
        if row is None:
            row = UserCapabilityState(
                user_id=user_id,
                capability_id=state["id"],
            )
            db.add(row)
        row.enabled = 1 if state["enabled"] else 0
        applied_states += 1
    db.commit()
    return {
        "imported": imported,
        "replaced": replaced,
        "skipped": skipped,
        "states_applied": applied_states,
        "preferences": normalized["preferences"],
    }
