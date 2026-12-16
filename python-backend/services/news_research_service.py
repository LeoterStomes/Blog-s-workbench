"""Structured multi-source news research with deterministic evidence scoring."""
import asyncio
import copy
import hashlib
import inspect
import os
import re
import shutil
import subprocess
import tempfile
import time
from collections import deque
from datetime import datetime, timezone
from difflib import SequenceMatcher
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import httpx
from bs4 import BeautifulSoup

from services.runtime_api_config import current_api_runtime_config
from services.web_fetch_service import (
    WebFetchError,
    extract_html_document,
    fetch_web,
    validate_public_url,
)


SEARCH_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json,text/html;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}
TRACKING_PARAMS = {
    "fbclid", "gclid", "spm", "share_token", "share_source",
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
}
OFFICIAL_DOMAINS = {
    "gov.cn", "www.gov.cn", "news.cn", "xinhuanet.com",
    "people.com.cn", "cctv.com", "china.com.cn",
    "chinadaily.com.cn", "chinanews.com.cn", "cnr.cn",
    "un.org", "europa.eu", "whitehouse.gov", "state.gov",
}
MAJOR_MEDIA_DOMAINS = {
    "reuters.com", "apnews.com", "bbc.com", "bbc.co.uk",
    "bloomberg.com", "ft.com", "nytimes.com", "wsj.com",
    "caixin.com", "yicai.com", "thepaper.cn", "jiemian.com",
}
SOCIAL_DOMAINS = {
    "weibo.com", "x.com", "twitter.com", "zhihu.com",
    "douyin.com", "toutiao.com", "bilibili.com",
    "weixin.qq.com", "mp.weixin.qq.com", "qq.com",
}
MULTI_LEVEL_SUFFIXES = {
    "com.cn", "net.cn", "org.cn", "gov.cn", "edu.cn",
    "co.uk", "com.hk", "com.tw", "co.jp",
}
JS_SHELL_MARKERS = {
    "enable javascript", "javascript is disabled", "请启用 javascript",
    "请开启javascript", "verify you are human", "checking your browser",
    "正在验证", "安全验证", "访问过于频繁",
}
MAX_SEARCH_QUERIES = 3
MAX_CANDIDATES = 10
MAX_SOURCE_EXCERPT = 700
MAX_DYNAMIC_RENDERS = 3
MAX_SOURCES_PER_EVENT = 6
RESULT_CACHE_TTL_SECONDS = 300
RESULT_CACHE_MAX_ENTRIES = 64
MAX_RESEARCHES_PER_USER_10_MIN = 6
_result_cache: dict[str, tuple[float, dict]] = {}
_user_research_state: dict[int, dict] = {}
_research_state_lock = asyncio.Lock()


def _cache_key(topic: str, hours: int, limit: int, render_dynamic: bool) -> str:
    return "|".join((
        topic.strip().lower(),
        str(hours),
        str(limit),
        "render" if render_dynamic else "static",
    ))


def _get_cached_result(key: str) -> tuple[dict, float] | None:
    cached = _result_cache.get(key)
    if not cached:
        return None
    cached_at, result = cached
    age = time.monotonic() - cached_at
    if age > RESULT_CACHE_TTL_SECONDS:
        _result_cache.pop(key, None)
        return None
    output = copy.deepcopy(result)
    output["cached"] = True
    output["cache_age_seconds"] = round(age, 1)
    return output, age


def _store_cached_result(key: str, result: dict) -> None:
    now = time.monotonic()
    expired = [
        cache_key
        for cache_key, (cached_at, _) in _result_cache.items()
        if now - cached_at > RESULT_CACHE_TTL_SECONDS
    ]
    for cache_key in expired:
        _result_cache.pop(cache_key, None)
    if len(_result_cache) >= RESULT_CACHE_MAX_ENTRIES:
        oldest = min(_result_cache.items(), key=lambda item: item[1][0])[0]
        _result_cache.pop(oldest, None)
    stored = copy.deepcopy(result)
    stored["cached"] = False
    stored["cache_age_seconds"] = 0
    _result_cache[key] = (now, stored)


async def _acquire_user_research_slot(user_id: int | None) -> None:
    if user_id is None:
        return
    now = time.monotonic()
    async with _research_state_lock:
        state = _user_research_state.setdefault(user_id, {
            "active": 0,
            "timestamps": deque(),
        })
        while state["timestamps"] and now - state["timestamps"][0] > 600:
            state["timestamps"].popleft()
        if state["active"] >= 1:
            raise ValueError("当前账号已有一个新闻研究任务在运行，请等待完成")
        if len(state["timestamps"]) >= MAX_RESEARCHES_PER_USER_10_MIN:
            raise ValueError("新闻研究调用过于频繁，请稍后再试")
        state["active"] += 1
        state["timestamps"].append(now)


async def _release_user_research_slot(user_id: int | None) -> None:
    if user_id is None:
        return
    async with _research_state_lock:
        state = _user_research_state.get(user_id)
        if state:
            state["active"] = max(0, state["active"] - 1)


async def _notify_progress(callback, message: str) -> None:
    if callback is None:
        return
    try:
        result = callback(message)
        if inspect.isawaitable(result):
            await result
    except Exception:
        pass


def _hostname_matches(domain: str, candidates: set[str]) -> bool:
    return any(domain == item or domain.endswith(f".{item}") for item in candidates)


def _source_type(url: str) -> str:
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return "other"
    if _hostname_matches(host, OFFICIAL_DOMAINS):
        return "official"
    if _hostname_matches(host, MAJOR_MEDIA_DOMAINS):
        return "major_media"
    if _hostname_matches(host, SOCIAL_DOMAINS):
        return "social"
    return "other"


def _normalize_url(raw_url: str) -> str:
    value = str(raw_url or "").strip()
    if not value:
        return ""
    parsed = urlsplit(value)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        return ""
    host = parsed.hostname.lower()
    try:
        port = parsed.port
    except ValueError:
        return ""
    if port and not (
        (parsed.scheme.lower() == "https" and port == 443)
        or (parsed.scheme.lower() == "http" and port == 80)
    ):
        host = f"{host}:{port}"
    query = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if key.lower() not in TRACKING_PARAMS
    ]
    return urlunsplit((
        parsed.scheme.lower(),
        host,
        parsed.path or "/",
        urlencode(query),
        "",
    ))


def _domain(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower().removeprefix("www.")
    except ValueError:
        return ""


def _site_group(domain: str) -> str:
    value = str(domain or "").lower().removeprefix("www.")
    if (
        value == "sina.cn"
        or value.endswith(".sina.cn")
        or value == "sina.com.cn"
        or value.endswith(".sina.com.cn")
        or value == "weibo.com"
        or value.endswith(".weibo.com")
    ):
        return "sina.com.cn"
    if (
        value == "qq.com"
        or value.endswith(".qq.com")
        or value == "weixin.qq.com"
        or value.endswith(".weixin.qq.com")
    ):
        return "tencent.com"
    parts = [part for part in value.split(".") if part]
    if len(parts) >= 3 and ".".join(parts[-2:]) in MULTI_LEVEL_SUFFIXES:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:]) if len(parts) >= 2 else value


def _parse_datetime(value) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    normalized = text.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except ValueError:
        pass
    try:
        parsed = parsedate_to_datetime(text)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _clean_title(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:500]


def _clean_snippet(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:1000]


def _title_keywords(title: str) -> set[str]:
    compact = re.sub(r"[^\w\u4e00-\u9fff]+", "", title.lower())
    for generic in (
        "最新消息", "最新", "热点", "新闻", "报道", "快讯",
        "今日", "今天", "官方", "发布", "视频", "独家",
    ):
        compact = compact.replace(generic, "")
    latin = set(re.findall(r"[a-z0-9]{2,}", compact))
    chinese = "".join(re.findall(r"[\u4e00-\u9fff]", compact))
    bigrams = {
        chinese[index:index + 2]
        for index in range(max(0, len(chinese) - 1))
    }
    return latin | bigrams


def _title_similarity(left: str, right: str) -> float:
    left_key = re.sub(r"[^\w\u4e00-\u9fff]+", "", left.lower())
    right_key = re.sub(r"[^\w\u4e00-\u9fff]+", "", right.lower())
    if not left_key or not right_key:
        return 0.0
    if min(len(left_key), len(right_key)) >= 10 and (
        left_key in right_key or right_key in left_key
    ):
        return 0.9
    left_tokens = _title_keywords(left)
    right_tokens = _title_keywords(right)
    jaccard = (
        len(left_tokens & right_tokens) / len(left_tokens | right_tokens)
        if left_tokens and right_tokens
        else 0.0
    )
    sequence = SequenceMatcher(None, left_key, right_key).ratio()
    return max(jaccard, sequence)


def _query_variants(topic: str, hours: int) -> list[str]:
    base = re.sub(r"\s+", " ", str(topic or "")).strip()[:180]
    if hours <= 30:
        period = "今天"
    elif hours <= 24 * 8:
        period = "最近一周"
    else:
        period = "最近一个月"
    variants = [
        f"{base} {period}",
        f"{base} 最新 热点",
        f"{base} 官方 通报",
    ]
    result = []
    for query in variants:
        if query not in result:
            result.append(query)
    return result[:MAX_SEARCH_QUERIES]


def _search_recency(hours: int) -> str:
    if hours <= 30:
        return "day"
    if hours <= 24 * 8:
        return "week"
    return "month"


def _normalize_search_item(item: dict, provider: str, query: str, position: int) -> dict | None:
    url = _normalize_url(item.get("url") or item.get("link") or "")
    title = _clean_title(item.get("title") or item.get("name") or "")
    if not url or len(title) < 2:
        return None
    path = urlsplit(url).path or "/"
    compact_title = re.sub(r"\s+", "", title)
    if path == "/":
        return None
    if re.search(r"(首页|频道|新闻中心|官方网站|官网)$", compact_title) and path.count("/") <= 2:
        return None
    return {
        "title": title,
        "url": url,
        "snippet": _clean_snippet(
            item.get("content")
            or item.get("summary")
            or item.get("snippet")
            or item.get("description")
            or ""
        ),
        "published_at": str(
            item.get("published_at")
            or item.get("publishedDate")
            or item.get("date")
            or item.get("publish_time")
            or ""
        )[:120],
        "provider": provider,
        "query": query,
        "position": position,
        "domain": _domain(url),
        "site_group": _site_group(_domain(url)),
        "source_type": _source_type(url),
    }


async def _search_baidu(
    client: httpx.AsyncClient,
    query: str,
    api_key: str,
    hours: int,
) -> list[dict]:
    response = await client.post(
        "https://qianfan.baidubce.com/v2/ai_search/web_search",
        headers={
            **SEARCH_HEADERS,
            "Content-Type": "application/json",
            "X-Appbuilder-Authorization": f"Bearer {api_key}",
        },
        json={
            "messages": [{"content": query, "role": "user"}],
            "search_recency_filter": _search_recency(hours),
            "resource_type_filter": [{"type": "web", "top_k": 10}],
        },
    )
    if response.status_code != 200:
        raise RuntimeError(f"Baidu HTTP {response.status_code}")
    references = response.json().get("references") or []
    return [
        normalized
        for position, item in enumerate(references[:10], start=1)
        if (normalized := _normalize_search_item(item, "baidu", query, position))
    ]


async def _search_searxng(
    client: httpx.AsyncClient,
    query: str,
    hours: int,
) -> list[dict]:
    response = await client.get(
        "https://search.sapti.me/search",
        params={
            "q": query,
            "format": "json",
            "time_range": _search_recency(hours),
        },
    )
    if response.status_code != 200:
        raise RuntimeError(f"SearXNG HTTP {response.status_code}")
    results = response.json().get("results") or []
    return [
        normalized
        for position, item in enumerate(results[:10], start=1)
        if (normalized := _normalize_search_item(item, "searxng", query, position))
    ]


async def _search_duckduckgo(
    client: httpx.AsyncClient,
    query: str,
    hours: int,
) -> list[dict]:
    response = await client.get(
        "https://lite.duckduckgo.com/lite/",
        params={"q": query, "df": _search_recency(hours)},
    )
    if response.status_code != 200:
        raise RuntimeError(f"DuckDuckGo HTTP {response.status_code}")
    soup = BeautifulSoup(response.text, "html.parser")
    results = []
    for position, anchor in enumerate(soup.select("a.result-link"), start=1):
        href = str(anchor.get("href") or "").strip()
        if not href:
            continue
        row_text = anchor.find_parent("tr").get_text(" ", strip=True) if anchor.find_parent("tr") else ""
        normalized = _normalize_search_item({
            "title": anchor.get_text(" ", strip=True),
            "url": urljoin("https://lite.duckduckgo.com", href),
            "snippet": row_text,
        }, "duckduckgo", query, position)
        if normalized:
            results.append(normalized)
    return results[:10]


async def _discover_candidates(topic: str, hours: int) -> tuple[list[dict], list[str]]:
    config = current_api_runtime_config()
    queries = _query_variants(topic, hours)
    warnings = []
    batches = []
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(12.0, connect=8.0),
        follow_redirects=True,
        headers=SEARCH_HEADERS,
    ) as client:
        tasks = []
        for query in queries:
            if config.baidu_api_key:
                tasks.append(("baidu", query, _search_baidu(client, query, config.baidu_api_key, hours)))
            tasks.append(("searxng", query, _search_searxng(client, query, hours)))
            if not config.baidu_api_key:
                tasks.append(("duckduckgo", query, _search_duckduckgo(client, query, hours)))
        gathered = await asyncio.gather(
            *(task[2] for task in tasks),
            return_exceptions=True,
        )
    for (provider, query, _), result in zip(tasks, gathered):
        if isinstance(result, Exception):
            warnings.append(f"{provider} 搜索“{query}”失败：{result}")
        else:
            batches.extend(result)
    if not batches:
        warnings.append("所有搜索提供方都没有返回可用结果")
        return [], warnings

    deduplicated = {}
    for item in batches:
        existing = deduplicated.get(item["url"])
        if existing is None:
            deduplicated[item["url"]] = item
            continue
        if not existing.get("snippet") and item.get("snippet"):
            existing["snippet"] = item["snippet"]
        existing.setdefault("providers", [existing["provider"]])
        if item["provider"] not in existing["providers"]:
            existing["providers"].append(item["provider"])
        existing["position"] = min(existing["position"], item["position"])

    candidates = list(deduplicated.values())
    authority_weight = {"official": 0, "major_media": 1, "other": 2, "social": 3}
    candidates.sort(key=lambda item: (
        authority_weight.get(item["source_type"], 2),
        item["position"],
    ))
    return candidates[:MAX_CANDIDATES], warnings


def _find_browser_executable() -> str | None:
    configured = os.getenv("WORKBENCH_BROWSER_EXECUTABLE", "").strip()
    candidates = [
        configured,
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        shutil.which("google-chrome"),
        shutil.which("chromium"),
        shutil.which("microsoft-edge"),
    ]
    return next((path for path in candidates if path and Path(path).exists()), None)


async def _render_dynamic_page(url: str) -> dict:
    executable = _find_browser_executable()
    if not executable:
        raise WebFetchError("未找到可用于动态渲染的 Chrome 或 Edge")
    safe_url = await validate_public_url(url)
    with tempfile.TemporaryDirectory(prefix="ray-news-browser-") as user_data:
        command = [
            executable,
            "--headless=new",
            "--disable-gpu",
            "--disable-extensions",
            "--disable-sync",
            "--disable-background-networking",
            "--disable-component-update",
            "--no-first-run",
            "--no-default-browser-check",
            "--virtual-time-budget=6000",
            f"--user-data-dir={user_data}",
            "--window-size=1280,1800",
            "--dump-dom",
            safe_url,
        ]
        process = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        try:
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=25.0)
        except asyncio.TimeoutError:
            process.kill()
            await process.communicate()
            raise WebFetchError("动态页面渲染超时")
    if process.returncode != 0 or not stdout:
        detail = stderr.decode("utf-8", errors="ignore").strip()[:240]
        raise WebFetchError(f"动态页面渲染失败：{detail or '浏览器没有返回内容'}")
    html = stdout.decode("utf-8", errors="replace")
    extracted = extract_html_document(html, safe_url, max_chars=20_000)
    if len(extracted.get("text", "")) < 80:
        raise WebFetchError("动态页面仍未提取到足够正文")
    extracted["fetch_method"] = "headless_browser"
    return extracted


def _page_needs_browser(page: dict) -> bool:
    text = str(page.get("text") or "")
    title = str(page.get("title") or "").lower()
    if len(text) < 300:
        return True
    return any(marker in text.lower() for marker in JS_SHELL_MARKERS) or any(
        marker in title for marker in JS_SHELL_MARKERS
    )


async def _fetch_candidate(candidate: dict, render_dynamic: bool = False) -> dict:
    source = {
        **candidate,
        "fetched": False,
        "fetch_method": "web_fetch",
        "fetch_error": "",
        "needs_browser": False,
        "excerpt": "",
    }
    try:
        page = await fetch_web(candidate["url"], response_mode="auto", max_chars=12_000)
        text = str(page.get("text") or "")
        source.update({
            "fetched": bool(text or page.get("data")),
            "title": _clean_title(page.get("title") or candidate["title"]),
            "snippet": source["snippet"] or _clean_snippet(page.get("description") or ""),
            "published_at": source["published_at"] or str(page.get("published_at") or "")[:120],
            "excerpt": _clean_snippet(text)[:MAX_SOURCE_EXCERPT],
            "final_url": page.get("final_url") or candidate["url"],
            "page_mode": page.get("response_mode") or "",
        })
        source["needs_browser"] = (
            page.get("response_mode") == "html"
            and _page_needs_browser(page)
        )
        if source["needs_browser"]:
            source["fetched"] = False
        if render_dynamic and source["needs_browser"]:
            try:
                rendered = await _render_dynamic_page(candidate["url"])
                source.update({
                    "fetched": True,
                    "fetch_method": "headless_browser",
                    "title": _clean_title(rendered.get("title") or source["title"]),
                    "snippet": source["snippet"] or _clean_snippet(rendered.get("description") or ""),
                    "published_at": source["published_at"] or str(rendered.get("published_at") or "")[:120],
                    "excerpt": _clean_snippet(rendered.get("text") or "")[:MAX_SOURCE_EXCERPT],
                    "needs_browser": False,
                })
            except Exception as exc:
                source["fetch_error"] = str(exc)
    except Exception as exc:
        source["fetch_error"] = str(exc)
        source["needs_browser"] = True
    return source


def _cluster_sources(sources: list[dict]) -> list[list[dict]]:
    clusters = []
    for source in sources:
        target = None
        for cluster in clusters:
            if any(_title_similarity(source["title"], item["title"]) >= 0.62 for item in cluster):
                target = cluster
                break
        if target is None:
            clusters.append([source])
        else:
            target.append(source)
    return clusters


def _freshness_score(published_at: str, now: datetime) -> tuple[int, float | None]:
    parsed = _parse_datetime(published_at)
    if parsed is None:
        return 8, None
    age_hours = max(0.0, (now - parsed).total_seconds() / 3600)
    if age_hours <= 24:
        return 25, age_hours
    if age_hours <= 72:
        return 18, age_hours
    if age_hours <= 24 * 8:
        return 11, age_hours
    return 4, age_hours


def _score_event(sources: list[dict], now: datetime) -> dict:
    successful = [item for item in sources if item.get("fetched")]
    domains = {
        _site_group(item["domain"])
        for item in successful
        if item.get("domain")
    }
    providers = {
        provider
        for item in sources
        for provider in item.get("providers", [item.get("provider")])
        if provider
    }
    source_types = {item["source_type"] for item in successful}
    if "official" in source_types:
        authority = 20
        authority_reason = "包含政府或官方机构来源"
    elif "major_media" in source_types:
        authority = 12
        authority_reason = "包含主流媒体来源"
    elif "other" in source_types:
        authority = 5
        authority_reason = "仅有一般网页来源"
    else:
        authority = 0
        authority_reason = "暂无可核实正文"
    coverage = min(len(domains), 6) * 5
    freshness = max(
        (_freshness_score(item.get("published_at", ""), now)[0] for item in sources),
        default=8,
    )
    positions = [int(item.get("position") or 10) for item in sources]
    search_presence = max(0, 15 - min(min(positions, default=10), 10))
    diversity = min(len(providers), 3) * 3
    score = min(100, coverage + authority + freshness + search_presence + diversity)
    if successful:
        if "official" in source_types:
            evidence_status = "official_confirmed"
            confidence = 0.92
            evidence_reason = "至少一个官方来源可读取；仍需区分官方事实与后续解读"
        elif len(domains) >= 2:
            evidence_status = "corroborated"
            confidence = 0.78
            evidence_reason = "至少两个独立域名提供了可读内容"
        else:
            evidence_status = "single_source"
            confidence = 0.55
            evidence_reason = "目前只有一个可读来源，建议继续核验"
    elif any(item.get("needs_browser") for item in sources):
        evidence_status = "needs_browser"
        confidence = 0.25
        evidence_reason = "现有网页抓取没有获得正文，可能需要在内置浏览器中查看"
    else:
        evidence_status = "inaccessible"
        confidence = 0.15
        evidence_reason = "候选来源均未能读取"
    return {
        "hotness_score": score,
        "hotness_label": "高" if score >= 70 else "中" if score >= 45 else "低",
        "score_breakdown": {
            "coverage": coverage,
            "authority": authority,
            "authority_reason": authority_reason,
            "freshness": freshness,
            "search_presence": search_presence,
            "provider_diversity": diversity,
            "independent_domains": len(domains),
            "providers": sorted(providers),
        },
        "evidence": {
            "status": evidence_status,
            "confidence": confidence,
            "reason": evidence_reason,
            "readable_sources": len(successful),
        },
    }


def _public_source(source: dict) -> dict:
    return {
        "title": source["title"],
        "url": source["url"],
        "domain": source["domain"],
        "site_group": source.get("site_group") or _site_group(source["domain"]),
        "source_type": source["source_type"],
        "providers": source.get("providers", [source.get("provider", "")]),
        "published_at": source.get("published_at", ""),
        "fetched": bool(source.get("fetched")),
        "fetch_method": source.get("fetch_method", "web_fetch"),
        "needs_browser": bool(source.get("needs_browser")),
        "fetch_error": source.get("fetch_error", ""),
        "snippet": source.get("snippet", ""),
        "excerpt": source.get("excerpt", ""),
    }


def _assemble_events(sources: list[dict]) -> list[dict]:
    now = datetime.now(timezone.utc)
    events = []
    for cluster in _cluster_sources(sources):
        cluster.sort(key=lambda item: (
            {"official": 0, "major_media": 1, "other": 2, "social": 3}.get(item["source_type"], 2),
            item.get("position", 99),
        ))
        representative = next((item for item in cluster if item.get("fetched")), cluster[0])
        event_id = hashlib.sha1(
            representative["url"].encode("utf-8")
        ).hexdigest()[:12]
        score = _score_event(cluster, now)
        events.append({
            "event_id": event_id,
            "title": representative["title"],
            "summary": representative.get("snippet") or representative.get("excerpt", ""),
            "source_count": len(cluster),
            "independent_domains": score["score_breakdown"]["independent_domains"],
            "needs_browser": any(item.get("needs_browser") for item in cluster),
            **score,
            "sources": [
                _public_source(item)
                for item in cluster[:MAX_SOURCES_PER_EVENT]
            ],
        })
    events.sort(
        key=lambda event: (
            event["hotness_score"],
            event["evidence"]["confidence"],
            event["source_count"],
        ),
        reverse=True,
    )
    return events


async def _research_news_uncached(
    clean_topic: str,
    safe_hours: int,
    safe_limit: int,
    render_dynamic: bool,
    on_progress,
) -> dict:
    await _notify_progress(on_progress, "正在检索多个公开来源…")
    candidates, warnings = await _discover_candidates(clean_topic, safe_hours)
    if not candidates:
        await _notify_progress(on_progress, "搜索完成，但没有找到可用候选")
        return {
            "topic": clean_topic,
            "time_window_hours": safe_hours,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "events": [],
            "warnings": warnings,
            "method": {
                "hotness_score": "coverage + source authority + freshness + search presence + provider diversity",
                "evidence_levels": ["official_confirmed", "corroborated", "single_source", "needs_browser", "inaccessible"],
            },
        }

    await _notify_progress(
        on_progress,
        f"搜索完成，发现 {len(candidates)} 个候选来源，正在读取正文…",
    )
    semaphore = asyncio.Semaphore(6)
    fetch_counter = 0
    fetch_counter_lock = asyncio.Lock()

    async def fetch_one(candidate: dict) -> dict:
        nonlocal fetch_counter
        async with semaphore:
            async with fetch_counter_lock:
                fetch_counter += 1
                current = fetch_counter
            await _notify_progress(
                on_progress,
                f"正在读取候选来源 {current}/{len(candidates)}…",
            )
            return await _fetch_candidate(candidate, render_dynamic)

    fetched = await asyncio.gather(*(fetch_one(candidate) for candidate in candidates))
    if render_dynamic:
        dynamic_sources = [
            source
            for source in fetched
            if source.get("needs_browser")
        ][:MAX_DYNAMIC_RENDERS]
        render_semaphore = asyncio.Semaphore(3)
        render_counter = 0
        render_counter_lock = asyncio.Lock()

        async def render_one(source: dict):
            nonlocal render_counter
            async with render_semaphore:
                try:
                    async with render_counter_lock:
                        render_counter += 1
                        current = render_counter
                    await _notify_progress(
                        on_progress,
                        f"正在渲染动态页面 {current}/{len(dynamic_sources)}…",
                    )
                    rendered = await _render_dynamic_page(source["url"])
                    source.update({
                        "fetched": True,
                        "fetch_method": "headless_browser",
                        "title": _clean_title(rendered.get("title") or source["title"]),
                        "snippet": source["snippet"] or _clean_snippet(rendered.get("description") or ""),
                        "published_at": source["published_at"] or str(rendered.get("published_at") or "")[:120],
                        "excerpt": _clean_snippet(rendered.get("text") or "")[:MAX_SOURCE_EXCERPT],
                        "needs_browser": False,
                        "fetch_error": "",
                    })
                except Exception as exc:
                    source["fetch_error"] = str(exc)

        await asyncio.gather(*(render_one(source) for source in dynamic_sources))
    await _notify_progress(on_progress, "正在聚合同一事件并计算热度与证据等级…")
    events = _assemble_events(fetched)
    result = {
        "topic": clean_topic,
        "time_window_hours": safe_hours,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "candidate_count": len(candidates),
        "events": events[:safe_limit],
        "warnings": warnings,
        "method": {
            "queries": _query_variants(clean_topic, safe_hours),
            "hotness_score": "coverage + source authority + freshness + search presence + provider diversity",
            "score_range": "0-100；这是相对研究排序，不等同于平台热搜指数",
            "evidence_levels": [
                "official_confirmed",
                "corroborated",
                "single_source",
                "needs_browser",
                "inaccessible",
            ],
        },
    }
    await _notify_progress(on_progress, "研究完成，正在整理可引用证据…")
    return result


async def research_news(
    topic: str,
    *,
    hours: int = 24,
    limit: int = 8,
    render_dynamic: bool = True,
    user_id: int | None = None,
    on_progress=None,
) -> dict:
    """Search, read, cluster, score, and layer evidence for a news topic."""
    clean_topic = re.sub(r"\s+", " ", str(topic or "")).strip()
    if not clean_topic:
        raise ValueError("需要提供新闻主题")
    if len(clean_topic) > 180:
        raise ValueError("新闻主题不能超过 180 个字符")
    safe_hours = min(max(int(hours), 1), 24 * 31)
    safe_limit = min(max(int(limit), 1), 12)
    cache_key = _cache_key(clean_topic, safe_hours, safe_limit, render_dynamic)
    cached = _get_cached_result(cache_key)
    if cached is not None:
        result, age = cached
        await _notify_progress(on_progress, f"命中 {round(age)} 秒前的新闻研究缓存…")
        return result

    await _acquire_user_research_slot(user_id)
    try:
        result = await _research_news_uncached(
            clean_topic,
            safe_hours,
            safe_limit,
            render_dynamic,
            on_progress,
        )
        result["cached"] = False
        result["cache_age_seconds"] = 0
        _store_cached_result(cache_key, result)
        return result
    finally:
        await _release_user_research_slot(user_id)
