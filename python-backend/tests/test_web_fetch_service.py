import asyncio
import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from services.agent_service import TOOLS_SCHEMA, execute_tool, filter_tools_by_mode
from services.web_fetch_service import WebFetchError, fetch_web


PUBLIC_URL = "https://1.1.1.1/api"


def run_fetch(handler, **kwargs):
    return asyncio.run(fetch_web(PUBLIC_URL, transport=httpx.MockTransport(handler), **kwargs))


class WebFetchServiceTest(unittest.TestCase):
    def test_parses_json_as_structured_data(self):
        payload = {
            "ok": True,
            "items": [
                {"id": 1, "title": "First"},
                {"id": 2, "title": "Second"},
            ],
        }
        result = run_fetch(
            lambda request: httpx.Response(
                200,
                headers={"content-type": "application/json; charset=utf-8"},
                content=json.dumps(payload).encode("utf-8"),
            ),
        )

        self.assertEqual(result["response_mode"], "json")
        self.assertEqual(result["data"], payload)
        self.assertFalse(result["truncated"])

    def test_explicit_text_mode_keeps_json_as_text(self):
        body = '{"ok": true}'
        result = run_fetch(
            lambda request: httpx.Response(
                200,
                headers={"content-type": "application/json"},
                content=body.encode(),
            ),
            response_mode="text",
        )

        self.assertEqual(result["response_mode"], "text")
        self.assertEqual(result["text"], body)
        self.assertNotIn("data", result)

    def test_extracts_readable_html_metadata_and_absolute_links(self):
        html = """
        <html>
          <head>
            <title>Page title</title>
            <meta name="description" content="Useful description">
            <meta property="article:published_time" content="2026-12-04T08:00:00Z">
          </head>
          <body>
            <nav>Navigation only</nav>
            <article>
              <h1>Article heading</h1>
              <p>Useful article body.</p>
              <a href="/docs?x=1#part">Documentation</a>
            </article>
            <footer>Footer only</footer>
          </body>
        </html>
        """
        result = run_fetch(
            lambda request: httpx.Response(
                200,
                headers={"content-type": "text/html; charset=utf-8"},
                content=html.encode("utf-8"),
            ),
        )

        self.assertEqual(result["title"], "Page title")
        self.assertEqual(result["description"], "Useful description")
        self.assertEqual(result["published_at"], "2026-12-04T08:00:00Z")
        self.assertIn("Useful article body.", result["text"])
        self.assertNotIn("Navigation only", result["text"])
        self.assertNotIn("Footer only", result["text"])
        self.assertEqual(result["links"][0]["url"], "https://1.1.1.1/docs?x=1")

    def test_links_mode_returns_a_deduplicated_link_list(self):
        html = """
        <html><body>
          <a href="/one">One</a>
          <a href="/one#again">Duplicate</a>
          <a href="https://example.com/two">Two</a>
        </body></html>
        """
        result = run_fetch(
            lambda request: httpx.Response(
                200,
                headers={"content-type": "text/html"},
                content=html.encode(),
            ),
            response_mode="links",
        )

        self.assertEqual(result["response_mode"], "links")
        self.assertEqual([item["title"] for item in result["links"]], ["One", "Two"])

    def test_rejects_private_and_loopback_targets(self):
        for target in ("http://127.0.0.1/", "http://169.254.169.254/latest", "http://10.0.0.1/"):
            with self.subTest(target=target), self.assertRaises(WebFetchError):
                asyncio.run(fetch_web(target))

    def test_rejects_redirects_to_private_addresses(self):
        def handler(request):
            return httpx.Response(302, headers={"location": "http://127.0.0.1/private"})

        with self.assertRaises(WebFetchError):
            run_fetch(handler)

    def test_invalid_json_is_reported_without_false_success(self):
        with self.assertRaisesRegex(WebFetchError, "JSON 解析失败"):
            run_fetch(
                lambda request: httpx.Response(
                    200,
                    headers={"content-type": "application/json"},
                    content=b'{"broken":',
                ),
            )

    def test_large_json_is_bounded(self):
        payload = {"items": [{"index": index, "text": "x" * 40} for index in range(200)]}
        result = run_fetch(
            lambda request: httpx.Response(
                200,
                headers={"content-type": "application/json"},
                content=json.dumps(payload).encode(),
            ),
            max_chars=1000,
        )

        self.assertTrue(result["truncated"])
        self.assertTrue(result["data"]["_truncated"])
        self.assertLess(len(json.dumps(result["data"], ensure_ascii=False)), 1100)

    def test_web_fetch_is_registered_as_read_only_tool(self):
        tool = next(item for item in TOOLS_SCHEMA if item["function"]["name"] == "web_fetch")
        modes = tool["function"]["parameters"]["properties"]["response_mode"]["enum"]
        self.assertEqual(set(modes), {"auto", "html", "text", "json", "links"})
        readonly_names = {
            item["function"]["name"]
            for item in filter_tools_by_mode(TOOLS_SCHEMA, "readonly")
        }
        self.assertIn("web_fetch", readonly_names)

    def test_tool_dispatch_returns_json_instead_of_crashing(self):
        with patch(
            "services.web_fetch_service.fetch_web",
            new=AsyncMock(return_value={"status": 200, "data": {"ok": True}}),
        ):
            raw = asyncio.run(execute_tool(
                "web_fetch",
                {"url": PUBLIC_URL, "response_mode": "json"},
                db=None,
            ))
        result = json.loads(raw)
        self.assertEqual(result["data"], {"ok": True})


if __name__ == "__main__":
    unittest.main()
