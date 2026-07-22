#!/usr/bin/env python3
"""
Web Engine — Search (Serper) + Scrape (Playwright, Firecrawl fallback for PDFs).

Free-first fetch cascade: httpx for static pages, Playwright for JS-heavy pages,
and the Firecrawl CLI only as a last resort for PDFs.
"""

import json
import os
import re
import subprocess
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

# ─── Config ──────────────────────────────────────────────────────────────────

SERPER_API_KEY = os.environ.get("SERPER_API_KEY", "")
if not SERPER_API_KEY:
    env_path = Path(__file__).parent / ".env"
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            if line.startswith("SERPER_API_KEY="):
                SERPER_API_KEY = line.split("=", 1)[1].strip()

FIRECRAWL = os.environ.get("FIRECRAWL_CMD", "firecrawl")
WORKDIR = Path(__file__).parent / ".firecrawl"


# ─── Search (Serper) ─────────────────────────────────────────────────────────

def search(query: str, limit: int = 10) -> list[dict]:
    """Search via Serper (Google Search API). Returns [{url, title, description}]."""
    print(f"  Searching: {query}")

    if not SERPER_API_KEY:
        print("  [WARN] No SERPER_API_KEY — falling back to Firecrawl search")
        return _search_firecrawl(query, limit)

    try:
        r = httpx.post(
            "https://google.serper.dev/search",
            json={"q": query, "num": limit},
            headers={"X-API-KEY": SERPER_API_KEY},
            timeout=15,
        )
        r.raise_for_status()
        data = r.json()

        results = []
        for item in data.get("organic", []):
            results.append({
                "url": item.get("link", ""),
                "title": item.get("title", ""),
                "description": item.get("snippet", ""),
                "position": item.get("position", 0),
            })

        # Also extract knowledge graph if present
        kg = data.get("knowledgeGraph", {})
        if kg.get("website"):
            results.append({
                "url": kg["website"],
                "title": kg.get("title", ""),
                "description": kg.get("description", ""),
                "position": 0,
                "source": "knowledge_graph",
            })

        return results

    except Exception as e:
        print(f"  [ERROR] Serper search failed: {e}")
        return _search_firecrawl(query, limit)


def search_places(query: str) -> dict | None:
    """Search Google Places via Serper. Returns place info (address, rating, GPS)."""
    if not SERPER_API_KEY:
        return None

    try:
        r = httpx.post(
            "https://google.serper.dev/places",
            json={"q": query},
            headers={"X-API-KEY": SERPER_API_KEY},
            timeout=15,
        )
        r.raise_for_status()
        data = r.json()
        places = data.get("places", [])
        return places[0] if places else None
    except Exception:
        return None


def _search_firecrawl(query: str, limit: int) -> list[dict]:
    """Fallback: Firecrawl CLI search."""
    slug = re.sub(r'[^a-z0-9]+', '-', query.lower())[:50]
    out_file = str(WORKDIR / f"search-{slug}.json")
    cmd = [FIRECRAWL, "search", query, "--limit", str(limit), "--json"]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30,
                                encoding="utf-8", errors="replace")
        if Path(out_file).exists():
            content = Path(out_file).read_text(encoding="utf-8", errors="replace")
        else:
            content = result.stdout
        data = json.loads(content)
        return data.get("data", {}).get("web", [])
    except Exception:
        return []


# ─── Scrape (Playwright) ─────────────────────────────────────────────────────

def scrape(url: str, filename: str = "", timeout: int = 30000) -> str | None:
    """Scrape a URL and return text content.
    Strategy: httpx first (fast), Playwright if content is too short (JS-heavy), Firecrawl for PDFs.
    """
    url_lower = url.lower()

    # PDFs → Firecrawl (Playwright can't parse PDFs)
    if url_lower.endswith(".pdf") or "/brochure/" in url_lower:
        return _scrape_firecrawl(url, filename, timeout=90)

    print(f"  Scraping: {url}")

    # Try httpx first (fast, ~1-2s)
    content = _scrape_httpx(url, filename)
    if content and len(content) > 1000:
        return content

    # Fallback to Playwright for JS-heavy pages
    print(f"  [httpx too short, trying Playwright]: {url}")
    return _scrape_playwright(url, filename, timeout)


def scrape_parallel(urls_and_names: list[tuple[str, str]]) -> dict[str, str]:
    """Scrape multiple URLs. Returns {filename: content}.
    Uses httpx first (fast), Playwright only for JS-heavy pages that return too little content.
    """
    results = {}
    needs_playwright = []

    for url, filename in urls_and_names:
        if url.lower().endswith(".pdf") or "/brochure/" in url.lower():
            content = _scrape_firecrawl(url, filename, timeout=90)
            if content:
                results[filename] = content
            continue

        # Try httpx first (fast)
        content = _scrape_httpx(url, filename)
        if content and len(content) > 1000:
            results[filename] = content
        else:
            needs_playwright.append((url, filename))

    # Batch Playwright for pages that need JS rendering
    if needs_playwright:
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                for url, filename in needs_playwright:
                    print(f"  Scraping (Playwright): {url}")
                    try:
                        page = browser.new_page(
                            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
                        )
                        page.goto(url, timeout=20000, wait_until="domcontentloaded")
                        page.wait_for_timeout(2000)
                        content = _extract_page_content(page)
                        page.close()

                        if filename and content:
                            out_path = WORKDIR / filename
                            out_path.parent.mkdir(parents=True, exist_ok=True)
                            out_path.write_text(content, encoding="utf-8")
                        if content:
                            results[filename] = content
                    except Exception as e:
                        print(f"  [ERROR] Playwright {url}: {e}")
                browser.close()
        except Exception as e:
            print(f"  [ERROR] Playwright browser failed: {e}")

    return results


def _scrape_playwright(url: str, filename: str = "", timeout: int = 20000) -> str | None:
    """Playwright scrape for JS-heavy pages."""
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
            )
            page.goto(url, timeout=timeout, wait_until="domcontentloaded")
            page.wait_for_timeout(2000)
            content = _extract_page_content(page)
            browser.close()

        if filename and content:
            out_path = WORKDIR / filename
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(content, encoding="utf-8")

        return content
    except Exception as e:
        print(f"  [ERROR] Playwright failed: {e}")
        return None


def _extract_page_content(page) -> str:
    """Extract structured content from a Playwright page as markdown-like text."""
    # Try to get main content area first
    selectors = [
        "main", "article", "[role='main']",
        ".property-details", ".project-details", ".listing-content",
        "#content", ".content",
    ]

    text = ""
    for sel in selectors:
        try:
            el = page.query_selector(sel)
            if el:
                text = el.inner_text()
                if len(text) > 500:
                    break
        except Exception:
            continue

    # Fallback to full body
    if len(text) < 500:
        text = page.inner_text("body")

    # Extract links and images that might be useful
    links = []
    try:
        for a in page.query_selector_all("a[href]"):
            href = a.get_attribute("href") or ""
            label = a.inner_text().strip()[:100]
            if href and any(kw in href.lower() for kw in ["brochure", "pdf", "floor", "plan", "download"]):
                links.append(f"[{label}]({href})")
    except Exception:
        pass

    # Extract image alt texts (often contain project info on PF/Bayut)
    alts = []
    try:
        for img in page.query_selector_all("img[alt]"):
            alt = img.get_attribute("alt") or ""
            if len(alt) > 10:
                alts.append(alt)
    except Exception:
        pass

    # Combine into markdown-like output
    output_parts = []
    if alts:
        output_parts.append("\n".join(f"![{a}]" for a in alts[:10]))
    output_parts.append(text)
    if links:
        output_parts.append("\n## Links\n" + "\n".join(links))

    return "\n\n".join(output_parts)


def _scrape_httpx(url: str, filename: str = "") -> str | None:
    """Simple HTTP scrape fallback for static pages."""
    try:
        r = httpx.get(url, timeout=20, follow_redirects=True,
                      headers={"User-Agent": "Mozilla/5.0 (compatible; ProspectBot/1.0)"})
        r.raise_for_status()

        from html.parser import HTMLParser

        class TextExtractor(HTMLParser):
            def __init__(self):
                super().__init__()
                self.text = []
                self.skip = False
            def handle_starttag(self, tag, attrs):
                if tag in ('script', 'style', 'nav', 'footer', 'header'):
                    self.skip = True
            def handle_endtag(self, tag):
                if tag in ('script', 'style', 'nav', 'footer', 'header'):
                    self.skip = False
            def handle_data(self, data):
                if not self.skip:
                    cleaned = data.strip()
                    if cleaned:
                        self.text.append(cleaned)

        extractor = TextExtractor()
        extractor.feed(r.text)
        content = "\n".join(extractor.text)

        if filename:
            out_path = WORKDIR / filename
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(content, encoding="utf-8")

        return content

    except Exception as e:
        print(f"  [ERROR] httpx scrape failed for {url}: {e}")
        return None


def _scrape_firecrawl(url: str, filename: str = "", timeout: int = 90) -> str | None:
    """Firecrawl CLI scrape — used for PDFs."""
    print(f"  Scraping (Firecrawl): {url}")
    out_file = str(WORKDIR / filename) if filename else None
    cmd = [FIRECRAWL, "scrape", url, "--only-main-content"]
    if out_file:
        cmd += ["-o", out_file]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                                encoding="utf-8", errors="replace")
        if out_file and Path(out_file).exists():
            return Path(out_file).read_text(encoding="utf-8", errors="replace")
        return result.stdout
    except subprocess.TimeoutExpired:
        print(f"  [TIMEOUT] Firecrawl scrape")
        return None
    except Exception as e:
        print(f"  [ERROR] Firecrawl scrape: {e}")
        return None
