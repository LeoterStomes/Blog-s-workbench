import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from database import Base
from models import User
from routers.api_manager import ApiKeyUpdate, list_keys, update_key


@compiles(BigInteger, "sqlite")
def compile_big_integer_as_sqlite_integer(type_, compiler, **kw):
    return "INTEGER"


class ApiManagerSecurityTest(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(bind=engine)
        self.db = sessionmaker(bind=engine)()
        self.db.add_all([
            User(id=1, username="reader", password="hashed", user_type=1),
            User(id=2, username="admin", password="hashed", user_type=2),
        ])
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def test_non_admin_cannot_read_deployment_keys(self):
        with self.assertRaises(HTTPException) as raised:
            list_keys(user_id=1, db=self.db)
        self.assertEqual(raised.exception.status_code, 403)

    def test_admin_catalog_keeps_mail_and_feishu_dependencies(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            env_path = Path(temp_dir) / ".env"
            env_path.write_text("SMTP_HOST=smtp.example.com\nAPP_ID=cli_demo\n", encoding="utf-8")
            with patch("routers.api_manager._ENV_PATH", str(env_path)):
                result = list_keys(user_id=2, db=self.db)

        keys = {item["key"] for item in result["data"]["items"]}
        self.assertIn("SMTP_HOST", keys)
        self.assertIn("SMTP_PASSWORD", keys)
        self.assertIn("APP_ID", keys)
        self.assertIn("APP_SECRET", keys)

    def test_admin_update_rejects_unknown_environment_keys(self):
        with self.assertRaises(HTTPException) as raised:
            update_key(ApiKeyUpdate(key="DATABASE_URL", value="unsafe"), user_id=2, db=self.db)
        self.assertEqual(raised.exception.status_code, 400)


if __name__ == "__main__":
    unittest.main()
