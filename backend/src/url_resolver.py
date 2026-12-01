import asyncio
import base64
import ipaddress
import json
from typing import Dict, List, Optional
from urllib.parse import parse_qs, urljoin, urlparse
import httpx
from bs4 import BeautifulSoup

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def is_safe_public_http_url(url: str) -> bool:
    """外部公開されている http/https URL か判定し、ローカル・プライベートIP宛てを拒否する。"""
    try:
        parsed = urlparse(url)
    except Exception:
        return False

    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False

    host = parsed.hostname.lower()
    if host in ("localhost", "localhost.localdomain") or host.endswith((".local", ".internal")):
        return False

    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return False
    except ValueError:
        pass

    return True


def _is_google_host(host: str) -> bool:
    lower = host.lower()
    return lower == "google.com" or lower.endswith(".google.com") or lower.endswith(".google.co.jp")


def extract_google_query_url(url: str) -> Optional[str]:
    """google.com/url?q=... 等のクエリ形式URLから遷移先URLを取り出す。"""
    parsed = urlparse(url)
    if not parsed.hostname or not _is_google_host(parsed.hostname):
        return None
    if parsed.path != "/url":
        return None

    params = parse_qs(parsed.query)
    for key in ("q", "url"):
        values = params.get(key)
        if values and is_safe_public_http_url(values[0]):
            return values[0]
    return None


def decode_legacy_google_news_url(url: str) -> Optional[str]:
    """旧形式の Base64 埋め込み Google ニュースURLをオフラインでデコードする。"""
    parsed = urlparse(url)
    if parsed.hostname != "news.google.com" or "/articles/" not in parsed.path:
        return None

    token = parsed.path.split("/articles/")[-1].split("?")[0]
    if not token:
        return None

    try:
        padded = token + "=" * (-len(token) % 4)
        raw = base64.urlsafe_b64decode(padded)
    except Exception:
        return None

    if b"AU_yqL" in raw:
        return None

    for prefix in (b"\x08\x13\x22", b"\x08\x13\x1a"):
        idx = raw.find(prefix)
        if idx != -1 and idx + 4 < len(raw):
            length = raw[idx + 3]
            candidate = raw[idx + 4 : idx + 4 + length].decode("utf-8", errors="ignore")
            if is_safe_public_http_url(candidate):
                return candidate
    return None


async def _fetch_google_news_page(client: httpx.AsyncClient, url: str) -> Optional[str]:
    """Google ドメイン内のリダイレクトのみ許可して記事中間ページを取得する。"""
    current_url = url
    for _ in range(4):
        parsed = urlparse(current_url)
        if not parsed.hostname or not _is_google_host(parsed.hostname):
            return None

        response = await client.get(current_url, follow_redirects=False)
        if response.status_code in (301, 302, 303, 307, 308):
            location = response.headers.get("location")
            if not location:
                return None
            current_url = urljoin(current_url, location)
            continue

        if response.status_code == 200:
            return response.text
        return None

    return None


async def _resolve_google_news_article(client: httpx.AsyncClient, url: str) -> Optional[str]:
    """Google ニュースの中間トークンを batchexecute RPC で元記事URLへ展開する。"""
    html = await _fetch_google_news_page(client, url)
    if not html:
        return None

    soup = BeautifulSoup(html, "lxml")
    cwiz = soup.select_one("c-wiz[data-p]")
    if not cwiz:
        return None

    data_p = cwiz.get("data-p")
    if not isinstance(data_p, str):
        return None

    obj = json.loads(data_p.replace("%.@.", '["garturlreq",'))
    if len(obj) < 8:
        return None

    req_data = obj[:-6] + obj[-2:]
    payload = {
        "f.req": json.dumps([[["Fbv4je", json.dumps(req_data), "null", "generic"]]])
    }
    res = await client.post(
        "https://news.google.com/_/DotsSplashUi/data/batchexecute",
        headers={
            "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
            "Referer": "https://news.google.com/",
        },
        data=payload,
    )
    if res.status_code != 200:
        return None

    for line in res.text.splitlines():
        if "garturlres" not in line:
            continue
        outer = json.loads(line)
        inner = json.loads(outer[0][2])
        if len(inner) >= 2 and isinstance(inner[1], str) and is_safe_public_http_url(inner[1]):
            return inner[1]

    return None


def needs_resolution(url: str) -> bool:
    """展開対象の Google 系URLかどうかを返す。"""
    parsed = urlparse(url)
    if not parsed.hostname:
        return False
    if parsed.hostname == "news.google.com" and "/articles/" in parsed.path:
        return True
    return _is_google_host(parsed.hostname) and parsed.path == "/url"


async def resolve_urls_async(
    urls: List[str], concurrency: int = 3, delay: float = 0.3
) -> Dict[str, str]:
    """Google 系URLを元記事URLへ非同期展開し、成功分のマッピングを返す。"""
    targets = list(dict.fromkeys(u for u in urls if needs_resolution(u)))
    if not targets:
        return {}

    resolved: Dict[str, str] = {}
    remote_targets: List[str] = []

    for url in targets:
        direct = extract_google_query_url(url) or decode_legacy_google_news_url(url)
        if direct:
            resolved[url] = direct
        else:
            remote_targets.append(url)

    if not remote_targets:
        return resolved

    sem = asyncio.Semaphore(concurrency)
    headers = {"User-Agent": USER_AGENT}

    async with httpx.AsyncClient(headers=headers, timeout=10.0) as client:
        async def worker(target_url: str) -> None:
            async with sem:
                try:
                    dest = await _resolve_google_news_article(client, target_url)
                    if dest:
                        resolved[target_url] = dest
                except Exception as e:
                    print(f"URL展開エラー ({target_url}): {e}")
                await asyncio.sleep(delay)

        await asyncio.gather(*(worker(u) for u in remote_targets))

    return resolved
