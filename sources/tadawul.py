#!/usr/bin/env python3
"""
Tadawul/Argaam source — Saudi Exchange listed real estate companies and REITs.

Argaam (argaam.com) publishes detailed profiles of all TASI and Nomu-listed companies.
The sector landing pages return 404 in both EN and AR, so we use:
  1. A curated seed list of known RE/REIT company slugs (built from search + verification)
  2. A search-based discovery pass via web_engine.search() to catch new listings
  3. Per-company page scrape to extract structured data

Data returned: name, ticker, market (TASI/Nomu), type (developer/reit_fund),
               sector_code, city, description, source_url.
"""

import re
from typing import Callable

# ─── Config ──────────────────────────────────────────────────────────────────

ARGAAM_BASE = "https://www.argaam.com"

# Curated list of known Saudi listed RE companies on TASI and Nomu.
# Slug → (display_name, market, type)
# type: "developer" | "reit_fund" | "property_manager" | "real_estate"
_KNOWN_COMPANIES: dict[str, tuple[str, str, str]] = {
    # ── TASI: Real Estate Development & Management ──────────────────────────
    "dar-alarkan":          ("Dar Alarkan Real Estate Development Co.", "TASI", "developer"),
    "jabal-omar":           ("Jabal Omar Development Co.", "TASI", "developer"),
    "ardco":                ("Arriyadh Development Co.", "TASI", "developer"),
    "alakaria":             ("Saudi Real Estate Co.", "TASI", "real_estate"),
    "retal":                ("Retal Urban Development Co.", "TASI", "developer"),
    "banan":                ("Banan Real Estate Co.", "TASI", "real_estate"),
    "sumou":                ("Sumou Real Estate Co.", "TASI", "developer"),
    "alramz":               ("Alramz Real Estate Co.", "TASI", "developer"),
    "almajdiah":            ("Dar Al Majed Real Estate Co.", "TASI", "developer"),
    "reom":                 ("Economic Cities Real Estate Property Operation and Management Co.", "TASI", "property_manager"),
    "aman-real-estate":     ("Aman Development and Real Estate Investment Co.", "TASI", "developer"),
    "al-aqeeq":             ("Al Aqeeq Real Estate Development Co.", "TASI", "developer"),
    "awj-for-development-and-real-estate-investment": ("Awj for Development and Real Estate Investment Co.", "TASI", "developer"),
    "real-estate-smart":    ("Real Estate Smart Co.", "TASI", "real_estate"),
    "real-estate-alliance": ("Real Estate Alliance Co.", "TASI", "real_estate"),
    "house-of-developers-real-estate-development": ("House of Developers Real Estate Development Co.", "TASI", "developer"),
    "dar-al-arkan-real-estate": ("Dar Al Arkan Real Estate", "TASI", "developer"),
    "al-dar-al-arabia":     ("Al Dar Al Arabia for Architecture and Construction Co.", "TASI", "developer"),
    # ── TASI: REITs ─────────────────────────────────────────────────────────
    "riyad-reit":           ("Riyad REIT Fund", "TASI", "reit_fund"),
    "aljazira-reit":        ("AlJazira REIT Fund", "TASI", "reit_fund"),
    "jadwa-reit-alharamain":("Jadwa REIT Al Haramain Fund", "TASI", "reit_fund"),
    "taleem-reit":          ("Taleem REIT Fund", "TASI", "reit_fund"),
    "mulkia-reit":          ("Mulkia Gulf Real Estate REIT", "TASI", "reit_fund"),
    "al-aziziah-reit":      ("Al Aziziah REIT Fund", "TASI", "reit_fund"),
    "al-rajhi-reit":        ("Al Rajhi REIT Fund", "TASI", "reit_fund"),
    "alahli-reit-1":        ("AlAhli REIT 1 Fund", "TASI", "reit_fund"),
    "derayah-reit":         ("Derayah REIT Fund", "TASI", "reit_fund"),
    "alkhabeer-reit":       ("AlKhabeer REIT Fund", "TASI", "reit_fund"),
    "mefic-reit":           ("MEFIC REIT Fund", "TASI", "reit_fund"),
    "bonyan-reit":          ("Bonyan REIT Fund", "TASI", "reit_fund"),
    # ── Nomu (parallel market): Real Estate ─────────────────────────────────
    "view":                 ("View United Real Estate Development Co.", "Nomu", "developer"),
    "first-avenue":         ("First Avenue for Real Estate Development Co.", "Nomu", "developer"),
    "hamad-bin-saedan-real-estate": ("Hamad Mohammed Bin Saedan Real Estate Co.", "Nomu", "developer"),
    "inmar":                ("Inmar Co. for Real Estate Development and Investment", "Nomu", "developer"),
    "kinan":                ("Kinan International for Real Estate Development Co.", "Nomu", "developer"),
    "adeer":                ("Adeer Real Estate Co.", "Nomu", "real_estate"),
    "asas-makeen":          ("Asas Makeen Real Estate Development and Investment Co.", "Nomu", "developer"),
    "diyar-al-mashreq-real-estate-development": ("Diyar Al Mashreq Real Estate Development Co.", "Nomu", "developer"),
}

# Search queries for discovery pass (picks up new listings not yet in seed list)
_DISCOVERY_QUERIES = [
    'site:argaam.com/en/tadawul/tasi "real estate" company',
    'site:argaam.com/en/tadawul/tasi reit fund',
    'site:argaam.com/en/tadawul/nomu "real estate" development company',
]

# Regex to extract ticker + market from Argaam company page text
# Pattern: "Company Name (TICKER) TASI" or "Company Name (TICKER) NOMU"
_RE_TICKER = re.compile(
    r'\(([A-Z0-9 ]+)\)\s+(TASI|NOMU)',
    re.IGNORECASE,
)
# Pattern: stock code like "4300\n" at the start of the page
_RE_SECTOR_CODE = re.compile(r'\b(4[0-9]{3}|9[0-9]{3})\b')


def _parse_company_page(url: str, content: str, slug: str, market: str, default_type: str) -> dict | None:
    """
    Extract structured data from a scraped Argaam company overview page.
    Returns a normalised company dict or None if extraction fails.
    """
    if not content or len(content) < 200:
        return None

    lines = [l.strip() for l in content.splitlines() if l.strip()]
    text = "\n".join(lines)

    # Extract company name and ticker from pattern "Name (TICKER) TASI"
    name = ""
    ticker = ""
    market_parsed = market

    m = _RE_TICKER.search(text)
    if m:
        ticker = m.group(1).strip()
        market_parsed = m.group(2).upper()
        # Company name is the text before the ticker parenthesis on the same logical chunk
        # Look backwards for the company name line
        before = text[: m.start()].strip().rsplit("\n", 1)[-1].strip()
        # Remove noise like chart labels or image alt text
        if len(before) > 5 and not before.startswith("!"):
            name = before

    # Fallback: first non-image, non-navigation line that looks like a company name
    if not name:
        for line in lines:
            if (
                len(line) > 10
                and not line.startswith("!")
                and not line.startswith("[")
                and line[0].isupper()
                and "argaam" not in line.lower()
                and "sector" not in line.lower()
            ):
                name = line
                break

    # Extract sector/stock code
    sector_code = ""
    code_match = _RE_SECTOR_CODE.search(text)
    if code_match:
        sector_code = code_match.group(1)

    # Determine type: use default_type from seed list (reliable) and only
    # override if the company name / ticker itself clearly signals the type.
    # Do NOT infer from body text — every Argaam page has a sidebar listing
    # all sectors including REITs, which would corrupt developer classifications.
    company_type = default_type
    name_lower = name.lower()
    ticker_lower = ticker.lower()
    if "reit" in name_lower or "reit" in ticker_lower:
        company_type = "reit_fund"
    elif ("development" in name_lower or "developer" in name_lower) and default_type == "real_estate":
        company_type = "developer"

    # Best-effort city extraction — Argaam pages sometimes mention HQ city
    city = ""
    city_patterns = [
        r'\b(Riyadh|Jeddah|Makkah|Madinah|Dammam|Khobar|Dhahran|Jubail|Yanbu|Tabuk|Abha|Najran)\b',
    ]
    for pat in city_patterns:
        cm = re.search(pat, text, re.IGNORECASE)
        if cm:
            city = cm.group(1).title()
            break

    return {
        "name":         name,
        "ticker":       ticker,
        "market":       market_parsed,
        "sector_code":  sector_code,
        "type":         company_type,
        "sector":       "real_estate",
        "city":         city,
        "website":      f"https://www.argaam.com/en/tadawul/{market.lower()}/{slug}",
        "description":  f"Saudi listed {company_type.replace('_', ' ')} ({market_parsed}:{ticker or slug})",
        "source":       "tadawul_argaam",
        "source_url":   url,
    }


def _discover_new_slugs(search_fn: Callable) -> dict[str, tuple[str, str, str]]:
    """
    Use search to discover RE company slugs not yet in the seed list.
    Returns additional {slug: (name, market, type)} entries.
    """
    discovered: dict[str, tuple[str, str, str]] = {}
    seen = set(_KNOWN_COMPANIES.keys())

    for query in _DISCOVERY_QUERIES:
        try:
            results = search_fn(query, limit=20)
            for r in results:
                url = r.get("url", "")
                title = r.get("title", "")
                # Match pattern: /en/tadawul/(tasi|nomu)/SLUG
                m = re.search(
                    r'argaam\.com/en/tadawul/(tasi|nomu)/([a-z0-9][a-z0-9\-]+?)(?:/|$)',
                    url, re.IGNORECASE
                )
                if not m:
                    continue
                mkt = m.group(1).upper()
                slug = m.group(2).lower()

                # Skip sub-pages (subsidiaries, financial-report, etc.)
                if slug in ("subsidiaries", "profile", "financial-report",
                            "company-actions", "company-facts", "reit-properties",
                            "financial-statements", "ratios"):
                    continue

                if slug not in seen and slug not in discovered:
                    # Guess type from title
                    t_lower = title.lower()
                    if "reit" in t_lower or "fund" in t_lower:
                        ctype = "reit_fund"
                    elif "development" in t_lower or "developer" in t_lower:
                        ctype = "developer"
                    else:
                        ctype = "real_estate"
                    discovered[slug] = (title.split("|")[0].strip(), mkt, ctype)
        except Exception as e:
            print(f"  [TADAWUL] Discovery search failed: {e}")

    return discovered


def scrape_listed_companies(scrape_fn: Callable, search_fn: Callable | None = None) -> list[dict]:
    """
    Scrape Argaam for all listed Saudi RE companies and REITs.

    Args:
        scrape_fn:  web_engine.scrape(url) → str | None
        search_fn:  web_engine.search(query, limit) → list[dict]
                    Optional — if provided, runs a discovery pass to catch
                    companies not in the seed list.

    Returns:
        List of normalised company dicts.
    """
    # Build full slug catalogue: seed + discovered
    catalogue = dict(_KNOWN_COMPANIES)

    if search_fn is not None:
        print("  [TADAWUL] Running discovery pass...")
        new_slugs = _discover_new_slugs(search_fn)
        if new_slugs:
            print(f"  [TADAWUL] Discovery found {len(new_slugs)} new slugs")
            catalogue.update(new_slugs)

    companies: list[dict] = []

    for slug, (default_name, market, default_type) in catalogue.items():
        mkt_path = market.lower().replace("nomu", "nomu")
        url = f"{ARGAAM_BASE}/en/tadawul/{mkt_path}/{slug}"

        print(f"  [TADAWUL] Scraping: {slug} ({market})")
        content = scrape_fn(url)

        if content and len(content) > 300:
            parsed = _parse_company_page(url, content, slug, market, default_type)
            if parsed:
                # Fill name from seed list if page parse failed to extract one
                if not parsed["name"]:
                    parsed["name"] = default_name
                companies.append(parsed)
        else:
            # Page unavailable — use seed list data as fallback
            print(f"  [TADAWUL] Page unavailable for {slug}, using seed data")
            companies.append({
                "name":        default_name,
                "ticker":      "",
                "market":      market,
                "sector_code": "",
                "type":        default_type,
                "sector":      "real_estate",
                "city":        "",
                "website":     url,
                "description": f"Saudi listed {default_type.replace('_', ' ')} ({market})",
                "source":      "tadawul_argaam",
                "source_url":  url,
            })

    print(f"  [TADAWUL] Total companies: {len(companies)}")
    return companies
