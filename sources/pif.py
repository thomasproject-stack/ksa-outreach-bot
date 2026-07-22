#!/usr/bin/env python3
"""
PIF (Public Investment Fund) portfolio — Saudi giga-projects and RE subsidiaries.

Strategy: hardcoded list as primary source (stable, well-known), with live scrape
of PIF's website as enrichment attempt for any new additions.
"""

import re


# ─── Hardcoded PIF RE Subsidiaries ────────────────────────────────────────────

PIF_COMPANIES = [
    {
        "name": "ROSHN",
        "city": "Riyadh",
        "type": "developer",
        "size_estimate": "mega",
        "website": "roshn.sa",
        "description": (
            "PIF's flagship national residential developer. Building integrated "
            "communities across Saudi Arabia with 400,000+ homes targeted. "
            "Projects: SEDRA (Riyadh), ALAROUS (Jeddah), WAREFA (Riyadh), ALFULWA."
        ),
    },
    {
        "name": "NEOM",
        "city": "Tabuk",
        "type": "developer",
        "size_estimate": "mega",
        "website": "neom.com",
        "description": (
            "USD 500bn+ futuristic city development on the Red Sea coast. "
            "Sub-projects: THE LINE, SINDALAH, AQABA, EPICON, MAGNA, HOSHAN, NEOM Bay."
        ),
    },
    {
        "name": "Red Sea Global",
        "city": "Tabuk",
        "type": "developer",
        "size_estimate": "mega",
        "website": "redseaglobal.com",
        "description": (
            "Luxury regenerative tourism destination on Saudi Arabia's Red Sea coast. "
            "Phase 1 operational: Shura Island. Includes The Red Sea and Amaala projects."
        ),
    },
    {
        "name": "Qiddiya Investment Company",
        "city": "Riyadh",
        "type": "developer",
        "size_estimate": "mega",
        "website": "qiddiya.com",
        "description": (
            "Entertainment, sports and arts destination 40km west of Riyadh. "
            "Features Six Flags theme park, motorsport track, stadiums. 367 km²."
        ),
    },
    {
        "name": "Diriyah Gate Development Authority",
        "city": "Riyadh",
        "type": "developer",
        "size_estimate": "mega",
        "website": "dgda.gov.sa",
        "description": (
            "Heritage, culture and tourism destination in historic Diriyah, birthplace "
            "of Saudi Arabia. Mixed-use development with luxury hotels, F&B, retail. "
            "USD 63.2bn investment."
        ),
    },
    {
        "name": "Jeddah Central Development Company",
        "city": "Jeddah",
        "type": "developer",
        "size_estimate": "mega",
        "website": "jeddahcentral.com",
        "description": (
            "5.7 km² waterfront redevelopment of the former Jeddah airport site. "
            "Includes opera house, sports stadium, aquarium, theme park, luxury hotels "
            "and 17,000 residential units."
        ),
    },
    {
        "name": "New Murabba Development Company",
        "city": "Riyadh",
        "type": "developer",
        "size_estimate": "mega",
        "website": "newmurabba.com",
        "description": (
            "Downtown Riyadh urban development anchored by The Mukaab — a 400m cube "
            "skyscraper. 19 km² mixed-use district with 104,000 residential units, "
            "retail, offices and cultural venues."
        ),
    },
    {
        "name": "Knowledge Economic City",
        "city": "Madinah",
        "type": "developer",
        "size_estimate": "large",
        "website": "madinahkec.com.sa",
        "description": (
            "Knowledge-based urban development near Madinah. Focuses on education, "
            "healthcare, R&D and technology industries. 4.8 km² master planned city."
        ),
    },
]


# ─── Live Scrape Attempt ───────────────────────────────────────────────────────

PIF_PORTFOLIO_URLS = [
    "https://www.pif.gov.sa/en/our-investments/portfolio-companies/",
    "https://www.pif.gov.sa/en/our-investments/",
    "https://www.pif.gov.sa/ar/our-investments/portfolio-companies/",
]

# Keywords that suggest a RE / development company in PIF portfolio pages
RE_KEYWORDS = [
    "real estate", "development", "developer", "housing", "urban",
    "city", "tourism", "giga", "project", "تطوير", "عقاري", "مدينة",
    "سياحة", "إسكان",
]


def _looks_like_re_company(text: str) -> bool:
    """Check if text snippet suggests a real estate company."""
    text_lower = text.lower()
    return any(kw in text_lower for kw in RE_KEYWORDS)


def _parse_pif_page(content: str) -> list[dict]:
    """
    Attempt to extract company names from PIF portfolio page content.
    Returns list of partial dicts to be merged with hardcoded data.
    """
    if not content or len(content) < 200:
        return []

    companies = []
    seen_names = {c["name"].lower() for c in PIF_COMPANIES}

    # Look for company name patterns in scraped text
    # PIF pages list companies with names followed by short descriptions
    lines = [line.strip() for line in content.split("\n") if line.strip()]

    for i, line in enumerate(lines):
        # Skip navigation, footers, short lines
        if len(line) < 4 or len(line) > 120:
            continue

        # Skip lines that are clearly navigation or metadata
        if any(skip in line.lower() for skip in [
            "home", "about", "contact", "privacy", "terms", "cookie",
            "©", "copyright", "menu", "search", "login", "sign"
        ]):
            continue

        # Check if surrounding context suggests RE
        context = " ".join(lines[max(0, i-2):min(len(lines), i+3)])
        if not _looks_like_re_company(context):
            continue

        # Check if this line looks like a company name (title case or Arabic)
        is_title_case = (
            re.match(r'^[A-Z][a-zA-Z\s&\-\.]+$', line) and
            len(line.split()) <= 6
        )
        has_arabic = bool(re.search(r'[\u0600-\u06FF]', line))
        has_re_keyword = _looks_like_re_company(line)

        if (is_title_case or has_arabic) and has_re_keyword:
            name_lower = line.lower()
            if name_lower not in seen_names:
                seen_names.add(name_lower)
                companies.append({
                    "name": line,
                    "city": "",
                    "type": "developer",
                    "size_estimate": "large",
                    "website": "",
                    "description": context[:200],
                    "source": "pif",
                    "sector": "real_estate",
                })

    return companies


def _format_company(raw: dict) -> dict:
    """Ensure all required fields present with defaults."""
    return {
        "name": raw.get("name", ""),
        "city": raw.get("city", ""),
        "type": raw.get("type", "developer"),
        "size_estimate": raw.get("size_estimate", "large"),
        "sector": "real_estate",
        "website": raw.get("website", ""),
        "source": "pif",
        "description": raw.get("description", ""),
    }


def scrape_pif(scrape_fn) -> list[dict]:
    """
    Return PIF RE subsidiaries. Uses hardcoded list as primary source,
    attempts live PIF website scrape for any additional companies.

    Args:
        scrape_fn: web_engine.scrape(url) -> str | None

    Returns:
        list of {name, city, type, size_estimate, sector, website, source, description}
    """
    # Start from hardcoded list (always reliable)
    companies = [_format_company(c) for c in PIF_COMPANIES]

    # Attempt live scrape for enrichment / new additions
    live_additions = []
    for url in PIF_PORTFOLIO_URLS:
        try:
            content = scrape_fn(url)
            if content and len(content) > 500:
                additions = _parse_pif_page(content)
                live_additions.extend(additions)
                if additions:
                    print(f"  [pif] Found {len(additions)} additional companies from live scrape")
                break  # Stop at first successful scrape
        except Exception as e:
            print(f"  [pif] Scrape failed for {url}: {e}")
            continue

    # Merge live additions (dedup against hardcoded)
    existing_names = {c["name"].lower() for c in companies}
    for company in live_additions:
        if company["name"].lower() not in existing_names:
            companies.append(company)
            existing_names.add(company["name"].lower())

    print(f"  [pif] Total: {len(companies)} companies ({len(PIF_COMPANIES)} hardcoded"
          f" + {len(companies) - len(PIF_COMPANIES)} from live scrape)")
    return companies
