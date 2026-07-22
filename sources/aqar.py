#!/usr/bin/env python3
"""
Aqar.fm source — Saudi real estate portal professional advertisers.

Strategy: Aqar.fm is a JS-heavy SPA, direct scraping is unreliable.
Use Google search (via search_fn) to find company profile pages, then
optionally scrape individual pages for enrichment.
"""

import re
from urllib.parse import urlparse


# Known Saudi cities for normalization
SAUDI_CITIES = {
    "riyadh", "jeddah", "mecca", "medina", "dammam", "khobar", "dhahran",
    "jubail", "yanbu", "tabuk", "abha", "qassim", "buraydah", "hail",
    "taif", "najran", "jizan", "al khobar", "eastern province",
    "الرياض", "جدة", "مكة", "المدينة", "الدمام", "الخبر", "الظهران",
    "ينبع", "تبوك", "أبها", "القصيم", "بريدة", "حائل", "الطائف",
    "نجران", "جازان",
}

CITY_NORMALIZER = {
    "الرياض": "Riyadh",
    "جدة": "Jeddah",
    "مكة": "Mecca",
    "المدينة": "Medina",
    "الدمام": "Dammam",
    "الخبر": "Al Khobar",
    "الظهران": "Dhahran",
    "ينبع": "Yanbu",
    "تبوك": "Tabuk",
    "أبها": "Abha",
    "القصيم": "Qassim",
    "بريدة": "Buraydah",
    "حائل": "Hail",
    "الطائف": "Taif",
    "نجران": "Najran",
    "جازان": "Jizan",
}

# Search queries to find Aqar.fm company/developer pages
SEARCH_QUERIES = [
    'site:sa.aqar.fm شركة تطوير عقاري',
    'site:sa.aqar.fm مطور عقاري',
    'site:aqar.fm real estate developer saudi arabia',
    'aqar.fm شركة عقارية الرياض مطور',
    'site:sa.aqar.fm عقارات للبيع شركة',
    'aqar.fm real estate company riyadh jeddah',
    'site:sa.aqar.fm developer listings',
    'aqar.fm مطورون عقاريون السعودية',
]


def _normalize_city(text: str) -> str:
    """Extract and normalize city name from text."""
    if not text:
        return ""

    # Check Arabic city names
    for arabic, english in CITY_NORMALIZER.items():
        if arabic in text:
            return english

    # Check English city names (case-insensitive)
    text_lower = text.lower()
    for city in ["riyadh", "jeddah", "dammam", "khobar", "medina", "mecca",
                 "tabuk", "abha", "yanbu", "taif", "jubail", "hail"]:
        if city in text_lower:
            return city.title()

    return ""


def _extract_company_from_result(result: dict) -> dict | None:
    """
    Parse a search result into a company dict.
    result: {url, title, description}
    """
    url = result.get("url", "")
    title = result.get("title", "")
    description = result.get("description", "")

    # Only process Aqar.fm URLs
    if "aqar.fm" not in url.lower():
        return None

    # Skip non-company pages (individual listings, search pages)
    parsed = urlparse(url)
    path = parsed.path.lower()

    # Skip pure listing pages (numeric IDs at root level like /12345)
    if re.match(r'^/\d+/?$', path):
        return None

    # Extract company name from title
    # Aqar titles often: "Company Name - Real Estate Developer | تطبيق عقار"
    # or "Company Name - aqar.fm" or "Company Name | عقار"
    name = title

    # Strip trailing Aqar branding first
    for separator in [" - aqar", " | aqar", " - عقار", " | عقار",
                      " - sa.aqar", "| sa.aqar", " - تطبيق عقار", " | تطبيق عقار"]:
        if separator.lower() in name.lower():
            idx = name.lower().index(separator.lower())
            name = name[:idx].strip()
            break

    # Strip generic descriptors appended after dash/pipe
    # e.g. " - Real Estate Developer" or " - Developer"
    name = re.sub(
        r'\s*[-|]\s*(real estate developer|developer|broker|agency|وكيل عقاري|'
        r'real estate agent|مطور عقاري|شركة عقارية|للتطوير العقاري)\s*$',
        '', name, flags=re.IGNORECASE
    ).strip()

    # Clean up noise words
    noise_patterns = [
        r'\bfor sale\b', r'\bللبيع\b', r'\bللإيجار\b', r'\bfor rent\b',
        r'\blistings?\b', r'\bعقارات\b$',  # trailing only
    ]
    for pattern in noise_patterns:
        name = re.sub(pattern, '', name, flags=re.IGNORECASE).strip()

    name = name.strip(" -|،,")

    if not name or len(name) < 3:
        return None

    # Detect city from title + description
    combined_text = f"{title} {description}"
    city = _normalize_city(combined_text)

    # Detect company type from description
    company_type = "developer"
    desc_lower = description.lower()
    if any(kw in desc_lower for kw in ["broker", "وساطة", "وسيط", "agency", "وكالة"]):
        company_type = "broker"
    elif any(kw in desc_lower for kw in ["developer", "مطور", "تطوير", "شركة تطوير"]):
        company_type = "developer"

    # Extract website from URL (the Aqar.fm page itself is the reference)
    website = url

    return {
        "name": name,
        "city": city,
        "type": company_type,
        "sector": "real_estate",
        "website": website,
        "source": "aqar",
        "description": description[:300] if description else "",
    }


def _deduplicate(companies: list[dict]) -> list[dict]:
    """Deduplicate by normalized name."""
    seen = set()
    result = []
    for c in companies:
        key = re.sub(r'\s+', ' ', c["name"].lower().strip())
        if key not in seen:
            seen.add(key)
            result.append(c)
    return result


def scrape_advertisers(search_fn, scrape_fn) -> list[dict]:
    """
    Find Aqar.fm professional advertisers (developers + brokers) via Google search.

    Args:
        search_fn: web_engine.search(query, limit) -> list[dict]
        scrape_fn: web_engine.scrape(url) -> str | None (used for enrichment)

    Returns:
        list of {name, city, type, sector, website, source, description}
    """
    all_results = []

    for query in SEARCH_QUERIES:
        try:
            results = search_fn(query, limit=10)
            for result in results:
                company = _extract_company_from_result(result)
                if company:
                    all_results.append(company)
        except Exception as e:
            print(f"  [aqar] Search error for '{query}': {e}")
            continue

    # Deduplicate
    companies = _deduplicate(all_results)

    # Note: Aqar.fm blocks direct scraping with 403 (SPA behind auth/CDN).
    # Company names and context come exclusively from Google search snippets.
    # scrape_fn is accepted for API compatibility but not invoked here.
    enriched = companies

    print(f"  [aqar] Found {len(enriched)} companies")
    return enriched


