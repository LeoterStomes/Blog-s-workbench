import unittest
from unittest.mock import patch

from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from database import Base
from models import User
from services.mcp_access_service import (
    filter_mcp_tools_for_user,
    is_mcp_tool_allowed,
    list_mcp_access,
    set_mcp_access,
)
from routers.chat import _filter_tools_for_user


@compiles(BigInteger, "sqlite")
def compile_big_integer_as_sqlite_integer(type_, compiler, **kw):
    return "INTEGER"


CATALOG = [
    {
        "name": "maps",
        "transport": "http",
        "tools": [
            {"name": "mcp_maps__search", "description": "", "parameters": {}},
        ],
    },
    {
        "name": "feishu",
        "transport": "stdio",
        "tools": [
            {"name": "mcp_feishu__send", "description": "", "parameters": {}},
        ],
    },
]

TOOLS = [
    {"type": "function", "function": {"name": "mcp_maps__search"}},
    {"type": "function", "function": {"name": "mcp_feishu__send"}},
    {"type": "function", "function": {"name": "search_web"}},
]


class McpAccessServiceTest(unittest.TestCase):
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

    @patch("services.mcp_access_service.get_mcp_catalog", return_value=CATALOG)
    def test_admin_inherits_all_servers(self, _catalog):
        access = list_mcp_access(self.db, 1)
        self.assertTrue(all(item["allowed"] for item in access))
        self.assertTrue(all(item["inherited"] for item in access))
        self.assertEqual(filter_mcp_tools_for_user(self.db, 1, TOOLS), TOOLS)

    @patch("services.mcp_access_service.get_mcp_catalog", return_value=CATALOG)
    def test_reader_is_denied_until_admin_grants_server(self, _catalog):
        self.assertEqual(filter_mcp_tools_for_user(self.db, 2, TOOLS), [])
        self.assertFalse(is_mcp_tool_allowed(self.db, 2, "mcp_maps__search"))

        set_mcp_access(self.db, 2, "maps", True)
        filtered = filter_mcp_tools_for_user(self.db, 2, TOOLS)
        self.assertEqual([tool["function"]["name"] for tool in filtered], ["mcp_maps__search"])
        self.assertTrue(is_mcp_tool_allowed(self.db, 2, "mcp_maps__search"))
        self.assertFalse(is_mcp_tool_allowed(self.db, 2, "mcp_feishu__send"))

        set_mcp_access(self.db, 2, "maps", False)
        self.assertFalse(is_mcp_tool_allowed(self.db, 2, "mcp_maps__search"))

    @patch("services.mcp_access_service.get_mcp_catalog", return_value=CATALOG)
    def test_unknown_server_is_rejected(self, _catalog):
        with self.assertRaisesRegex(ValueError, "不存在"):
            set_mcp_access(self.db, 2, "unknown", True)

    @patch("routers.chat.get_mcp_tools", return_value=TOOLS)
    @patch("services.mcp_access_service.get_mcp_catalog", return_value=CATALOG)
    def test_chat_tool_catalog_only_exposes_granted_mcp(self, _catalog, _tools):
        reader_tools = _filter_tools_for_user(self.db, 2, "execute")
        self.assertFalse(any(
            tool["function"]["name"].startswith("mcp_")
            for tool in reader_tools
        ))

        set_mcp_access(self.db, 2, "maps", True)
        granted_tools = _filter_tools_for_user(self.db, 2, "execute")
        mcp_names = {
            tool["function"]["name"]
            for tool in granted_tools
            if tool["function"]["name"].startswith("mcp_")
        }
        self.assertEqual(mcp_names, {"mcp_maps__search"})


if __name__ == "__main__":
    unittest.main()
