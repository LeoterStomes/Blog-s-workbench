"""Persistent, user-scoped local directory grants for the Workbench Agent."""

from __future__ import annotations

import hashlib
import threading
import time
from pathlib import Path

from sqlalchemy.orm import Session

from models import User, UserLocalFileGrant


MAX_PERSISTENT_GRANTS = 12
SESSION_GRANT_TTL_SECONDS = 24 * 60 * 60
MAX_SESSION_GRANTS = 500

_session_roots: dict[int, list[str]] = {}
_session_seen: dict[int, float] = {}
_session_lock = threading.RLock()


class LocalFileGrantError(ValueError):
    pass


def resolve_local_access_scope(requested_path: str) -> str:
    value = str(requested_path or "").strip()
    if not value:
        raise LocalFileGrantError("需要提供本地文件或目录路径")
    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        raise LocalFileGrantError("请提供完整的绝对路径")
    try:
        resolved = candidate.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise LocalFileGrantError("文件或目录不存在，或当前账号无权访问") from exc
    scope = resolved if resolved.is_dir() else resolved.parent
    return str(scope)


def _path_hash(path: str) -> str:
    normalized = str(Path(path).resolve()).replace("/", "\\").casefold()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def list_persistent_local_grants(db: Session, user_id: int) -> list[str]:
    rows = (
        db.query(UserLocalFileGrant)
        .filter(UserLocalFileGrant.user_id == user_id)
        .order_by(UserLocalFileGrant.created_at.asc())
        .all()
    )
    grants = []
    stale_ids = []
    for row in rows:
        try:
            path = Path(row.path).expanduser().resolve(strict=True)
        except (OSError, RuntimeError):
            stale_ids.append(row.id)
            continue
        if path.is_dir() and str(path) not in grants:
            grants.append(str(path))
        elif not path.is_dir():
            stale_ids.append(row.id)
    if stale_ids:
        db.query(UserLocalFileGrant).filter(
            UserLocalFileGrant.id.in_(stale_ids)
        ).delete(synchronize_session=False)
        db.commit()
    return grants


def save_persistent_local_grant(db: Session, user_id: int, requested_path: str) -> str:
    user = db.query(User).filter(User.id == user_id).first()
    if not user or user.user_type != 2:
        raise PermissionError("仅管理员可以使用本地文件访问")
    path = resolve_local_access_scope(requested_path)
    digest = _path_hash(path)
    existing = (
        db.query(UserLocalFileGrant)
        .filter(
            UserLocalFileGrant.user_id == user_id,
            UserLocalFileGrant.path_hash == digest,
        )
        .first()
    )
    if existing:
        existing.path = path
        db.commit()
        return path
    count = db.query(UserLocalFileGrant).filter(UserLocalFileGrant.user_id == user_id).count()
    if count >= MAX_PERSISTENT_GRANTS:
        raise LocalFileGrantError(f"长期授权目录最多 {MAX_PERSISTENT_GRANTS} 个")
    db.add(UserLocalFileGrant(user_id=user_id, path=path, path_hash=digest))
    db.commit()
    return path


def grant_local_access_requests(
    db: Session,
    user_id: int,
    requested_paths: list[str],
    scope: str,
) -> list[str]:
    granted = []
    for requested_path in requested_paths:
        try:
            path = resolve_local_access_scope(requested_path)
            if scope == "always":
                path = save_persistent_local_grant(db, user_id, path)
        except (LocalFileGrantError, PermissionError):
            continue
        if path not in granted:
            granted.append(path)
    return granted


def _cleanup_session_roots_locked() -> None:
    now = time.monotonic()
    expired = [
        session_id
        for session_id, seen_at in _session_seen.items()
        if now - seen_at > SESSION_GRANT_TTL_SECONDS
    ]
    for session_id in expired:
        _session_roots.pop(session_id, None)
        _session_seen.pop(session_id, None)
    if len(_session_seen) <= MAX_SESSION_GRANTS:
        return
    oldest = sorted(_session_seen, key=_session_seen.get)[
        :len(_session_seen) - MAX_SESSION_GRANTS
    ]
    for session_id in oldest:
        _session_roots.pop(session_id, None)
        _session_seen.pop(session_id, None)


def get_session_local_roots(session_id: int) -> list[str]:
    with _session_lock:
        _cleanup_session_roots_locked()
        roots = list(_session_roots.get(session_id, []))
        if session_id in _session_seen:
            _session_seen[session_id] = time.monotonic()
        return roots


def set_session_local_roots(session_id: int, roots: list[str]) -> None:
    with _session_lock:
        _cleanup_session_roots_locked()
        normalized = list(dict.fromkeys(str(root) for root in roots if root))
        if normalized:
            _session_roots[session_id] = normalized
            _session_seen[session_id] = time.monotonic()
        else:
            _session_roots.pop(session_id, None)
            _session_seen.pop(session_id, None)


def remove_session_local_root(session_id: int, requested_path: str) -> bool:
    try:
        path = resolve_local_access_scope(requested_path)
    except LocalFileGrantError:
        return False
    with _session_lock:
        roots = _session_roots.get(session_id, [])
        remaining = [root for root in roots if root != path]
        changed = len(remaining) != len(roots)
        set_session_local_roots(session_id, remaining)
        return changed


def clear_session_local_roots(session_id: int) -> None:
    with _session_lock:
        _session_roots.pop(session_id, None)
        _session_seen.pop(session_id, None)


def revoke_persistent_local_grant(db: Session, user_id: int, requested_path: str) -> bool:
    path = resolve_local_access_scope(requested_path)
    removed = (
        db.query(UserLocalFileGrant)
        .filter(
            UserLocalFileGrant.user_id == user_id,
            UserLocalFileGrant.path_hash == _path_hash(path),
        )
        .delete(synchronize_session=False)
    )
    db.commit()
    return bool(removed)
