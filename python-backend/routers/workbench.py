import json
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from auth import get_current_user_id
from database import get_db
from models import CapabilityAsset, ConsultationSession, User
from services.asset_service import list_assets, set_capability_enabled
from services.capability_document import (
    detect_capability_kind,
    merge_capability_metadata,
    normalize_capability_category,
    parse_capability_document,
)
from services.mcp_client import activate_mcp_server
from services.resource_service import build_resource_catalog
from services.local_file_grant_service import (
    LocalFileGrantError,
    list_persistent_local_grants,
    remove_session_local_root,
    revoke_persistent_local_grant,
)
from services.capability_override_service import (
    restore_builtin_override,
    save_builtin_override,
    user_can_edit_asset,
)
from services.prompt_builder import get_prompt_catalog, get_skill_catalog
from services.delivery_templates import get_delivery_templates
from services.web_material_service import (
    delete_web_material,
    get_web_material,
    list_web_materials,
    save_web_material,
)
from services.agent_preset_service import export_preset, import_preset, preview_preset


router = APIRouter(prefix="/api/workbench", tags=["内容工作台"])


class CapabilityImportBody(BaseModel):
    kind: Literal["skill", "mcp", "prompt"]
    name: str = Field(min_length=1, max_length=160)
    category: str = Field(default="自定义", max_length=80)
    description: str = Field(default="", max_length=600)
    content: str = ""
    config: dict = Field(default_factory=dict)


class CapabilityInspectBody(BaseModel):
    kind: Literal["skill", "mcp", "prompt", "auto"] = "auto"
    filename: str = Field(default="", max_length=255)
    content: str = ""


class CapabilityToggleBody(BaseModel):
    enabled: bool


class CapabilityContentBody(BaseModel):
    content: str = Field(min_length=1, max_length=100_000)
    category: str = Field(default="", max_length=80)
    tools: list[str] | None = Field(default=None, max_length=100)
    triggers: list[str] | None = Field(default=None, max_length=100)
    links: list[str] | None = Field(default=None, max_length=100)


class WebMaterialBody(BaseModel):
    title: str = Field(default="", max_length=500)
    url: str = Field(min_length=1, max_length=2000)
    content: str = Field(default="", max_length=80_000)
    selected_text: str = Field(default="", max_length=20_000)
    summary: str = Field(default="", max_length=1000)
    tags: list[str] = Field(default_factory=list, max_length=12)


class PresetExportBody(BaseModel):
    app_version: str = Field(default="", max_length=40)
    preferences: dict = Field(default_factory=dict)


class PresetPreviewBody(BaseModel):
    package: dict


class PresetImportBody(BaseModel):
    package: dict
    conflict_mode: Literal["skip", "replace"] = "skip"


def _require_admin(db: Session, user_id: int):
    user = db.query(User).filter(User.id == user_id).first()
    if not user or user.user_type != 2:
        raise HTTPException(status_code=403, detail="仅管理员可以导入或删除能力资产")


def _inspect_mcp(content: str, filename: str) -> dict:
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="MCP 配置必须是有效 JSON") from exc
    if not isinstance(parsed, dict):
        raise HTTPException(status_code=400, detail="MCP 配置必须是 JSON 对象")
    servers = parsed.get("mcpServers")
    if isinstance(servers, dict) and servers:
        name = next(iter(servers))
        target = servers[name]
    else:
        name = Path(filename or "mcp").stem or "mcp"
        target = parsed
    if not isinstance(target, dict) or not (target.get("url") or target.get("command")):
        raise HTTPException(status_code=400, detail="MCP 配置必须包含 url 或 command")
    return {
        "kind": "mcp",
        "name": name,
        "description": f"MCP 外部连接 · {len(target.get('tools', [])) if isinstance(target.get('tools'), list) else 0} 个工具",
        "category": "外部连接",
        "triggers": [],
        "tools": target.get("tools", []),
        "links": [],
        "always": False,
        "version": "1",
        "license": "",
        "metadata": {},
        "config": parsed,
    }


@router.post("/assets/inspect")
def inspect_asset(
    body: CapabilityInspectBody,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    _require_admin(db, user_id)
    kind = detect_capability_kind(body.filename, body.content, body.kind)
    if kind == "mcp":
        return {"code": "200", "msg": "ok", "data": _inspect_mcp(body.content, body.filename)}
    stem = Path(body.filename or kind).stem or kind
    parsed = parse_capability_document(body.content, kind, stem)
    return {
        "code": "200",
        "msg": "ok",
        "data": {
            **parsed,
            "config": {
                "triggers": parsed["triggers"],
                "tools": parsed["tools"],
                "links": parsed["links"],
                "always": parsed["always"],
                "version": parsed["version"],
                "license": parsed["license"],
                "metadata": parsed["metadata"],
                "source_format": "yaml" if parsed["has_frontmatter"] else "legacy",
            },
        },
    }


@router.get("/assets")
def assets(
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    return {"code": "200", "msg": "ok", "data": list_assets(db, user_id)}


@router.get("/resources")
def resources(
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    _require_admin(db, user_id)
    return {
        "code": "200",
        "msg": "ok",
        "data": build_resource_catalog(db, include_absolute=True),
    }


@router.get("/local-grants")
def local_grants(
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    _require_admin(db, user_id)
    return {
        "code": "200",
        "msg": "ok",
        "data": {"paths": list_persistent_local_grants(db, user_id)},
    }


@router.delete("/local-grants")
def remove_local_grant(
    path: str = Query(min_length=1, max_length=2000),
    session_id: int | None = Query(default=None, ge=1),
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    _require_admin(db, user_id)
    try:
        removed = revoke_persistent_local_grant(db, user_id, path)
    except LocalFileGrantError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    session_revoked = False
    if session_id is not None:
        session = db.query(ConsultationSession).filter(
            ConsultationSession.id == session_id,
            ConsultationSession.user_id == user_id,
        ).first()
        if session:
            session_revoked = remove_session_local_root(session_id, path)
    if not removed and not session_revoked:
        raise HTTPException(status_code=404, detail="授权目录不存在")
    return {
        "code": "200",
        "msg": "已撤销本地访问",
        "data": {
            "path": path,
            "session_revoked": session_revoked,
        },
    }


@router.get("/delivery-templates")
def delivery_templates(user_id: int = Depends(get_current_user_id)):
    return {"code": "200", "msg": "ok", "data": get_delivery_templates()}


@router.get("/materials")
def materials(
    query: str = "",
    limit: int = 24,
    offset: int = 0,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    return {
        "code": "200",
        "msg": "ok",
        "data": list_web_materials(db, user_id, query=query, limit=limit, offset=offset),
    }


@router.get("/materials/{material_id}")
def material_detail(
    material_id: str,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    item = get_web_material(db, user_id, material_id)
    if not item:
        raise HTTPException(status_code=404, detail="网页素材不存在")
    return {"code": "200", "msg": "ok", "data": item}


@router.post("/materials/web")
def save_material(
    body: WebMaterialBody,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    try:
        result = save_web_material(
            db,
            user_id,
            title=body.title,
            url=body.url,
            content=body.content,
            selected_text=body.selected_text,
            summary=body.summary,
            tags=body.tags,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "code": "200",
        "msg": "网页素材已更新" if not result["created"] else "网页素材已保存",
        "data": result["item"],
    }


@router.delete("/materials/{material_id}")
def remove_material(
    material_id: str,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    if not delete_web_material(db, user_id, material_id):
        raise HTTPException(status_code=404, detail="网页素材不存在")
    return {"code": "200", "msg": "网页素材已移除", "data": None}


@router.post("/presets/export")
def export_agent_preset(
    body: PresetExportBody,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    try:
        package = export_preset(
            db,
            user_id,
            app_version=body.app_version,
            preferences=body.preferences,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"code": "200", "msg": "预设已生成", "data": package}


@router.post("/presets/preview")
def preview_agent_preset(
    body: PresetPreviewBody,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    try:
        result = preview_preset(db, user_id, body.package)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"code": "200", "msg": "预设可导入", "data": result}


@router.post("/presets/import")
def import_agent_preset(
    body: PresetImportBody,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    try:
        result = import_preset(
            db,
            user_id,
            body.package,
            conflict_mode=body.conflict_mode,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"code": "200", "msg": "预设已导入", "data": result}


@router.post("/assets/import")
def import_asset(
    body: CapabilityImportBody,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    _require_admin(db, user_id)
    name = body.name.strip()
    content = body.content.strip()
    config = body.config or {}

    if body.kind in {"skill", "prompt"} and not content:
        raise HTTPException(status_code=400, detail="Skill 或 Prompt 内容不能为空")
    parsed_description = body.description.strip()
    parsed_category = normalize_capability_category(body.category)
    if body.kind in {"skill", "prompt"}:
        parsed = parse_capability_document(content, body.kind, name)
        if name.lower() in {"", "skill", "skill.md"}:
            name = parsed["name"] or name
        content = parsed["body"]
        parsed_description = parsed_description or parsed["description"]
        if parsed_category == "自定义":
            parsed_category = normalize_capability_category(
                parsed["category"] or parsed_category
            )
        existing_metadata = (
            config.get("metadata")
            if isinstance(config.get("metadata"), dict)
            else {}
        )
        config_metadata = merge_capability_metadata(
            existing_metadata,
            parsed["metadata"],
            name,
            parsed["name"],
        )
        config.update({
            "triggers": parsed["triggers"],
            "tools": parsed["tools"],
            "links": parsed["links"],
            "always": parsed["always"],
            "version": parsed["version"],
            "license": parsed["license"],
            "metadata": config_metadata,
            "source_format": "yaml" if parsed["has_frontmatter"] else "legacy",
        })
    if body.kind == "mcp":
        target = config.get("mcpServers", {}).get(name, config) if isinstance(config, dict) else {}
        if not target.get("url") and not target.get("command"):
            raise HTTPException(status_code=400, detail="MCP 配置必须包含 url 或 command")
        config = target

    row = (
        db.query(CapabilityAsset)
        .filter(
            CapabilityAsset.user_id == user_id,
            CapabilityAsset.kind == body.kind,
            CapabilityAsset.name == name,
        )
        .first()
    )
    if row is None:
        row = CapabilityAsset(
            user_id=user_id,
            kind=body.kind,
            name=name,
        )
        db.add(row)
    row.category = parsed_category
    row.description = (parsed_description or content[:180])[:600]
    row.category = parsed_category[:80]
    row.content = content
    row.config_json = json.dumps(config, ensure_ascii=False)
    row.status = 1
    db.commit()
    db.refresh(row)
    return {"code": "200", "msg": "能力资产已导入", "data": {"id": f"capability:{row.id}"}}


@router.put("/assets/{asset_id}/enabled")
def toggle_asset(
    asset_id: str,
    body: CapabilityToggleBody,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    _require_admin(db, user_id)
    response_status = "active"
    if asset_id.startswith("capability:"):
        try:
            row_id = int(asset_id.split(":", 1)[1])
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="能力资产 ID 无效")
        row = (
            db.query(CapabilityAsset)
            .filter(CapabilityAsset.id == row_id, CapabilityAsset.user_id == user_id)
            .first()
        )
        if not row:
            raise HTTPException(status_code=404, detail="能力资产不存在")
        if body.enabled:
            if row.kind == "mcp":
                try:
                    config = json.loads(row.config_json or "{}")
                except json.JSONDecodeError:
                    config = {}
                activated, reason = activate_mcp_server(row.name, config)
                if not activated:
                    raise HTTPException(status_code=502, detail=f"MCP 启用失败：{reason}")
            row.status = 1
            db.commit()
        response_status = (
            "connected" if row.kind == "mcp" and body.enabled
            else "pending" if row.kind == "mcp"
            else "active"
        )
    elif not asset_id.startswith(("skill:", "prompt:", "mcp:")):
        raise HTTPException(status_code=400, detail="能力资产 ID 无效")

    set_capability_enabled(db, user_id, asset_id, body.enabled)
    return {
        "code": "200",
        "msg": "开关已更新",
        "data": {
            "id": asset_id,
            "enabled": body.enabled,
            "status": response_status,
        },
    }


@router.put("/assets/{asset_id}/content")
def update_asset_content(
    asset_id: str,
    body: CapabilityContentBody,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    allowed, kind = user_can_edit_asset(db, user_id, asset_id)
    if not allowed:
        raise HTTPException(status_code=403, detail="当前账号无权编辑此能力正文")
    raw_content = body.content.strip()
    if not raw_content:
        raise HTTPException(status_code=400, detail="能力正文不能为空")

    if asset_id.startswith("capability:"):
        try:
            row_id = int(asset_id.split(":", 1)[1])
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="能力资产 ID 无效")
        row = (
            db.query(CapabilityAsset)
            .filter(
                CapabilityAsset.id == row_id,
                CapabilityAsset.user_id == user_id,
                CapabilityAsset.status > 0,
            )
            .first()
        )
        if not row:
            raise HTTPException(status_code=404, detail="能力资产不存在")
        content = raw_content
        response_category = row.category
        response_config = {}
        try:
            response_config = json.loads(row.config_json or "{}")
        except json.JSONDecodeError:
            response_config = {}
        if row.kind in {"skill", "prompt"}:
            parsed = parse_capability_document(raw_content, row.kind, row.name)
            content = parsed["body"]
            existing_metadata = (
                response_config.get("metadata")
                if isinstance(response_config.get("metadata"), dict)
                else {}
            )
            config_metadata = merge_capability_metadata(
                existing_metadata,
                parsed["metadata"],
                row.name,
                parsed["name"],
            )
            response_config.update({
                "triggers": (
                    body.triggers
                    if body.triggers is not None
                    else parsed["triggers"]
                ),
                "tools": (
                    body.tools
                    if body.tools is not None
                    else parsed["tools"]
                ),
                "links": (
                    body.links
                    if body.links is not None
                    else parsed["links"]
                ),
                "always": parsed["always"],
                "version": parsed["version"],
                "license": parsed["license"],
                "metadata": config_metadata,
                "source_format": "yaml" if parsed["has_frontmatter"] else "legacy",
            })
            response_category = normalize_capability_category(
                body.category
                or parsed["category"]
                or row.category
            )
            row.category = response_category
        elif body.category:
            response_category = normalize_capability_category(body.category)
            row.category = response_category
        row.content = content
        row.config_json = json.dumps(response_config, ensure_ascii=False)
        db.commit()
        return {
            "code": "200",
            "msg": "能力正文已同步",
            "data": {
                "id": asset_id,
                "content": content,
                "scope": "account",
                "category": response_category,
                "aliases": config_metadata.get("aliases", []),
                "tools": response_config.get("tools", []),
                "triggers": response_config.get("triggers", []),
                "links": response_config.get("links", []),
            },
        }

    if kind not in {"prompt", "skill"} or ":" not in asset_id:
        raise HTTPException(status_code=400, detail="该能力不支持在线编辑")
    _, name = asset_id.split(":", 1)
    if kind == "prompt":
        source = next((item for item in get_prompt_catalog() if item["name"] == name), None)
    else:
        source = next((item for item in get_skill_catalog() if item["stem"] == name), None)
    if not source:
        raise HTTPException(status_code=404, detail="内置能力不存在")

    config = {
        "triggers": source.get("triggers", []),
        "tools": source.get("tools", []),
        "links": source.get("links", []),
        "always": bool(source.get("always", False)),
    }
    row = save_builtin_override(db, user_id, kind, name, raw_content, config)
    return {
        "code": "200",
        "msg": "能力正文已同步到后端",
        "data": {
            "id": asset_id,
            "content": raw_content,
            "scope": "system" if row.scope == "system" else "account",
        },
    }


@router.delete("/assets/{asset_id}/content")
def restore_asset_content(
    asset_id: str,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    if not asset_id.startswith(("prompt:", "skill:")):
        raise HTTPException(status_code=400, detail="只有内置能力可以恢复默认正文")
    allowed, kind = user_can_edit_asset(db, user_id, asset_id)
    if not allowed:
        raise HTTPException(status_code=403, detail="当前账号无权恢复此能力正文")
    _, name = asset_id.split(":", 1)
    restore_builtin_override(db, user_id, kind, name)
    return {"code": "200", "msg": "已恢复默认能力正文", "data": {"id": asset_id}}


@router.delete("/assets/{asset_id}")
def delete_imported_asset(
    asset_id: str,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    _require_admin(db, user_id)
    if not asset_id.startswith("capability:"):
        raise HTTPException(status_code=400, detail="内置或运行时资产不能删除")
    try:
        row_id = int(asset_id.split(":", 1)[1])
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="能力资产 ID 无效")
    row = (
        db.query(CapabilityAsset)
        .filter(CapabilityAsset.id == row_id, CapabilityAsset.user_id == user_id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="能力资产不存在")
    row.status = 0
    db.commit()
    return {"code": "200", "msg": "已移除导入资产", "data": None}
