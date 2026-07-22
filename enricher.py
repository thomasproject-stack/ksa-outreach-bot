#!/usr/bin/env python3
"""
Contact enrichment pipeline — fully automated.

For each company without contacts:
1. Search Google for CEO/MD/founder via LinkedIn
2. Scrape company website team/about page
3. Extract decision-maker names + titles
4. Guess email from name + company domain
5. Insert contacts into DB

Usage:
    python3 enricher.py                    # Enrich all companies without contacts
    python3 enricher.py --limit 20         # Enrich max 20 companies
    python3 enricher.py --company-id 42    # Enrich a specific company
    python3 enricher.py --dry-run          # Search but don't insert
"""

import argparse
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx

# ---------------------------------------------------------------------------
# Load .env
# ---------------------------------------------------------------------------
_ENV_PATH = Path(__file__).parent / ".env"
if _ENV_PATH.exists():
    for _line in _ENV_PATH.read_text().splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip())

from db import init_db, insert_contact  # noqa: E402
from web_engine import search, scrape  # noqa: E402

DB_PATH = Path(__file__).parent / "prospects.db"
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
TELEGRAM_USER_ID = os.environ.get("TELEGRAM_USER_ID", "")

# ---------------------------------------------------------------------------
# Telegram notification
# ---------------------------------------------------------------------------

def notify(text: str) -> None:
    """Send a Telegram notification to the operator."""
    if not TELEGRAM_TOKEN or not TELEGRAM_USER_ID:
        return
    try:
        chunks = [text[i:i + 4000] for i in range(0, max(len(text), 1), 4000)]
        for chunk in chunks:
            httpx.post(
                f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
                json={"chat_id": int(TELEGRAM_USER_ID), "text": chunk, "parse_mode": "HTML"},
                timeout=15,
            )
    except Exception as e:
        print(f"  [WARN] Telegram notify failed: {e}")


# ---------------------------------------------------------------------------
# Domain extraction
# ---------------------------------------------------------------------------

def extract_domain(website: str) -> str | None:
    """Extract clean domain from a website URL."""
    if not website:
        return None
    # Skip non-website URLs (Argaam, Bayut, etc.)
    skip = ["argaam.com", "bayut.", "propertyfinder.", "dubizzle.", "aqar.fm"]
    for s in skip:
        if s in website.lower():
            return None
    url = website if "://" in website else f"https://{website}"
    try:
        parsed = urlparse(url)
        domain = parsed.hostname or ""
        domain = domain.lower().removeprefix("www.")
        if domain and "." in domain:
            return domain
    except Exception:
        pass
    return None


# ---------------------------------------------------------------------------
# Email guessing
# ---------------------------------------------------------------------------

# Common patterns for Saudi/GCC companies
EMAIL_PATTERNS = [
    "{first}.{last}@{domain}",       # john.smith@company.com
    "{first}@{domain}",              # john@company.com
    "{f}{last}@{domain}",            # jsmith@company.com
    "{first}{l}@{domain}",           # johns@company.com
    "{first}_{last}@{domain}",       # john_smith@company.com
    "{last}@{domain}",               # smith@company.com
]


def guess_emails(full_name: str, domain: str) -> list[str]:
    """Generate candidate emails from a name and domain."""
    if not domain or not full_name:
        return []

    # Clean name — handle "Dr. Ahmed Al-Rashid" → Ahmed AlRashid
    name = re.sub(r"^(dr|mr|mrs|ms|eng|prof|sheikh|hh|hrh)\.?\s+", "", full_name, flags=re.I)
    parts = name.strip().split()
    if len(parts) < 2:
        return []

    first = parts[0].lower()
    last = parts[-1].lower()
    # Remove al-/el- prefix for email (Al-Rashid → rashid)
    last_clean = re.sub(r"^(al|el|al-|el-)", "", last)
    if not last_clean:
        last_clean = last
    f = first[0]
    l = last_clean[0]

    emails = []
    for pattern in EMAIL_PATTERNS:
        email = pattern.format(first=first, last=last_clean, f=f, l=l, domain=domain)
        if email not in emails:
            emails.append(email)

    return emails


def pick_best_email(full_name: str, domain: str) -> str | None:
    """Return the most likely email. For now just pick first pattern."""
    candidates = guess_emails(full_name, domain)
    return candidates[0] if candidates else None


# ---------------------------------------------------------------------------
# Search for decision-makers
# ---------------------------------------------------------------------------

# Titles we care about (decision-makers, not random employees)
TARGET_TITLES = [
    "CEO", "Chief Executive", "Managing Director", "MD",
    "Founder", "Co-Founder", "Chairman", "Vice Chairman",
    "President", "General Manager", "GM",
    "COO", "Chief Operating",
    "Chief Investment", "CIO",
    "VP", "Vice President",
    "Director", "Head of",
    "Partner", "Principal",
]

TITLE_PATTERN = re.compile(
    r"\b(" + "|".join(re.escape(t) for t in TARGET_TITLES) + r")\b",
    re.IGNORECASE,
)


def _clean_name(name: str) -> str:
    """Clean extracted name: remove titles, extra whitespace."""
    name = re.sub(r"^(dr|mr|mrs|ms|eng|prof|sheikh|hh|hrh)\.?\s+", "", name, flags=re.I)
    name = re.sub(r"\s+", " ", name).strip()
    return name


def _is_valid_name(name: str) -> bool:
    """Check if a string looks like a person's name."""
    if not name or len(name) < 4 or len(name) > 60:
        return False
    # Must have at least 2 words
    if len(name.split()) < 2:
        return False
    # Must be mostly letters
    alpha_ratio = sum(c.isalpha() or c == " " for c in name) / len(name)
    if alpha_ratio < 0.8:
        return False
    # No obvious non-names
    bad = ["company", "group", "corp", "inc", "ltd", "llc", "real estate",
           "development", "investment", "holdings", "about", "team", "management",
           "contact", "email", "phone", "privacy", "policy", "careers"]
    if any(b in name.lower() for b in bad):
        return False
    return True


def search_linkedin_leaders(company_name: str, city: str = "") -> list[dict]:
    """Search Google for company leaders on LinkedIn."""
    contacts = []

    # Search for CEO/MD on LinkedIn
    location = f" {city}" if city else " Saudi Arabia"
    queries = [
        f'"{company_name}" CEO OR "Managing Director" OR founder site:linkedin.com/in',
        f'"{company_name}"{location} CEO OR MD OR "General Manager" site:linkedin.com/in',
    ]

    seen_names = set()
    for query in queries:
        results = search(query, limit=5)
        time.sleep(0.5)  # Rate limit

        for r in results:
            url = r.get("url", "")
            title_text = r.get("title", "")
            desc = r.get("description", "")

            if "linkedin.com/in/" not in url:
                continue

            # Extract name from LinkedIn title: "Ahmed Al-Rashid - CEO - ROSHN | LinkedIn"
            # Remove "| LinkedIn" suffix first
            clean_title = re.sub(r"\s*[|]\s*LinkedIn\s*$", "", title_text, flags=re.I)
            name_match = re.match(r"^([^-–|]+)", clean_title)
            if not name_match:
                continue
            name = _clean_name(name_match.group(1).strip())
            # Remove Unicode control chars (RTL marks, zero-width, etc.)
            name = re.sub(r"[\u200e\u200f\u200b\u200c\u200d\u202a-\u202e\u2066-\u2069\ufeff]", "", name).strip()
            # Title-case names that come in lowercase
            if name == name.lower():
                name = name.title()
            if not _is_valid_name(name):
                continue

            # Extract title: take the segment between first and second dash
            # "Ahmed Al-Rashid - CEO at ROSHN - LinkedIn" → "CEO at ROSHN"
            title = ""
            segments = re.split(r"\s*[-–]\s*", clean_title)
            if len(segments) >= 2:
                # Find the segment with a title keyword
                for seg in segments[1:]:
                    seg = seg.strip()
                    if TITLE_PATTERN.search(seg):
                        # Clean: remove "at Company" part if too long
                        title = seg[:80]
                        break
            if not title:
                # Fallback: check description
                desc_hit = TITLE_PATTERN.search(desc)
                if desc_hit:
                    start = max(0, desc_hit.start())
                    end = min(len(desc), desc_hit.end() + 30)
                    title = desc[start:end].split("\n")[0].strip()[:80]
            if not title:
                title = "Executive"

            # Clean Unicode from title too
            title = re.sub(r"[\u200e\u200f\u200b\u200c\u200d\u202a-\u202e\u2066-\u2069\ufeff]", "", title).strip()
            # Truncate title cleanly (no mid-word cut)
            if len(title) > 60:
                title = title[:60].rsplit(" ", 1)[0].rstrip(" ,.-")
            # Remove trailing "at CompanyName" / "of CompanyName" if title is clear enough
            title = re.sub(r"\s+(at|of|for|in|with)\s+.*$", "", title, flags=re.I) if len(title) > 30 else title

            name_lower = name.lower()
            if name_lower in seen_names:
                continue
            seen_names.add(name_lower)

            contacts.append({
                "name": name,
                "title": title or "Executive",
                "linkedin": url.split("?")[0],  # Remove tracking params
                "source": "linkedin_search",
            })

        if contacts:
            break  # Got results from first query, skip second

    return contacts[:3]  # Max 3 contacts per company


def scrape_team_page(website: str) -> list[dict]:
    """Try to find and scrape the team/about/leadership page on company website."""
    domain = extract_domain(website)
    if not domain:
        return []

    base_url = f"https://{domain}"
    contacts = []

    # Common team page paths
    team_paths = [
        "/about", "/about-us", "/team", "/our-team", "/leadership",
        "/management", "/board", "/about/team", "/about/leadership",
        "/en/about", "/en/about-us", "/en/team",
    ]

    # First scrape homepage to find the actual team page link
    homepage = scrape(base_url, filename="")
    if homepage:
        # Look for team/about links in the homepage
        for path in team_paths:
            if path in homepage.lower():
                found_path = path
                break
        else:
            found_path = "/about"
    else:
        found_path = "/about"

    # Scrape the team page
    team_url = f"{base_url}{found_path}"
    content = scrape(team_url, filename="")
    if not content or len(content) < 200:
        # Try /about-us as fallback
        if found_path != "/about-us":
            content = scrape(f"{base_url}/about-us", filename="")
    if not content or len(content) < 200:
        return []

    # Extract people from the content
    contacts = extract_people_from_text(content)
    for c in contacts:
        c["source"] = "website_team"

    return contacts[:5]


def extract_people_from_text(text: str) -> list[dict]:
    """Extract person names + titles from scraped text."""
    contacts = []
    seen = set()

    # Pattern 1: "Title: Name" or "Name, Title" or "Name - Title"
    # Look for lines with a known title near a name-like string
    lines = text.split("\n")
    for i, line in enumerate(lines):
        line = line.strip()
        if not line or len(line) > 200:
            continue

        if not TITLE_PATTERN.search(line):
            continue

        # Try "Name — Title" pattern (common on websites)
        for sep in [" - ", " – ", " — ", ", ", " | "]:
            if sep in line:
                parts = line.split(sep, 1)
                name_candidate = _clean_name(parts[0].strip())
                title_candidate = parts[1].strip()[:80]

                if _is_valid_name(name_candidate) and TITLE_PATTERN.search(title_candidate):
                    key = name_candidate.lower()
                    if key not in seen:
                        seen.add(key)
                        contacts.append({"name": name_candidate, "title": title_candidate})
                    break

                # Try reverse: "Title — Name"
                name_candidate = _clean_name(parts[1].strip())
                title_candidate = parts[0].strip()[:80]
                if _is_valid_name(name_candidate) and TITLE_PATTERN.search(title_candidate):
                    key = name_candidate.lower()
                    if key not in seen:
                        seen.add(key)
                        contacts.append({"name": name_candidate, "title": title_candidate})
                    break

        # Pattern 2: Name on one line, title on next line
        if not contacts or line not in str(contacts):
            if _is_valid_name(line) and i + 1 < len(lines):
                next_line = lines[i + 1].strip()
                if TITLE_PATTERN.search(next_line) and len(next_line) < 100:
                    key = line.lower()
                    if key not in seen:
                        seen.add(key)
                        contacts.append({"name": _clean_name(line), "title": next_line[:80]})

    return contacts


# ---------------------------------------------------------------------------
# Enrich a single company
# ---------------------------------------------------------------------------

def enrich_company(conn, company: dict, dry_run: bool = False) -> list[dict]:
    """Enrich a single company. Returns list of contacts found."""
    cid = company["id"]
    name = company["name"]
    city = company.get("city") or ""
    website = company.get("website") or ""
    domain = extract_domain(website)

    print(f"\n{'='*60}")
    print(f"[{cid}] {name} ({city}) — {website}")
    print(f"{'='*60}")

    all_contacts = []

    # Strategy 1: LinkedIn search
    print("  → LinkedIn search...")
    linkedin_contacts = search_linkedin_leaders(name, city)
    all_contacts.extend(linkedin_contacts)
    print(f"    Found {len(linkedin_contacts)} via LinkedIn")

    # Strategy 2: Website team page (only if we have a real domain)
    if domain:
        print(f"  → Scraping team page on {domain}...")
        team_contacts = scrape_team_page(website)
        # Merge with LinkedIn results (dedup by name)
        existing_names = {c["name"].lower() for c in all_contacts}
        for tc in team_contacts:
            if tc["name"].lower() not in existing_names:
                all_contacts.append(tc)
                existing_names.add(tc["name"].lower())
        print(f"    Found {len(team_contacts)} on website")

    if not all_contacts:
        print(f"  ✗ No contacts found for {name}")
        return []

    # Add email guesses
    for contact in all_contacts:
        if domain and not contact.get("email"):
            contact["email"] = pick_best_email(contact["name"], domain)

    # Insert into DB
    if not dry_run:
        for contact in all_contacts:
            insert_contact(conn, {
                "company_id": cid,
                "name": contact["name"],
                "title": contact.get("title"),
                "email": contact.get("email"),
                "phone_whatsapp": contact.get("phone_whatsapp"),
                "linkedin": contact.get("linkedin"),
                "language": "en",
            })
            print(f"  ✓ Added: {contact['name']} — {contact.get('title', '?')} — {contact.get('email', 'no email')}")
    else:
        for contact in all_contacts:
            print(f"  [DRY] {contact['name']} — {contact.get('title', '?')} — {contact.get('email', 'no email')}")

    return all_contacts


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------

def run_enrichment(limit: int = 0, company_id: int = 0, dry_run: bool = False) -> dict:
    """Run enrichment pipeline. Returns stats."""
    conn = init_db(str(DB_PATH))

    if company_id:
        rows = conn.execute(
            "SELECT id, name, city, type, website, source FROM companies WHERE id = ?",
            (company_id,),
        ).fetchall()
    else:
        # Get companies without contacts, prioritize those with real websites
        rows = conn.execute(
            """SELECT c.id, c.name, c.city, c.type, c.website, c.source
               FROM companies c
               LEFT JOIN contacts co ON co.company_id = c.id
               WHERE co.id IS NULL
               ORDER BY
                   CASE
                       WHEN c.website IS NOT NULL
                            AND c.website != ''
                            AND c.website NOT LIKE '%argaam%'
                            AND c.website NOT LIKE '%bayut%'
                       THEN 0 ELSE 1
                   END,
                   CASE c.type
                       WHEN 'developer' THEN 0
                       WHEN 'mixed' THEN 1
                       WHEN 'investor' THEN 2
                       WHEN 'reit_fund' THEN 3
                       ELSE 4
                   END,
                   c.id"""
        ).fetchall()

    if limit > 0:
        rows = rows[:limit]

    total = len(rows)
    enriched = 0
    contacts_found = 0
    errors = 0

    print(f"\nEnrichment pipeline — {total} companies to process")
    print(f"{'='*60}\n")

    for i, row in enumerate(rows):
        company = dict(row)
        print(f"\n[{i+1}/{total}]", end="")

        try:
            contacts = enrich_company(conn, company, dry_run=dry_run)
            if contacts:
                enriched += 1
                contacts_found += len(contacts)
        except Exception as e:
            print(f"  [ERROR] {company['name']}: {e}")
            errors += 1

        # Rate limit: 2s between companies to be nice to Google/LinkedIn
        if i < total - 1:
            time.sleep(2)

    stats = {
        "total_processed": total,
        "enriched": enriched,
        "contacts_found": contacts_found,
        "no_contacts_found": total - enriched - errors,
        "errors": errors,
    }

    # Send Telegram recap
    recap = (
        f"<b>Enrichment complete</b>\n\n"
        f"Companies processed : <b>{total}</b>\n"
        f"Enriched (≥1 contact) : <b>{enriched}</b>\n"
        f"Contacts found : <b>{contacts_found}</b>\n"
        f"No result : <b>{total - enriched - errors}</b>\n"
        f"Errors : <b>{errors}</b>"
    )
    if not dry_run:
        notify(recap)
    print(f"\n\n{'='*60}")
    print(recap.replace("<b>", "").replace("</b>", "").replace("\n", "\n"))

    return stats


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Enrich prospect contacts")
    parser.add_argument("--limit", type=int, default=0, help="Max companies to process (0=all)")
    parser.add_argument("--company-id", type=int, default=0, help="Enrich a specific company")
    parser.add_argument("--dry-run", action="store_true", help="Search but don't insert")
    args = parser.parse_args()

    run_enrichment(limit=args.limit, company_id=args.company_id, dry_run=args.dry_run)
