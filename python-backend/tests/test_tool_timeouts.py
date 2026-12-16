import unittest

from routers.chat import tool_timeout_seconds


class ToolTimeoutTest(unittest.TestCase):
    def test_news_research_has_a_full_multi_stage_budget(self):
        self.assertGreaterEqual(tool_timeout_seconds("news_research"), 120.0)

    def test_web_fetch_allows_more_than_its_connect_and_read_timeout(self):
        self.assertGreaterEqual(tool_timeout_seconds("web_fetch"), 30.0)

    def test_regular_tools_keep_the_existing_short_timeout(self):
        self.assertEqual(tool_timeout_seconds("search_articles"), 15.0)


if __name__ == "__main__":
    unittest.main()
