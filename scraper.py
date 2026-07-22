#!/usr/bin/env python3
"""
Scraper orchestrator — runs all sources, deduplicates, stores in SQLite, reports via Telegram.

Usage:
    python3 scraper.py                  # Run all sources
    python3 scraper.py --source bayut   # Run one source only
    python3 scraper.py --dry-run        # Scrape but don't insert into DB
"""

import argparse
import os
import sys
import traceback
from pathlib import Path

import httpx

# ─── Load .env ────────────────────────────────────────────────────────────────

_env_path = Path(__file__).parent / ".env"
if _env_path.exists():
    for _line in _env_path.read_text().splitlines():
        if "=" in _line and not _line.startswith("#"):
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip())

# ─── Config ───────────────────────────────────────────────────────────────────

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
TELEGRAM_USER_ID = os.environ.get("TELEGRAM_USER_ID", "")
DB_PATH = str(Path(__file__).parent / "prospects.db")

# ─── Imports ──────────────────────────────────────────────────────────────────

# DB
from db import init_db, insert_company, get_stats  # noqa: E402

# Web engine
from web_engine import search, scrape  # noqa: E402

# Source scrapers
from sources.eye_of_riyadh import scrape_directory as scrape_eor  # noqa: E402
from sources.bayut_ksa import scrape_directory as scrape_bayut    # noqa: E402
from sources.wathq import query_companies as query_wathq           # noqa: E402
from sources.tadawul import scrape_listed_companies as scrape_tadawul  # noqa: E402
from sources.aqar import scrape_advertisers as scrape_aqar         # noqa: E402
from sources.pif import scrape_pif                                  # noqa: E402


# ─── Telegram ─────────────────────────────────────────────────────────────────

def notify_telegram(message: str) -> bool:
    """Send an HTML message to the operator via the Telegram Bot API. Returns True on success."""
    if not TELEGRAM_TOKEN or not TELEGRAM_USER_ID:
        print("[WARN] Telegram not configured — skipping notification")
        return False
    try:
        r = httpx.post(
            f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
            json={
                "chat_id": TELEGRAM_USER_ID,
                "text": message,
                "parse_mode": "HTML",
            },
            timeout=15,
        )
        r.raise_for_status()
        return True
    except Exception as e:
        print(f"[WARN] Telegram notification failed: {e}")
        return False


# ─── Source Registry ──────────────────────────────────────────────────────────

def _build_sources() -> dict:
    """Return ordered dict of source_name -> callable."""
    return {
        "eye_of_riyadh": lambda: scrape_eor(scrape),
        "bayut":          lambda: scrape_bayut(scrape),
        "wathq":          lambda: query_wathq(),
        "tadawul":        lambda: scrape_tadawul(scrape, search),
        "aqar":           lambda: scrape_aqar(search, scrape),
        "pif":            lambda: scrape_pif(scrape),
    }


# ─── Orchestrator ─────────────────────────────────────────────────────────────

def run_scraper(source_filter: str | None = None, dry_run: bool = False) -> None:
    """Run all scrapers (or a single one), insert results into DB, report via Telegram."""

    sources = _build_sources()

    # Validate filter early
    if source_filter and source_filter not in sources:
        print(f"[ERROR] Unknown source '{source_filter}'. Available: {', '.join(sources)}")
        sys.exit(1)

    # Init DB
    conn = init_db(DB_PATH)
    stats_before = get_stats(conn)
    print(f"[DB] Before: {stats_before['total_companies']} companies")

    # Determine which sources to run
    to_run = {source_filter: sources[source_filter]} if source_filter else sources

    results_by_source: dict[str, dict] = {}

    for name, fn in to_run.items():
        print(f"\n{'='*60}")
        print(f"[{name.upper()}] Starting...")
        print(f"{'='*60}")
        source_new = 0
        source_total = 0
        source_error = None

        try:
            companies = fn()
            source_total = len(companies)
            print(f"[{name}] Scraped {source_total} companies")

            if not dry_run:
                # Filter out brokers, agents, property managers — not our targets
                EXCLUDED_TYPES = {"broker", "property_manager", "consultant", "real_estate_company"}
                companies = [c for c in companies if c.get("type") not in EXCLUDED_TYPES]
                print(f"[{name}] After filtering non-targets: {len(companies)} companies")

                for company in companies:
                    try:
                        existing_id = conn.execute(
                            "SELECT id FROM companies WHERE name_normalized = ? AND city IS ?",
                            (
                                _normalize_name(company.get("name", "")),
                                (company.get("city") or "").strip() or None,
                            ),
                        ).fetchone()
                        is_new = existing_id is None
                        insert_company(conn, company)
                        if is_new:
                            source_new += 1
                    except Exception as e:
                        print(f"  [WARN] Failed to insert '{company.get('name', '?')}': {e}")
            else:
                print(f"  [DRY-RUN] Would insert {source_total} companies (skipping DB)")

        except Exception as e:
            source_error = str(e)
            print(f"[{name}] ERROR: {e}")
            traceback.print_exc()

        results_by_source[name] = {
            "total": source_total,
            "new": source_new,
            "error": source_error,
        }

    # Stats after
    stats_after = get_stats(conn)
    conn.close()

    total_new = stats_after["total_companies"] - stats_before["total_companies"]

    # ─── Console Report ────────────────────────────────────────────────────────
    print(f"\n{'='*60}")
    print("SCRAPING COMPLETE")
    print(f"{'='*60}")
    print(f"Companies before : {stats_before['total_companies']}")
    print(f"Companies after  : {stats_after['total_companies']}")
    print(f"New insertions   : {total_new}")
    print()
    for src, r in results_by_source.items():
        status = "ERROR" if r["error"] else "OK"
        if dry_run:
            print(f"  {src:<20} [{status}] scraped={r['total']}")
        else:
            print(f"  {src:<20} [{status}] scraped={r['total']} new={r['new']}")
    if dry_run:
        print("\n[DRY-RUN] No data written to DB.")

    # ─── Telegram Report ───────────────────────────────────────────────────────
    mode_label = " (dry-run)" if dry_run else ""
    lines = [f"<b>Outreach Scraper{mode_label}</b>"]

    if not dry_run:
        lines.append(f"<b>+{total_new} new companies</b> ({stats_after['total_companies']} total)\n")
    else:
        total_scraped = sum(r["total"] for r in results_by_source.values())
        lines.append(f"Dry-run — would insert up to {total_scraped} records\n")

    for src, r in results_by_source.items():
        if r["error"]:
            icon = "❌"
            detail = f"ERROR: {r['error'][:80]}"
        else:
            icon = "✅"
            detail = f"scraped {r['total']}" + (f", +{r['new']} new" if not dry_run else "")
        lines.append(f"{icon} <b>{src}</b>: {detail}")

    notify_telegram("\n".join(lines))


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _normalize_name(name: str) -> str:
    """Mirrors db._normalize_name for pre-insert dedup check."""
    import re
    name = name.lower().strip()
    name = re.sub(r"[^a-z0-9\u0600-\u06ff]", "", name)
    return name


# ─── CLI ──────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Outreach bot scraper — collect KSA real estate companies from all sources."
    )
    parser.add_argument(
        "--source",
        metavar="NAME",
        help=f"Run a single source only. Choices: {', '.join(_build_sources())}",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Scrape but do not write to the database.",
    )
    args = parser.parse_args()

    run_scraper(source_filter=args.source, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
