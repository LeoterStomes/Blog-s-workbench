import asyncio
import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

from services.agent_service import TOOLS_SCHEMA, execute_tool, filter_tools_by_mode
from services.news_research_service import (
    _acquire_user_research_slot,
    _assemble_events,
    _cluster_sources,
    _normalize_search_item,
    _query_variants,
    _release_user_research_slot,
    _result_cache,
    _score_event,
    _user_research_state,
    research_news,
)


def source(
    title,
    url,
    domain,
    source_type,
    *,
    fetched=True,
    position=1,
    published_at="",
    needs_browser=False,
):
    return {
        "title": title,
        "url": url,
        "domain": domain,
        "source_type": source_type,
        "provider": "searxng",
        "providers": ["searxng"],
        "query": "今日时政",
        "position": position,
        "published_at": published_at,
        "snippet": "同一事件的摘要",
        "excerpt": "正文摘录",
        "fetched": fetched,
        "fetch_method": "web_fetch",
        "fetch_error": "",
        "needs_browser": needs_browser,
    }


class NewsResearchServiceTest(unittest.TestCase):
    def setUp(self):
        _result_cache.clear()
        _user_research_state.clear()

    def test_rejects_search_engine_homepages_and_channel_entries(self):
        self.assertIsNone(_normalize_search_item({
            "title": "新华网",
            "url": "https://www.news.cn/",
        }, "baidu", "今日时政", 1))
        self.assertIsNone(_normalize_search_item({
            "title": "时政频道",
            "url": "https://www.news.cn/politics/",
        }, "baidu", "今日时政", 2))
        article = _normalize_search_item({
            "title": "有关部门发布今日重要政策",
            "url": "https://www.news.cn/politics/20261204/example.html",
        }, "baidu", "今日时政", 3)
        self.assertEqual(article["domain"], "news.cn")

    def test_query_variants_include_requested_recency(self):
        self.assertIn("今日时政 今天", _query_variants("今日时政", 24))
        self.assertIn("人工智能 最近一周", _query_variants("人工智能", 24 * 7))
        self.assertEqual(len(_query_variants("时政", 24)), 3)

    def test_similar_titles_cluster_into_one_event(self):
        clusters = _cluster_sources([
            source(
                "中央经济工作会议部署明年重点任务",
                "https://www.gov.cn/event",
                "gov.cn",
                "official",
            ),
            source(
                "中央经济工作会议部署明年重点任务",
                "https://news.cn/event",
                "news.cn",
                "official",
                position=2,
            ),
            source(
                "人工智能产业发布新政策",
                "https://example.com/ai",
                "example.com",
                "other",
            ),
        ])
        self.assertEqual(len(clusters), 2)
        self.assertEqual(len(clusters[0]), 2)

    def test_official_and_multi_source_evidence_scores_higher(self):
        recent = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
        stronger = _score_event([
            source(
                "官方发布重要政策",
                "https://www.gov.cn/policy",
                "gov.cn",
                "official",
                published_at=recent,
            ),
            source(
                "官方发布重要政策",
                "https://news.cn/policy",
                "news.cn",
                "official",
                position=2,
                published_at=recent,
            ),
        ], datetime.now(timezone.utc))
        weaker = _score_event([
            source(
                "一般网站转载消息",
                "https://example.com/story",
                "example.com",
                "other",
                position=9,
            ),
        ], datetime.now(timezone.utc))

        self.assertGreater(stronger["hotness_score"], weaker["hotness_score"])
        self.assertEqual(stronger["evidence"]["status"], "official_confirmed")
        self.assertEqual(weaker["evidence"]["status"], "single_source")
        self.assertIn("hotness_score", stronger)

    def test_unreadable_dynamic_page_is_marked_needs_browser(self):
        result = _assemble_events([
            source(
                "需要动态渲染的新闻",
                "https://example.com/dynamic",
                "example.com",
                "other",
                fetched=False,
                needs_browser=True,
            ),
        ])[0]
        self.assertEqual(result["evidence"]["status"], "needs_browser")
        self.assertTrue(result["needs_browser"])

    def test_subdomains_from_the_same_media_group_are_not_corroboration(self):
        result = _assemble_events([
            source(
                "人工智能取得新进展",
                "https://k.sina.com.cn/story-1",
                "k.sina.com.cn",
                "other",
            ),
            source(
                "人工智能取得新进展",
                "https://k.sina.cn/story-2",
                "k.sina.cn",
                "other",
            ),
        ])[0]
        self.assertEqual(result["independent_domains"], 1)
        self.assertEqual(result["evidence"]["status"], "single_source")

    def test_research_uses_headless_rendering_for_shell_pages(self):
        candidate = source(
            "动态新闻标题",
            "https://example.com/dynamic",
            "example.com",
            "other",
            position=1,
        )
        shell = {
            "response_mode": "html",
            "title": "动态新闻标题",
            "description": "",
            "published_at": "",
            "text": "Enable JavaScript to continue",
            "links": [],
            "final_url": candidate["url"],
        }
        rendered = {
            "title": "动态新闻标题",
            "description": "渲染后的摘要",
            "published_at": "",
            "text": "这是浏览器渲染后得到的完整新闻正文。" * 30,
            "links": [],
        }
        with (
            patch(
                "services.news_research_service._discover_candidates",
                new=AsyncMock(return_value=([candidate], [])),
            ),
            patch(
                "services.news_research_service.fetch_web",
                new=AsyncMock(return_value=shell),
            ),
            patch(
                "services.news_research_service._render_dynamic_page",
                new=AsyncMock(return_value=rendered),
            ) as renderer,
        ):
            result = asyncio.run(research_news("今日时政", limit=3, render_dynamic=True))

        renderer.assert_awaited_once()
        event_source = result["events"][0]["sources"][0]
        self.assertEqual(event_source["fetch_method"], "headless_browser")
        self.assertTrue(event_source["fetched"])
        self.assertFalse(event_source["needs_browser"])

    def test_tool_is_registered_read_only_and_dispatches(self):
        tool = next(
            item for item in TOOLS_SCHEMA
            if item["function"]["name"] == "news_research"
        )
        properties = tool["function"]["parameters"]["properties"]
        self.assertEqual(properties["hours"]["default"], 24)
        self.assertEqual(properties["limit"]["default"], 8)
        readonly = {
            item["function"]["name"]
            for item in filter_tools_by_mode(TOOLS_SCHEMA, "readonly")
        }
        self.assertIn("news_research", readonly)
        with patch(
            "services.news_research_service.research_news",
            new=AsyncMock(return_value={"events": [{"title": "新闻"}]}),
        ):
            raw = asyncio.run(execute_tool(
                "news_research",
                {"topic": "今日时政", "hours": 24, "limit": 3},
                db=None,
            ))
        self.assertEqual(json.loads(raw)["events"][0]["title"], "新闻")

    def test_research_reports_progress_stages(self):
        candidate = source(
            "人工智能最新进展",
            "https://example.com/ai",
            "example.com",
            "other",
        )
        messages = []

        async def progress(message):
            messages.append(message)

        with (
            patch(
                "services.news_research_service._discover_candidates",
                new=AsyncMock(return_value=([candidate], [])),
            ),
            patch(
                "services.news_research_service.fetch_web",
                new=AsyncMock(return_value={
                    "response_mode": "html",
                    "title": "人工智能最新进展",
                    "text": "正文" * 200,
                    "links": [],
                    "description": "",
                    "published_at": "",
                    "final_url": candidate["url"],
                }),
            ),
        ):
            asyncio.run(research_news(
                "人工智能",
                render_dynamic=False,
                on_progress=progress,
            ))

        self.assertTrue(any("正在检索" in item for item in messages))
        self.assertTrue(any("正在读取候选来源" in item for item in messages))
        self.assertTrue(any("正在聚合同一事件" in item for item in messages))

    def test_repeated_research_uses_cache(self):
        candidate = source(
            "人工智能最新进展",
            "https://example.com/cache",
            "example.com",
            "other",
        )
        with (
            patch(
                "services.news_research_service._discover_candidates",
                new=AsyncMock(return_value=([candidate], [])),
            ) as discover,
            patch(
                "services.news_research_service.fetch_web",
                new=AsyncMock(return_value={
                    "response_mode": "html",
                    "title": candidate["title"],
                    "text": "正文" * 200,
                    "links": [],
                    "description": "",
                    "published_at": "",
                    "final_url": candidate["url"],
                }),
            ),
        ):
            first = asyncio.run(research_news("人工智能缓存", user_id=1))
            second = asyncio.run(research_news("人工智能缓存", user_id=2))

        self.assertFalse(first["cached"])
        self.assertTrue(second["cached"])
        discover.assert_awaited_once()

    def test_same_user_cannot_run_two_researches_at_once(self):
        async def exercise():
            await _acquire_user_research_slot(7)
            try:
                with self.assertRaisesRegex(ValueError, "已有一个"):
                    await _acquire_user_research_slot(7)
            finally:
                await _release_user_research_slot(7)

        asyncio.run(exercise())


if __name__ == "__main__":
    unittest.main()
