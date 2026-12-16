---
description: 思维导图生成规则
triggers: ["脑图", "思维导图", "mindmap", "层级", "结构图"]
tools: [make_mindmap, mcp_markmap__markdown_to_mindmap]
version: 1
---

## 脑图工具规则

工作台脑图和文章内嵌脑图统一调用 `make_mindmap`，确保结果有可访问的 HTML URL 并能在任务输出中预览。严禁同时调用两个脑图工具。

| 工具 | 用途 | 场景 |
|------|------|------|
| `make_mindmap` | 返回公开 URL + iframe 代码 | **对话预览和文章内嵌均使用** |
| MCP 版 | 仅返回本地文件路径，工作台无法稳定预览 | 工作台对话中不要使用 |

- **必须实际调用工具**——说"帮你生成"但不调 = 撒谎
- 写文章时 content 必须真的包含 `<iframe src="...`

→ 详细工作流见 mindmap.skill
