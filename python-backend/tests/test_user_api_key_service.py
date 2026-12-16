import os
import tempfile
import unittest
from unittest.mock import patch

from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from database import Base
from models import User, UserApiKey
from services.user_api_key_service import (
    clear_user_api_key,
    list_user_api_keys,
    resolve_api_runtime_config,
    set_user_api_key,
)


@compiles(BigInteger, "sqlite")
def compile_big_integer_as_sqlite_integer(type_, compiler, **kw):
    return "INTEGER"


class UserApiKeyServiceTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.env_patch = patch.dict(os.environ, {"WORKBENCH_DATA_ROOT": self.temp_dir.name})
        self.env_patch.start()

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
        self.env_patch.stop()
        self.temp_dir.cleanup()

    @patch.dict(
        "services.user_api_key_service._ENV_DEFAULTS",
        {
            "AI_API_KEY": "env-model-key",
            "AI_BASE_URL": "https://env.example.com",
            "AI_MODEL": "env-model",
            "BAIDU_API_KEY": "",
        },
    )
    def test_user_key_is_encrypted_masked_and_isolated(self):
        plaintext = "sk-user-secret-1234"
        set_user_api_key(self.db, 1, "AI_API_KEY", plaintext)

        row = self.db.query(UserApiKey).filter(UserApiKey.user_id == 1).one()
        self.assertNotEqual(row.encrypted_value, plaintext)
        self.assertNotIn("secret", row.encrypted_value)
        self.assertEqual(row.value_hint, "1234")

        user_one = {item["key"]: item for item in list_user_api_keys(self.db, 1)}
        user_two = {item["key"]: item for item in list_user_api_keys(self.db, 2)}
        self.assertEqual(user_one["AI_API_KEY"]["source"], "user")
        self.assertEqual(user_one["AI_API_KEY"]["value"], "••••••••1234")
        self.assertEqual(user_two["AI_API_KEY"]["source"], "missing")
        self.assertNotIn(plaintext, str(user_one))

    @patch.dict(
        "services.user_api_key_service._ENV_DEFAULTS",
        {
            "AI_API_KEY": "env-model-key",
            "AI_BASE_URL": "https://env.example.com",
            "AI_MODEL": "env-model",
            "BAIDU_API_KEY": "",
        },
    )
    def test_resolution_prefers_user_values_and_clear_falls_back(self):
        set_user_api_key(self.db, 1, "AI_API_KEY", "sk-personal-5678")
        set_user_api_key(self.db, 1, "AI_BASE_URL", "https://api.example.com/v1/")
        set_user_api_key(self.db, 1, "AI_MODEL", "personal-model")

        runtime = resolve_api_runtime_config(self.db, 1)
        self.assertEqual(runtime.api_key, "sk-personal-5678")
        self.assertEqual(runtime.base_url, "https://api.example.com/v1")
        self.assertEqual(runtime.model, "personal-model")
        self.assertEqual(runtime.chat_completions_url, "https://api.example.com/v1/chat/completions")

        clear_user_api_key(self.db, 1, "AI_API_KEY")
        fallback = resolve_api_runtime_config(self.db, 1)
        self.assertEqual(fallback.api_key, "env-model-key")

    @patch.dict(
        "services.user_api_key_service._ENV_DEFAULTS",
        {
            "AI_API_KEY": "env-model-key",
            "AI_BASE_URL": "https://env.example.com",
            "AI_MODEL": "env-model",
            "BAIDU_API_KEY": "env-search-key",
        },
    )
    def test_reader_must_use_personal_keys_without_system_fallback(self):
        missing = resolve_api_runtime_config(self.db, 2)
        self.assertEqual(missing.api_key, "")
        self.assertEqual(missing.baidu_api_key, "")

        set_user_api_key(self.db, 2, "AI_API_KEY", "sk-reader-9012")
        configured = resolve_api_runtime_config(self.db, 2)
        self.assertEqual(configured.api_key, "sk-reader-9012")
        self.assertEqual(configured.baidu_api_key, "")

    def test_invalid_base_url_and_unknown_key_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "HTTP"):
            set_user_api_key(self.db, 1, "AI_BASE_URL", "not-a-url")
        with self.assertRaisesRegex(ValueError, "不支持"):
            set_user_api_key(self.db, 1, "UNKNOWN_KEY", "value")


if __name__ == "__main__":
    unittest.main()
