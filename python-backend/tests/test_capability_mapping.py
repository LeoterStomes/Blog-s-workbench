import json
import unittest

from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from database import Base
from models import CapabilityAsset, User, UserCapabilityState
from routers.workbench import (
    CapabilityContentBody,
    CapabilityImportBody,
    CapabilityToggleBody,
    import_asset,
    toggle_asset,
    update_asset_content,
)
from services.agent_service import _submit_capability_draft, _use_skill
from services.asset_service import imported_skill_body, list_assets
from services.capability_document import normalize_capability_category, parse_capability_document


@compiles(BigInteger, "sqlite")
def compile_big_integer_as_sqlite_integer(type_, compiler, **kw):
    return "INTEGER"


class CapabilityMappingTest(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(bind=engine)
        self.db = sessionmaker(bind=engine)()
        self.db.add(User(id=1, username="admin", password="hashed", user_type=2))
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def test_yaml_aliases_and_category_normalization(self):
        parsed = parse_capability_document(
            """---
name: steam-rating
description: Steam rating lookup
category: search
allowed-tools:
  - search_web
trigger: [Steam 游戏, 好评率]
linked-files: [research.md]
---
# Steam rating
""",
            "skill",
            "steam-rating",
        )
        self.assertEqual(parsed["category"], "研究与检索")
        self.assertEqual(parsed["tools"], ["search_web"])
        self.assertEqual(parsed["triggers"], ["Steam 游戏", "好评率"])
        self.assertEqual(parsed["links"], ["research.md"])
        self.assertEqual(normalize_capability_category("search"), "研究与检索")

    def test_chinese_legacy_sections_are_mapped(self):
        parsed = parse_capability_document(
            """# Steam

## 工具映射
- `search_web`
- `web_fetch`

## 触发词
- Steam 游戏

## 关联文档
- steam-research.md
""",
            "skill",
            "steam",
        )
        self.assertEqual(parsed["tools"], ["search_web", "web_fetch"])
        self.assertEqual(parsed["triggers"], ["Steam 游戏"])
        self.assertEqual(parsed["links"], ["steam-research.md"])

    def test_agent_submit_reports_missing_mapping_and_suggestions(self):
        result = json.loads(_submit_capability_draft(
            self.db,
            {
                "kind": "skill",
                "name": "Steam map test",
                "category": "search",
                "content": """---
name: steam-map-test
description: Steam rating lookup
---
# Steam

Use `search_web` to find the store page.
""",
            },
            user_id=1,
        ))
        self.assertEqual(result["category"], "研究与检索")
        self.assertIn("search_web", result["suggested_tools"])
        self.assertIn("steam-map-test", result["aliases"])
        self.assertIn("mapping_warning", result)

    def test_imported_skill_can_be_loaded_by_display_name_or_yaml_alias(self):
        imported = import_asset(
            CapabilityImportBody(
                kind="skill",
                name="Steam Game Rating Lookup / Steam 游戏评分查询",
                category="search",
                content="""---
name: steam-rating
description: Steam rating lookup
tools: [search_web]
---
# Steam rating

Use `search_web` to find the Steam store page.
""",
            ),
            user_id=1,
            db=self.db,
        )

        asset_id = imported["data"]["id"]
        catalog = list_assets(self.db, 1)
        asset = next(item for item in catalog["items"] if item["id"] == asset_id)
        self.assertIn("steam-rating", asset["aliases"])
        self.assertIsNotNone(imported_skill_body(
            self.db,
            1,
            "Steam Game Rating Lookup / Steam 游戏评分查询",
        ))
        self.assertIsNotNone(imported_skill_body(self.db, 1, "steam-rating"))
        self.assertIn("Steam rating", _use_skill("steam-rating", self.db, 1))

    def test_imported_asset_mapping_can_be_updated(self):
        imported = import_asset(
            CapabilityImportBody(
                kind="skill",
                name="Mapped Skill",
                category="search",
                description="Mapping test",
                content="""---
name: mapped-skill
description: Mapping test
allowed-tools: [search_web]
triggers: [Steam 游戏]
---
# Mapped
""",
            ),
            user_id=1,
            db=self.db,
        )
        asset_id = imported["data"]["id"]
        update_asset_content(
            asset_id,
            CapabilityContentBody(
                content="""---
name: mapped-skill
description: Mapping test
allowed-tools: [search_web, web_fetch]
triggers: [Steam 游戏, 游戏口碑]
category: search
links: [notes.md]
---
# Mapped
""",
            ),
            user_id=1,
            db=self.db,
        )
        catalog = list_assets(self.db, 1)
        asset = next(item for item in catalog["items"] if item["id"] == asset_id)
        self.assertEqual(asset["category"], "研究与检索")
        self.assertEqual(asset["tools"], ["search_web", "web_fetch"])
        self.assertEqual(asset["triggers"], ["Steam 游戏", "游戏口碑"])
        self.assertEqual(asset["links"], ["notes.md"])

    def test_enabling_review_draft_updates_both_asset_and_user_state(self):
        result = json.loads(_submit_capability_draft(
            self.db,
            {
                "kind": "skill",
                "name": "口语对话模式",
                "category": "系统规则",
                "content": "# 口语对话模式\n\n回答直接，不绕。",
            },
            user_id=1,
        ))
        asset_id = result["id"]

        enabled_result = toggle_asset(
            asset_id,
            CapabilityToggleBody(enabled=True),
            user_id=1,
            db=self.db,
        )
        row_id = int(asset_id.split(":", 1)[1])
        row = self.db.query(CapabilityAsset).filter(CapabilityAsset.id == row_id).first()
        state = (
            self.db.query(UserCapabilityState)
            .filter(
                UserCapabilityState.user_id == 1,
                UserCapabilityState.capability_id == asset_id,
            )
            .first()
        )
        self.assertEqual(row.status, 1)
        self.assertEqual(state.enabled, 1)
        self.assertEqual(enabled_result["data"]["status"], "active")
        self.assertIn("回答直接", imported_skill_body(self.db, 1, "口语对话模式"))


if __name__ == "__main__":
    unittest.main()
