import unittest

from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from database import Base
from models import User
from services.web_material_service import (
    delete_web_material,
    get_web_material,
    list_web_materials,
    normalize_web_url,
    save_web_material,
)


@compiles(BigInteger, "sqlite")
def compile_big_integer_as_sqlite_integer(type_, compiler, **kw):
    return "INTEGER"


class WebMaterialServiceTest(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(bind=engine)
        self.db = sessionmaker(bind=engine)()
        self.db.add_all([
            User(id=1, username="first", password="hashed", user_type=2),
            User(id=2, username="second", password="hashed", user_type=1),
        ])
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def test_normalizes_web_urls_and_rejects_unsafe_protocols(self):
        self.assertEqual(
            normalize_web_url("HTTPS://Example.com:443/path?q=1#section"),
            "https://example.com/path?q=1",
        )
        with self.assertRaises(ValueError):
            normalize_web_url("javascript:alert(1)")
        with self.assertRaises(ValueError):
            normalize_web_url("file:///C:/secret.txt")

    def test_materials_are_deduplicated_and_isolated_per_user(self):
        first = save_web_material(
            self.db,
            1,
            title="第一版标题",
            url="https://example.com/article#intro",
            content="第一段正文",
            tags=["研究", "网页收藏"],
        )
        self.assertTrue(first["created"])
        updated = save_web_material(
            self.db,
            1,
            title="更新后的标题",
            url="https://example.com/article",
            content="更新后的正文",
            selected_text="重点段落",
            tags=["研究"],
        )
        self.assertFalse(updated["created"])
        page = list_web_materials(self.db, 1)
        self.assertEqual(page["total"], 1)
        self.assertEqual(len(page["items"]), 1)
        item = page["items"][0]
        self.assertEqual(item["title"], "更新后的标题")
        self.assertNotIn("selected_text", item)
        self.assertNotIn("content", item)
        detail = get_web_material(self.db, 1, item["id"])
        self.assertEqual(detail["selected_text"], "重点段落")
        self.assertEqual(list_web_materials(self.db, 2)["items"], [])
        self.assertIsNone(get_web_material(self.db, 2, item["id"]))
        self.assertFalse(delete_web_material(self.db, 2, item["id"]))
        self.assertTrue(delete_web_material(self.db, 1, item["id"]))

    def test_search_matches_body_and_tags(self):
        save_web_material(
            self.db,
            1,
            title="设计系统",
            url="https://example.com/design",
            content="组件与色彩规范",
            tags=["设计", "规范"],
        )
        save_web_material(
            self.db,
            1,
            title="研究方法",
            url="https://example.com/research",
            content="访谈与观察",
            tags=["研究"],
        )
        self.assertEqual(len(list_web_materials(self.db, 1, query="色彩")["items"]), 1)
        self.assertEqual(len(list_web_materials(self.db, 1, query="规范")["items"]), 1)

    def test_material_list_is_paginated(self):
        for index in range(5):
            save_web_material(
                self.db,
                1,
                title=f"素材 {index}",
                url=f"https://example.com/page-{index}",
                content=f"正文 {index}",
            )
        first = list_web_materials(self.db, 1, limit=2, offset=0)
        second = list_web_materials(self.db, 1, limit=2, offset=2)
        self.assertEqual(first["total"], 5)
        self.assertTrue(first["has_more"])
        self.assertEqual(first["items"][0]["id"] != second["items"][0]["id"], True)


if __name__ == "__main__":
    unittest.main()
