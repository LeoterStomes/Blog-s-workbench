from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from auth import get_current_user_id
from database import get_db
from services.note_service import (
    NoteConflictError,
    NoteNotFoundError,
    create_note,
    create_note_folder,
    delete_note_folder,
    delete_note,
    get_note,
    list_note_folders,
    list_note_templates,
    list_notes,
    rename_note_folder,
    update_note,
)


router = APIRouter(prefix="/api/notes", tags=["工作台笔记"])


class NoteCreateBody(BaseModel):
    title: str = Field(default="未命名笔记", max_length=200)
    template_id: str = Field(default="free", max_length=64)
    tags: list[str] = Field(default_factory=list, max_length=16)
    folder_id: int | None = None


class NoteUpdateBody(BaseModel):
    title: str = Field(default="未命名笔记", max_length=200)
    tags: list[str] = Field(default_factory=list, max_length=16)
    content: dict
    expected_revision: int = Field(ge=1)
    folder_id: int | None = None


class NoteFolderBody(BaseModel):
    name: str = Field(min_length=1, max_length=100)


@router.get("/templates")
def note_templates(user_id: int = Depends(get_current_user_id)):
    return {"code": "200", "msg": "ok", "data": list_note_templates()}


@router.get("")
def notes(
    query: str = "",
    limit: int = 30,
    offset: int = 0,
    folder_id: int | None = None,
    unfiled: bool = False,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    return {
        "code": "200",
        "msg": "ok",
        "data": list_notes(
            db,
            user_id,
            query=query,
            limit=limit,
            offset=offset,
            folder_id=folder_id,
            unfiled=unfiled,
        ),
    }


@router.post("")
def new_note(
    body: NoteCreateBody,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    try:
        item = create_note(
            db,
            user_id,
            title=body.title,
            template_id=body.template_id,
            tags=body.tags,
            folder_id=body.folder_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"code": "200", "msg": "笔记已创建", "data": item}


@router.get("/folders")
def note_folders(
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    return {
        "code": "200",
        "msg": "ok",
        "data": list_note_folders(db, user_id),
    }


@router.post("/folders")
def new_note_folder(
    body: NoteFolderBody,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    try:
        item = create_note_folder(db, user_id, body.name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"code": "200", "msg": "文件夹已创建", "data": item}


@router.put("/folders/{folder_id}")
def edit_note_folder(
    folder_id: int,
    body: NoteFolderBody,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    try:
        item = rename_note_folder(db, user_id, folder_id, body.name)
    except NoteNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"code": "200", "msg": "文件夹已重命名", "data": item}


@router.delete("/folders/{folder_id}")
def remove_note_folder(
    folder_id: int,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    try:
        delete_note_folder(db, user_id, folder_id)
    except NoteNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"code": "200", "msg": "文件夹已删除，笔记已移至未分类", "data": None}


@router.get("/{note_id}")
def note_detail(
    note_id: str,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    try:
        item = get_note(db, user_id, note_id)
    except NoteNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"code": "200", "msg": "ok", "data": item}


@router.put("/{note_id}")
def save_note(
    note_id: str,
    body: NoteUpdateBody,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    try:
        item = update_note(
            db,
            user_id,
            note_id,
            title=body.title,
            tags=body.tags,
            content=body.content,
            expected_revision=body.expected_revision,
            folder_id=body.folder_id,
            update_folder="folder_id" in body.model_fields_set,
        )
    except NoteNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except NoteConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"code": "200", "msg": "笔记已保存", "data": item}


@router.delete("/{note_id}")
def remove_note(
    note_id: str,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    try:
        delete_note(db, user_id, note_id)
    except NoteNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"code": "200", "msg": "笔记已删除", "data": None}
