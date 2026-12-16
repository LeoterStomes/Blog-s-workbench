import unittest

from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from database import Base
from models import User
from routers.workbench import CapabilityContentBody, update_asset_content
from services.capability_override_service import (
    effective_skill_body,
    prompt_overrides_for_user,
    user_can_edit_asset,
)
from services.prompt_builder import build_system_prompt


@compiles(BigInteger, "sqlite")
def compile_big_integer_as_sqlite_integer(type_, compiler, **kw):
    return "INTEGER"


class CapabilityOverrideTest(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(bind=engine)
        self.db = sessionmaker(bind=engine)()
        self.db.add_all([
            User(id=1, username="admin", password="hashed", user_type=2),
            User(id=2, username="reader", password="hashed", user_type=1),
        ])
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def test_reader_can_edit_only_allowlisted_prompt(self):
        self.assertTrue(user_can_edit_asset(self.db, 2, "prompt:natural-voice")[0])
        self.assertTrue(user_can_edit_asset(self.db, 2, "prompt:citation")[0])
        self.assertFalse(user_can_edit_asset(self.db, 2, "prompt:core")[0])
        self.assertFalse(user_can_edit_asset(self.db, 2, "skill:content-writer")[0])

        update_asset_content(
            "prompt:natural-voice",
            CapabilityContentBody(content="回复先给结论，并使用自然表达。"),
            user_id=2,
            db=self.db,
        )
        overrides = prompt_overrides_for_user(self.db, 2)
        self.assertEqual(overrides["natural-voice"]["body"], "回复先给结论，并使用自然表达。")
        prompt, _ = build_system_prompt("", prompt_overrides=overrides)
        self.assertIn("回复先给结论", prompt)

        admin_overrides = prompt_overrides_for_user(self.db, 1)
        self.assertNotIn("natural-voice", admin_overrides)

    def test_admin_can_override_skill_globally(self):
        self.assertTrue(user_can_edit_asset(self.db, 1, "skill:content-writer")[0])
        result = update_asset_content(
            "skill:content-writer",
            CapabilityContentBody(content="# Content Writer\n管理员定制流程。"),
            user_id=1,
            db=self.db,
        )
        self.assertEqual(result["data"]["scope"], "system")
        self.assertIn(
            "管理员定制流程",
            effective_skill_body(self.db, 1, "content-writer"),
        )
        self.assertIn(
            "管理员定制流程",
            effective_skill_body(self.db, 2, "content-writer"),
        )

    def test_reader_cannot_edit_skill_or_core_prompt(self):
        for asset_id in ("skill:content-writer", "prompt:core"):
            with self.assertRaises(Exception) as raised:
                update_asset_content(
                    asset_id,
                    CapabilityContentBody(content="unauthorized"),
                    user_id=2,
                    db=self.db,
                )
            self.assertEqual(getattr(raised.exception, "status_code", None), 403)


if __name__ == "__main__":
    unittest.main()
