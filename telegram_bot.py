#!/usr/bin/env python3
"""
Telegram bot for outreach prospect management.

Commands:
    /prospects  — Stats overview
    /pending    — Companies without contacts
    /search X   — Search companies by name
    /add        — Start adding a contact (interactive)
    /export     — Export DB as TSV file
    /help       — Show commands

Usage:
    python3 telegram_bot.py          # Run bot (polling mode)
    python3 telegram_bot.py --report # Send weekly report and exit
"""

import io
import os
import subprocess
import sys
import time
from pathlib import Path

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

TOKEN = os.environ["TELEGRAM_TOKEN"]
USER_ID = int(os.environ["TELEGRAM_USER_ID"])

API = f"https://api.telegram.org/bot{TOKEN}"

# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------
DB_PATH = Path(__file__).parent / "prospects.db"

from db import init_db, insert_company, insert_contact  # noqa: E402
from db import get_companies_without_contacts, get_stats, search_companies  # noqa: E402

_conn = init_db(str(DB_PATH))

# ---------------------------------------------------------------------------
# Telegram helpers
# ---------------------------------------------------------------------------

def send(text: str, parse_mode: str = "HTML") -> None:
    """Send a message to the operator, splitting if over 4000 chars."""
    chunks = [text[i:i + 4000] for i in range(0, max(len(text), 1), 4000)]
    for chunk in chunks:
        httpx.post(
            f"{API}/sendMessage",
            json={"chat_id": USER_ID, "text": chunk, "parse_mode": parse_mode},
            timeout=15,
        )


def send_document(filename: str, content: bytes, caption: str = "") -> None:
    """Send a file to the operator."""
    httpx.post(
        f"{API}/sendDocument",
        data={"chat_id": USER_ID, "caption": caption},
        files={"document": (filename, io.BytesIO(content), "text/plain")},
        timeout=30,
    )


def get_updates(offset: int = 0, timeout: int = 30) -> list[dict]:
    """Long-poll for new updates."""
    try:
        r = httpx.get(
            f"{API}/getUpdates",
            params={"offset": offset, "timeout": timeout, "allowed_updates": ["message"]},
            timeout=timeout + 5,
        )
        data = r.json()
        if data.get("ok"):
            return data["result"]
    except Exception as e:
        print(f"[getUpdates error] {e}", flush=True)
    return []

# ---------------------------------------------------------------------------
# Command handlers
# ---------------------------------------------------------------------------

def cmd_help() -> None:
    send(
        "<b>Outreach Bot — Commands</b>\n\n"
        "/prospects — Stats overview\n"
        "/pending — Companies without a contact (20 max)\n"
        "/contacts — Latest enriched contacts\n"
        "/search &lt;query&gt; — Search for a company\n"
        "/add — Add a contact (interactive)\n"
        "/enrich [N] — Enrich N companies (default: 20)\n"
        "/export — Export the DB as a TSV file\n"
        "/help — Show this message"
    )


def cmd_prospects() -> None:
    stats = get_stats(_conn)

    # Breakdown by type
    rows_type = _conn.execute(
        "SELECT type, COUNT(*) as n FROM companies WHERE type IS NOT NULL GROUP BY type ORDER BY n DESC LIMIT 8"
    ).fetchall()

    # Top cities
    rows_city = _conn.execute(
        "SELECT city, COUNT(*) as n FROM companies WHERE city IS NOT NULL GROUP BY city ORDER BY n DESC LIMIT 8"
    ).fetchall()

    lines = [
        "<b>Prospect Stats</b>",
        "",
        f"Total companies   : <b>{stats['total_companies']}</b>",
        f"With a contact    : <b>{stats['companies_with_contacts']}</b>",
        f"Without a contact : <b>{stats['companies_without_contacts']}</b>",
        f"Total contacts    : <b>{stats['total_contacts']}</b>",
    ]

    if rows_type:
        lines += ["", "<b>By type:</b>"]
        for r in rows_type:
            lines.append(f"  {r['type']} — {r['n']}")

    if rows_city:
        lines += ["", "<b>Top cities:</b>"]
        for r in rows_city:
            lines.append(f"  {r['city']} — {r['n']}")

    send("\n".join(lines))


def cmd_pending() -> None:
    companies = get_companies_without_contacts(_conn, limit=20)
    if not companies:
        send("No companies without a contact.")
        return

    lines = [f"<b>Companies without a contact ({len(companies)})</b>", ""]
    for c in companies:
        parts = [f"<b>{c['name']}</b>"]
        if c.get("city"):
            parts.append(c["city"])
        if c.get("type"):
            parts.append(c["type"])
        line = " | ".join(parts)
        if c.get("website"):
            line += f"\n  <a href=\"{c['website']}\">{c['website']}</a>"
        lines.append(line)
        lines.append("")

    send("\n".join(lines))


def cmd_search(query: str) -> None:
    if not query.strip():
        send("Usage: /search &lt;company name&gt;")
        return

    results = search_companies(_conn, query.strip())
    if not results:
        send(f"No results for <i>{query}</i>.")
        return

    lines = [f"<b>Results for \"{query}\" ({len(results)})</b>", ""]
    for c in results:
        parts = [f"<b>{c['name']}</b>"]
        if c.get("city"):
            parts.append(c["city"])
        if c.get("type"):
            parts.append(c["type"])
        if c.get("sector"):
            parts.append(c["sector"])
        line = " | ".join(parts)
        if c.get("website"):
            line += f"\n  <a href=\"{c['website']}\">{c['website']}</a>"
        if c.get("source"):
            line += f"\n  source: {c['source']}"
        lines.append(f"[{c['id']}] {line}")
        lines.append("")

    send("\n".join(lines))


def cmd_contacts(limit: int = 20) -> None:
    """Show recent contacts."""
    rows = _conn.execute(
        """SELECT co.name, co.title, co.email, co.linkedin, c.name as company_name
           FROM contacts co
           JOIN companies c ON c.id = co.company_id
           ORDER BY co.added_at DESC
           LIMIT ?""",
        (limit,),
    ).fetchall()

    if not rows:
        send("No contacts in the database.")
        return

    lines = [f"<b>Latest contacts ({len(rows)})</b>", ""]
    for r in rows:
        parts = [f"<b>{r['name']}</b>"]
        if r["title"]:
            parts.append(r["title"])
        parts.append(f"@ {r['company_name']}")
        line = " — ".join(parts)
        if r["email"]:
            line += f"\n  📧 {r['email']}"
        if r["linkedin"]:
            line += f"\n  🔗 <a href=\"{r['linkedin']}\">LinkedIn</a>"
        lines.append(line)
        lines.append("")

    send("\n".join(lines))


def cmd_enrich(limit_str: str = "") -> None:
    """Launch enrichment in background."""
    limit = 20
    if limit_str.strip().isdigit():
        limit = int(limit_str.strip())
        limit = min(limit, 200)  # Safety cap

    # Check how many need enrichment
    pending = _conn.execute(
        """SELECT COUNT(*) FROM companies c
           LEFT JOIN contacts co ON co.company_id = c.id
           WHERE co.id IS NULL"""
    ).fetchone()[0]

    if pending == 0:
        send("Every company already has at least one contact.")
        return

    actual = min(limit, pending)
    send(f"Enrichment started for <b>{actual}</b> companies ({pending} remaining without a contact).\nI'll send a recap when it's done.")

    # Launch enricher.py in background
    script = str(Path(__file__).parent / "enricher.py")
    log_path = Path(__file__).parent / "enricher.log"
    subprocess.Popen(
        ["python3", script, "--limit", str(actual)],
        cwd=str(Path(__file__).parent),
        stdout=open(log_path, "w"),
        stderr=subprocess.STDOUT,
    )


def cmd_export() -> None:
    rows = _conn.execute(
        """SELECT c.id, c.name, c.name_ar, c.city, c.type, c.sector, c.website,
                  c.size_estimate, c.source, c.created_at,
                  co.name as contact_name, co.title, co.email,
                  co.phone_whatsapp, co.language
           FROM companies c
           LEFT JOIN contacts co ON co.company_id = c.id
           ORDER BY c.id"""
    ).fetchall()

    headers = [
        "id", "name", "name_ar", "city", "type", "sector", "website",
        "size_estimate", "source", "created_at",
        "contact_name", "title", "email", "phone_whatsapp", "language",
    ]

    lines = ["\t".join(headers)]
    for r in rows:
        lines.append("\t".join("" if r[h] is None else str(r[h]) for h in headers))

    content = "\n".join(lines).encode("utf-8")
    send_document(
        "prospects_export.tsv",
        content,
        caption=f"DB export — {len(rows)} rows",
    )


# ---------------------------------------------------------------------------
# /add interactive flow
# State machine stored per-user (single authorized operator, so one dict suffices)
# ---------------------------------------------------------------------------

_add_state: dict = {}  # keys: step, data

_ADD_STEPS = [
    ("company_query", "Company name (or ID if you know it):"),
    ("contact_name",  "Contact name:"),
    ("title",         "Title / Role:"),
    ("email",         "Email (or - to skip):"),
    ("whatsapp",      "WhatsApp (international format, or - to skip):"),
    ("language",      "Language (en / ar / fr):"),
]


def cmd_add() -> None:
    _add_state.clear()
    _add_state["step"] = 0
    _add_state["data"] = {}
    send(
        "<b>Add a contact</b>\n\n"
        "Send /cancel to abort at any time.\n\n"
        + _ADD_STEPS[0][1]
    )


def handle_add_flow(text: str) -> None:
    """Continue the /add interactive flow."""
    step = _add_state.get("step", 0)

    if step == 0:
        # Resolve company: try integer ID first, then search
        text = text.strip()
        if text.isdigit():
            row = _conn.execute(
                "SELECT id, name, city FROM companies WHERE id = ?", (int(text),)
            ).fetchone()
            if not row:
                send(f"No company with ID {text}. Try a name instead.")
                return
            _add_state["data"]["company_id"] = row["id"]
            _add_state["data"]["company_name"] = row["name"]
            _add_state["step"] = 1
            send(f"Company: <b>{row['name']}</b>\n\n{_ADD_STEPS[1][1]}")
        else:
            results = search_companies(_conn, text, limit=5)
            if not results:
                # Create new company on the fly
                cid = insert_company(_conn, {"name": text, "source": "telegram_add"})
                _add_state["data"]["company_id"] = cid
                _add_state["data"]["company_name"] = text
                _add_state["step"] = 1
                send(f"Company <b>{text}</b> created (ID {cid}).\n\n{_ADD_STEPS[1][1]}")
            elif len(results) == 1:
                _add_state["data"]["company_id"] = results[0]["id"]
                _add_state["data"]["company_name"] = results[0]["name"]
                _add_state["step"] = 1
                send(f"Company: <b>{results[0]['name']}</b>\n\n{_ADD_STEPS[1][1]}")
            else:
                options = "\n".join(
                    f"  <b>{r['id']}</b> — {r['name']}" + (f" ({r['city']})" if r.get("city") else "")
                    for r in results
                )
                send(f"Multiple results. Send the ID:\n\n{options}")

    elif step == 1:
        _add_state["data"]["name"] = text.strip()
        _add_state["step"] = 2
        send(_ADD_STEPS[2][1])

    elif step == 2:
        _add_state["data"]["title"] = text.strip() if text.strip() != "-" else None
        _add_state["step"] = 3
        send(_ADD_STEPS[3][1])

    elif step == 3:
        _add_state["data"]["email"] = text.strip() if text.strip() != "-" else None
        _add_state["step"] = 4
        send(_ADD_STEPS[4][1])

    elif step == 4:
        _add_state["data"]["phone_whatsapp"] = text.strip() if text.strip() != "-" else None
        _add_state["step"] = 5
        send(_ADD_STEPS[5][1])

    elif step == 5:
        lang = text.strip().lower() or "en"
        if lang not in ("en", "ar", "fr"):
            lang = "en"
        _add_state["data"]["language"] = lang

        # Insert contact
        d = _add_state["data"]
        cid = insert_contact(_conn, {
            "company_id": d["company_id"],
            "name": d["name"],
            "title": d.get("title"),
            "email": d.get("email"),
            "phone_whatsapp": d.get("phone_whatsapp"),
            "language": lang,
        })
        company_name = d.get("company_name", f"ID {d['company_id']}")
        send(
            f"Contact added (ID {cid}):\n"
            f"  Company : {company_name}\n"
            f"  Name : {d['name']}\n"
            f"  Title : {d.get('title') or '—'}\n"
            f"  Email : {d.get('email') or '—'}\n"
            f"  WhatsApp : {d.get('phone_whatsapp') or '—'}\n"
            f"  Language : {lang}"
        )
        _add_state.clear()


# ---------------------------------------------------------------------------
# Weekly report (--report mode)
# ---------------------------------------------------------------------------

def send_report() -> None:
    stats = get_stats(_conn)
    pending = get_companies_without_contacts(_conn, limit=5)

    top_types = _conn.execute(
        "SELECT type, COUNT(*) as n FROM companies WHERE type IS NOT NULL GROUP BY type ORDER BY n DESC LIMIT 5"
    ).fetchall()

    lines = [
        "<b>Weekly report — Outreach</b>",
        "",
        f"Total companies   : <b>{stats['total_companies']}</b>",
        f"With a contact    : <b>{stats['companies_with_contacts']}</b>",
        f"Without a contact : <b>{stats['companies_without_contacts']}</b>",
        f"Total contacts    : <b>{stats['total_contacts']}</b>",
    ]

    if top_types:
        lines += ["", "<b>Top types:</b>"]
        for r in top_types:
            lines.append(f"  {r['type']} — {r['n']}")

    if pending:
        lines += ["", "<b>Next to process:</b>"]
        for c in pending:
            line = f"  {c['name']}"
            if c.get("city"):
                line += f" ({c['city']})"
            lines.append(line)

    send("\n".join(lines))


# ---------------------------------------------------------------------------
# Main polling loop
# ---------------------------------------------------------------------------

def process_message(msg: dict) -> None:
    """Route a single message to the appropriate handler."""
    user = msg.get("from", {})
    if user.get("id") != USER_ID:
        return  # Ignore messages not from the authorized operator

    text = msg.get("text", "").strip()
    if not text:
        return

    # Handle /add interactive flow
    if _add_state:
        if text.lower() in ("/cancel", "/stop"):
            _add_state.clear()
            send("Cancelled.")
            return
        handle_add_flow(text)
        return

    # Command routing
    if text.startswith("/help"):
        cmd_help()
    elif text.startswith("/prospects"):
        cmd_prospects()
    elif text.startswith("/pending"):
        cmd_pending()
    elif text.startswith("/contacts"):
        cmd_contacts()
    elif text.startswith("/search"):
        query = text[len("/search"):].strip()
        cmd_search(query)
    elif text.startswith("/add"):
        cmd_add()
    elif text.startswith("/enrich"):
        limit_str = text[len("/enrich"):].strip()
        cmd_enrich(limit_str)
    elif text.startswith("/export"):
        cmd_export()
    else:
        send("Unknown command. Type /help.")


def run_polling() -> None:
    print("Starting polling...", flush=True)
    offset = 0
    while True:
        updates = get_updates(offset=offset)
        for upd in updates:
            offset = upd["update_id"] + 1
            msg = upd.get("message")
            if msg:
                try:
                    process_message(msg)
                except Exception as e:
                    print(f"[handler error] {e}", flush=True)
                    send(f"Internal error: {e}")
        if not updates:
            time.sleep(0.1)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    if "--report" in sys.argv:
        send_report()
        sys.exit(0)
    else:
        run_polling()
