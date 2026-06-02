import httpx
import re
import html
import logging
from urllib.parse import quote_plus, urlparse, parse_qs, unquote
from src import config
from src.utils.text import strip_html

logger = logging.getLogger(__name__)


def normalize_duckduckgo_url(url: str) -> str:
    url = html.unescape(url)
    if url.startswith("//"):
        url = "https:" + url
    if url.startswith("/"):
        url = "https://duckduckgo.com" + url

    parsed = urlparse(url)
    params = parse_qs(parsed.query)
    if "uddg" in params and params["uddg"]:
        return unquote(params["uddg"][0])
    return url


def extract_urls(text: str) -> list[str]:
    return re.findall(r"https?://[^\s<>)\"']+", text)


def should_use_web(text: str) -> bool:
    lowered = text.lower()
    triggers = (
        "в интернете", "интернет", "погугли", "загугли", "гугл", "google",
        "найди в сети", "посмотри в сети", "посмотри в интернете", "найди онлайн",
        "поищи", "поиск", "найди инфу", "найди информацию", "актуально", "свежие данные",
        "новости", "курс", "цена", "сайт", "ссылка",
        "расписание на завтра", "какое расписание", "что завтра по расписанию",
    )
    action_words = ("найди", "поищи", "посмотри", "проверь", "узнай", "загугли", "погугли")
    web_words = ("интернет", "гугл", "google", "сеть", "онлайн", "сайт", "ссылка")
    return any(trigger in lowered for trigger in triggers) or (
        any(action in lowered for action in action_words)
        and any(web_word in lowered for web_word in web_words)
    )


async def search_web(query: str, limit: int = config.WEB_SEARCH_RESULTS) -> list[dict[str, str]]:
    url = f"https://duckduckgo.com/html/?q={quote_plus(query)}"
    headers = {"User-Agent": "Mozilla/5.0"}
    results: list[dict[str, str]] = []

    try:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True, headers=headers) as client:
            resp = await client.get(url)
            resp.raise_for_status()
    except Exception as e:
        logger.error(f"Ошибка веб-поиска: {e}")
        return results

    pattern = re.compile(
        r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>.*?'
        r'<a[^>]+class="result__snippet"[^>]*>(.*?)</a>',
        flags=re.DOTALL,
    )
    for href, title, snippet in pattern.findall(resp.text):
        normalized_url = normalize_duckduckgo_url(href)
        results.append({
            "title": strip_html(title),
            "url": normalized_url,
            "snippet": strip_html(snippet),
        })
        if len(results) >= limit:
            break

    if not results:
        simple_pattern = re.compile(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', flags=re.DOTALL)
        for href, title in simple_pattern.findall(resp.text):
            results.append({
                "title": strip_html(title),
                "url": normalize_duckduckgo_url(href),
                "snippet": "",
            })
            if len(results) >= limit:
                break

    return results


async def fetch_page_text(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return ""

    headers = {"User-Agent": "Mozilla/5.0"}
    try:
        async with httpx.AsyncClient(timeout=25.0, follow_redirects=True, headers=headers) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            return strip_html(resp.text)[:config.WEB_PAGE_CHARS]
    except Exception as e:
        logger.error(f"Ошибка чтения страницы {url}: {e}")
        return ""


async def build_web_context(query: str) -> str:
    direct_urls = extract_urls(query)
    if direct_urls:
        chunks = []
        for index, url in enumerate(direct_urls[:config.WEB_SEARCH_RESULTS], 1):
            page_text = await fetch_page_text(url)
            chunks.append(f"[{index}] Прямая ссылка\nURL: {url}\nТекст страницы: {page_text}")
        return "\n\n".join(chunks)

    results = await search_web(query)
    if not results:
        return ""

    chunks = []
    for index, result in enumerate(results, 1):
        page_text = await fetch_page_text(result["url"]) if index <= 2 else ""
        chunks.append(
            f"[{index}] {result['title']}\n"
            f"URL: {result['url']}\n"
            f"Кратко: {result['snippet']}\n"
            f"Текст страницы: {page_text[:1200]}"
        )
    return "\n\n".join(chunks)
