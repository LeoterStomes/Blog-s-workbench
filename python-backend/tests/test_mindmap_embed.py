import unittest

from services.agent_service import _inject_mindmap_embed_styles


class MindmapEmbedTest(unittest.TestCase):
    def test_injected_styles_hide_markmap_export_toolbars(self):
        html = "<html><head><title>Mindmap</title></head><body><div class='mm-export-toolbar'></div></body></html>"
        result = _inject_mindmap_embed_styles(html)

        self.assertEqual(result.count('id="workbench-mindmap-styles"'), 1)
        self.assertIn(".mm-export-toolbar", result)
        self.assertIn(".mm-toolbar", result)
        self.assertIn(".markmap-toolbar", result)
        self.assertIn("display: none !important", result)
        self.assertIn("</head>", result)

    def test_style_injection_works_without_head_tag(self):
        result = _inject_mindmap_embed_styles("<body>Mindmap</body>")
        self.assertTrue(result.startswith('<style id="workbench-mindmap-styles">'))


if __name__ == "__main__":
    unittest.main()
