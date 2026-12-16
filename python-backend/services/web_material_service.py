"""Per-user web clipping storage used by the embedded Workbench browser."""
import hashlib
import re
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import or_
from sqlalchemy.orm import Session

from models import WebMaterial


MAX_CONTENT_CHARS = 80_000
MAX_SELECTED_CHARS = 20_000


def normalize_web_url(raw_url: str) -> str:
    value = str(raw_url or "").strip()
    if not value:
        raise ValueError("网页地址不能为空")
    parsed = urlsplit(value)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        raise ValueError("仅支持 HTTP 或 HTTPS 网页")
    if parsed.username or parsed.password:
        raise ValueError("网页地址不能包含登录凭据")
    scheme = parsed.scheme.lower()
    host = parsed.hostname.lower()
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    default_port = 443 if scheme == "https" else 80
    if parsed.port and parsed.port != default_port:
        host = f"{host}:{parsed.port}"
    normalized = urlunsplit((
        scheme,
        host,
        parsed.path or "/",
        parsed.query,
        "",
    ))
    return normalized


def _clean_tags(tags: list[str] | str | None) -> str:
    values = tags if isinstance(tags, list) else re.split(r"[,，]", str(tags or ""))
    cleaned = []
    for value in values:
        tag = re.sub(r"\s+", " ", str(value)).strip()
        if tag and tag not in cleaned:
            cleaned.append(tag[:40])
        if len(cleaned) >= 12:
            break
    return ",".join(cleaned)


def _serialize(row: WebMaterial, *, include_content: bool = False) -> dict:
    item = {
        "id": f"web:{row.id}",
        "title": row.title,
        "url": row.url,
        "summary": row.summary,
        "excerpt": re.sub(r"\s+", " ", row.selected_text or row.content or "").strip()[:360],
        "content_length": len(row.content or ""),
        "selected_text_length": len(row.selected_text or ""),
        "tags": [tag for tag in (row.tags or "").split(",") if tag],
        "created_at": row.created_at.isoformat() if row.created_at else "",
        "updated_at": row.updated_at.isoformat() if row.updated_at else "",
    }
    if include_content:
        item["content"] = row.content
        item["selected_text"] = row.selected_text
    return item


def save_web_material(
    db: Session,
    user_id: int,
    *,
    title: str,
    url: str,
    content: str,
    selected_text: str = "",
    summary: str = "",
    tags: list[str] | str | None = None,
) -> dict:
    normalized_url = normalize_web_url(url)
    url_hash = hashlib.sha256(normalized_url.encode("utf-8")).hexdigest()
    clean_content = str(content or "").strip()[:MAX_CONTENT_CHARS]
    clean_selected = str(selected_text or "").strip()[:MAX_SELECTED_CHARS]
    if not clean_content and not clean_selected:
        raise ValueError("当前网页没有可保存的文字内容")

    clean_summary = re.sub(r"\s+", " ", str(summary or "")).strip()
    if not clean_summary:
        clean_summary = re.sub(r"\s+", " ", clean_selected or clean_content).strip()[:360]

    row = (
        db.query(WebMaterial)
        .filter(
            WebMaterial.user_id == user_id,
            WebMaterial.url_hash == url_hash,
        )
        .first()
    )
    created = row is None
    if row is None:
        row = WebMaterial(user_id=user_id, normalized_url=normalized_url, url_hash=url_hash)
        db.add(row)

    row.url_hash = url_hash
    row.title = (str(title or "").strip() or urlsplit(normalized_url).hostname or "网页素材")[:500]
    row.url = normalized_url[:2000]
    row.summary = clean_summary[:1000]
    row.content = clean_content
    row.selected_text = clean_selected
    row.tags = _clean_tags(tags or ["网页收藏"])
    db.commit()
    db.refresh(row)
    return {"created": created, "item": _serialize(row, include_content=True)}


def list_web_materials(
    db: Session,
    user_id: int,
    *,
    query: str = "",
    limit: int = 24,
    offset: int = 0,
) -> dict:
    statement = db.query(WebMaterial).filter(WebMaterial.user_id == user_id)
    needle = str(query or "").strip()
    if needle:
        pattern = f"%{needle}%"
        statement = statement.filter(or_(
            WebMaterial.title.ilike(pattern),
            WebMaterial.url.ilike(pattern),
            WebMaterial.summary.ilike(pattern),
            WebMaterial.content.ilike(pattern),
            WebMaterial.tags.ilike(pattern),
        ))
    safe_limit = min(max(int(limit), 1), 100)
    safe_offset = max(int(offset), 0)
    total = statement.count()
    rows = (
        statement
        .order_by(WebMaterial.updated_at.desc())
        .offset(safe_offset)
        .limit(safe_limit)
        .all()
    )
    return {
        "items": [_serialize(row) for row in rows],
        "total": total,
        "offset": safe_offset,
        "limit": safe_limit,
        "has_more": safe_offset + len(rows) < total,
    }


def get_web_material(db: Session, user_id: int, material_id: str) -> dict | None:
    value = str(material_id or "").strip()
    if value.startswith("web:"):
        value = value.split(":", 1)[1]
    try:
        row_id = int(value)
    except (TypeError, ValueError):
        return None
    row = (
        db.query(WebMaterial)
        .filter(WebMaterial.id == row_id, WebMaterial.user_id == user_id)
        .first()
    )
    return _serialize(row, include_content=True) if row else None


def delete_web_material(db: Session, user_id: int, material_id: str) -> bool:
    value = str(material_id or "").strip()
    if value.startswith("web:"):
        value = value.split(":", 1)[1]
    try:
        row_id = int(value)
    except (TypeError, ValueError):
        return False
    row = (
        db.query(WebMaterial)
        .filter(WebMaterial.id == row_id, WebMaterial.user_id == user_id)
        .first()
    )
    if row is None:
        return False
    db.delete(row)
    db.commit()
    return True
