import unittest

from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from database import Base
from models import User
from services.note_service import (
    create_note,
    get_note,
    markdown_to_blocks,
    patch_note,
)


@compiles(BigInteger, "sqlite")
def compile_big_integer_as_sqlite_integer(type_, compiler, **kw):
    return "INTEGER"


class NoteMarkdownImportTest(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(bind=engine)
        self.db = sessionmaker(bind=engine)()
        self.db.add(User(id=1, username="admin", password="hashed", user_type=2))
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def test_markdown_parser_preserves_structure_and_code(self):
        blocks = markdown_to_blocks(
            "# Linux 基础命令\n\n"
            "## Shell\n\n"
            "Shell 是命令解释器。\n\n"
            "- `pwd` 查看目录\n"
            "\n"
            "- `ls -l` 查看详情\n\n"
            "```bash\npwd\nls -l\n```\n\n"
            "| 命令 | 作用 |\n| --- | --- |\n| `cd` | 切换目录 |\n"
        )
        self.assertEqual([block["type"] for block in blocks], [
            "heading", "heading", "paragraph", "list", "code", "table",
        ])
        self.assertEqual(blocks[1]["level"], 2)
        self.assertEqual(blocks[3]["items"][1]["text"], "ls -l 查看详情")
        self.assertIn("ls -l", blocks[4]["code"])
        self.assertEqual(blocks[5]["rows"][0][0], "cd")

    def test_visually_bold_sentences_do_not_all_become_headings(self):
        blocks = markdown_to_blocks(
            "**Linux 基础命令**\n\n"
            "**Shell 的工作原理：**\n\n"
            "**点击图片可查看完整电子表格**\n"
        )
        self.assertEqual([block["type"] for block in blocks], [
            "heading", "heading", "paragraph",
        ])
        self.assertEqual(blocks[0]["level"], 1)
        self.assertTrue(blocks[2]["bold"])

    def test_append_and_replace_markdown_apply_as_reviewable_block_operations(self):
        note = create_note(self.db, 1, title="Linux 命令", template_id="free")
        content = get_note(self.db, 1, note["id"])["content"]
        section_id = content["sections"][0]["id"]
        patched = patch_note(
            self.db,
            1,
            note["id"],
            expected_revision=1,
            operations=[{
                "op": "append_markdown",
                "section_id": section_id,
                "markdown": "## 文件操作\n\n使用 `pwd` 查看当前目录。\n\n```bash\npwd\n```",
            }],
        )
        blocks = patched["content"]["sections"][0]["blocks"]
        self.assertEqual([block["type"] for block in blocks[-3:]], [
            "heading", "paragraph", "code",
        ])

        paragraph_id = blocks[-2]["id"]
        replaced = patch_note(
            self.db,
            1,
            note["id"],
            expected_revision=patched["revision"],
            operations=[{
                "op": "replace_block_markdown",
                "block_id": paragraph_id,
                "markdown": "第一段。\n\n第二段。",
            }],
        )
        replaced_blocks = replaced["content"]["sections"][0]["blocks"]
        paragraph_texts = [
            block["text"] for block in replaced_blocks if block["type"] == "paragraph"
        ]
        self.assertIn("第一段。", paragraph_texts)
        self.assertIn("第二段。", paragraph_texts)
