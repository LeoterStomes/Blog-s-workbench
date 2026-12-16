import json

from sqlalchemy.orm import Session

from models import CapabilityAsset, CapabilityOverride, User


USER_EDITABLE_PROMPTS = {"natural-voice", "citation"}


def _user_scope(user_id: int) -> str:
    return f"user:{user_id}"


def _is_admin(db: Session, user_id: int) -> bool:
    user = db.query(User).filter(User.id == user_id).first()
    return bool(user and user.user_type == 2)


def user_can_edit_asset(db: Session, user_id: int, asset_id: str) -> tuple[bool, str]:
    if asset_id.startswith("capability:"):
        try:
            row_id = int(asset_id.split(":", 1)[1])
        except (TypeError, ValueError):
            return False, ""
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
            return False, ""
        allowed = row.kind == "prompt" or _is_admin(db, user_id)
        return allowed, row.kind

    if asset_id.startswith("prompt:"):
        name = asset_id.split(":", 1)[1]
        return (_is_admin(db, user_id) or name in USER_EDITABLE_PROMPTS), "prompt"
    if asset_id.startswith("skill:"):
        return _is_admin(db, user_id), "skill"
    return False, ""


def prompt_overrides_for_user(db: Session, user_id: int) -> dict[str, dict]:
    rows = (
        db.query(CapabilityOverride)
        .filter(
            CapabilityOverride.kind == "prompt",
            CapabilityOverride.scope.in_(["system", _user_scope(user_id)]),
        )
        .all()
    )
    effective: dict[str, CapabilityOverride] = {}
    for row in rows:
        existing = effective.get(row.name)
        if existing is None or row.scope == _user_scope(user_id):
            effective[row.name] = row
    result = {}
    for name, row in effective.items():
        try:
            config = json.loads(row.config_json or "{}")
        except json.JSONDecodeError:
            config = {}
        result[name] = {
            "body": row.content,
            "triggers": config.get("triggers", []),
            "always": bool(config.get("always", False)),
        }
    return result


def effective_skill_body(db: Session, user_id: int, name: str) -> str | None:
    row = (
        db.query(CapabilityOverride)
        .filter(
            CapabilityOverride.kind == "skill",
            CapabilityOverride.name == name,
            CapabilityOverride.scope.in_(["system", _user_scope(user_id)]),
        )
        .order_by(CapabilityOverride.scope.desc())
        .first()
    )
    return row.content if row else None


def effective_override_map(db: Session, user_id: int, kind: str) -> dict[str, CapabilityOverride]:
    rows = (
        db.query(CapabilityOverride)
        .filter(
            CapabilityOverride.kind == kind,
            CapabilityOverride.scope.in_(["system", _user_scope(user_id)]),
        )
        .all()
    )
    effective: dict[str, CapabilityOverride] = {}
    for row in rows:
        existing = effective.get(row.name)
        if existing is None or row.scope == _user_scope(user_id):
            effective[row.name] = row
    return effective


def save_builtin_override(
    db: Session,
    user_id: int,
    kind: str,
    name: str,
    content: str,
    config: dict,
) -> CapabilityOverride:
    scope = "system" if _is_admin(db, user_id) else _user_scope(user_id)
    row = (
        db.query(CapabilityOverride)
        .filter(
            CapabilityOverride.scope == scope,
            CapabilityOverride.kind == kind,
            CapabilityOverride.name == name,
        )
        .first()
    )
    if row is None:
        row = CapabilityOverride(
            scope=scope,
            user_id=None if scope == "system" else user_id,
            kind=kind,
            name=name,
            updated_by=user_id,
        )
        db.add(row)
    row.content = content
    row.config_json = json.dumps(config, ensure_ascii=False)
    row.updated_by = user_id
    db.commit()
    db.refresh(row)
    return row


def restore_builtin_override(db: Session, user_id: int, kind: str, name: str) -> None:
    scope = "system" if _is_admin(db, user_id) else _user_scope(user_id)
    row = (
        db.query(CapabilityOverride)
        .filter(
            CapabilityOverride.scope == scope,
            CapabilityOverride.kind == kind,
            CapabilityOverride.name == name,
        )
        .first()
    )
    if row:
        db.delete(row)
        db.commit()
