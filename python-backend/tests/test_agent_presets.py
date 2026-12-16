import unittest

from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from database import Base
from models import CapabilityAsset, User
from services.agent_preset_service import (
    PRESET_FORMAT,
    PRESET_VERSION,
    export_preset,
    import_preset,
    preview_preset,
)
from services.capability_override_service import save_builtin_override
from services.prompt_builder import get_prompt_catalog


@compiles(BigInteger, "sqlite")
def compile_big_integer_as_sqlite_integer(type_, compiler, **kw):
    return "INTEGER"


def package(**overrides):
    value = {
        "format": PRESET_FORMAT,
        "version": PRESET_VERSION,
        "exported_at": "",
        "app_version": "",
        "prompts": [],
        "skills": [],
        "capability_states": [],
        "preferences": {
            "default_agent_mode": "plan",
            "appearance": {"opacity": 0.8, "blur": 12, "dark": False},
            "delivery_template": "editorial",
        },
    }
    value.update(overrides)
    return value


class AgentPresetTest(unittest.TestCase):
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

    def test_export_is_user_scoped_and_never_contains_mcp_credentials(self):
        save_builtin_override(
            self.db,
            2,
            "prompt",
            "natural-voice",
            "保持自然表达。",
            {"triggers": ["自然"], "always": False},
        )
        self.db.add(CapabilityAsset(
            user_id=1,
            kind="mcp",
            name="private-search",
            category="外部连接",
            content="",
            config_json='{"url":"https://secret.example","headers":{"Authorization":"Bearer SECRET"}}',
            status=1,
        ))
        self.db.commit()

        reader_package = export_preset(self.db, 2)
        self.assertEqual([item["name"] for item in reader_package["prompts"]], ["natural-voice"])
        serialized = str(reader_package)
        self.assertNotIn("SECRET", serialized)
        self.assertNotIn("private-search", serialized)
        self.assertFalse(reader_package["skills"])

    def test_reader_can_import_only_allowed_prompt_and_skills_are_skipped(self):
        incoming = package(
            prompts=[{
                "kind": "prompt",
                "name": "citation",
                "content": "引用必须附来源。",
                "source": "builtin",
                "always": True,
                "triggers": ["试图覆盖触发规则"],
            }],
            skills=[{
                "kind": "skill",
                "name": "content-writer",
                "content": "# Private skill",
                "source": "builtin",
            }],
        )
        preview = preview_preset(self.db, 2, incoming)
        self.assertEqual(preview["counts"]["skipped"], 1)
        result = import_preset(self.db, 2, incoming, conflict_mode="skip")
        self.assertEqual(result["imported"], 1)
        self.assertEqual(result["skipped"], 1)
        exported = export_preset(self.db, 2)
        citation = next(item for item in exported["prompts"] if item["name"] == "citation")
        source = next(item for item in get_prompt_catalog() if item["name"] == "citation")
        self.assertEqual(citation["always"], bool(source.get("always", False)))
        self.assertNotEqual(citation["triggers"], ["试图覆盖触发规则"])

    def test_conflicts_can_be_skipped_or_replaced(self):
        first = package(prompts=[{
            "kind": "prompt",
            "name": "citation",
            "content": "第一版引用规则",
            "source": "builtin",
        }])
        import_preset(self.db, 2, first)
        second = package(prompts=[{
            "kind": "prompt",
            "name": "citation",
            "content": "第二版引用规则",
            "source": "builtin",
        }])
        self.assertTrue(preview_preset(self.db, 2, second)["items"][0]["conflict"])
        skipped = import_preset(self.db, 2, second, conflict_mode="skip")
        self.assertEqual(skipped["skipped"], 1)
        replaced = import_preset(self.db, 2, second, conflict_mode="replace")
        self.assertEqual(replaced["replaced"], 1)
        exported = export_preset(self.db, 2)
        citation = next(item for item in exported["prompts"] if item["name"] == "citation")
        self.assertEqual(citation["content"], "第二版引用规则")

    def test_unknown_or_credential_like_fields_are_rejected(self):
        with self.assertRaises(ValueError):
            preview_preset(self.db, 2, package(api_key="SECRET"))
        with self.assertRaises(ValueError):
            preview_preset(self.db, 2, package(prompts=[{
                "kind": "prompt",
                "name": "citation",
                "content": "规则",
                "source": "builtin",
                "headers": {"Authorization": "SECRET"},
            }]))


if __name__ == "__main__":
    unittest.main()
