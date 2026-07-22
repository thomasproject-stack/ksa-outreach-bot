"""
Eye of Riyadh — Real Estate Companies Directory Scraper.

Directory URL: https://www.eyeofriyadh.com/directory/category/14_real-estates-companies

Strategy:
  1. Use Playwright directly to collect all company detail-page URLs from the listing page.
     (web_engine.scrape() only returns extracted text and misses company links.)
  2. For each detail page, call scrape_fn(url) -> text and parse with parse_company_card().

HTML observations (April 2026):
  - Listing page: company cards are <div class="col-md-3 col-sm-3 col-xs-3"> with
    <a href="/directory/details/ID_slug"> links. All 72 entries are on a single page.
  - Detail page text layout (after nav noise):
      Company Name
      Listed in :
      Category > Subcategory
      [blank]
      City
      Phone (optional)
      email (optional)
      website (optional)
      [blank]
      Description paragraphs
      Contact Company Name   <- sentinel
"""

import re
import time
from typing import Callable

BASE_URL = "https://www.eyeofriyadh.com"
DIRECTORY_URL = "https://www.eyeofriyadh.com/directory/category/14_real-estates-companies"

# Known Saudi/GCC city names (lowercase for matching)
_KNOWN_CITIES = {
    "riyadh", "jeddah", "mecca", "makkah", "medina", "dammam",
    "khobar", "al khobar", "dhahran", "al ahsaa", "khamis mushait",
    "abha", "taif", "jubail", "yanbu", "tabuk", "hail", "buraydah",
    "najran", "al ula", "neom", "diriyah", "qassim", "online",
    "dubai", "abu dhabi", "sharjah", "doha", "kuwait", "kuwait city",
    "muscat", "bahrain", "manama", "ras al-khaimah",
}

# Company type keywords
_DEVELOPER_KW = [
    "development", "developer", "developing", "construction", "contracting",
    "build", "project", "urban", "housing",
]
_INVESTOR_KW = [
    "investment", "invest", "capital", "fund", "holding", "asset", "reit",
    "financing", "finance",
]
_BROKER_KW = [
    "brokerage", "broker", "agency", "agent", "marketing", "valuation",
    "property management", "leasing",
]


def _infer_type(category: str, description: str) -> str:
    """Infer company type from categories and description text.

    Returns one of: developer, investor, broker, mixed.
    """
    text = (category + " " + description).lower()

    is_dev = any(kw in text for kw in _DEVELOPER_KW)
    is_inv = any(kw in text for kw in _INVESTOR_KW)
    is_bro = any(kw in text for kw in _BROKER_KW)

    count = sum([is_dev, is_inv, is_bro])
    if count >= 2:
        return "mixed"
    if is_dev:
        return "developer"
    if is_inv:
        return "investor"
    if is_bro:
        return "broker"
    return "mixed"


def parse_company_card(html: str) -> dict:
    """Parse the text content of a company detail page (as returned by web_engine.scrape()).

    The ``html`` parameter name is kept for API compatibility but the function
    actually operates on the plain-text output of web_engine.scrape().

    Returns a dict with keys:
        name, city, type, sector, website, description, source, email, phone, categories
    Returns an empty dict {} if the page cannot be parsed.
    """
    if not html:
        return {}

    lines = [l.strip() for l in html.split("\n") if l.strip()]

    # Find "Listed in :" marker — this anchors all other fields
    listed_idx = next(
        (i for i, l in enumerate(lines) if "Listed in" in l),
        -1,
    )
    if listed_idx < 0:
        return {}

    # Company name: search backwards from "Listed in", skipping navigation noise
    name = ""
    _nav_noise = {"share", "directory", "whatsapp", "email", "linkedin",
                  "facebook", "x", "sponsored by"}
    for i in range(listed_idx - 1, max(0, listed_idx - 6), -1):
        candidate = lines[i]
        if len(candidate) > 3 and candidate.lower() not in _nav_noise:
            name = candidate
            break
    if not name:
        return {}

    # Categories: lines after "Listed in :" that contain ">"
    categories: list[str] = []
    i = listed_idx + 1
    while i < len(lines) and i < listed_idx + 10:
        if ">" in lines[i]:
            categories.append(lines[i].strip())
        i += 1

    sector_text = " ".join(categories).lower()

    # Determine the primary sector label
    sector = "real_estate"

    # After categories, scan for city / phone / email / website
    city = ""
    phone = ""
    email = ""
    website = ""

    scan_end = min(listed_idx + 25, len(lines))
    for j in range(listed_idx + 1, scan_end):
        line = lines[j]

        if not city and line.lower() in _KNOWN_CITIES:
            city = line
            continue

        if not email and "@" in line and "." in line and " " not in line:
            email = line
            continue

        # Phone: digits/spaces/+/- only, 7-20 chars (avoid catching website slugs)
        if not phone and re.match(r"^[\d\s\+\-\(\)]{7,20}$", line):
            phone = line.strip()
            continue

        # Website: contains dot, no spaces, no @, not a category separator
        if (not website and "." in line and " " not in line
                and "@" not in line and ">" not in line and len(line) > 4):
            website = line
            continue

    # Description: lines after website/contact fields, before "Contact <name>"
    contact_sentinel = f"Contact {name}".lower()
    desc_lines: list[str] = []
    in_desc = False
    for j in range(listed_idx + 1, min(listed_idx + 50, len(lines))):
        line = lines[j]
        if line.lower().startswith("contact ") and line.lower() in (contact_sentinel, f"contact {name.lower()}"):
            break
        # Start description after we've seen the website
        if website and line == website:
            in_desc = True
            continue
        # Also start if we've passed the short metadata block
        if not in_desc and j > listed_idx + 8:
            in_desc = True
        if in_desc and len(line) > 20:
            desc_lines.append(line)
        if len(desc_lines) >= 5:
            break

    description = " ".join(desc_lines)

    company_type = _infer_type(sector_text, description)

    return {
        "name": name,
        "city": city,
        "type": company_type,
        "sector": "real_estate",
        "website": website,
        "email": email,
        "phone": phone,
        "description": description[:600],
        "categories": categories,
        "source": "eyeofriyadh",
    }


def _collect_detail_urls() -> list[str]:
    """Use Playwright to collect all company detail URLs from the listing page.

    Returns a list of absolute URLs like:
      https://www.eyeofriyadh.com/directory/details/ID_slug
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("  [ERROR] Playwright not available — cannot collect detail URLs")
        return []

    urls: list[str] = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0.0.0 Safari/537.36"
                )
            )
            page.goto(DIRECTORY_URL, timeout=30000, wait_until="domcontentloaded")
            page.wait_for_timeout(3000)

            raw_hrefs: list[str] = page.evaluate(
                """
                () => {
                    const links = Array.from(
                        document.querySelectorAll('a[href*="/directory/details/"]')
                    );
                    return [...new Set(links.map(a => a.getAttribute('href')))];
                }
                """
            )
            browser.close()

        for href in raw_hrefs:
            if href.startswith("/"):
                urls.append(BASE_URL + href)
            elif href.startswith("http"):
                urls.append(href)

    except Exception as exc:
        print(f"  [ERROR] Playwright listing scrape failed: {exc}")

    return urls


def scrape_directory(scrape_fn: Callable[[str], str | None]) -> list[dict]:
    """Scrape all companies from the Eye of Riyadh real estate directory.

    Args:
        scrape_fn: Callable that takes a URL string and returns the page text
                   (e.g. web_engine.scrape).

    Returns:
        List of company dicts with keys:
          name, city, type, sector, website, email, phone, description, categories, source.
    """
    print(f"  [EyeOfRiyadh] Collecting company URLs from listing page...")
    detail_urls = _collect_detail_urls()
    print(f"  [EyeOfRiyadh] Found {len(detail_urls)} company URLs")

    if not detail_urls:
        print("  [EyeOfRiyadh] No URLs found — aborting")
        return []

    companies: list[dict] = []
    for idx, url in enumerate(detail_urls, start=1):
        print(f"  [EyeOfRiyadh] ({idx}/{len(detail_urls)}) {url}")
        try:
            text = scrape_fn(url)
            if not text:
                print(f"    [WARN] Empty response for {url}")
                continue

            company = parse_company_card(text)
            if not company:
                print(f"    [WARN] Could not parse {url}")
                continue

            company["source_url"] = url
            companies.append(company)

            # Polite delay between requests
            if idx < len(detail_urls):
                time.sleep(0.5)

        except Exception as exc:
            print(f"    [ERROR] {url}: {exc}")
            continue

    print(f"  [EyeOfRiyadh] Done — {len(companies)} companies scraped")
    return companies
