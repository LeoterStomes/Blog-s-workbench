import tempfile
import unittest
from pathlib import Path

from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from database import Base
from models import ConsultationSession, User
from routers.chat import (
    CONFIRMATION_TOOLS,
    _filter_tools_for_user,
    remember_session_auto_confirmations,
    requires_confirmation,
    trusted_local_file_roots,
)
from routers.workbench import remove_local_grant
from services.local_file_grant_service import (
    clear_session_local_roots,
    get_session_local_roots,
    grant_local_access_requests,
    list_persistent_local_grants,
    remove_session_local_root,
    resolve_local_access_scope,
    revoke_persistent_local_grant,
    save_persistent_local_grant,
    set_session_local_roots,
)


@compiles(BigInteger, "sqlite")
def compile_big_integer_as_sqlite_integer(type_, compiler, **kw):
    return "INTEGER"


class LocalFileGrantTest(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(bind=engine)
        self.db = sessionmaker(bind=engine)()
        self.db.add_all([
            User(id=1, username="admin", password="hashed", user_type=2),
            User(id=2, username="reader", password="hashed", user_type=1),
        ])
        self.db.commit()
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name).resolve()
        self.file = self.root / "notes.txt"
        self.file.write_text("local content", encoding="utf-8")

    def tearDown(self):
        self.db.close()
        self.temp_dir.cleanup()

    def test_file_request_becomes_parent_directory_grant(self):
        self.assertEqual(resolve_local_access_scope(str(self.file)), str(self.root))
        saved = save_persistent_local_grant(self.db, 1, str(self.file))
        self.assertEqual(saved, str(self.root))
        self.assertEqual(list_persistent_local_grants(self.db, 1), [str(self.root)])
        self.assertTrue(revoke_persistent_local_grant(self.db, 1, str(self.root)))
        self.assertEqual(list_persistent_local_grants(self.db, 1), [])

    def test_reader_cannot_create_local_grant(self):
        with self.assertRaises(PermissionError):
            save_persistent_local_grant(self.db, 2, str(self.file))

    def test_task_scope_grants_directory_without_persisting_it(self):
        granted = grant_local_access_requests(
            self.db,
            1,
            [str(self.file)],
            "task",
        )
        self.assertEqual(granted, [str(self.root)])
        self.assertEqual(list_persistent_local_grants(self.db, 1), [])

    def test_always_scope_persists_directory(self):
        granted = grant_local_access_requests(
            self.db,
            1,
            [str(self.file)],
            "always",
        )
        self.assertEqual(granted, [str(self.root)])
        self.assertEqual(list_persistent_local_grants(self.db, 1), [str(self.root)])

    def test_agent_can_request_access_before_local_tools_are_enabled(self):
        self.assertIn("request_local_file_access", CONFIRMATION_TOOLS)
        without_grant = {
            tool["function"]["name"]
            for tool in _filter_tools_for_user(
                self.db,
                1,
                agent_mode="readonly",
                allow_local_files=False,
            )
        }
        self.assertIn("request_local_file_access", without_grant)
        self.assertNotIn("list_local_files", without_grant)
        self.assertNotIn("read_local_file", without_grant)

        with_grant = {
            tool["function"]["name"]
            for tool in _filter_tools_for_user(
                self.db,
                1,
                agent_mode="readonly",
                allow_local_files=True,
            )
        }
        self.assertIn("request_local_file_access", with_grant)
        self.assertIn("list_local_files", with_grant)
        self.assertIn("read_local_file", with_grant)

    def test_reader_never_receives_local_file_tools(self):
        names = {
            tool["function"]["name"]
            for tool in _filter_tools_for_user(
                self.db,
                2,
                agent_mode="execute",
                allow_local_files=True,
            )
        }
        self.assertNotIn("request_local_file_access", names)
        self.assertNotIn("list_local_files", names)
        self.assertNotIn("read_local_file", names)

    def test_no_follow_up_only_auto_confirms_note_writes_for_the_session(self):
        remember_session_auto_confirmations(
            987654,
            {"patch_note", "create_article_from_note"},
        )
        self.assertFalse(requires_confirmation(987654, "patch_note"))
        self.assertTrue(requires_confirmation(987654, "create_article_from_note"))
        self.assertTrue(requires_confirmation(987655, "patch_note"))

    def test_trusted_roots_only_use_server_session_and_persistent_grants(self):
        set_session_local_roots(1234, [str(self.root)])
        try:
            self.assertEqual(
                trusted_local_file_roots(self.db, 1, 1234),
                [str(self.root)],
            )
            self.assertTrue(remove_session_local_root(1234, str(self.root)))
            self.assertEqual(get_session_local_roots(1234), [])
        finally:
            clear_session_local_roots(1234)

    def test_revoke_endpoint_clears_current_session_access(self):
        self.db.add(ConsultationSession(
            id=4321,
            user_id=1,
            session_title="grant test",
        ))
        self.db.commit()
        set_session_local_roots(4321, [str(self.root)])
        try:
            result = remove_local_grant(
                path=str(self.root),
                session_id=4321,
                user_id=1,
                db=self.db,
            )
            self.assertTrue(result["data"]["session_revoked"])
            self.assertEqual(get_session_local_roots(4321), [])
        finally:
            clear_session_local_roots(4321)


if __name__ == "__main__":
    unittest.main()
