"""Read-only HTTP fetcher with structured JSON and readable HTML extraction."""
import asyncio
import ipaddress
import json
import re
import socket
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup


MAX_BYTES = 5 * 1024 * 1024
DEFAULT_MAX_CHARS = 30_000
MAX_MAX_CHARS = 60_000
MAX_REDIRECTS = 5
MAX_LINKS = 200
RESPONSE_MODES = {"auto", "html", "text", "json", "links"}
REQUEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": (
        "application/json,text/html,application/xhtml+xml,"
        "application/xml;q=0.9,text/plain;q=0.8,*/*;q=0.5"
    ),
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}


class WebFetchError(ValueError):
    """A user-facing failure from the public web fetcher."""


def _validated_url_shape(raw_url: str):
    value = str(raw_url or "").strip()
    if not value:
        raise WebFetchError("需要提供 URL")
    parsed = urlsplit(value)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        raise WebFetchError("仅支持 HTTP 或 HTTPS 公共网址")
    if parsed.username or parsed.password:
        raise WebFetchError("网址不能包含用户名或密码")
    try:
        port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    except ValueError as exc:
        raise WebFetchError("网址端口无效") from exc
    return value, parsed, port


async def _validate_public_url(raw_url: str) -> str:
    value, parsed, port = _validated_url_shape(raw_url)
    hostname = parsed.hostname.lower()
    try:
        literal = ipaddress.ip_address(hostname)
    except ValueError:
        literal = None

    if literal is not None:
        if not literal.is_global:
            raise WebFetchError("web_fetch 不允许访问内网、回环或保留地址")
        return value

    try:
        records = await asyncio.to_thread(
            socket.getaddrinfo,
            hostname,
            port,
            type=socket.SOCK_STREAM,
        )
    except OSError as exc:
        raise WebFetchError(f"域名解析失败：{hostname}") from exc

    addresses = {
        ipaddress.ip_address(record[4][0].split("%", 1)[0])
        for record in records
        if record[4]
    }
    if not addresses:
        raise WebFetchError(f"域名没有可用地址：{hostname}")
    if any(not address.is_global for address in addresses):
        raise WebFetchError("web_fetch 不允许访问内网、回环或保留地址")
    return value


def _decode_body(body: bytes, encoding: str | None) -> str:
    candidates = [encoding, "utf-8-sig", "utf-8", "gb18030"]
    for candidate in candidates:
        if not candidate:
            continue
        try:
            return body.decode(candidate)
        except (LookupError, UnicodeDecodeError):
            continue
    return body.decode("utf-8", errors="replace")


def _normalized_lines(text: str) -> str:
    lines = []
    for raw_line in str(text or "").replace("\r", "\n").split("\n"):
        line = re.sub(r"[ \t\u00a0]+", " ", raw_line).strip()
        if line:
            lines.append(line)
        elif lines and lines[-1] != "":
            lines.append("")
    return "\n".join(lines).strip()


def _meta_content(soup: BeautifulSoup, *keys: str) -> str:
    for key in keys:
        tag = soup.find("meta", attrs={"property": key}) or soup.find("meta", attrs={"name": key})
        if tag and tag.get("content"):
            return str(tag["content"]).strip()
    return ""


def _extract_links(soup: BeautifulSoup, base_url: str) -> list[dict]:
    links = []
    seen = set()
    for anchor in soup.find_all("a", href=True):
        href = str(anchor.get("href") or "").strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        absolute = urljoin(base_url, href).split("#", 1)[0]
        if not absolute.startswith(("http://", "https://")) or absolute in seen:
            continue
        label = re.sub(r"\s+", " ", anchor.get_text(" ", strip=True)).strip()
        seen.add(absolute)
        links.append({
            "title": label[:300] or absolute,
            "url": absolute,
        })
        if len(links) >= MAX_LINKS:
            break
    return links


def _extract_html(raw_html: str, final_url: str, max_chars: int) -> dict:
    soup = BeautifulSoup(raw_html, "html.parser")
    title = _meta_content(soup, "og:title", "twitter:title")
    if not title and soup.title:
        title = soup.title.get_text(" ", strip=True)
    description = _meta_content(
        soup,
        "og:description",
        "description",
        "twitter:description",
    )
    canonical_tag = soup.find("link", rel=lambda value: value and "canonical" in value)
    canonical = (
        urljoin(final_url, str(canonical_tag.get("href")))
        if canonical_tag and canonical_tag.get("href")
        else ""
    )
    published_at = _meta_content(
        soup,
        "article:published_time",
        "datePublished",
        "date",
    )
    links = _extract_links(soup, final_url)

    for tag in soup.select(
        "script,style,noscript,template,svg,canvas,form,"
        "nav,footer,[aria-hidden='true'],[hidden]"
    ):
        tag.decompose()
    container = soup.find("article") or soup.find("main") or soup.body or soup
    text = _normalized_lines(container.get_text("\n", strip=True))
    truncated = len(text) > max_chars
    return {
        "title": title[:500],
        "description": description[:1000],
        "canonical_url": canonical,
        "published_at": published_at[:120],
        "text": text[:max_chars],
        "links": links[:80],
        "truncated": truncated,
    }


async def validate_public_url(raw_url: str) -> str:
    """Public wrapper used by browser-assisted research."""
    return await _validate_public_url(raw_url)


def extract_html_document(raw_html: str, final_url: str, max_chars: int = 20_000) -> dict:
    """Public wrapper for extracting already-rendered HTML."""
    return _extract_html(raw_html, final_url, max_chars)


def _json_fits(value, max_chars: int) -> bool:
    try:
        return len(json.dumps(value, ensure_ascii=False, separators=(",", ":"))) <= max_chars
    except (TypeError, ValueError):
        return False


def _bounded_json(value, max_chars: int):
    if _json_fits(value, max_chars):
        return value, False
    if isinstance(value, list):
        output = []
        for item in value:
            candidate = [*output, item]
            if not _json_fits(candidate, max_chars - 40):
                break
            output.append(item)
        output.append({"_truncated": True, "_original_length": len(value)})
        return output, True
    if isinstance(value, dict):
        output = {}
        for key, item in value.items():
            candidate = {**output, key: item}
            if not _json_fits(candidate, max_chars - 80):
                break
            output[key] = item
        output["_truncated"] = True
        output["_original_keys"] = len(value)
        return output, True
    return str(value)[:max_chars], True


def _looks_like_json(text: str) -> bool:
    stripped = text.lstrip("\ufeff \t\r\n")
    return stripped.startswith(("{", "["))


async def fetch_web(
    url: str,
    *,
    response_mode: str = "auto",
    max_chars: int = DEFAULT_MAX_CHARS,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict:
    """Fetch one public URL without executing JavaScript or sending credentials."""
    mode = str(response_mode or "auto").strip().lower()
    if mode not in RESPONSE_MODES:
        raise WebFetchError("response_mode 必须是 auto、html、text、json 或 links")
    try:
        char_limit = int(max_chars)
    except (TypeError, ValueError) as exc:
        raise WebFetchError("max_chars 必须是整数") from exc
    char_limit = min(max(char_limit, 1000), MAX_MAX_CHARS)

    current_url = await _validate_public_url(url)
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(20.0, connect=10.0),
        follow_redirects=False,
        transport=transport,
        headers=REQUEST_HEADERS,
    ) as client:
        for redirect_index in range(MAX_REDIRECTS + 1):
            async with client.stream("GET", current_url) as response:
                if response.status_code in {301, 302, 303, 307, 308}:
                    location = response.headers.get("location", "")
                    if not location:
                        raise WebFetchError("网页重定向缺少目标地址")
                    if redirect_index >= MAX_REDIRECTS:
                        raise WebFetchError("网页重定向次数过多")
                    current_url = await _validate_public_url(urljoin(current_url, location))
                    continue

                content_type_header = response.headers.get("content-type", "")
                content_type = content_type_header.split(";", 1)[0].strip().lower()
                body = bytearray()
                body_truncated = False
                async for chunk in response.aiter_bytes():
                    remaining = MAX_BYTES - len(body)
                    if remaining <= 0:
                        body_truncated = True
                        break
                    body.extend(chunk[:remaining])
                    if len(chunk) > remaining:
                        body_truncated = True
                        break

                status = response.status_code
                final_url = str(response.url)
                charset = response.charset_encoding

            if status < 200 or status >= 300:
                raise WebFetchError(f"网页返回 HTTP {status}")
            raw_text = _decode_body(bytes(body), charset)
            is_json = (
                content_type in {"application/json", "application/ld+json"}
                or content_type.endswith("+json")
                or _looks_like_json(raw_text)
            )

            if mode == "json" and not is_json:
                raise WebFetchError(f"该地址返回的不是 JSON（{content_type or 'unknown'}）")

            if mode == "text":
                text = _normalized_lines(raw_text)
                return {
                    "status": status,
                    "url": str(url),
                    "final_url": final_url,
                    "content_type": content_type or "text/plain",
                    "response_mode": "text",
                    "text": text[:char_limit],
                    "truncated": bool(body_truncated or len(text) > char_limit),
                }

            if is_json:
                if mode in {"html", "links"}:
                    raise WebFetchError(f"该地址返回的不是 HTML（{content_type or 'application/json'}）")
                try:
                    parsed = json.loads(raw_text)
                except json.JSONDecodeError as exc:
                    if body_truncated:
                        raise WebFetchError("JSON 响应超过大小上限，无法完整解析") from exc
                    raise WebFetchError(f"JSON 解析失败：{exc.msg}（第 {exc.lineno} 行）") from exc
                data, data_truncated = _bounded_json(parsed, char_limit)
                return {
                    "status": status,
                    "url": str(url),
                    "final_url": final_url,
                    "content_type": content_type or "application/json",
                    "response_mode": "json",
                    "data": data,
                    "truncated": bool(body_truncated or data_truncated),
                }

            is_html = content_type in {"text/html", "application/xhtml+xml"} or bool(
                re.search(r"<(?:!doctype\s+html|html|head|body)\b", raw_text, re.I)
            )
            if mode == "links":
                if not is_html:
                    raise WebFetchError("该地址不是 HTML，无法提取页面链接")
                soup = BeautifulSoup(raw_text, "html.parser")
                return {
                    "status": status,
                    "url": str(url),
                    "final_url": final_url,
                    "content_type": content_type or "text/html",
                    "response_mode": "links",
                    "links": _extract_links(soup, final_url),
                    "truncated": body_truncated,
                }

            if is_html:
                extracted = _extract_html(raw_text, final_url, char_limit)
                return {
                    "status": status,
                    "url": str(url),
                    "final_url": final_url,
                    "content_type": content_type or "text/html",
                    "response_mode": "html" if mode in {"auto", "html"} else "text",
                    **extracted,
                    "truncated": bool(body_truncated or extracted["truncated"]),
                }

            if mode == "html":
                raise WebFetchError(f"该地址返回的不是 HTML（{content_type or 'unknown'}）")
            text = _normalized_lines(raw_text)
            return {
                "status": status,
                "url": str(url),
                "final_url": final_url,
                "content_type": content_type or "text/plain",
                "response_mode": "text",
                "text": text[:char_limit],
                "truncated": bool(body_truncated or len(text) > char_limit),
            }

    raise WebFetchError("网页请求未完成")
