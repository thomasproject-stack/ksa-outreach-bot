#!/usr/bin/env python3
"""
WATHQ source — Saudi Ministry of Commerce commercial registration API.
https://developer.wathq.sa

Queries Saudi commercial registrations for real estate companies.
Requires WATHQ_API_KEY in .env (apply at developer.wathq.sa).
"""

import os
from pathlib import Path

import httpx

# ─── Config ──────────────────────────────────────────────────────────────────

WATHQ_API_KEY = os.environ.get("WATHQ_API_KEY", "")
if not WATHQ_API_KEY:
    _env = Path(__file__).parent.parent / ".env"
    if _env.exists():
        for line in _env.read_text().splitlines():
            if line.startswith("WATHQ_API_KEY="):
                WATHQ_API_KEY = line.split("=", 1)[1].strip()

WATHQ_BASE_URL = "https://api.wathq.sa/v5"

# Arabic + English search terms covering all KSA real estate verticals
SEARCH_TERMS = [
    # Arabic
    "تطوير عقاري",       # Real estate development
    "مجمعات سكنية",      # Residential complexes
    "إدارة عقارات",      # Property management
    "صناديق عقارية",     # Real estate funds
    "وساطة عقارية",      # Real estate brokerage
    "مقاولات عامة",      # General contracting
    "استثمار عقاري",     # Real estate investment
    # English
    "real estate development",
    "property management",
    "real estate investment",
    "residential development",
    "construction development",
]

# Activity keywords that signal a real estate company
_DEVELOPER_KEYWORDS = [
    "development", "developer", "تطوير", "تطوير عقاري", "تشييد",
    "residential", "سكني", "مشاريع عقارية", "إنشاء",
]
_BROKER_KEYWORDS = [
    "brokerage", "broker", "وساطة", "سمسار", "وسيط", "تسويق عقاري",
]
_FUND_KEYWORDS = [
    "reit", "fund", "صندوق", "استثمار عقاري", "investment trust",
]
_PM_KEYWORDS = [
    "management", "إدارة", "property management", "إدارة عقارات",
    "تشغيل", "operation",
]
_CONTRACTOR_KEYWORDS = [
    "contracting", "contractor", "مقاولات", "إنشاء", "بناء", "construction",
]


# ─── Parsing ─────────────────────────────────────────────────────────────────

def _infer_type(activity: str) -> str:
    """Infer company type from CR main activity string."""
    if not activity:
        return "real_estate"

    text = activity.lower()

    if any(kw in text for kw in _FUND_KEYWORDS):
        return "reit_fund"
    if any(kw in text for kw in _DEVELOPER_KEYWORDS):
        return "developer"
    if any(kw in text for kw in _BROKER_KEYWORDS):
        return "broker"
    if any(kw in text for kw in _PM_KEYWORDS):
        return "property_manager"
    if any(kw in text for kw in _CONTRACTOR_KEYWORDS):
        return "contractor"

    return "real_estate"


def _estimate_size(capital: int | float | None) -> str:
    """Estimate company size from registered capital (SAR)."""
    if capital is None:
        return "unknown"
    capital = float(capital)
    if capital >= 500_000_000:
        return "large"        # 500M SAR+
    if capital >= 50_000_000:
        return "medium"       # 50M–500M SAR
    if capital >= 1_000_000:
        return "small"        # 1M–50M SAR
    return "micro"            # <1M SAR


def parse_cr_record(record: dict) -> dict:
    """
    Parse a WATHQ CR record into a normalised company dict.

    Expected record keys (WATHQ v5 schema):
      crNumber, crName, crNameEn, crMainActivity, location.city,
      capital, status.name, email, phone, website
    """
    activity = record.get("crMainActivity", "") or ""
    location = record.get("location") or {}
    city = location.get("city", "") if isinstance(location, dict) else ""
    status_obj = record.get("status") or {}
    status = status_obj.get("name", "") if isinstance(status_obj, dict) else str(status_obj)
    capital = record.get("capital")

    return {
        "name":          record.get("crNameEn") or record.get("crName", ""),
        "name_ar":       record.get("crName", ""),
        "cr_number":     record.get("crNumber", ""),
        "city":          city,
        "type":          _infer_type(activity),
        "sector":        "real_estate",
        "website":       record.get("website", ""),
        "email":         record.get("email", ""),
        "phone":         record.get("phone", ""),
        "size_estimate": _estimate_size(capital),
        "capital_sar":   capital,
        "status":        status,
        "description":   activity,
        "source":        "wathq",
    }


# ─── API Query ────────────────────────────────────────────────────────────────

def query_companies() -> list[dict]:
    """
    Query WATHQ API for real estate CR records.

    Returns a deduplicated list of parsed company dicts.
    Requires WATHQ_API_KEY — if missing, prints a warning and returns [].
    """
    if not WATHQ_API_KEY:
        print(
            "[WARN] WATHQ_API_KEY not set. "
            "Apply for access at https://developer.wathq.sa "
            "and add WATHQ_API_KEY=<your_key> to .env"
        )
        return []

    headers = {
        "apiKey": WATHQ_API_KEY,
        "Content-Type": "application/json",
    }

    seen_cr = set()
    companies: list[dict] = []

    for term in SEARCH_TERMS:
        print(f"  [WATHQ] Searching: {term}")
        try:
            # WATHQ v5 commercial registration search endpoint
            r = httpx.get(
                f"{WATHQ_BASE_URL}/commercialRegistration/search",
                params={"crName": term, "pageSize": 50},
                headers=headers,
                timeout=15,
            )
            r.raise_for_status()
            data = r.json()

            # Response: {"result": [...], "totalCount": N}
            records = data.get("result") or data.get("data") or []
            if isinstance(records, dict):
                records = records.get("items") or []

            for record in records:
                cr_num = record.get("crNumber", "")
                # Skip duplicates (same CR can match multiple search terms)
                if cr_num and cr_num in seen_cr:
                    continue
                if cr_num:
                    seen_cr.add(cr_num)

                parsed = parse_cr_record(record)
                # Only keep active companies
                if parsed.get("status", "").lower() in ("active", "نشط", ""):
                    companies.append(parsed)

        except httpx.HTTPStatusError as e:
            print(f"  [WATHQ] HTTP error for '{term}': {e.response.status_code} {e.response.text[:200]}")
        except Exception as e:
            print(f"  [WATHQ] Error for '{term}': {e}")

    print(f"  [WATHQ] Total companies retrieved: {len(companies)}")
    return companies
