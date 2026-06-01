from dataclasses import dataclass
from datetime import datetime, timezone as dt_timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
import json
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse
import re

from bs4 import BeautifulSoup
import requests


DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/125.0 Safari/537.36 EarningsMonitor/1.0"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


@dataclass(frozen=True)
class LinkCandidate:
    title: str
    url: str
    published_at: datetime | None = None
    source: str = "html"


def stable_hash(value):
    return sha256((value or "").encode("utf-8", errors="ignore")).hexdigest()


def fetch_html(url, timeout=5):
    response = requests.get(url, headers=DEFAULT_HEADERS, timeout=timeout)
    response.raise_for_status()
    return response.text


def fetch_dynamic_html(url, timeout_ms=8000):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(user_agent=DEFAULT_HEADERS["User-Agent"])
        page.goto(url, wait_until="networkidle", timeout=timeout_ms)
        html = page.content()
        browser.close()
        return html


def fetch_html_with_fallback(url, timeout=5):
    if has_spa_route_fragment(url):
        try:
            return fetch_dynamic_html(url)
        except Exception:
            pass

    try:
        html = fetch_html(url, timeout=timeout)
        if len(page_to_text(html)) > 200 or len(extract_links(url, html)) > 0:
            return html
    except Exception:
        html = ""
    try:
        return fetch_dynamic_html(url)
    except Exception:
        if html:
            return html
        raise


def extract_links(base_url, html):
    soup = BeautifulSoup(html or "", "lxml")
    links = []
    seen = set()

    for anchor in soup.find_all("a"):
        href = (anchor.get("href") or "").strip()
        resolved = canonicalize_url(base_url, href)
        if not resolved:
            continue
        title = normalize_space(anchor.get_text(" ", strip=True))
        if not title:
            title = normalize_space(anchor.get("aria-label") or anchor.get("title") or title_from_url(resolved))
        if resolved in seen:
            continue
        seen.add(resolved)
        links.append(
            LinkCandidate(
                title=title[:500],
                url=resolved,
                published_at=extract_context_date(anchor),
                source="html",
            )
        )

    for link in extract_json_ld_links(base_url, soup):
        if link.url in seen:
            continue
        seen.add(link.url)
        links.append(link)

    return links


def page_to_text(html):
    soup = BeautifulSoup(html or "", "lxml")

    for element in soup(["script", "style", "noscript", "svg", "nav", "footer"]):
        element.decompose()

    table_lines = []
    for table in soup.find_all("table"):
        for row in table.find_all("tr"):
            cells = [normalize_space(cell.get_text(" ", strip=True)) for cell in row.find_all(["th", "td"])]
            cells = [cell for cell in cells if cell]
            if cells:
                table_lines.append(" | ".join(cells))

    text = soup.get_text("\n", strip=True)
    lines = [normalize_space(line) for line in text.splitlines()]
    lines = [line for line in lines if line]
    return "\n".join(lines + table_lines)


def normalize_space(value):
    return re.sub(r"\s+", " ", (value or "")).strip()


TRACKING_QUERY_KEYS = {
    "fbclid",
    "gclid",
    "mc_cid",
    "mc_eid",
    "yclid",
}


def canonicalize_url(base_url, href):
    href = (href or "").strip()
    if not href or href.lower().startswith(("mailto:", "tel:", "javascript:")):
        return None
    if href.startswith("#") and not is_spa_route_fragment(href[1:]):
        return None

    resolved = urljoin(base_url, href)
    parsed = urlparse(resolved)
    if parsed.scheme not in {"http", "https"}:
        return None

    query = urlencode(
        [
            (key, value)
            for key, value in parse_qsl(parsed.query, keep_blank_values=True)
            if not key.lower().startswith("utm_") and key.lower() not in TRACKING_QUERY_KEYS
        ],
        doseq=True,
    )
    fragment = parsed.fragment if is_spa_route_fragment(parsed.fragment) else ""
    path = parsed.path or "/"
    return urlunparse(
        (
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            path,
            "",
            query,
            fragment,
        )
    )


def is_spa_route_fragment(fragment):
    fragment = (fragment or "").strip()
    return fragment.startswith(("/", "!/")) or fragment.startswith("?/")


def has_spa_route_fragment(url):
    return is_spa_route_fragment(urlparse(url).fragment)


def title_from_url(url):
    parsed = urlparse(url)
    path = parsed.path.strip("/").split("/")[-1] or parsed.netloc
    if has_spa_route_fragment(url):
        path = parsed.fragment.strip("/").split("/")[-1] or path
    return normalize_space(re.sub(r"[-_]+", " ", path))


def extract_context_date(anchor):
    for parent in [anchor, *anchor.parents]:
        if getattr(parent, "name", None) in {"article", "li", "tr", "section", "div", "body"}:
            date_value = extract_date_from_element(parent)
            if date_value:
                return date_value
        if getattr(parent, "name", None) == "body":
            break
    return None


def extract_date_from_element(element):
    for time_tag in element.find_all("time"):
        value = time_tag.get("datetime") or time_tag.get("content") or time_tag.get_text(" ", strip=True)
        parsed = parse_datetime(value)
        if parsed:
            return parsed

    for meta in element.find_all(["meta", "span"]):
        key = " ".join(
            [
                str(meta.get("itemprop") or ""),
                str(meta.get("property") or ""),
                str(meta.get("name") or ""),
                str(meta.get("class") or ""),
            ]
        ).lower()
        if not any(term in key for term in ["date", "published", "modified", "time"]):
            continue
        value = meta.get("content") or meta.get("datetime") or meta.get_text(" ", strip=True)
        parsed = parse_datetime(value)
        if parsed:
            return parsed
    return None


def extract_json_ld_links(base_url, soup):
    links = []
    for script in soup.find_all("script", attrs={"type": re.compile("ld\\+json", re.I)}):
        try:
            payload = json.loads(script.string or script.get_text() or "{}")
        except json.JSONDecodeError:
            continue
        for item in iter_json_ld_items(payload):
            link = json_ld_item_to_link(base_url, item)
            if link:
                links.append(link)
    return links


def iter_json_ld_items(payload):
    if isinstance(payload, list):
        for item in payload:
            yield from iter_json_ld_items(item)
    elif isinstance(payload, dict):
        yield payload
        graph = payload.get("@graph")
        if graph:
            yield from iter_json_ld_items(graph)
        elements = payload.get("itemListElement")
        if elements:
            yield from iter_json_ld_items(elements)
        nested = payload.get("item")
        if nested:
            yield from iter_json_ld_items(nested)


def json_ld_item_to_link(base_url, item):
    if not isinstance(item, dict):
        return None
    item_type = item.get("@type") or ""
    if isinstance(item_type, list):
        item_type = " ".join(item_type)
    item_type = str(item_type).lower()
    if item_type and not any(
        term in item_type
        for term in ["article", "newsarticle", "pressrelease", "blogposting", "creativework"]
    ):
        return None

    raw_url = item.get("url") or item.get("@id")
    if isinstance(raw_url, dict):
        raw_url = raw_url.get("@id") or raw_url.get("url")
    url = canonicalize_url(base_url, raw_url)
    if not url:
        return None
    title = (
        item.get("headline")
        or item.get("name")
        or item.get("title")
        or title_from_url(url)
    )
    published_at = parse_datetime(
        item.get("datePublished")
        or item.get("dateCreated")
        or item.get("dateModified")
    )
    return LinkCandidate(
        title=normalize_space(str(title))[:500],
        url=url,
        published_at=published_at,
        source="json-ld",
    )


def parse_datetime(value):
    value = normalize_space(str(value or ""))
    if not value:
        return None
    candidates = [value]
    if value.endswith("Z"):
        candidates.append(f"{value[:-1]}+00:00")

    for candidate in candidates:
        try:
            parsed = datetime.fromisoformat(candidate)
            return ensure_aware_utc(parsed)
        except ValueError:
            pass

    for fmt in ["%B %d, %Y", "%b %d, %Y", "%Y-%m-%d", "%m/%d/%Y"]:
        try:
            return ensure_aware_utc(datetime.strptime(value, fmt))
        except ValueError:
            pass

    try:
        return ensure_aware_utc(parsedate_to_datetime(value))
    except (TypeError, ValueError, IndexError):
        return None


def ensure_aware_utc(value):
    if value.tzinfo is None:
        value = value.replace(tzinfo=dt_timezone.utc)
    return value.astimezone(dt_timezone.utc)


def discover_feed_urls(base_url, html):
    soup = BeautifulSoup(html or "", "lxml")
    urls = []
    for tag in soup.find_all("link"):
        rel = " ".join(tag.get("rel") or []).lower()
        type_value = (tag.get("type") or "").lower()
        if "alternate" not in rel:
            continue
        if not any(term in type_value for term in ["rss", "atom", "xml"]):
            continue
        url = canonicalize_url(base_url, tag.get("href"))
        if url:
            urls.append(url)
    return list(dict.fromkeys(urls))


def fetch_optional_url(url, timeout=4):
    try:
        return fetch_html(url, timeout=timeout)
    except Exception:
        return ""


def extract_feed_links(base_url, xml):
    soup = BeautifulSoup(xml or "", "xml")
    links = []

    for item in soup.find_all("item"):
        raw_url = item.find("link")
        raw_url = raw_url.get_text(" ", strip=True) if raw_url else ""
        if not raw_url:
            guid = item.find("guid")
            if guid and str(guid.get("isPermaLink", "")).lower() != "false":
                raw_url = guid.get_text(" ", strip=True)
        url = canonicalize_url(base_url, raw_url)
        if not url:
            continue
        title = item.find("title")
        published_at = parse_datetime(
            (item.find("pubDate") or item.find("published") or item.find("updated") or "").get_text(
                " ", strip=True
            )
            if (item.find("pubDate") or item.find("published") or item.find("updated"))
            else ""
        )
        links.append(
            LinkCandidate(
                title=normalize_space(title.get_text(" ", strip=True) if title else title_from_url(url))[:500],
                url=url,
                published_at=published_at,
                source="feed",
            )
        )

    for entry in soup.find_all("entry"):
        link_tag = entry.find("link", href=True) or entry.find("link")
        raw_url = link_tag.get("href") if link_tag and link_tag.has_attr("href") else ""
        if not raw_url and link_tag:
            raw_url = link_tag.get_text(" ", strip=True)
        url = canonicalize_url(base_url, raw_url)
        if not url:
            continue
        title = entry.find("title")
        date_tag = entry.find("published") or entry.find("updated")
        links.append(
            LinkCandidate(
                title=normalize_space(title.get_text(" ", strip=True) if title else title_from_url(url))[:500],
                url=url,
                published_at=parse_datetime(date_tag.get_text(" ", strip=True) if date_tag else ""),
                source="feed",
            )
        )

    return links


def discover_sitemap_urls(listing_url):
    parsed = urlparse(listing_url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    urls = []
    robots = fetch_optional_url(f"{origin}/robots.txt", timeout=3)
    for line in robots.splitlines():
        if line.lower().startswith("sitemap:"):
            url = canonicalize_url(origin, line.split(":", 1)[1].strip())
            if url:
                urls.append(url)
    urls.extend(
        [
            f"{origin}/sitemap.xml",
            f"{origin}/sitemap_index.xml",
            f"{origin}/news-sitemap.xml",
        ]
    )
    return list(dict.fromkeys(urls))


SITEMAP_URL_HINT_RE = re.compile(
    r"(news|press|release|article|investor|earnings|results|financial|pr)", re.I
)


def extract_sitemap_links(base_url, xml, limit=100):
    soup = BeautifulSoup(xml or "", "xml")
    links = []
    url_nodes = soup.find_all("url")
    for node in url_nodes:
        loc = node.find("loc")
        url = canonicalize_url(base_url, loc.get_text(" ", strip=True) if loc else "")
        if not url or not SITEMAP_URL_HINT_RE.search(url):
            continue
        lastmod = node.find("lastmod")
        links.append(
            LinkCandidate(
                title=title_from_url(url)[:500],
                url=url,
                published_at=parse_datetime(lastmod.get_text(" ", strip=True) if lastmod else ""),
                source="sitemap",
            )
        )
        if len(links) >= limit:
            break
    return links


def merge_link_candidates(*groups):
    merged = []
    seen = set()
    for group in groups:
        for link in group:
            if link.url in seen:
                continue
            seen.add(link.url)
            merged.append(link)
    return merged


def is_local_aether_url(url):
    parsed = urlparse(url)
    return parsed.hostname in {"localhost", "127.0.0.1", "::1"} and parsed.port == 5100


def local_aether_api_url(url):
    if not is_local_aether_url(url):
        return None
    hostname = urlparse(url).hostname or "localhost"
    if hostname == "127.0.0.1":
        api_host = "127.0.0.1"
    else:
        api_host = "localhost"
    return f"http://{api_host}:8080/api/blog-posts/"


def category_from_aether_url(url):
    fragment = urlparse(url).fragment or ""
    query = urlparse(fragment).query
    for key, value in parse_qsl(query, keep_blank_values=True):
        if key == "category" and value:
            return value
    return None


def aether_post_id_from_url(url):
    fragment = urlparse(url).fragment or ""
    match = re.search(r"(?:^|/)post/([^/?#]+)", fragment)
    return match.group(1) if match else None


def fetch_local_aether_posts(url):
    api_url = local_aether_api_url(url)
    if not api_url:
        return []
    try:
        response = requests.get(api_url, headers=DEFAULT_HEADERS, timeout=4)
        response.raise_for_status()
        payload = response.json()
    except Exception:
        return []
    return payload if isinstance(payload, list) else []


def local_aether_links(url):
    posts = fetch_local_aether_posts(url)
    category = category_from_aether_url(url)
    parsed = urlparse(url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    links = []
    for post in posts:
        if not isinstance(post, dict):
            continue
        post_id = str(post.get("id") or "").strip()
        if not post_id:
            continue
        post_category = str(post.get("category") or "").strip()
        if category and post_category != category:
            continue
        links.append(
            LinkCandidate(
                title=normalize_space(post.get("title") or title_from_url(post_id))[:500],
                url=f"{origin}/#/post/{post_id}",
                published_at=parse_datetime(post.get("date") or post.get("published_at")),
                source="local-aether-api",
            )
        )
    return links


def local_aether_release_text(url):
    post_id = aether_post_id_from_url(url)
    if not post_id:
        return None
    for post in fetch_local_aether_posts(url):
        if not isinstance(post, dict) or str(post.get("id")) != post_id:
            continue
        parts = [
            post.get("title"),
            f"Category: {post.get('category')}" if post.get("category") else "",
            f"Published: {post.get('date')}" if post.get("date") else "",
            post.get("excerpt"),
            post.get("content"),
        ]
        return "\n".join(normalize_space(part) for part in parts if normalize_space(part))
    return None


def fetch_listing(url, include_debug=False):
    html = fetch_html_with_fallback(url, timeout=5)
    html_links = extract_links(url, html)
    api_links = local_aether_links(url)
    feed_links = []
    for feed_url in discover_feed_urls(url, html)[:3]:
        feed_links.extend(extract_feed_links(feed_url, fetch_optional_url(feed_url)))
    sitemap_links = []
    if len(html_links) + len(feed_links) < 5:
        for sitemap_url in discover_sitemap_urls(url)[:3]:
            sitemap_links.extend(extract_sitemap_links(sitemap_url, fetch_optional_url(sitemap_url)))
    links = merge_link_candidates(api_links, html_links, feed_links, sitemap_links)
    listing_hash = stable_hash(html)
    if include_debug:
        return links, listing_hash, page_to_text(html), len(html)
    return links, listing_hash


def fetch_release_text(url):
    local_text = local_aether_release_text(url)
    if local_text:
        return local_text, stable_hash(local_text)
    html = fetch_html_with_fallback(url, timeout=6)
    text = page_to_text(html)
    return text, stable_hash(text)
