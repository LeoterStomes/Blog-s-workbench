import json
import asyncio
import unittest

from sqlalchemy import BigInteger, create_engine, inspect, text
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from database import Base
from models import KnowledgeArticle, KnowledgeCategory, NoteArticleLink, User
from services.note_service import (
    NoteConflictError,
    create_article_from_note,
    create_note,
    create_note_folder,
    delete_note_folder,
    delete_note,
    get_note,
    list_note_folders,
    list_notes,
    note_to_markdown,
    patch_note,
    update_note,
)
from services.agent_service import TOOLS_SCHEMA, execute_tool
from schema_migrations import migrate_note_folders
from routers.chat import _filter_tools_for_user


@compiles(BigInteger, "sqlite")
def compile_big_integer_as_sqlite_integer(type_, compiler, **kw):
    return "INTEGER"


def rich_content():
    return {
        "version": 1,
        "sections": [
            {
                "id": "summary",
                "title": "摘要",
                "blocks": [
                    {"id": "heading_1", "type": "heading", "level": 2, "text": "核心结论"},
                    {"id": "paragraph_1", "type": "paragraph", "text": "这是笔记正文。"},
                    {
                        "id": "callout_1",
                        "type": "callout",
                        "variant": "warning",
                        "title": "待核实",
                        "text": "该数据仍需要第二个来源。",
                    },
                    {
                        "id": "code_1",
                        "type": "code",
                        "language": "python",
                        "filename": "demo.py",
                        "code": "print('hello')",
                    },
                    {
                        "id": "table_1",
                        "type": "table",
                        "columns": ["来源", "等级"],
                        "rows": [["gov.cn", "official"]],
                    },
                ],
            },
        ],
    }


class NoteServiceTest(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(bind=engine)
        self.db = sessionmaker(bind=engine)()
        self.db.add_all([
            User(id=1, username="admin", password="hashed", user_type=2),
            User(id=2, username="reader", password="hashed", user_type=1),
            KnowledgeCategory(id=1, category_name="技术"),
        ])
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def test_notes_are_private_and_searchable(self):
        note = create_note(
            self.db,
            1,
            title="研究笔记",
            template_id="research",
            tags=["研究"],
        )
        update_note(
            self.db,
            1,
            note["id"],
            title="研究笔记",
            tags=["研究", "AI"],
            content=rich_content(),
            expected_revision=1,
        )
        own = list_notes(self.db, 1, query="待核实")
        other = list_notes(self.db, 2, query="待核实")
        self.assertEqual(own["total"], 1)
        self.assertEqual(other["total"], 0)
        self.assertEqual(own["items"][0]["tags"], ["研究", "AI"])

    def test_folders_filter_notes_and_deletion_moves_notes_to_unfiled(self):
        folder = create_note_folder(self.db, 1, "时政研究")
        note = create_note(
            self.db,
            1,
            title="文件夹内笔记",
            template_id="free",
            folder_id=folder["id"],
        )
        folder_list = list_note_folders(self.db, 1)
        self.assertEqual(folder_list["folders"][0]["count"], 1)
        self.assertEqual(
            list_notes(self.db, 1, folder_id=folder["id"])["total"],
            1,
        )
        delete_note_folder(self.db, 1, folder["id"])
        moved = get_note(self.db, 1, note["id"])
        self.assertIsNone(moved["folder_id"])
        self.assertEqual(list_notes(self.db, 1, unfiled=True)["total"], 1)

    def test_structured_blocks_round_trip_to_markdown(self):
        note = create_note(self.db, 1, title="富文本笔记", template_id="free")
        saved = update_note(
            self.db,
            1,
            note["id"],
            title="富文本笔记",
            tags=[],
            content=rich_content(),
            expected_revision=1,
        )
        self.assertEqual(saved["content"]["sections"][0]["blocks"][3]["language"], "python")
        markdown = note_to_markdown(saved["title"], saved["content"])
        self.assertIn("## 核心结论", markdown)
        self.assertIn("```python", markdown)
        self.assertIn("| 来源 | 等级 |", markdown)
        self.assertIn("[!WARNING]", markdown)

    def test_block_text_formatting_round_trips_and_is_sanitized(self):
        note = create_note(self.db, 1, title="文字格式", template_id="free")
        saved = update_note(
            self.db,
            1,
            note["id"],
            title="文字格式",
            tags=[],
            content={
                "version": 1,
                "sections": [{
                    "id": "body",
                    "title": "正文",
                    "blocks": [{
                        "id": "paragraph_format",
                        "type": "paragraph",
                        "text": "格式文字",
                        "fontSize": 18,
                        "bold": True,
                        "italic": True,
                        "underline": True,
                        "color": "#5b7bff",
                        "align": "center",
                    }, {
                        "id": "paragraph_invalid",
                        "type": "paragraph",
                        "text": "非法格式会被忽略",
                        "fontSize": 200,
                        "color": "red;display:none",
                        "align": "justify",
                    }],
                }],
            },
            expected_revision=1,
        )
        blocks = get_note(self.db, 1, note["id"])["content"]["sections"][0]["blocks"]
        formatted = blocks[0]
        self.assertEqual(formatted["fontSize"], 18)
        self.assertTrue(formatted["bold"])
        self.assertTrue(formatted["italic"])
        self.assertTrue(formatted["underline"])
        self.assertEqual(formatted["color"], "#5b7bff")
        self.assertEqual(formatted["align"], "center")
        self.assertEqual(blocks[1]["fontSize"], 72)
        self.assertNotIn("color", blocks[1])
        self.assertNotIn("align", blocks[1])
        markdown = note_to_markdown(saved["title"], saved["content"])
        self.assertIn("font-size:18px", markdown)
        self.assertIn("color:#5b7bff", markdown)
        self.assertIn("text-align:center", markdown)
        self.assertEqual(saved["revision"], 2)

    def test_duplicate_block_and_list_item_ids_are_repaired(self):
        note = create_note(self.db, 1, title="ID 冲突", template_id="free")
        update_note(
            self.db,
            1,
            note["id"],
            title="ID 冲突",
            tags=[],
            content={
                "version": 1,
                "sections": [{
                    "id": "body",
                    "title": "正文",
                    "blocks": [{
                        "id": "duplicate_block",
                        "type": "paragraph",
                        "text": "第一段",
                    }, {
                        "id": "duplicate_block",
                        "type": "paragraph",
                        "text": "第二段",
                    }, {
                        "id": "list_duplicate",
                        "type": "list",
                        "style": "bullet",
                        "items": [
                            {"id": "same_item", "text": "项目一"},
                            {"id": "same_item", "text": "项目二"},
                        ],
                    }],
                }],
            },
            expected_revision=1,
        )
        blocks = get_note(self.db, 1, note["id"])["content"]["sections"][0]["blocks"]
        block_ids = [block["id"] for block in blocks]
        item_ids = [item["id"] for item in blocks[2]["items"]]
        self.assertEqual(len(block_ids), len(set(block_ids)))
        self.assertEqual(len(item_ids), len(set(item_ids)))

    def test_stale_revision_is_rejected(self):
        note = create_note(self.db, 1, title="版本测试", template_id="free")
        update_note(
            self.db,
            1,
            note["id"],
            title="版本测试",
            tags=[],
            content=rich_content(),
            expected_revision=1,
        )
        with self.assertRaises(NoteConflictError):
            update_note(
                self.db,
                1,
                note["id"],
                title="旧版本覆盖",
                tags=[],
                content=rich_content(),
                expected_revision=1,
            )

    def test_patch_note_appends_and_replaces_specific_blocks(self):
        note = create_note(self.db, 1, title="局部修改", template_id="research")
        saved = update_note(
            self.db,
            1,
            note["id"],
            title="局部修改",
            tags=[],
            content=rich_content(),
            expected_revision=1,
        )
        patched = patch_note(
            self.db,
            1,
            note["id"],
            expected_revision=saved["revision"],
            operations=[
                {"op": "set_section_title", "section_id": "summary", "title": "研究摘要"},
                {
                    "op": "append_block",
                    "section_id": "summary",
                    "block": {
                        "type": "paragraph",
                        "text": "Agent 追加的正文。",
                    },
                },
            ],
        )
        self.assertEqual(patched["revision"], saved["revision"] + 1)
        self.assertEqual(patched["content"]["sections"][0]["title"], "研究摘要")
        self.assertEqual(
            patched["content"]["sections"][0]["blocks"][-1]["text"],
            "Agent 追加的正文。",
        )
        with self.assertRaises(NoteConflictError):
            patch_note(
                self.db,
                1,
                note["id"],
                expected_revision=saved["revision"],
                operations=[{"op": "set_title", "title": "过期覆盖"}],
            )

    def test_deleted_note_disappears_from_owner_list(self):
        note = create_note(self.db, 1, title="待删除", template_id="free")
        delete_note(self.db, 1, note["id"])
        self.assertEqual(list_notes(self.db, 1)["total"], 0)
        with self.assertRaises(Exception):
            get_note(self.db, 1, note["id"])

    def test_note_to_article_records_revision_without_modifying_note(self):
        note = create_note(self.db, 1, title="选题笔记", template_id="content")
        saved = update_note(
            self.db,
            1,
            note["id"],
            title="选题笔记",
            tags=["专栏"],
            content=rich_content(),
            expected_revision=1,
        )
        result = create_article_from_note(
            self.db,
            1,
            note_id=note["id"],
            title="生成的文章",
            content="<p>文章正文</p>",
            summary="摘要",
            tags="专栏",
            category_id=1,
            expected_note_revision=saved["revision"],
        )
        article = self.db.query(KnowledgeArticle).filter_by(id=result["article_id"]).first()
        link = self.db.query(NoteArticleLink).filter_by(article_id=result["article_id"]).first()
        unchanged = get_note(self.db, 1, note["id"])
        self.assertEqual(article.status, 0)
        self.assertEqual(link.note_revision, saved["revision"])
        self.assertEqual(unchanged["revision"], saved["revision"])

    def test_reader_cannot_publish_note_as_article(self):
        note = create_note(self.db, 2, title="读者笔记", template_id="free")
        with self.assertRaises(PermissionError):
            create_article_from_note(
                self.db,
                2,
                note_id=note["id"],
                title="不应生成",
                content="<p>正文</p>",
            )

    def test_agent_note_tools_respect_owner_and_return_markdown_chunks(self):
        note = create_note(self.db, 1, title="Agent 阅读测试", template_id="free")
        update_note(
            self.db,
            1,
            note["id"],
            title="Agent 阅读测试",
            tags=["agent"],
            content=rich_content(),
            expected_revision=1,
        )
        listed = json.loads(asyncio.run(execute_tool(
            "list_notes",
            {"query": "Agent 阅读", "limit": 5},
            self.db,
            user_id=1,
        )))
        detail = json.loads(asyncio.run(execute_tool(
            "get_note",
            {"note_id": note["id"], "max_chars": 2000},
            self.db,
            user_id=1,
        )))
        patched = json.loads(asyncio.run(execute_tool(
            "patch_note",
            {
                "note_id": note["id"],
                "expected_revision": detail["revision"],
                "operations": [{
                    "op": "append_block",
                    "section_id": "summary",
                    "block": {"type": "paragraph", "text": "工具追加内容"},
                }],
            },
            self.db,
            user_id=1,
        )))
        denied = json.loads(asyncio.run(execute_tool(
            "get_note",
            {"note_id": note["id"]},
            self.db,
            user_id=2,
        )))
        self.assertEqual(listed["total"], 1)
        self.assertIn("```python", detail["markdown"])
        self.assertTrue(detail["complete"])
        self.assertIn("Complete note content", detail["read_instruction"])
        self.assertEqual(patched["revision"], detail["revision"] + 1)
        self.assertIn("error", denied)

    def test_patch_note_schema_exposes_markdown_operations(self):
        patch_tool = next(
            tool for tool in TOOLS_SCHEMA
            if tool["function"]["name"] == "patch_note"
        )
        properties = patch_tool["function"]["parameters"]["properties"]
        operation = properties["operations"]["items"]["properties"]
        self.assertIn("append_markdown", operation["op"]["enum"])
        self.assertIn("replace_block_markdown", operation["op"]["enum"])
        self.assertIn("fenced code", operation["markdown"]["description"])

    def test_reader_can_patch_own_notes_but_not_write_blog_articles(self):
        names = {
            tool["function"]["name"]
            for tool in _filter_tools_for_user(self.db, 2, agent_mode="execute")
        }
        self.assertIn("patch_note", names)
        self.assertIn("get_note", names)
        self.assertNotIn("create_article_from_note", names)
        self.assertNotIn("create_draft", names)


class NoteFolderMigrationTest(unittest.TestCase):
    def test_legacy_note_table_gets_folder_column(self):
        engine = create_engine("sqlite:///:memory:")
        with engine.begin() as connection:
            connection.execute(text(
                "CREATE TABLE workbench_note (id VARCHAR(64) PRIMARY KEY)"
            ))
        migrate_note_folders(engine)
        columns = {
            column["name"]
            for column in inspect(engine).get_columns("workbench_note")
        }
        self.assertIn("folder_id", columns)


if __name__ == "__main__":
    unittest.main()
