import os
import tempfile
import unittest
from unittest.mock import patch

from docx import Document

from services import export_service
from services.agent_service import TOOLS_SCHEMA
from services.delivery_templates import get_delivery_templates, normalize_docx_template


class DeliveryExportTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.patch_export_dir = patch.object(export_service, "EXPORT_DIR", self.temp_dir.name)
        self.patch_export_dir.start()

    def tearDown(self):
        self.patch_export_dir.stop()
        self.temp_dir.cleanup()

    def test_docx_templates_produce_native_editable_structure(self):
        content = """
        <h1>核心结论</h1>
        <p>这是第一段正文。</p>
        <ul><li>第一条</li><li>第二条</li></ul>
        <blockquote>一句引用</blockquote>
        <table>
          <tr><th>指标</th><th>结果</th></tr>
          <tr><td>完成度</td><td>100%</td></tr>
        </table>
        """
        for template_id in ("classic", "editorial", "brief"):
            with self.subTest(template_id=template_id):
                result = export_service.export_docx("交付测试", content, template_id)
                self.assertEqual(result["template"], template_id)
                path = os.path.join(self.temp_dir.name, result["filename"])
                document = Document(path)
                texts = [paragraph.text for paragraph in document.paragraphs]
                self.assertIn("交付测试", texts)
                self.assertIn("核心结论", texts)
                self.assertIn("这是第一段正文。", texts)
                self.assertEqual(len(document.tables), 1)
                self.assertEqual(document.tables[0].cell(1, 1).text, "100%")
                self.assertTrue(document.styles["Title"].font.name)

    def test_invalid_docx_template_falls_back_to_classic(self):
        self.assertEqual(normalize_docx_template("unknown"), "classic")
        result = export_service.export_docx("回退测试", "<p>正文</p>", "unknown")
        self.assertEqual(result["template"], "classic")

    def test_template_catalog_and_tool_schema_are_synchronized(self):
        templates = get_delivery_templates()
        self.assertEqual(
            {item["id"] for item in templates if item["kind"] == "docx"},
            {"classic", "editorial", "brief"},
        )
        export_tool = next(item for item in TOOLS_SCHEMA if item["function"]["name"] == "export_file")
        template_schema = export_tool["function"]["parameters"]["properties"]["template"]
        self.assertEqual(set(template_schema["enum"]), {"classic", "editorial", "brief"})


if __name__ == "__main__":
    unittest.main()
