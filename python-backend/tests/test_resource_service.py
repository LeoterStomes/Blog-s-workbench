import tempfile
import unittest
from pathlib import Path

from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from database import Base
from models import KnowledgeArticle
from services.resource_service import build_resource_catalog


@compiles(BigInteger, "sqlite")
def compile_big_integer_as_sqlite_integer(type_, compiler, **kw):
    return "INTEGER"


class ResourceCatalogTest(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(bind=engine)
        self.db = sessionmaker(bind=engine)()
        self.db.add(KnowledgeArticle(
            id="article-1",
            title="Python 继承",
            content="<p>正文</p>",
            status=1,
        ))
        self.db.commit()
        self.temp_dir = tempfile.TemporaryDirectory()
        self.upload_root = Path(self.temp_dir.name)
        for relative, content in {
            "rag/0123456789abcdef0123456789abcdef_notes.pdf": b"knowledge",
            "agent/task-file.md": b"attachment",
            "export/result.docx": b"output",
        }.items():
            path = self.upload_root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)

    def tearDown(self):
        self.db.close()
        self.temp_dir.cleanup()

    def test_catalog_groups_managed_resources_and_cleans_storage_prefix(self):
        catalog = build_resource_catalog(
            self.db,
            upload_root=self.upload_root,
            include_absolute=True,
        )
        items = {item["id"]: item for item in catalog["items"]}
        roots = {root["id"]: root for root in catalog["roots"]}

        self.assertIn("article:article-1", items)
        self.assertIn("knowledge:uploads/rag/0123456789abcdef0123456789abcdef_notes.pdf", items)
        self.assertEqual(roots["knowledge"]["count"], 1)
        self.assertEqual(roots["task"]["count"], 1)
        self.assertEqual(roots["output"]["count"], 1)

        knowledge = next(item for item in items.values() if item["rootId"] == "knowledge")
        self.assertEqual(knowledge["name"], "notes.pdf")
        self.assertTrue(knowledge["absolutePath"].endswith("notes.pdf"))
        self.assertEqual(knowledge["url"], "/uploads/rag/0123456789abcdef0123456789abcdef_notes.pdf")

    def test_catalog_can_hide_absolute_paths(self):
        catalog = build_resource_catalog(self.db, upload_root=self.upload_root)

        self.assertTrue(all(item["absolutePath"] is None for item in catalog["items"]))
        self.assertTrue(all(root["absolutePath"] is None for root in catalog["roots"]))


if __name__ == "__main__":
    unittest.main()
