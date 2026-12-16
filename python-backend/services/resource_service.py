"""Build a read-only catalog of files managed by the workbench."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from models import KnowledgeArticle


BACKEND_ROOT = Path(__file__).resolve().parent.parent
UPLOAD_ROOT = BACKEND_ROOT / "uploads"

_STORAGE_PREFIX = re.compile(r"^[0-9a-f]{32}_", re.IGNORECASE)

_FILE_ROOTS = (
    ("knowledge", "知识库文档", "uploads/rag", "knowledge"),
    ("task", "任务附件", "uploads/agent", "attachment"),
    ("output", "任务输出", "uploads/export", "output"),
)


def _iso_time(value: datetime | None) -> str:
    if value is None:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def _file_time(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat()


def _display_name(filename: str) -> str:
    return _STORAGE_PREFIX.sub("", filename, count=1)


def _article_resources(db: Session) -> list[dict]:
    articles = (
        db.query(KnowledgeArticle)
        .order_by(KnowledgeArticle.updated_at.desc(), KnowledgeArticle.title.asc())
        .all()
    )
    resources = []
    for article in articles:
        content = article.content or ""
        resources.append({
            "id": f"article:{article.id}",
            "rootId": "articles",
            "name": article.title or "未命名文章",
            "location": f"knowledge_article/{article.id}",
            "absolutePath": None,
            "url": f"/blog/{article.id}",
            "kind": "article",
            "sizeBytes": len(content.encode("utf-8")),
            "modifiedAt": _iso_time(article.updated_at or article.created_at),
            "detail": article.category.category_name if article.category else "未分类",
            "articleId": article.id,
            "status": article.status,
        })
    return resources


def _directory_resources(
    root_id: str,
    label: str,
    relative_path: str,
    kind: str,
    upload_root: Path,
    include_absolute: bool,
) -> tuple[dict, list[dict]]:
    directory = upload_root / relative_path.removeprefix("uploads/")
    directory.mkdir(parents=True, exist_ok=True)
    resources = []
    if directory.is_dir():
        for path in directory.rglob("*"):
            if not path.is_file() or any(part.startswith(".") for part in path.relative_to(directory).parts):
                continue
            storage_name = path.name
            relative_file = (Path("uploads") / path.relative_to(upload_root)).as_posix()
            resources.append({
                "id": f"{root_id}:{relative_file}",
                "rootId": root_id,
                "name": _display_name(storage_name),
                "storageName": storage_name,
                "location": relative_file,
                "absolutePath": str(path.resolve()) if include_absolute else None,
                "url": f"/uploads/{relative_path.removeprefix('uploads/')}/{path.relative_to(directory).as_posix()}",
                "kind": kind,
                "extension": path.suffix.lower().lstrip("."),
                "sizeBytes": path.stat().st_size,
                "modifiedAt": _file_time(path),
                "detail": label,
                "articleId": None,
                "status": None,
            })
    resources.sort(key=lambda item: (item["modifiedAt"], item["name"]), reverse=True)
    root = {
        "id": root_id,
        "label": label,
        "kind": "directory",
        "location": relative_path,
        "absolutePath": str(directory.resolve()) if include_absolute else None,
        "count": len(resources),
    }
    return root, resources


def build_resource_catalog(
    db: Session,
    *,
    upload_root: Path | None = None,
    include_absolute: bool = False,
) -> dict:
    """Return workbench-managed resources without exposing unrelated files."""
    resolved_upload_root = (upload_root or UPLOAD_ROOT).resolve()
    article_items = _article_resources(db)
    article_root = {
        "id": "articles",
        "label": "博客文章",
        "kind": "database",
        "location": "knowledge_article",
        "absolutePath": None,
        "count": len(article_items),
    }

    roots = [article_root]
    items = list(article_items)
    for root_id, label, relative_path, kind in _FILE_ROOTS:
        root, root_items = _directory_resources(
            root_id,
            label,
            relative_path,
            kind,
            resolved_upload_root,
            include_absolute,
        )
        roots.append(root)
        items.extend(root_items)

    return {"roots": roots, "items": items}
