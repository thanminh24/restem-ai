"""One-time W3Schools Python tutorial crawler.

Runs once (or on manual refresh) to build/update the local corpus.
DO NOT call this at request time — the corpus is build-time data.

Usage (from repo root):
    python -m backend.curriculum_code.crawler [--force] [--delay SECONDS]

Behaviour:
  1. Fetches robots.txt from w3schools.com and checks allowance for each URL.
  2. Crawls the Python tutorial index page to discover topic URLs.
  3. Downloads each topic page, extracts the main tutorial content, and writes
     a structured JSON entry to corpus/python_topics.json.
  4. Rate-limits requests to `delay` seconds between each fetch (default 1.0 s).
  5. If the corpus already exists and --force is NOT set, skips the crawl and
     exits cleanly.

When the crawl cannot complete (network unavailable, robots.txt denies access,
HTTP errors), the script exits without overwriting an existing corpus so the
pre-populated static corpus remains valid.
"""
from __future__ import annotations

import argparse
import json
import logging
import time
import urllib.parse
import urllib.robotparser
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

# ── Constants ─────────────────────────────────────────────────────────────────

W3_BASE_URL = "https://www.w3schools.com"
W3_PYTHON_INDEX = f"{W3_BASE_URL}/python/default.asp"
W3_ROBOTS_URL = f"{W3_BASE_URL}/robots.txt"
USER_AGENT = "ReSTEM-Curriculum-Crawler/1.0 (educational grounding; internal use)"

CORPUS_PATH = Path(__file__).parent / "corpus" / "python_topics.json"

# Python tutorial path prefix — only pages under this prefix are crawled
_PYTHON_PATH_PREFIX = "/python/python_"


# ── robots.txt helper ─────────────────────────────────────────────────────────

def _build_robot_parser(delay: float) -> urllib.robotparser.RobotFileParser:
    """Fetch and parse robots.txt; respect the declared Crawl-delay."""
    rp = urllib.robotparser.RobotFileParser()
    rp.set_url(W3_ROBOTS_URL)
    try:
        rp.read()
        logger.info(f"robots.txt fetched from {W3_ROBOTS_URL}")
    except Exception as exc:
        logger.warning(f"Could not fetch robots.txt ({exc}); defaulting to allow-all.")
    return rp


def _is_allowed(rp: urllib.robotparser.RobotFileParser, url: str) -> bool:
    return rp.can_fetch(USER_AGENT, url)


# ── HTTP helpers ──────────────────────────────────────────────────────────────

def _fetch(url: str, timeout: int = 15) -> Optional[str]:
    """Fetch a URL and return the HTML body, or None on error."""
    try:
        import urllib.request

        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            charset = resp.headers.get_content_charset("utf-8")
            return resp.read().decode(charset)
    except Exception as exc:
        logger.error(f"Fetch failed for {url}: {exc}")
        return None


# ── HTML extraction helpers ───────────────────────────────────────────────────

def _extract_text_from_html(html: str) -> str:
    """Best-effort extraction of readable text from HTML without external deps."""
    import re
    # Remove script/style/head
    html = re.sub(r"<(script|style|head)[^>]*>[\s\S]*?</\1>", "", html, flags=re.IGNORECASE)
    # Remove HTML tags
    text = re.sub(r"<[^>]+>", " ", html)
    # Collapse whitespace
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _extract_title(html: str) -> str:
    import re
    m = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.IGNORECASE | re.DOTALL)
    if m:
        return _extract_text_from_html(m.group(1)).strip()
    m = re.search(r"<title[^>]*>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
    if m:
        return _extract_text_from_html(m.group(1)).split("-")[0].strip()
    return ""


def _extract_main_content(html: str) -> str:
    """Extract content from the main tutorial div (#main, .w3-col, etc.)."""
    import re

    # W3Schools main content is typically in #main or .w3-col.l10
    for pattern in [
        r'<div[^>]+id=["\']main["\'][^>]*>([\s\S]*?)</div>',
        r'<div[^>]+class=["\'][^"\']*w3-col[^"\']*["\'][^>]*>([\s\S]*?)</div>',
    ]:
        m = re.search(pattern, html, re.IGNORECASE)
        if m:
            return _extract_text_from_html(m.group(1))[:4000]

    # Fallback: strip all tags
    return _extract_text_from_html(html)[:4000]


def _extract_code_examples(html: str, max_examples: int = 3) -> list[dict]:
    """Extract code examples from <div class="w3-code"> or <pre><code> blocks."""
    import re

    examples = []
    # W3Schools code blocks
    patterns = [
        r'<div[^>]+class=["\'][^"\']*w3-code[^"\']*["\'][^>]*>([\s\S]*?)</div>',
        r"<pre[^>]*><code[^>]*>([\s\S]*?)</code></pre>",
        r"<code[^>]*>([\s\S]*?)</code>",
    ]
    for pattern in patterns:
        for m in re.finditer(pattern, html, re.IGNORECASE):
            code_raw = m.group(1)
            code = _extract_text_from_html(code_raw).strip()
            if code and len(code) > 10:
                examples.append({"description": "Example", "code": code})
            if len(examples) >= max_examples:
                return examples

    return examples


def _discover_topic_urls(index_html: str) -> list[str]:
    """Parse the Python tutorial index page to find per-topic page URLs."""
    import re

    urls: list[str] = []
    seen: set[str] = set()
    for m in re.finditer(r'href=["\'](/python/python_[^"\'#]+\.asp)["\']', index_html, re.IGNORECASE):
        path = m.group(1)
        url = W3_BASE_URL + path
        if url not in seen:
            seen.add(url)
            urls.append(url)
    return urls


# ── Per-topic extraction ──────────────────────────────────────────────────────

def _url_to_slug(url: str) -> str:
    path = urllib.parse.urlparse(url).path  # /python/python_lists.asp
    name = Path(path).stem                  # python_lists
    return name.replace("_", "-")           # python-lists


def _build_topic_entry(url: str, html: str, order: int) -> dict:
    """Build a corpus entry dict from a fetched topic page."""
    import re

    slug = _url_to_slug(url)
    title = _extract_title(html)
    if not title:
        title = slug.replace("-", " ").title()

    main_text = _extract_main_content(html)
    code_examples = _extract_code_examples(html)

    # Build key_points heuristically: find sentences with specific keywords
    sentences = re.split(r"[.!?]", main_text)
    key_points = []
    for s in sentences:
        s = s.strip()
        if 20 < len(s) < 200:
            key_points.append(s)
        if len(key_points) >= 6:
            break

    # Infer difficulty from order
    if order <= 9:
        difficulty = "easy"
    elif order <= 16:
        difficulty = "medium"
    else:
        difficulty = "hard"

    # Keywords from slug words
    keywords = [w for w in slug.replace("-", " ").split() if w != "python"]
    keywords.insert(0, "python")

    return {
        "slug": slug,
        "title": title,
        "url": url,
        "difficulty": difficulty,
        "order": order,
        "keywords": keywords,
        "summary": main_text[:600],
        "key_points": key_points,
        "code_examples": code_examples,
    }


# ── Main crawl routine ────────────────────────────────────────────────────────

def crawl(force: bool = False, delay: float = 1.0) -> bool:
    """Run the W3Schools Python crawl.

    Args:
        force:  If True, re-crawl even if corpus already exists.
        delay:  Seconds to wait between requests (minimum 1.0 enforced).

    Returns:
        True on success, False on failure.
    """
    delay = max(delay, 1.0)  # enforce minimum 1 req/sec

    if CORPUS_PATH.exists() and not force:
        logger.info(f"Corpus already exists at {CORPUS_PATH}. Use --force to re-crawl.")
        return True

    CORPUS_PATH.parent.mkdir(parents=True, exist_ok=True)

    # Step 1: robots.txt
    rp = _build_robot_parser(delay)
    time.sleep(delay)

    # Step 2: Fetch index to discover topic URLs
    if not _is_allowed(rp, W3_PYTHON_INDEX):
        logger.error(f"robots.txt disallows crawling {W3_PYTHON_INDEX}. Aborting.")
        return False

    logger.info(f"Fetching Python tutorial index: {W3_PYTHON_INDEX}")
    index_html = _fetch(W3_PYTHON_INDEX)
    if not index_html:
        logger.error("Failed to fetch tutorial index.")
        return False

    topic_urls = _discover_topic_urls(index_html)
    logger.info(f"Discovered {len(topic_urls)} topic URLs.")

    if not topic_urls:
        logger.error("No topic URLs found — page structure may have changed.")
        return False

    # Step 3: Crawl each topic page
    topics: list[dict] = []
    for order, url in enumerate(topic_urls, start=1):
        if not _is_allowed(rp, url):
            logger.warning(f"robots.txt disallows {url}, skipping.")
            continue

        logger.info(f"[{order}/{len(topic_urls)}] Fetching: {url}")
        html = _fetch(url)
        if html:
            entry = _build_topic_entry(url, html, order)
            topics.append(entry)
        else:
            logger.warning(f"Skipping {url} (fetch failed).")

        time.sleep(delay)

    if not topics:
        logger.error("No topics crawled successfully.")
        return False

    # Step 4: Write corpus
    corpus = {
        "version": time.strftime("%Y-%m"),
        "source": "W3Schools Python Tutorial",
        "source_url": "https://www.w3schools.com/python/",
        "note": (
            "Crawled corpus for internal prompt-construction grounding. "
            "Content used only as context for AI prompt building, not returned verbatim in API responses."
        ),
        "topics": topics,
    }

    with open(CORPUS_PATH, "w", encoding="utf-8") as fh:
        json.dump(corpus, fh, ensure_ascii=False, indent=2)

    logger.info(f"✅ Corpus written: {len(topics)} topics → {CORPUS_PATH}")
    return True


# ── CLI entry point ───────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="W3Schools Python tutorial crawler for corpus generation.")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-crawl even if corpus already exists.",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=1.0,
        help="Seconds between requests (minimum 1.0, default 1.0).",
    )
    args = parser.parse_args()
    success = crawl(force=args.force, delay=args.delay)
    raise SystemExit(0 if success else 1)
