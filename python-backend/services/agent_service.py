"""Agent tools definition + executor"""
import json, re, uuid
from datetime import datetime, timezone
import httpx
from sqlalchemy.orm import Session
from sqlalchemy import or_
from models import KnowledgeArticle, KnowledgeCategory

TOOLS_SCHEMA = [
    {"type":"function","function":{"name":"use_skill","description":"加载一个技能的完整操作流程与规则。先看 system prompt 里的「可用技能目录」判断需要哪个技能，再调用本工具获取它的详细步骤（workflow + tools + rules）。一次加载一个。","parameters":{"type":"object","properties":{"skill_name":{"type":"string","description":"技能名称，用目录里的名称或文件名，如 'Content Writer' 或 'feishu-article'"}},"required":["skill_name"]}}},
    {"type":"function","function":{"name":"search_articles","description":"Semantic search the entire knowledge base (blog articles + imported reference docs like PDFs). Returns relevant chunks with similarity scores. Use this for any knowledge lookup - one search covers everything.","parameters":{"type":"object","properties":{"query":{"type":"string","description":"Search query in natural language"},"limit":{"type":"integer","description":"Max results, default 5","default":5}},"required":["query"]}}},
    {"type":"function","function":{"name":"get_article","description":"Read an article by ID. Long content is returned in chunks; continue with next_offset until has_more is false when full text is required.","parameters":{"type":"object","properties":{"article_id":{"type":"string","description":"Article ID (UUID)"},"offset":{"type":"integer","description":"Character offset for long content, default 0","default":0},"max_chars":{"type":"integer","description":"Maximum characters per chunk, default 12000, max 30000","default":12000}},"required":["article_id"]}}},
    {"type":"function","function":{"name":"list_articles","description":"List every blog article with stable pagination. Use this when the user asks for all articles or when search may miss items. Continue with next_offset until has_more is false. Admin users may include drafts; readers only receive published articles.","parameters":{"type":"object","properties":{"status":{"type":"string","description":"published, draft, or all; draft/all require admin","default":"published"},"offset":{"type":"integer","description":"Start offset, default 0","default":0},"limit":{"type":"integer","description":"Page size, default 50, max 100","default":50}},"required":[]}}},
    {"type":"function","function":{"name":"submit_capability_draft","description":"Submit a Skill, Prompt, or MCP configuration as a draft for the admin to review in the capability library. For Skill/Prompt, explicitly provide tool, trigger and linked-file mappings when applicable. Drafts are never enabled automatically; MCP drafts never execute commands.","parameters":{"type":"object","properties":{"kind":{"type":"string","enum":["skill","mcp","prompt"]},"name":{"type":"string","description":"Capability name"},"category":{"type":"string","description":"Canonical category such as 内容创作, 研究与检索, 生成与交付, 助手与运营, 系统规则, 写作规范, 站点知识 or 外部连接"},"description":{"type":"string","description":"Short description"},"content":{"type":"string","description":"Full Skill or Prompt source; omit for MCP"},"tools":{"type":"array","items":{"type":"string"},"description":"Explicit tool names used by this skill"},"triggers":{"type":"array","items":{"type":"string"},"description":"User phrases that should activate this skill"},"links":{"type":"array","items":{"type":"string"},"description":"Related skill or document links"},"config":{"type":"object","description":"Optional metadata; MCP server config with url or command"}},"required":["kind","name"]}}},
    {"type":"function","function":{"name":"get_categories","description":"List all blog categories with article counts","parameters":{"type":"object","properties":{}}}},
    {"type":"function","function":{"name":"recommend_articles","description":"Recommend related articles by category","parameters":{"type":"object","properties":{"article_id":{"type":"string","description":"Current article ID"},"limit":{"type":"integer","description":"Max results, default 3","default":3}},"required":["article_id"]}}},
    {"type":"function","function":{"name":"search_web","description":"Search the web with Baidu AI Search when configured, then SearXNG and DuckDuckGo fallback. No JavaScript execution; returns text results.","parameters":{"type":"object","properties":{"query":{"type":"string","description":"Search keyword in natural language, e.g. 'github trending projects this week'"},"engine":{"type":"string","enum":["auto","baidu","searxng","duckduckgo"],"description":"Search provider; default auto tries the configured fallback chain.","default":"auto"}},"required":["query"]}}},
    {"type":"function","function":{"name":"read_url","description":"Read any webpage URL and return text content","parameters":{"type":"object","properties":{"url":{"type":"string","description":"Full URL to read"}},"required":["url"]}}},
    {"type":"function","function":{"name":"web_fetch","description":"Read one public HTTP/HTTPS URL without executing JavaScript. Automatically returns parsed JSON, readable HTML text plus metadata and links, plain text, or a dedicated link list. Use this for JSON APIs, RSS/XML-adjacent pages, article pages, and public documentation. It is read-only, never sends cookies or credentials, follows public redirects, and blocks private or loopback addresses.","parameters":{"type":"object","properties":{"url":{"type":"string","description":"Full public HTTP or HTTPS URL"},"response_mode":{"type":"string","enum":["auto","html","text","json","links"],"description":"auto detects content type; json requires and parses JSON; html extracts readable article text and links; links returns page links only; text returns plain decoded text."},"max_chars":{"type":"integer","description":"Maximum returned text or JSON characters, 1000-60000, default 30000","default":30000}},"required":["url"]}}},
    {"type":"function","function":{"name":"news_research","description":"Research current news through multiple search providers, fetch candidate sources, cluster reports about the same event, calculate a deterministic 0-100 hotness score, and label evidence as official_confirmed, corroborated, single_source, needs_browser, or inaccessible. Use for recent/hot topics, current-affairs briefs, and source-backed daily research. The result is structured evidence for the assistant to synthesize; it is not a platform trending-rank snapshot.","parameters":{"type":"object","properties":{"topic":{"type":"string","description":"News topic or question in natural language"},"hours":{"type":"integer","description":"Recency window in hours, default 24, max 744","default":24},"limit":{"type":"integer","description":"Maximum clustered events to return, default 8, max 12","default":8},"render_dynamic":{"type":"boolean","description":"Try Chrome or Edge headless rendering for public pages that return a JavaScript shell. No cookies or logged-in profile are used.","default":True}},"required":["topic"]}}},
    {"type":"function","function":{"name":"get_recent_articles","description":"Get the most recent published articles","parameters":{"type":"object","properties":{"limit":{"type":"integer","description":"Max results, default 5","default":5}}}}},
    {"type":"function","function":{"name":"list_notes","description":"List the current user's private Workbench notes, optionally filtered by a title, tag, or body query. Notes are never shared across accounts.","parameters":{"type":"object","properties":{"query":{"type":"string","description":"Optional title, tag, or body search text","default":""},"limit":{"type":"integer","description":"Maximum notes to return, default 20, max 50","default":20}},"required":[]}}},
    {"type":"function","function":{"name":"get_note","description":"Read a private Workbench note as Markdown with stable note ID and revision. Long notes are returned in chunks; continue with offset until has_more is false.","parameters":{"type":"object","properties":{"note_id":{"type":"string","description":"Workbench note ID"},"offset":{"type":"integer","description":"Markdown character offset","default":0},"max_chars":{"type":"integer","description":"Maximum characters per chunk, default 20000, max 30000","default":20000}},"required":["note_id"]}}},
    {"type":"function","function":{"name":"patch_note","description":"Modify the current user's private Workbench note with small reviewable operations. Read the full note first, including every get_note chunk until has_more=false, and supply that revision. For documents or multi-block content, prefer append_markdown or replace_block_markdown so headings, paragraphs, lists, code and tables become native note blocks instead of raw Markdown in one paragraph. Never rewrite the entire note implicitly.","parameters":{"type":"object","properties":{"note_id":{"type":"string","description":"Workbench note ID"},"expected_revision":{"type":"integer","description":"Revision returned by get_note"},"operations":{"type":"array","description":"Ordered note patch operations","items":{"type":"object","properties":{"op":{"type":"string","enum":["set_title","set_tags","add_section","set_section_title","append_block","append_markdown","replace_block","replace_block_markdown","delete_block"]},"title":{"type":"string"},"tags":{"type":"array","items":{"type":"string"}},"section_id":{"type":"string"},"block_id":{"type":"string"},"markdown":{"type":"string","description":"Markdown for append_markdown or replace_block_markdown. Use standard headings, lists, fenced code and pipe tables."},"section":{"type":"object","description":"Section object for add_section"},"block":{"type":"object","description":"Native block for append_block/replace_block. Use type plus required fields: heading(level,text), paragraph(text), list(style,items), code(language,code,filename), quote(text,source), callout(variant,title,text), table(columns,rows), image(url,alt,caption), divider."}},"required":["op"]}}},"required":["note_id","expected_revision","operations"]}}},
    {"type":"function","function":{"name":"create_article_from_note","description":"Create an independent blog draft from one private note after transforming it into publication-ready HTML. This records the source note revision but never modifies or deletes the note. Admin only.","parameters":{"type":"object","properties":{"note_id":{"type":"string","description":"Source Workbench note ID"},"title":{"type":"string","description":"Blog article title"},"content":{"type":"string","description":"Complete publication-ready HTML article"},"summary":{"type":"string","description":"Article summary"},"tags":{"type":"string","description":"Comma-separated article tags"},"category_id":{"type":"integer","description":"Blog category ID, optional"},"cover_image":{"type":"string","description":"Cover image URL, optional"},"expected_note_revision":{"type":"integer","description":"Revision read from get_note; prevents generating from stale content"}},"required":["note_id","title","content"]}}},
    {"type":"function","function":{"name":"create_draft","description":"Create a draft blog article","parameters":{"type":"object","properties":{"title":{"type":"string","description":"Article title"},"content":{"type":"string","description":"Article content (HTML)"},"summary":{"type":"string","description":"Summary, optional"},"tags":{"type":"string","description":"Comma-separated tags"},"category_id":{"type":"integer","description":"Category ID, optional"},"cover_image":{"type":"string","description":"Cover image URL, optional"}},"required":["title","content"]}}},
    {"type":"function","function":{"name":"update_article","description":"Update an existing article/draft by ID. Change title/content/summary/tags/category/cover. Use get_article first to read current content, then edit it.","parameters":{"type":"object","properties":{"article_id":{"type":"string","description":"Article ID (UUID)"},"title":{"type":"string","description":"New title (optional)"},"content":{"type":"string","description":"New HTML content (optional)"},"summary":{"type":"string","description":"New summary (optional)"},"tags":{"type":"string","description":"New comma-separated tags (optional)"},"category_id":{"type":"integer","description":"New category ID (optional)"},"cover_image":{"type":"string","description":"New cover image URL (optional)"}},"required":["article_id"]}}},
    {"type":"function","function":{"name":"apply_humanized_article","description":"Apply a humanized prose rewrite to an article after deterministic fact checks. Preserve the original HTML structure, links, images, code, numbers, dates, quotations, and claims. If validation fails, nothing is written. Use this instead of update_article for Article Humanizer tasks.","parameters":{"type":"object","properties":{"article_id":{"type":"string","description":"Article ID (UUID)"},"content":{"type":"string","description":"Complete rewritten HTML content"},"change_summary":{"type":"string","description":"Short summary of prose changes"}},"required":["article_id","content"]}}},
    {"type":"function","function":{"name":"list_drafts","description":"List draft articles (status=draft). Use to find the ID of a draft so you can edit or publish it.","parameters":{"type":"object","properties":{"limit":{"type":"integer","description":"Max results, default 10","default":10}}}}},
    {"type":"function","function":{"name":"set_status","description":"Publish (status=1) or unpublish/draft (status=0) an article by ID.","parameters":{"type":"object","properties":{"article_id":{"type":"string","description":"Article ID (UUID)"},"status":{"type":"integer","description":"1=publish, 0=unpublish"}},"required":["article_id","status"]}}},
    {"type":"function","function":{"name":"delete_article","description":"Delete an article/draft by ID.","parameters":{"type":"object","properties":{"article_id":{"type":"string","description":"Article ID (UUID)"}},"required":["article_id"]}}},
    {"type":"function","function":{"name":"make_mindmap","description":"Generate and publish an interactive mind map as an HTML artifact. Use this for both Workbench chat previews and article embedding. Returns a public URL plus iframe/embed code. Do not call the direct Markmap MCP tool in Workbench conversations.","parameters":{"type":"object","properties":{"markdown":{"type":"string","description":"Markdown outline for the mind map"}},"required":["markdown"]}}},
    {"type":"function","function":{"name":"read_document","description":"Read PDF, DOCX, PPTX, XLS/XLSX/XLSM or text document content from URL. Long extracted text is chunked; continue with next_offset until has_more is false.","parameters":{"type":"object","properties":{"url":{"type":"string","description":"Document URL"},"offset":{"type":"integer","description":"Extracted text character offset","default":0},"max_chars":{"type":"integer","description":"Maximum characters to return, default 30000, max 30000","default":30000}},"required":["url"]}}},
    {"type":"function","function":{"name":"summarize_url","description":"Summarize a webpage URL using AI. Returns a concise Chinese summary","parameters":{"type":"object","properties":{"url":{"type":"string","description":"Webpage URL to summarize"}},"required":["url"]}}},
    {"type":"function","function":{"name":"summarize_text","description":"Summarize text content using AI. Returns a concise Chinese summary","parameters":{"type":"object","properties":{"content":{"type":"string","description":"Text to summarize"},"max_length":{"type":"integer","description":"Max summary length, default 300","default":300}},"required":["content"]}}},
    {"type":"function","function":{"name":"export_file","description":"Export editable content as PDF/DOCX/TXT. DOCX supports classic, editorial, and brief native Word templates. Returns a download URL.","parameters":{"type":"object","properties":{"title":{"type":"string","description":"Document title"},"content":{"type":"string","description":"Content to export (HTML or plain text)"},"format":{"type":"string","description":"File format: pdf / docx / txt","default":"pdf"},"template":{"type":"string","enum":["classic","editorial","brief"],"description":"DOCX delivery template. Use classic for formal documents, editorial for articles, brief for compact reports.","default":"classic"}},"required":["title","content"]}}},
    {"type":"function","function":{"name":"generate_presentation","description":"Generate a professional PowerPoint presentation. Provide JSON with title, theme (dark/tech/warm), and slides. Each content slide can have title, bullets, image_url (for embedding pictures), code, and speaker notes. Use extract_images to get real project images from web pages.","parameters":{"type":"object","properties":{"script_json":{"type":"string","description":"JSON: {title, theme, slides: [{type, title, subtitle, bullets, image_url, code, notes}]}"}},"required":["script_json"]}}},
    {"type":"function","function":{"name":"extract_images","description":"Visit a webpage and extract all image URLs from it. Returns up to 10 image URLs with descriptions. Useful for getting real project logos, screenshots, and article images for PPTs.","parameters":{"type":"object","properties":{"url":{"type":"string","description":"Full webpage URL to extract images from"}},"required":["url"]}}},
    {"type":"function","function":{"name":"generate_weekly_video","description":"Generate a video from PPT slides + voiceover. First creates a PPT, then converts each slide to a video frame with TTS narration from speaker notes. Returns download URL for the MP4 video.","parameters":{"type":"object","properties":{"script_json":{"type":"string","description":"JSON: {title, theme, slides: [{type, title, subtitle, bullets, notes}]}. Same format as generate_presentation but notes field is used for TTS voiceover."}},"required":["script_json"]}}},
    {"type":"function","function":{"name":"request_local_file_access","description":"Ask the user for read-only access to a local file or folder when the user references a local path that is not already authorized. This tool does not read the file. The UI lets the user allow only this task, allow permanently, or reject. After approval, use list_local_files/read_local_file.","parameters":{"type":"object","properties":{"path":{"type":"string","description":"Absolute Windows, macOS or Linux file/directory path mentioned by the user; directories are preferred."},"reason":{"type":"string","description":"Short explanation of why local access is needed."}},"required":["path"]}}},
    {"type":"function","function":{"name":"list_local_files","description":"List files in a directory explicitly authorized by the user for this task. Use absolute paths returned by this tool; recursive scanning is limited in depth and count.","parameters":{"type":"object","properties":{"path":{"type":"string","description":"Absolute directory path. Leave empty only when exactly one authorized root is available."},"recursive":{"type":"boolean","description":"Whether to scan subdirectories, default false"},"query":{"type":"string","description":"Optional case-insensitive filename filter"},"limit":{"type":"integer","description":"Maximum entries, default 200, max 500"}}}}},
    {"type":"function","function":{"name":"read_local_file","description":"Read a file inside a user-authorized directory. Supports text/code, PDF, DOCX, PPTX, XLS, XLSX and XLSM. DOCX/Excel are returned as structured Markdown; Excel output preserves sheet names, cell addresses, formulas, cached values and merged ranges. Use offset/next_offset until has_more is false for long content. This tool is read-only.","parameters":{"type":"object","properties":{"path":{"type":"string","description":"Absolute file path returned by list_local_files"},"offset":{"type":"integer","description":"Character offset, default 0"},"max_chars":{"type":"integer","description":"Maximum characters to return, default 20000, max 30000"}},"required":["path"]}}},
]

AGENT_MODES = {"readonly", "plan", "execute"}
READ_ONLY_TOOLS = {
    "use_skill",
    "search_articles",
    "get_article",
    "list_articles",
    "get_categories",
    "recommend_articles",
    "search_web",
    "read_url",
    "web_fetch",
    "news_research",
    "get_recent_articles",
    "list_notes",
    "get_note",
    "list_drafts",
    "read_document",
    "summarize_url",
    "summarize_text",
    "extract_images",
    "request_local_file_access",
    "list_local_files",
    "read_local_file",
}


def normalize_agent_mode(mode: str | None) -> str:
    """Keep legacy clients working while failing closed for unknown modes."""
    if not mode:
        return "execute"
    normalized = str(mode).strip().lower()
    return normalized if normalized in AGENT_MODES else "readonly"


def filter_tools_by_mode(tools: list[dict], mode: str) -> list[dict]:
    normalized = normalize_agent_mode(mode)
    if normalized == "execute":
        return tools
    return [
        tool for tool in tools
        if tool.get("function", {}).get("name") in READ_ONLY_TOOLS
    ]


def agent_mode_instruction(mode: str) -> str:
    normalized = normalize_agent_mode(mode)
    if normalized == "readonly":
        return (
            "\n## Harness 模式：只读\n"
            "当前只能查询博客、知识库、网页和文档。不得声称已经创建、修改、发布或删除内容；"
            "如果任务需要写入，请给出计划并提示用户切换到计划或执行模式。"
        )
    if normalized == "plan":
        return (
            "\n## Harness 模式：计划\n"
            "先研究和拆解任务，输出可执行方案、风险、验收标准和需要用户确认的决策。"
            "当前没有写入工具，不要声称已经修改博客或生成交付文件。"
        )
    return (
        "\n## Harness 模式：执行\n"
        "在用户授权范围内完成任务。执行写操作前确认目标和影响；完成后必须报告产物、"
        "关键变更以及如何验证。"
    )

async def execute_tool(
    name: str,
    args: dict,
    db: Session,
    user_id: int | None = None,
    file_roots: list[str] | None = None,
    progress_callback=None,
) -> str:
    if name == "use_skill": return _use_skill(args.get("skill_name",""), db, user_id)
    elif name == "search_articles": return await _search_articles_async(db, args.get("query",""), args.get("limit",5))
    elif name == "get_article": return _get_article(db, args.get("article_id",""), args.get("offset",0), args.get("max_chars",12000))
    elif name == "list_articles": return _list_articles(db, args, user_id)
    elif name == "submit_capability_draft": return _submit_capability_draft(db, args, user_id)
    elif name == "get_categories": return _get_categories(db)
    elif name == "recommend_articles": return _recommend_articles(db, args.get("article_id",""), args.get("limit",3))
    elif name == "search_web": return await _search_web(args.get("query",""), args.get("engine","auto"))
    elif name == "read_url": return await _read_url(args.get("url",""))
    elif name == "web_fetch":
        from .web_fetch_service import fetch_web
        try:
            return json.dumps(
                await fetch_web(
                    str(args.get("url") or ""),
                    response_mode=str(args.get("response_mode") or "auto"),
                    max_chars=args.get("max_chars", 30000),
                ),
                ensure_ascii=False,
            )
        except Exception as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False)
    elif name == "news_research":
        from .news_research_service import research_news
        try:
            return json.dumps(
                await research_news(
                    str(args.get("topic") or ""),
                    hours=args.get("hours", 24),
                    limit=args.get("limit", 8),
                    render_dynamic=bool(args.get("render_dynamic", True)),
                    user_id=user_id,
                    on_progress=progress_callback,
                ),
                ensure_ascii=False,
            )
        except Exception as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False)
    elif name == "get_recent_articles": return _get_recent(db, args.get("limit",5))
    elif name == "list_notes":
        if user_id is None:
            return json.dumps({"error": "需要登录后读取笔记"}, ensure_ascii=False)
        from services.note_service import list_notes
        return json.dumps(
            list_notes(
                db,
                user_id,
                query=str(args.get("query") or ""),
                limit=args.get("limit", 20),
            ),
            ensure_ascii=False,
        )
    elif name == "get_note":
        if user_id is None:
            return json.dumps({"error": "需要登录后读取笔记"}, ensure_ascii=False)
        from services.note_service import NoteNotFoundError, get_note
        try:
            note = get_note(db, user_id, str(args.get("note_id") or ""))
        except NoteNotFoundError as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False)
        markdown = note.get("markdown", "")
        try:
            offset = max(int(args.get("offset", 0)), 0)
        except (TypeError, ValueError):
            offset = 0
        try:
            max_chars = min(max(int(args.get("max_chars", 20000)), 1000), 30000)
        except (TypeError, ValueError):
            max_chars = 20000
        chunk = markdown[offset:offset + max_chars]
        structure = [
            {
                "id": section.get("id", ""),
                "title": section.get("title", ""),
                "blocks": [
                    {
                        "id": block.get("id", ""),
                        "type": block.get("type", ""),
                        "preview": str(
                            block.get("text")
                            or block.get("title")
                            or block.get("filename")
                            or block.get("code")
                            or ""
                        )[:160],
                    }
                    for block in section.get("blocks", [])
                ],
            }
            for section in note.get("content", {}).get("sections", [])
        ]
        return json.dumps({
            "id": note["id"],
            "title": note["title"],
            "template_id": note["template_id"],
            "tags": note["tags"],
            "revision": note["revision"],
            "updated_at": note["updated_at"],
            "markdown": chunk,
            "structure": structure,
            "offset": offset,
            "next_offset": offset + len(chunk),
            "total_chars": len(markdown),
            "has_more": offset + len(chunk) < len(markdown),
            "complete": offset + len(chunk) >= len(markdown),
            "read_instruction": (
                f"Content is incomplete. Call get_note again with offset={offset + len(chunk)} until has_more is false."
                if offset + len(chunk) < len(markdown)
                else "Complete note content has been read. Use this revision when patching."
            ),
        }, ensure_ascii=False)
    elif name == "patch_note":
        if user_id is None:
            return json.dumps({"error": "需要登录后修改笔记"}, ensure_ascii=False)
        from services.note_service import NoteConflictError, NoteNotFoundError, patch_note
        try:
            result = patch_note(
                db,
                user_id,
                str(args.get("note_id") or ""),
                expected_revision=args.get("expected_revision"),
                operations=args.get("operations") or [],
            )
            return json.dumps({
                "note_id": result["id"],
                "title": result["title"],
                "revision": result["revision"],
                "updated_at": result["updated_at"],
            }, ensure_ascii=False)
        except (NoteNotFoundError, NoteConflictError, ValueError, TypeError) as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False)
    elif name == "create_article_from_note":
        if user_id is None:
            return json.dumps({"error": "需要登录后生成文章"}, ensure_ascii=False)
        from services.note_service import (
            NoteConflictError,
            NoteNotFoundError,
            create_article_from_note,
        )
        try:
            result = create_article_from_note(
                db,
                user_id,
                note_id=str(args.get("note_id") or ""),
                title=str(args.get("title") or ""),
                content=str(args.get("content") or ""),
                summary=str(args.get("summary") or ""),
                tags=str(args.get("tags") or ""),
                category_id=args.get("category_id"),
                cover_image=args.get("cover_image"),
                expected_note_revision=args.get("expected_note_revision"),
            )
            return json.dumps(result, ensure_ascii=False)
        except (NoteNotFoundError, NoteConflictError, PermissionError, ValueError) as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False)
    elif name == "create_draft": return _create_draft(db, args)
    elif name == "update_article": return _update_article(db, args)
    elif name == "apply_humanized_article":
        from .article_humanizer_service import apply_humanized_article
        return apply_humanized_article(
            db,
            str(args.get("article_id") or ""),
            str(args.get("content") or ""),
            str(args.get("change_summary") or ""),
        )
    elif name == "list_drafts": return _list_drafts(db, args.get("limit", 10))
    elif name == "set_status": return _set_status(db, args)
    elif name == "delete_article": return _delete_article(db, args.get("article_id",""))
    elif name == "read_document": return await _read_document(args.get("url",""), args.get("offset", 0), args.get("max_chars", 30000))
    elif name == "summarize_url": return await _summarize_url(args.get("url",""))
    elif name == "summarize_text": return await _summarize_text(args.get("content",""), args.get("max_length",300))
    elif name == "export_file": return _export_file(args)
    elif name == "make_mindmap": return _make_mindmap(args.get("markdown",""))
    elif name == "generate_presentation": return await _generate_ppt(args.get("script_json",""))
    elif name == "extract_images": return await _extract_images(args.get("url",""))
    elif name == "generate_weekly_video": return await _generate_video(args.get("script_json",""))
    elif name == "request_local_file_access":
        from services.local_file_grant_service import LocalFileGrantError, resolve_local_access_scope
        try:
            scope = resolve_local_access_scope(str(args.get("path") or ""))
            return json.dumps({
                "access_requested": True,
                "scope": scope,
                "reason": str(args.get("reason") or "")[:500],
            }, ensure_ascii=False)
        except LocalFileGrantError as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False)
    elif name == "list_local_files":
        from .local_file_service import list_authorized_files, local_file_tool_result
        return local_file_tool_result(
            list_authorized_files,
            file_roots or [],
            str(args.get("path") or ""),
            recursive=bool(args.get("recursive")),
            query=str(args.get("query") or ""),
            limit=args.get("limit", 200),
        )
    elif name == "read_local_file":
        from .local_file_service import read_authorized_file, local_file_tool_result
        return local_file_tool_result(
            read_authorized_file,
            file_roots or [],
            str(args.get("path") or ""),
            offset=args.get("offset", 0),
            max_chars=args.get("max_chars", 20000),
        )
    return json.dumps({"error":f"Unknown tool: {name}"}, ensure_ascii=False)

# --- implementations ---

def _use_skill(skill_name: str, db: Session | None = None, user_id: int | None = None) -> str:
    """加载指定技能的完整流程，返回给 agent 遵循"""
    if not skill_name or not skill_name.strip():
        return json.dumps({"error": "需要提供技能名称"}, ensure_ascii=False)
    from services.prompt_builder import get_skill_body, get_skill_catalog, build_skill_index
    if db is not None and user_id is not None:
        from services.capability_override_service import effective_skill_body
        key = skill_name.strip().lower()
        stem = next(
            (
                skill["stem"]
                for skill in get_skill_catalog()
                if key in {skill["stem"].lower(), skill["name"].lower()}
            ),
            key,
        )
        override = effective_skill_body(db, user_id, stem)
        if override:
            return override
    if db is not None and user_id is not None:
        from services.asset_service import is_capability_enabled
        key = skill_name.strip().lower()
        skills = get_skill_catalog()
        matched = next(
            (skill for skill in skills if key in (skill["name"].lower(), skill["stem"].lower())),
            None,
        )
        if matched is None:
            hits = [
                skill for skill in skills
                if key in skill["name"].lower() or key in skill["stem"].lower()
            ]
            matched = hits[0] if len(hits) == 1 else None
        if matched and not is_capability_enabled(db, user_id, f"skill:{matched['stem']}"):
            return json.dumps({"error": f"技能 '{skill_name}' 已被当前用户关闭"}, ensure_ascii=False)
    body = get_skill_body(skill_name)
    if not body and db is not None and user_id is not None:
        from services.asset_service import imported_skill_body
        body = imported_skill_body(db, user_id, skill_name)
    if not body:
        return json.dumps({"error": f"未找到技能 '{skill_name}'", "available_skills": build_skill_index()}, ensure_ascii=False)
    return json.dumps({"skill": skill_name, "content": body}, ensure_ascii=False)

def _rag_search_articles(query, limit):
    from services.rag_service import search_all as rag_search
    return rag_search(query, limit)


def _format_article_search(db, query, limit, results):
    if results:
        articles = []
        docs = []
        for r in results:
            if "article_id" in r and r["article_id"]:
                a = db.query(KnowledgeArticle).filter(KnowledgeArticle.id == r["article_id"]).first()
                if a:
                    d = _a2d(a)
                    d["score"] = r.get("score", 0)
                    d["chunk_text"] = r.get("chunk_text", "")
                    d["source_type"] = "article"
                    articles.append(d)
            elif "filename" in r and r["filename"]:
                docs.append({
                    "filename": r["filename"],
                    "chunk_text": r.get("chunk_text", ""),
                    "score": r.get("score", 0),
                    "source_type": "reference_doc",
                })
        if articles or docs:
            return json.dumps({
                "count": len(articles) + len(docs),
                "articles": articles,
                "reference_docs": docs,
                "search_type": "semantic",
            }, ensure_ascii=False)

    kw = f"%{query.strip()}%"
    arts = (
        db.query(KnowledgeArticle)
        .outerjoin(KnowledgeCategory, KnowledgeArticle.category_id == KnowledgeCategory.id)
        .filter(
            KnowledgeArticle.status == 1,
            or_(
                KnowledgeArticle.title.like(kw),
                KnowledgeArticle.summary.like(kw),
                KnowledgeArticle.tags.like(kw),
                KnowledgeArticle.content.like(kw),
                KnowledgeCategory.category_name.like(kw),
            ),
        )
        .order_by(KnowledgeArticle.published_at.desc())
        .limit(limit)
        .all()
    )
    return json.dumps({
        "count": len(arts),
        "articles": [_a2d(a) for a in arts],
        "reference_docs": [],
        "search_type": "keyword_fallback",
        "note": "Semantic index was unavailable; results use category/content keyword matching.",
    }, ensure_ascii=False)


def _search_articles(db, query, limit=5):
    """Synchronous compatibility wrapper used by tests and legacy callers."""
    if not query: return json.dumps({"error":"Need keyword"}, ensure_ascii=False)
    limit = min(max(limit,1),10)
    try:
        results = _rag_search_articles(query, limit)
    except Exception:
        results = []
    return _format_article_search(db, query, limit, results)


async def _search_articles_async(db, query, limit=5):
    if not query: return json.dumps({"error":"Need keyword"}, ensure_ascii=False)
    limit = min(max(limit,1),10)
    try:
        import asyncio
        results = await asyncio.to_thread(_rag_search_articles, query, limit)
    except Exception:
        results = []
    return _format_article_search(db, query, limit, results)

def _get_article(db, aid, offset=0, max_chars=12000):
    if not aid: return json.dumps({"error":"Need ID"}, ensure_ascii=False)
    a = db.query(KnowledgeArticle).filter(KnowledgeArticle.id==aid).first()
    if not a: return json.dumps({"error":"Not found"}, ensure_ascii=False)
    try:
        start = max(0, int(offset))
    except (TypeError, ValueError):
        start = 0
    try:
        limit = min(max(int(max_chars), 1000), 30000)
    except (TypeError, ValueError):
        limit = 12000
    content = a.content or ""
    end = min(len(content), start + limit)
    d = _a2d(a)
    d["content"] = content[start:end]
    d["content_offset"] = start
    d["content_length"] = len(content)
    d["next_offset"] = end if end < len(content) else None
    d["has_more"] = end < len(content)
    d["content_truncated"] = end < len(content)
    return json.dumps(d, ensure_ascii=False)

def _list_articles(db, args, user_id=None):
    try:
        offset = max(0, int(args.get("offset", 0)))
    except (TypeError, ValueError):
        offset = 0
    try:
        limit = min(max(int(args.get("limit", 50)), 1), 100)
    except (TypeError, ValueError):
        limit = 50

    from models import User
    user = db.query(User).filter(User.id == user_id).first() if user_id else None
    is_admin = bool(user and user.user_type == 2)
    requested_status = str(args.get("status") or "published").lower()
    if requested_status not in {"published", "draft", "all"} or not is_admin:
        requested_status = "published"

    q = db.query(KnowledgeArticle)
    if requested_status == "published":
        q = q.filter(KnowledgeArticle.status == 1)
    elif requested_status == "draft":
        q = q.filter(KnowledgeArticle.status == 0)
    q = q.order_by(KnowledgeArticle.published_at.desc(), KnowledgeArticle.created_at.desc())
    total = q.count()
    rows = q.offset(offset).limit(limit).all()
    next_offset = offset + len(rows)
    return json.dumps({
        "count": len(rows),
        "total": total,
        "offset": offset,
        "next_offset": next_offset if next_offset < total else None,
        "has_more": next_offset < total,
        "status": requested_status,
        "articles": [_a2d(a) for a in rows],
    }, ensure_ascii=False)


def _mapping_values(value) -> list[str]:
    if value is None:
        return []
    values = value if isinstance(value, (list, tuple, set)) else re.split(
        r"[\n,，、/]+",
        str(value),
    )
    result = []
    for item in values:
        cleaned = re.sub(r"^[-*]\s+", "", str(item)).strip().strip("`").strip()
        if cleaned and cleaned not in result:
            result.append(cleaned)
    return result


def _suggested_tools_from_content(content: str) -> list[str]:
    from services.capability_document import suggest_tool_mappings
    return suggest_tool_mappings(
        content,
        [tool["function"]["name"] for tool in TOOLS_SCHEMA],
    )


def _submit_capability_draft(db, args, user_id=None):
    if user_id is None:
        return json.dumps({"error": "需要登录后才能提交能力草稿"}, ensure_ascii=False)
    kind = str(args.get("kind") or "").strip().lower()
    name = str(args.get("name") or "").strip()
    if kind not in {"skill", "mcp", "prompt"} or not name:
        return json.dumps({"error": "kind 必须为 skill/mcp/prompt，且 name 不能为空"}, ensure_ascii=False)

    from models import CapabilityAsset, User
    from services.capability_document import (
        merge_capability_metadata,
        normalize_capability_category,
        parse_capability_document,
    )

    user = db.query(User).filter(User.id == user_id).first()
    if not user or user.user_type != 2:
        return json.dumps({"error": "仅管理员可以提交能力草稿"}, ensure_ascii=False)

    existing = (
        db.query(CapabilityAsset)
        .filter(
            CapabilityAsset.user_id == user_id,
            CapabilityAsset.kind == kind,
            CapabilityAsset.name == name,
        )
        .first()
    )
    if existing:
        return json.dumps({
            "error": "同名能力资产已存在，请使用其他名称或让用户手动更新",
            "id": f"capability:{existing.id}",
        }, ensure_ascii=False)

    content = str(args.get("content") or "").strip()
    config = args.get("config") if isinstance(args.get("config"), dict) else {}
    description = str(args.get("description") or "").strip()
    category = normalize_capability_category(args.get("category") or "自定义")
    explicit_tools = _mapping_values(args.get("tools"))
    explicit_triggers = _mapping_values(args.get("triggers"))
    explicit_links = _mapping_values(args.get("links"))
    suggested_tools = []

    if kind in {"skill", "prompt"} and not content:
        return json.dumps({"error": f"{kind} 草稿必须提供 content"}, ensure_ascii=False)
    if kind in {"prompt", "skill"}:
        parsed = parse_capability_document(content, kind, name)
        raw_content = content
        content = parsed["body"]
        existing_metadata = (
            config.get("metadata")
            if isinstance(config.get("metadata"), dict)
            else {}
        )
        config_metadata = merge_capability_metadata(
            existing_metadata,
            parsed["metadata"],
            name,
            parsed["name"],
        )
        config.update({
            "triggers": explicit_triggers or parsed["triggers"],
            "tools": explicit_tools or parsed["tools"],
            "links": explicit_links or parsed["links"],
            "always": parsed["always"],
            "version": parsed["version"],
            "license": parsed["license"],
            "metadata": config_metadata,
            "source_format": "yaml" if parsed["has_frontmatter"] else "legacy",
        })
        description = description or parsed["description"]
        category = normalize_capability_category(
            parsed["category"]
            if category == "自定义"
            else category
        )
        if not config["tools"]:
            suggested_tools = _suggested_tools_from_content(raw_content)
    elif kind == "mcp":
        target = config.get("mcpServers", {}).get(name, config) if isinstance(config, dict) else {}
        if not target.get("url") and not target.get("command"):
            return json.dumps({"error": "MCP 草稿必须包含 url 或 command"}, ensure_ascii=False)
        config = target
        category = "外部连接"

    row = CapabilityAsset(
        user_id=user_id,
        kind=kind,
        name=name,
        category=category,
        description=description or content[:180],
        content=content,
        config_json=json.dumps(config, ensure_ascii=False),
        status=2,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    response = {
        "id": f"capability:{row.id}",
        "name": row.name,
        "kind": row.kind,
        "category": category,
        "aliases": parsed.get("aliases", []) if kind in {"skill", "prompt"} else [],
        "tools": config.get("tools", []),
        "triggers": config.get("triggers", []),
        "links": config.get("links", []),
        "suggested_tools": suggested_tools,
        "status": "pending_review",
        "enabled": False,
        "note": "已保存为待确认草稿。请打开或刷新素材库的“能力库”查看；不会自动启用或执行。",
    }
    if kind in {"skill", "prompt"} and not (
        config.get("tools") or config.get("triggers") or config.get("links")
    ):
        response["mapping_warning"] = (
            "未配置工具、触发词或关联文档。请补充 YAML tools/triggers/links，"
            "或审核 suggested_tools 后在能力库中确认映射。"
        )
    return json.dumps(response, ensure_ascii=False)

def _get_categories(db):
    cats = db.query(KnowledgeCategory).all()
    r = [{"id":c.id,"name":c.category_name,"description":c.description,
          "article_count":db.query(KnowledgeArticle).filter(
              KnowledgeArticle.category_id==c.id,KnowledgeArticle.status==1).count()} for c in cats]
    return json.dumps({"categories":r}, ensure_ascii=False)

def _recommend_articles(db, aid, limit=3):
    if not aid: return json.dumps({"error":"Need ID"}, ensure_ascii=False)
    a = db.query(KnowledgeArticle).filter(KnowledgeArticle.id==aid).first()
    if not a: return json.dumps({"error":"Not found"}, ensure_ascii=False)
    q = db.query(KnowledgeArticle).filter(KnowledgeArticle.status==1,KnowledgeArticle.id!=aid)
    if a.category_id: q = q.filter(KnowledgeArticle.category_id==a.category_id)
    arts = q.order_by(KnowledgeArticle.published_at.desc()).limit(limit).all()
    return json.dumps({"count":len(arts),"articles":[_a2d(x) for x in arts]}, ensure_ascii=False)

def _get_recent(db, limit=5):
    limit = min(max(limit,1),10)
    arts = db.query(KnowledgeArticle).filter(KnowledgeArticle.status==1
        ).order_by(KnowledgeArticle.published_at.desc()).limit(limit).all()
    return json.dumps({"count":len(arts),"articles":[_a2d(a) for a in arts]}, ensure_ascii=False)

def _create_draft(db, args):
    title = args.get("title","Untitled")
    content = args.get("content","")
    if not content: return json.dumps({"error":"Content required"}, ensure_ascii=False)
    try:
        from models import User
        author = db.query(User).filter(User.user_type==2).first()
        author_id = author.id if author else 1
    except: author_id = 1
    try:
        a = KnowledgeArticle(id=str(uuid.uuid4()),title=title,summary=args.get("summary","") or "",
            content=content,tags=args.get("tags","") or "",category_id=args.get("category_id") or None,
            cover_image=args.get("cover_image") or None,
            author_id=author_id,status=0,published_at=datetime.now(timezone.utc).replace(tzinfo=None))
        db.add(a); db.commit()
        return json.dumps({"id":a.id,"title":title,"url":f"/blog/{a.id}","status":"draft"}, ensure_ascii=False)
    except Exception as e: return json.dumps({"error":str(e)}, ensure_ascii=False)

def _update_article(db, args):
    aid = args.get("article_id","")
    if not aid: return json.dumps({"error":"Need article_id"}, ensure_ascii=False)
    data = {}
    for f in ["title","summary","content","tags"]:
        if args.get(f) is not None:
            data[f] = args[f]
    if args.get("category_id") is not None:
        data["categoryId"] = args["category_id"]
    if not data:
        return json.dumps({"error":"Nothing to update"}, ensure_ascii=False)
    try:
        from services.article_service import update_article
        if update_article(db, aid, data):
            return json.dumps({"id":aid,"status":"updated"}, ensure_ascii=False)
        return json.dumps({"error":f"文章不存在: {aid}"}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"error":str(e)}, ensure_ascii=False)

def _list_drafts(db, limit=10):
    try:
        rows = (db.query(KnowledgeArticle).filter(KnowledgeArticle.status == 0)
                .order_by(KnowledgeArticle.published_at.desc()).limit(min(max(limit,1),50)).all())
        drafts = [{"id":a.id,"title":a.title,"tags":a.tags or ""} for a in rows]
        return json.dumps({"count":len(drafts),"drafts":drafts}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"error":str(e)}, ensure_ascii=False)

def _set_status(db, args):
    aid = args.get("article_id","")
    status = args.get("status")
    if not aid or status is None:
        return json.dumps({"error":"Need article_id and status"}, ensure_ascii=False)
    try:
        from services.article_service import set_status
        st = int(status)
        if set_status(db, aid, st):
            return json.dumps({"id":aid,"status":"published" if st==1 else "draft"}, ensure_ascii=False)
        return json.dumps({"error":f"文章不存在: {aid}"}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"error":str(e)}, ensure_ascii=False)

def _delete_article(db, aid):
    if not aid: return json.dumps({"error":"Need article_id"}, ensure_ascii=False)
    try:
        from services.article_service import delete
        if delete(db, aid):
            return json.dumps({"id":aid,"status":"deleted"}, ensure_ascii=False)
        return json.dumps({"error":f"文章不存在: {aid}"}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"error":str(e)}, ensure_ascii=False)

def _a2d(a):
    return {"id":a.id,"title":a.title,"summary":a.summary,
        "category":a.category.category_name if a.category else "Unknown",
        "tags":a.tags,"read_count":a.read_count or 0,
        "status":"published" if a.status == 1 else "draft",
        "published_at":a.published_at.isoformat() if a.published_at else "",
        "updated_at":a.updated_at.isoformat() if a.updated_at else "",
        "url":f"/blog/{a.id}"}

async def _extract_images(url: str) -> str:
    """提取网页中的图片 URL"""
    if not url:
        return json.dumps({"error": "Need URL"}, ensure_ascii=False)
    try:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as c:
            r = await c.get(url, headers={"User-Agent": "Mozilla/5.0"})
            if r.status_code != 200:
                return json.dumps({"error": f"HTTP {r.status_code}"}, ensure_ascii=False)
            html = r.text

        images = []
        # 提取 og:image（文章主图，最优先）
        og_match = re.search(r'<meta[^>]+property="og:image"[^>]+content="([^"]+)"', html, re.I)
        if og_match:
            images.append({"url": og_match.group(1), "type": "og:image", "label": "文章主图"})

        # 提取所有 <img> 的 src
        img_matches = re.finditer(r'<img[^>]+src="([^"]+)"[^>]*(?:alt="([^"]*)")?', html, re.I)
        for m in img_matches:
            src = m.group(1)
            alt = m.group(2) or ""
            # 过滤小图标和占位符
            if any(s in src.lower() for s in ['avatar', 'icon', 'logo-small', '1x1', 'pixel', 'spacer', 'tracking']):
                continue
            # 补全相对路径
            if src.startswith("//"):
                src = "https:" + src
            elif src.startswith("/"):
                from urllib.parse import urljoin
                src = urljoin(url, src)
            if src.startswith("http") and len(src) < 2000:
                label = alt[:50] if alt else "配图"
                images.append({"url": src, "type": "img", "label": label})

        # 去重，最多 10 张
        seen = set()
        unique = []
        for img in images:
            if img["url"] not in seen:
                seen.add(img["url"])
                unique.append(img)
        unique = unique[:10]

        return json.dumps({"url": url, "image_count": len(unique), "images": unique}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"error": str(e)}, ensure_ascii=False)


async def _read_url(url):
    if not url: return json.dumps({"error":"Need URL"}, ensure_ascii=False)
    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as c:
            r = await c.get(url, headers={"User-Agent":"Mozilla/5.0"})
            if r.status_code==200:
                t = r.text
                t = re.sub(r'<script[^>]*>.*?</script>','',t,flags=re.DOTALL)
                t = re.sub(r'<style[^>]*>.*?</style>','',t,flags=re.DOTALL)
                t = re.sub(r'<[^>]+>',' ',t); t = re.sub(r'\s+',' ',t).strip()
                if len(t)>3000: t = t[:8000]+"...(truncated)"
                return json.dumps({"url":url,"content":t}, ensure_ascii=False)
    except Exception as e: return json.dumps({"error":str(e)}, ensure_ascii=False)
    return json.dumps({"error":"Failed"}, ensure_ascii=False)

async def _read_document(url, offset=0, max_chars=30000):
    if not url: return json.dumps({"error":"Need URL"}, ensure_ascii=False)
    try:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as c:
            r = await c.get(url, headers={"User-Agent":"Mozilla/5.0"})
            if r.status_code!=200: return json.dumps({"error":f"HTTP {r.status_code}"}, ensure_ascii=False)
            content, ct = r.content, r.headers.get("content-type","").lower()
        from urllib.parse import urlsplit
        ul = urlsplit(url).path.lower(); text = ""
        if "pdf" in ct or ul.endswith(".pdf"):
            try:
                from PyPDF2 import PdfReader; import io
                pages = [p.extract_text() or "" for p in PdfReader(io.BytesIO(content)).pages[:10]]
                text = "\n".join(pages)
            except Exception as e: return json.dumps({"error":f"PDF: {e}"}, ensure_ascii=False)
        elif "docx" in ct or "word" in ct or ul.endswith(".docx"):
            try:
                import io
                from services.local_file_service import docx_bytes_to_markdown
                text = docx_bytes_to_markdown(io.BytesIO(content))
            except Exception as e: return json.dumps({"error":f"DOCX: {e}"}, ensure_ascii=False)
        elif (
            "spreadsheet" in ct
            or "excel" in ct
            or ("officedocument" in ct and "sheet" in ct)
            or ul.endswith((".xlsx", ".xlsm", ".xltx", ".xltm", ".xls"))
        ):
            try:
                from services.spreadsheet_service import spreadsheet_bytes_to_markdown
                text = spreadsheet_bytes_to_markdown(content, ul)
            except Exception as e: return json.dumps({"error":f"EXCEL: {e}"}, ensure_ascii=False)
        elif "pptx" in ct or "presentation" in ct or ul.endswith(".pptx"):
            try:
                from pptx import Presentation; import io
                prs = Presentation(io.BytesIO(content))
                slides_text = []
                for i, slide in enumerate(prs.slides):
                    parts = [f"--- Slide {i+1} ---"]
                    for shape in slide.shapes:
                        if shape.has_text_frame:
                            parts.append(shape.text_frame.text)
                    slides_text.append("\n".join(parts))
                text = "\n\n".join(slides_text[:20])  # 最多 20 页
            except Exception as e: return json.dumps({"error":f"PPTX: {e}"}, ensure_ascii=False)
        elif "text/plain" in ct: text = content.decode("utf-8",errors="ignore")
        else:
            t = content.decode("utf-8",errors="ignore")
            t = re.sub(r'<script[^>]*>.*?</script>','',t,flags=re.DOTALL)
            t = re.sub(r'<style[^>]*>.*?</style>','',t,flags=re.DOTALL)
            t = re.sub(r'<[^>]+>',' ',t); text = re.sub(r'\s+',' ',t).strip()
        if not text.strip(): return json.dumps({"error":"No text extracted"}, ensure_ascii=False)
        start = max(int(offset or 0), 0)
        limit = min(max(int(max_chars or 30000), 1000), 30000)
        end = min(len(text), start + limit)
        return json.dumps({
            "url": url,
            "type": ct or "unknown",
            "content": text[start:end],
            "offset": start,
            "next_offset": end if end < len(text) else None,
            "total_chars": len(text),
            "has_more": end < len(text),
            "truncated": end < len(text),
        }, ensure_ascii=False)
    except Exception as e: return json.dumps({"error":str(e)}, ensure_ascii=False)

MINDMAP_EMBED_STYLES = """<style id="workbench-mindmap-styles">
body {
  margin: 0 !important;
  overflow: hidden !important;
  background: #fff !important;
  color: #1e293b !important;
}
body .markmap-node text { fill: #334155 !important; }
body .markmap-link { stroke: #94a3b8 !important; }
svg#mindmap, svg.markmap { background: #fff !important; }
.markmap-toolbar,
.mm-toolbar,
.mm-export-toolbar {
  display: none !important;
  visibility: hidden !important;
  pointer-events: none !important;
}
</style>"""


def _inject_mindmap_embed_styles(html: str) -> str:
    if "</head>" in html:
        return html.replace("</head>", MINDMAP_EMBED_STYLES + "</head>", 1)
    return MINDMAP_EMBED_STYLES + html


def _make_mindmap(markdown: str) -> str:
    """生成脑图 HTML 并复制到 /uploads/export/，返回公开 URL"""
    import shutil, uuid, os
    if not markdown:
        return json.dumps({"error": "请提供 Markdown 内容"}, ensure_ascii=False)
    try:
        # 调用 markmap MCP 生成 HTML
        from services.mcp_client import _servers
        markmap_server = _servers.get("markmap")
        if not markmap_server:
            # fallback: 手动调用 markmap-mcp-server
            from services.mcp_client import MCPServer
            markmap_server = MCPServer('markmap', 'C:/Users/Administrator/AppData/Roaming/npm/markmap-mcp-server.cmd', [])
            if not markmap_server.start():
                return json.dumps({"error": "markmap 服务未启动"}, ensure_ascii=False)

        result = markmap_server.call_tool('mcp_markmap__markdown_to_mindmap', {'markdown': markdown})
        d = json.loads(result)
        src = json.loads(d.get("result", "{}")).get("filePath", "")
        if not src or not os.path.exists(src):
            return json.dumps({"error": f"脑图生成失败，路径: {src}"}, ensure_ascii=False)

        # 复制到公开目录，并注入浅色主题样式
        export_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "uploads", "export")
        os.makedirs(export_dir, exist_ok=True)
        filename = f"mindmap_{uuid.uuid4().hex[:8]}.html"
        dst = os.path.join(export_dir, filename)
        shutil.copy2(src, dst)
        # 注入浅色主题 CSS，覆盖 markmap 默认暗色背景
        with open(dst, "r", encoding="utf-8") as f:
            html = f.read()
        html = _inject_mindmap_embed_styles(html)
        with open(dst, "w", encoding="utf-8") as f:
            f.write(html)
        url = f"/uploads/export/{filename}"
        return json.dumps({"url": url, "filename": filename, "iframe": f'<iframe src="{url}" width="100%" height="500" style="border:none;border-radius:8px;margin:16px 0;background:#fff"></iframe>'}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"error": str(e)}, ensure_ascii=False)


async def _generate_ppt(script_json: str) -> str:
    """生成 PPT 幻灯片"""
    if not script_json:
        return json.dumps({"error": "请提供幻灯片脚本 JSON"}, ensure_ascii=False)
    try:
        script = json.loads(script_json) if isinstance(script_json, str) else script_json
        from .slide_service import generate_presentation
        result = await generate_presentation(script)
        return json.dumps(result, ensure_ascii=False)
    except json.JSONDecodeError:
        return json.dumps({"error": "脚本 JSON 格式错误"}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"error": str(e)}, ensure_ascii=False)


async def _generate_video(script_json: str) -> str:
    """PPT → 视频（v2）"""
    if not script_json:
        return json.dumps({"error": "请提供脚本 JSON"}, ensure_ascii=False)
    try:
        script = json.loads(script_json) if isinstance(script_json, str) else script_json
        from .video_service import ppt_to_video
        result = await ppt_to_video(script)
        return json.dumps(result, ensure_ascii=False)
    except json.JSONDecodeError:
        return json.dumps({"error": "脚本 JSON 格式错误"}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"error": str(e)}, ensure_ascii=False)


def _export_file(args: dict) -> str:
    """Export content as PDF/DOCX/TXT/HTML"""
    from .export_service import export_pdf, export_docx, export_txt, export_html
    title = args.get("title", "Untitled")
    content = args.get("content", "")
    fmt = args.get("format", "pdf").lower()
    template = str(args.get("template") or "classic").lower()
    try:
        if fmt == "docx": r = export_docx(title, content, template)
        elif fmt == "txt": r = export_txt(title, content)
        elif fmt == "html": r = export_html(title, content)
        else: r = export_pdf(title, content)
        return json.dumps({
            "title": title,
            "format": fmt,
            "template": r.get("template", template) if fmt == "docx" else "",
            "url": r["url"],
            "filename": r["filename"],
        }, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"error": str(e)}, ensure_ascii=False)

async def _summarize_url(url):
    if not url: return json.dumps({"error":"Need URL"}, ensure_ascii=False)
    from .summarize import summarize_url
    try:
        summary = await summarize_url(url)
        return json.dumps({"url":url,"summary":summary}, ensure_ascii=False)
    except Exception as e: return json.dumps({"error":str(e)}, ensure_ascii=False)

async def _summarize_text(content, max_length=300):
    if not content: return json.dumps({"error":"Need content"}, ensure_ascii=False)
    from .summarize import summarize_text
    try:
        summary = await summarize_text(content, max_length)
        return json.dumps({"summary":summary}, ensure_ascii=False)
    except Exception as e: return json.dumps({"error":str(e)}, ensure_ascii=False)

async def _search_web(query, engine="auto"):
    if not query: return json.dumps({"query":query,"results":"No query"}, ensure_ascii=False)
    import asyncio as _asyncio
    from services.runtime_api_config import current_api_runtime_config
    baidu_api_key = current_api_runtime_config().baidu_api_key
    # 多引擎故障转移：百度AI搜索 → SearXNG → DuckDuckGo(lite)
    engines = []
    if baidu_api_key:
        engines.append(("baidu", "https://qianfan.baidubce.com/v2/ai_search/web_search", {
            "messages": [{"content": query, "role": "user"}],
            "search_recency_filter": "month",
            "resource_type_filter": [{"type": "web", "top_k": 8}],
        }))
    engines += [
        ("searxng", "https://search.sapti.me/search", {"q": query, "format": "json"}),
        ("duckduckgo", "https://lite.duckduckgo.com/lite/", {"q": query}),
    ]
    if engine != "auto":
        engines = [e for e in engines if e[0] == engine] or engines

    async def _try_one(eng_name, eng_url, eng_params):
        hdrs = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8", "Content-Type": "application/json"}
        async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as c:
            # 百度 API 用 POST + JSON
            if eng_name == "baidu":
                r = await c.post(eng_url, headers={**hdrs, "X-Appbuilder-Authorization": f"Bearer {baidu_api_key}"},
                                 json=eng_params)
            else:
                r = await c.get(eng_url, params=eng_params, headers=hdrs)
            if r.status_code != 200: return None
            # 百度返回 JSON（字段名: references）
            if eng_name == "baidu":
                try:
                    data = r.json()
                    refs = data.get("references", [])[:10]
                    lines = []
                    for item in refs:
                        title = item.get("title", "")
                        url = item.get("url", "")
                        snippet = item.get("content", "") or item.get("summary", "")
                        if title and url:
                            lines.append(f"- {title}\\n  {url}\\n  {snippet[:150]}")
                    if lines:
                        return json.dumps({"engine": "baidu", "query": query, "results": '\\n'.join(lines)[:2000]}, ensure_ascii=False)
                except Exception:
                    pass
                return None
            # SearXNG 返回 JSON
            if eng_name == "searxng":
                try:
                    data = r.json()
                    results = data.get("results", [])[:8]
                    lines = []
                    for item in results:
                        title = item.get("title", "")
                        url = item.get("url", "")
                        snippet = item.get("content", "") or item.get("snippet", "")
                        if title and url:
                            lines.append(f"- {title}\\n  {url}\\n  {snippet[:100]}")
                    if lines:
                        return json.dumps({"engine": eng_name, "query": query, "results": '\\n'.join(lines)[:1500]}, ensure_ascii=False)
                except Exception:
                    pass
                return None
            # DuckDuckGo：提取文本
            text = _extract_text(r.text)
            if text and len(text) > 50:
                return json.dumps({"engine": eng_name, "query": query, "results": text[:1500]}, ensure_ascii=False)
            return None

    for eng_name, eng_url, eng_params in engines:
        try:
            result = await _asyncio.wait_for(_try_one(eng_name, eng_url, eng_params), timeout=10.0)
            if result: return result
        except (_asyncio.TimeoutError, Exception):
            continue
    return json.dumps({"query": query, "results": "搜索超时：可能是网络不稳定（部分搜索引擎在国内无法访问），建议打开 VPN 后重试"}, ensure_ascii=False)


def _extract_text(html):
    """HTML → text with result extraction"""
    t = re.sub(r'<script[^>]*>.*?</script>', '', html, flags=re.DOTALL)
    t = re.sub(r'<style[^>]*>.*?</style>', '', t, flags=re.DOTALL)
    t = re.sub(r'<[^>]+>', ' ', t)
    t = re.sub(r'\s+', ' ', t).strip()
    results = []
    for m in re.finditer(r'<a[^>]*href="(https?://[^"]+)"[^>]*>([^<]{5,80})</a>', t):
        lt = re.sub(r'\s+', ' ', m.group(2)).strip()
        if lt and not any(s in lt.lower() for s in ['首页','下一页','登录','注册','广告','更多']):
            results.append(f"- {lt}\n  {m.group(1)}")
    return "\n".join(results[:8]) if results else t[:1500]
