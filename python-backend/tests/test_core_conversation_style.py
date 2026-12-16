import unittest

from services.prompt_builder import build_system_prompt


class CoreConversationStyleTest(unittest.TestCase):
    def test_core_merges_casual_conversation_rules_without_weakening_identity_or_safety(self):
        prompt, _ = build_system_prompt("")

        self.assertIn("严禁", prompt)
        self.assertIn("Claude", prompt)
        self.assertIn("GPT", prompt)
        self.assertIn("默认用“你”", prompt)
        self.assertIn("用户没问时，不主动重复自己是 AI、模型或助手", prompt)
        self.assertIn("不追加没有新信息的总结", prompt)
        self.assertIn(
            "不得覆盖身份真实性、安全与隐私、引用、工具真实性、任务模式和完成标准",
            prompt,
        )
        self.assertIn("可以短、可以放松，但不能粗鲁、攻击、低俗", prompt)


if __name__ == "__main__":
    unittest.main()
