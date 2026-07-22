# KSA Outreach Bot

**A six-source prospecting orchestrator for the Saudi real-estate market.** It scrapes company directories from six KSA sources on a cost-conscious *free-first* fetch cascade, enriches each company with decision-maker contacts (LinkedIn parsing + email-pattern inference), deduplicates everything into SQLite, and is driven end-to-end from a Telegram bot.

---

## Why it's interesting

Most "lead scrapers" are a single brittle script pointed at one website. This one is a small **data-engineering pipeline**: six heterogeneous sources (an HTML directory, a JS SPA, a government API, a stock-exchange data site, a search-snippet harvester, and a curated portfolio) are normalised behind one interface, reconciled by a dedup key, and enriched by a second stage — all while keeping fetch costs near zero.

- **Free-first fetch cascade.** Every page goes through `httpx` first; only if the response is too thin does it escalate to a headless Playwright browser, and only PDFs fall through to the paid Firecrawl CLI. The expensive tool is the last resort, never the first.
- **Six sources, one schema.** Each scraper returns the same company dict, so the orchestrator can dedup and merge across sources without special-casing any of them. A company found on both Bayut and WATHQ becomes one row with a merged `source` list.
- **Real Unicode handling.** The enricher parses Arabic/RTL LinkedIn result titles, strips zero-width and bidirectional control characters, and reconciles honorifics (`Dr.`, `Eng.`, `Sheikh`) before inferring an email — the messy-real-world part most scrapers skip.
- **Driven from Telegram.** No dashboard to host: a single-operator Telegram bot exposes stats, search, an interactive state-machine `/add` flow, and a background enrichment trigger.

## The mechanics, precisely

No hand-waving — here is exactly how the load-bearing pieces work.

### Free-first fetch cascade (`web_engine.py`)

| Layer | When it runs | Cost |
|---|---|---|
| **`httpx` + `HTMLParser`** | Always tried first; kept if the extracted text is **> 1000 chars** | Free |
| **Playwright / Chromium** | Only when `httpx` returns too little (JS-rendered pages) | Free |
| **Firecrawl CLI** | Only for URLs ending in `.pdf` or containing `/brochure/` | Paid — last resort |

Search follows the same discipline: `search()` calls the Serper Google Search API and only falls back to a Firecrawl CLI search if `SERPER_API_KEY` is unset.

### Dedup key (`db.py`)

Company identity is a normalised name plus city:

```python
name_normalized = re.sub(r"[^a-z0-9\u0600-\u06ff]", "", name.lower().strip())
# UNIQUE(name_normalized, city)
```

The regex keeps Latin letters, digits **and** the Arabic Unicode block (`U+0600–U+06FF`), so `Dar Al Arkan` and `DAR ALARKAN` collapse to one row while an Arabic-only name still normalises stably. On a duplicate insert the new source is appended to a comma-separated `source` list instead of creating a second row.

### Contact enrichment (`enricher.py`)

For every company without contacts:

1. **LinkedIn discovery** — Google is queried with `"<company>" CEO OR "Managing Director" OR founder site:linkedin.com/in`. Each result title (e.g. `Ahmed Al-Rashid - CEO - <Company> | LinkedIn`) is split on dashes to separate name from title.
2. **Unicode scrub** — names and titles are stripped of RTL/zero-width marks (`U+200E`, `U+200F`, `U+200B`–`U+200D`, `U+202A`–`U+202E`, `U+2066`–`U+2069`, `U+FEFF`) and lowercase names are title-cased.
3. **Name validation** — a candidate must be 2+ words, 4–60 chars, ≥ 80% letters, and not contain company-noise tokens (`group`, `holdings`, `careers`, …).
4. **Email inference** — the name + company domain are expanded against six common corporate patterns:

   ```
   {first}.{last}   {first}   {f}{last}   {first}{l}   {first}_{last}   {last}   @ {domain}
   ```

   Arabic surname prefixes (`Al-`, `El-`) are stripped first, so `Ahmed Al-Rashid @ example.sa` yields `ahmed.rashid@example.sa`.

### Company-registry sizing (`sources/wathq.py`)

The WATHQ source queries the Saudi Ministry of Commerce API with **12 bilingual search terms** (Arabic *and* English, covering development / brokerage / funds / contracting) and estimates company size from registered capital in SAR:

| Registered capital (SAR) | Size |
|---|---|
| ≥ 500,000,000 | large |
| 50,000,000 – 500M | medium |
| 1,000,000 – 50M | small |
| < 1,000,000 | micro |

## The six sources

| Source | Type | Fetch strategy |
|---|---|---|
| **Eye of Riyadh** | HTML business directory | Playwright collects detail-page URLs, then each card is parsed from extracted text |
| **Bayut KSA** | JS agency directory (~2,000 agencies) | Paginated Playwright + BeautifulSoup; browser restarts every 20 pages to dodge CDN rate-limiting |
| **WATHQ** | Ministry of Commerce CR **API** | `httpx` with 12 bilingual query terms; capital → size estimate |
| **Tadawul / Argaam** | Listed RE companies + REITs | Curated seed slugs + a search-driven discovery pass + per-company page scrape |
| **Aqar.fm** | JS SPA (blocks direct scraping) | Companies recovered from Google `site:` search snippets |
| **PIF portfolio** | Sovereign-fund giga-projects | Curated list of public developers, with a live-scrape enrichment attempt |

## How it works

```
 SIX KSA SOURCES                         web_engine.py — free-first fetch cascade
 ┌──────────────────────────┐          ┌───────────────────────────────────────────┐
 │ Eye of Riyadh (Playwright)│          │ search():  Serper API ───────▶ Firecrawl   │
 │ Bayut KSA     (Playwright)│ ───────▶ │ scrape():  httpx ─▶ Playwright ─▶ Firecrawl│
 │ WATHQ MoC API (httpx)     │          │                                 (PDFs only)│
 │ Tadawul/Argaam(scrape+srch)          └───────────────────────────────────────────┘
 │ Aqar.fm       (Google srch)│                            │
 │ PIF portfolio (curated)   │                            ▼
 └──────────────────────────┘             scraper.py  —  orchestrator
                                           normalise · dedup (name + city) · merge source
                                                          │
                                                          ▼
                                     db.py  ───▶  prospects.db  (SQLite, WAL)
                                     companies · contacts · outreach · sequences
                                                          │
              ┌────────────────────────────────────────── ┼───────────────────────────┐
              ▼                                                                         ▼
     enricher.py                                                         telegram_bot.py
  LinkedIn google-results parsing                            /prospects /pending /search /contacts
  RTL / zero-width Unicode scrub                             /add  (interactive state machine)
  email-pattern inference                                    /enrich  (background) · /export
                                                             single-operator auth · weekly report
```

- **`web_engine.py`** — the shared search + scrape layer implementing the fetch cascade.
- **`sources/`** — one module per source, each exposing a `scrape_*` function that returns the common company dict.
- **`scraper.py`** — the orchestrator: runs the sources (all or one via `--source`), filters non-target company types, dedups, and reports to Telegram.
- **`enricher.py`** — the second-stage contact pipeline (LinkedIn + website team pages + email inference).
- **`db.py`** — SQLite schema and dedup/insert helpers (`companies`, `contacts`, `outreach`, `sequences`).
- **`telegram_bot.py`** — the polling bot: stats, search, the `/add` state machine, and background enrichment.
- **`tests/`** — a `pytest` suite covering the dedup logic, WATHQ parsing/sizing, and the Eye of Riyadh card parser (38 tests, no network required).

## Tech stack

Python 3.12 · httpx · Playwright / Chromium · BeautifulSoup · SQLite · Serper (Google Search API) · Firecrawl CLI · WATHQ API · Telegram Bot API · pytest

## Running it locally

> **No data is included in this repo** (see *Data & privacy*). A fresh, empty `prospects.db` is created on first run.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium

cp .env.example .env      # then fill in your own API keys

# Scrape one source (dry-run: no DB writes)
python3 scraper.py --source pif --dry-run

# Scrape everything into prospects.db
python3 scraper.py

# Enrich the first 20 companies that have no contacts
python3 enricher.py --limit 20

# Run the Telegram bot (polling mode)
python3 telegram_bot.py

# Tests (no network needed)
python3 -m pytest -q
```

Environment variables are documented in [`.env.example`](.env.example). Sources degrade gracefully: WATHQ returns `[]` without a key, and `scrape()` falls back through the cascade automatically.

## Data & privacy

This repository contains **code only**. It ships **no database, no scraped companies, and no contacts** — the SQLite file (`prospects.db`), any TSV export, and the Firecrawl cache are all git-ignored and never leave the machine that runs the pipeline. Every source targets **publicly listed** Saudi developers, funds, and government registries. Run it against your own API keys and it rebuilds a local database from scratch.

## License

MIT — see [LICENSE](LICENSE).
