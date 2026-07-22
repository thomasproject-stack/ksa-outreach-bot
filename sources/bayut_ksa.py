#!/usr/bin/env python3
"""
Bayut KSA Company Directory Scraper
Source: https://www.bayut.sa/en/companies/search/

Scrapes the Bayut Saudi Arabia agency directory.
Returns companies with name, city, type, sector, website, description, source.

Pagination: /en/companies/search/page-N/ (12 companies per page, ~2040 total)
"""

import re
from bs4 import BeautifulSoup

BASE_URL = "https://www.bayut.sa"
DIRECTORY_URL = "https://www.bayut.sa/en/companies/search/"

# Keywords used to classify company type
_TYPE_KEYWORDS = {
    "developer": ["developer", "development", "developments", "properties", "real estate development"],
    "broker": ["broker", "brokerage", "agency", "agencies", "real estate company",
               "real estate office", "real estate services", "estate office"],
    "consultant": ["consultant", "consulting", "advisory", "advisors", "advisor"],
    "property_manager": ["management", "property management", "asset management"],
    "valuation": ["valuation", "appraisal"],
    "investment": ["investment", "invest", "fund", "capital", "holding"],
}


def _infer_type(type_text: str) -> str:
    """
    Infer company type from name/description text.
    Returns one of: developer, broker, consultant, property_manager,
                    valuation, investment, or real_estate_company (default).
    """
    lower = type_text.lower()
    for type_name, keywords in _TYPE_KEYWORDS.items():
        if any(kw in lower for kw in keywords):
            return type_name
    return "real_estate_company"


def _extract_city(service_areas_text: str) -> str:
    """
    Extract the primary city from a service areas string.
    'Service Areas: Riyadh, Jeddah, ...' -> 'Riyadh'
    Returns empty string if not found.
    """
    if not service_areas_text:
        return ""
    # Strip the label prefix
    text = re.sub(r"^Service Areas?\s*:?\s*", "", service_areas_text, flags=re.IGNORECASE).strip()
    if not text:
        return ""
    # First city is the primary market
    first = text.split(";")[0].split(",")[0].strip()
    return first


def parse_company_card(html: str) -> dict:
    """
    Parse a single company card (article element HTML) into a company dict.

    Returns:
        {
            name: str,
            city: str,
            type: str,
            sector: str,
            website: str,       # Bayut profile URL (full)
            description: str,   # service areas summary
            source: "bayut_ksa"
        }
    """
    soup = BeautifulSoup(html, "html.parser")
    article = soup.find("article") or soup

    # Name
    name_el = article.find("span", {"aria-label": "Agency name"})
    name = name_el.get_text(strip=True) if name_el else ""

    # Profile URL -> website field
    link_el = article.find("a", {"aria-label": "Agency link"})
    profile_path = link_el.get("href", "") if link_el else ""
    website = BASE_URL + profile_path if profile_path else ""

    # Service areas -> used for city extraction + description
    areas_el = article.find("div", {"aria-label": "Service areas"})
    areas_text = ""
    if areas_el:
        # The label span says "Service Areas: " — get only the areas part
        label_span = areas_el.find("span")
        if label_span:
            label_span.extract()
        areas_text = areas_el.get_text(strip=True).rstrip(";")

    city = _extract_city(areas_text)

    # Property count (bonus context)
    props_el = article.find("div", {"aria-label": "Total properties"})
    props_text = ""
    if props_el:
        raw = props_el.get_text(strip=True)
        m = re.search(r"[\d,]+", raw)
        props_text = m.group(0) if m else ""

    # Type: infer from name
    company_type = _infer_type(name)

    # Description: service areas as a readable string + property count
    description_parts = []
    if areas_text:
        description_parts.append(f"Service areas: {areas_text}")
    if props_text:
        description_parts.append(f"{props_text} properties on Bayut KSA")
    description = " | ".join(description_parts)

    return {
        "name": name,
        "city": city,
        "type": company_type,
        "sector": "Real Estate",
        "website": website,
        "description": description,
        "source": "bayut_ksa",
    }


def scrape_directory(scrape_fn, max_pages: int = 0) -> list[dict]:
    """
    Scrape the Bayut KSA agency directory.

    Args:
        scrape_fn: callable(url) -> str|None  (from web_engine.scrape, kept for
                   interface compatibility but this scraper uses Playwright directly
                   since the site requires JS rendering and we need raw HTML for parsing)
        max_pages: cap on pages to fetch (0 = all pages). Default 0.

    Returns:
        list of company dicts (see parse_company_card for schema)
    """
    import math
    import time
    from playwright.sync_api import sync_playwright

    companies = []
    total_pages = 170  # safe default (~2040 agencies / 12 per page)
    # Restart browser every N pages to avoid session-based rate limiting
    BROWSER_RESTART_INTERVAL = 20
    # Delay between pages (seconds) — Bayut CDN blocks after ~20 rapid requests
    PAGE_DELAY = 2.0

    page_num = 1

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        pages_in_session = 0

        while page_num <= total_pages:
            if max_pages and page_num > max_pages:
                break

            # Restart browser session every BROWSER_RESTART_INTERVAL pages
            if pages_in_session >= BROWSER_RESTART_INTERVAL:
                browser.close()
                time.sleep(1)
                browser = playwright.chromium.launch(headless=True)
                pages_in_session = 0
                print(f"  [bayut_ksa] Browser restarted at page {page_num}")

            url = DIRECTORY_URL if page_num == 1 else f"{BASE_URL}/en/companies/search/page-{page_num}/"
            print(f"  [bayut_ksa] Page {page_num}: {url}")

            html = None
            for attempt in range(2):
                try:
                    pw_page = browser.new_page(
                        user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
                    )
                    pw_page.goto(url, timeout=30000, wait_until="domcontentloaded")
                    pw_page.wait_for_timeout(1500)
                    html = pw_page.content()
                    pw_page.close()
                    break
                except Exception as e:
                    print(f"  [bayut_ksa] Attempt {attempt + 1} failed for page {page_num}: {e}")
                    try:
                        pw_page.close()
                    except Exception:
                        pass
                    if attempt == 0:
                        time.sleep(2)

            if not html:
                print(f"  [bayut_ksa] Skipping page {page_num} after failures")
                page_num += 1
                continue

            soup = BeautifulSoup(html, "html.parser")
            articles = soup.find_all("article")
            pages_in_session += 1

            if not articles:
                print(f"  [bayut_ksa] No articles on page {page_num} — rate limited, waiting 15s then retrying")
                browser.close()
                time.sleep(15)
                browser = playwright.chromium.launch(headless=True)
                pages_in_session = 0

                # Retry once after waiting
                try:
                    pw_page = browser.new_page(
                        user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
                    )
                    pw_page.goto(url, timeout=30000, wait_until="domcontentloaded")
                    pw_page.wait_for_timeout(2000)
                    html = pw_page.content()
                    pw_page.close()
                    soup = BeautifulSoup(html, "html.parser")
                    articles = soup.find_all("article")
                except Exception as e:
                    print(f"  [bayut_ksa] Retry failed: {e}")

                if not articles:
                    print(f"  [bayut_ksa] Still no articles after retry — stopping at page {page_num}")
                    break

            page_companies = [parse_company_card(str(a)) for a in articles]
            companies.extend(page_companies)
            print(f"  [bayut_ksa] +{len(page_companies)} companies (total: {len(companies)})")

            # Detect total count from page 1 to set accurate page limit
            if page_num == 1:
                count_el = soup.find(string=lambda s: s and "Showing" in str(s) and "Agenc" in str(s))
                if count_el:
                    m = re.search(r"of\s+([\d,]+)\s+Agenc", str(count_el), re.IGNORECASE)
                    if m:
                        total = int(m.group(1).replace(",", ""))
                        total_pages = math.ceil(total / 12)
                        print(f"  [bayut_ksa] {total} agencies across {total_pages} pages")

            page_num += 1
            if PAGE_DELAY > 0:
                time.sleep(PAGE_DELAY)

        browser.close()

    return companies


def _parse_from_text(text: str) -> list[dict]:
    """
    Fallback: parse company info from plain text output (when HTML is unavailable).
    Extracts name + service areas from text blocks.
    """
    companies = []

    # Pattern: company name followed by "X Properties" then "Service Areas: ..."
    blocks = re.split(r"\n(?=\S)", text)
    for block in blocks:
        # Try to extract name (line before "X Properties")
        m_name = re.match(r"^(.+?)\n[\d,]+ Properties", block.strip())
        if not m_name:
            continue
        name = m_name.group(1).strip()
        if len(name) < 3 or len(name) > 120:
            continue

        # Extract service areas
        areas_match = re.search(r"Service Areas?:?\s*(.+?)(?:\n|$)", block, re.IGNORECASE)
        areas_text = areas_match.group(1).strip().rstrip(";") if areas_match else ""

        city = _extract_city("Service Areas: " + areas_text) if areas_text else ""
        company_type = _infer_type(name)

        description_parts = []
        if areas_text:
            description_parts.append(f"Service areas: {areas_text}")
        description = " | ".join(description_parts)

        companies.append({
            "name": name,
            "city": city,
            "type": company_type,
            "sector": "Real Estate",
            "website": "",
            "description": description,
            "source": "bayut_ksa",
        })

    return companies
