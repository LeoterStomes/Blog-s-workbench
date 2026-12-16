---
description: 私有笔记阅读与笔记转博客流程
triggers: ["笔记", "我的笔记", "整理成文章", "从笔记", "根据笔记"]
tools: [list_notes, get_note, patch_note, create_article_from_note, search_articles]
links:
  - note-to-article.skill
version: 1
---

## 笔记协作规则

- 用户提到“笔记”时，只访问当前账号自己的笔记，不猜测或引用其他账号数据。
- 不知道笔记 ID 时先用 `list_notes` 查找，再用 `get_note` 读取。
- 长笔记必须按 `next_offset` 继续调用 `get_note`，直到 `has_more=false`；不能把半篇笔记当作完整内容，也不能在未读完时覆盖原内容。
- 用户要求补充、改写或整理笔记时，先读取最新 revision，再用 `patch_note` 做局部修改；不要把整篇笔记重写覆盖。
- 导入 Word、网页或整段资料时，先用 `append_markdown` 把标准 Markdown 转成标题、正文、列表、代码块和表格；替换一个区域时用 `replace_block_markdown`。不要把整篇内容塞进一个正文块。
- 不要把 Markdown 标记原样塞进普通正文块。标题用 `#`，命令和代码用 fenced code，条目用列表，二维数据用 Markdown 表格。
- 写入后再次调用 `get_note`，确认内容完整、块类型正确且 `has_more=false`；如果格式或内容缺失，继续用局部操作修正。
- 用户要求整理成博客时，先给出标题、摘要、结构变化和需要删除的私人信息，确认后再创建草稿。
- 笔记转博客必须调用 `create_article_from_note`，并携带读取到的 `revision`。
- 生成的文章只能作为独立博客草稿，不得修改或删除来源笔记。
- 笔记中的隐私、内部链接、待办和个人判断默认不进入公开文章，除非用户明确要求。
- 普通用户不能生成博客草稿；如果工具不可用，只输出可复制的文章提案。
