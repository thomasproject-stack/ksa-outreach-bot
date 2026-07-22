"""SQLite database for outreach prospects."""

import re
import sqlite3
from datetime import datetime, timezone


def _normalize_name(name: str) -> str:
    """Normalize company name for dedup: lowercase, remove spaces/punctuation."""
    name = name.lower().strip()
    name = re.sub(r"[^a-z0-9\u0600-\u06ff]", "", name)  # keep latin + arabic chars + digits
    return name


def init_db(path: str = "prospects.db") -> sqlite3.Connection:
    """Create tables and return connection."""
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS companies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            name_ar TEXT,
            name_normalized TEXT,
            city TEXT,
            type TEXT,
            sector TEXT,
            website TEXT,
            size_estimate TEXT,
            source TEXT,
            description TEXT,
            notes TEXT,
            scraped_at TEXT,
            created_at TEXT DEFAULT (datetime('now')),
            UNIQUE(name_normalized, city)
        );

        CREATE TABLE IF NOT EXISTS contacts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company_id INTEGER NOT NULL REFERENCES companies(id),
            name TEXT NOT NULL,
            title TEXT,
            email TEXT,
            phone_whatsapp TEXT,
            linkedin TEXT,
            language TEXT DEFAULT 'en',
            added_at TEXT DEFAULT (datetime('now')),
            added_by TEXT DEFAULT 'manual'
        );

        CREATE TABLE IF NOT EXISTS outreach (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            contact_id INTEGER NOT NULL REFERENCES contacts(id),
            channel TEXT NOT NULL,
            step INTEGER NOT NULL,
            message TEXT,
            sent_at TEXT,
            opened INTEGER DEFAULT 0,
            replied INTEGER DEFAULT 0,
            reply_text TEXT,
            reply_at TEXT
        );

        CREATE TABLE IF NOT EXISTS sequences (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            contact_id INTEGER NOT NULL REFERENCES contacts(id),
            status TEXT DEFAULT 'pending',
            current_step INTEGER DEFAULT 0,
            started_at TEXT,
            next_action_at TEXT,
            paused_reason TEXT,
            qualified_at TEXT,
            booked_at TEXT,
            stopped_reason TEXT,
            created_at TEXT DEFAULT (datetime('now'))
        );
    """)
    conn.commit()
    return conn


def insert_company(conn: sqlite3.Connection, data: dict) -> int:
    """Insert company with dedup. Returns existing ID if duplicate found."""
    name = data.get("name", "").strip()
    city = (data.get("city") or "").strip() or None
    normalized = _normalize_name(name)

    # Check for existing with same normalized name + city
    row = conn.execute(
        "SELECT id FROM companies WHERE name_normalized = ? AND city IS ?",
        (normalized, city),
    ).fetchone()

    if row:
        # Update source if new source adds info
        existing_source = conn.execute("SELECT source FROM companies WHERE id = ?", (row["id"],)).fetchone()["source"]
        new_source = data.get("source", "")
        if new_source and new_source not in (existing_source or ""):
            combined = f"{existing_source},{new_source}" if existing_source else new_source
            conn.execute("UPDATE companies SET source = ? WHERE id = ?", (combined, row["id"]))
            conn.commit()
        return row["id"]

    now = datetime.now(timezone.utc).isoformat()
    cursor = conn.execute(
        """INSERT INTO companies (name, name_ar, name_normalized, city, type, sector, website,
           size_estimate, source, description, notes, scraped_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            name,
            data.get("name_ar"),
            normalized,
            city,
            data.get("type"),
            data.get("sector"),
            data.get("website"),
            data.get("size_estimate"),
            data.get("source"),
            data.get("description"),
            data.get("notes"),
            now,
        ),
    )
    conn.commit()
    return cursor.lastrowid


def insert_contact(conn: sqlite3.Connection, data: dict) -> int:
    """Insert a contact linked to a company."""
    cursor = conn.execute(
        """INSERT INTO contacts (company_id, name, title, email, phone_whatsapp, linkedin, language)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            data["company_id"],
            data["name"],
            data.get("title"),
            data.get("email"),
            data.get("phone_whatsapp"),
            data.get("linkedin"),
            data.get("language", "en"),
        ),
    )
    conn.commit()
    return cursor.lastrowid


def get_companies_without_contacts(conn: sqlite3.Connection, limit: int = 50) -> list[dict]:
    """Return companies that have no contacts yet."""
    rows = conn.execute(
        """SELECT c.id, c.name, c.city, c.type, c.source, c.website
           FROM companies c
           LEFT JOIN contacts co ON co.company_id = c.id
           WHERE co.id IS NULL
           ORDER BY c.created_at DESC
           LIMIT ?""",
        (limit,),
    ).fetchall()
    return [dict(r) for r in rows]


def get_stats(conn: sqlite3.Connection) -> dict:
    """Return overview stats."""
    total = conn.execute("SELECT COUNT(*) FROM companies").fetchone()[0]
    with_contacts = conn.execute(
        "SELECT COUNT(DISTINCT company_id) FROM contacts"
    ).fetchone()[0]
    total_contacts = conn.execute("SELECT COUNT(*) FROM contacts").fetchone()[0]
    return {
        "total_companies": total,
        "total_contacts": total_contacts,
        "companies_with_contacts": with_contacts,
        "companies_without_contacts": total - with_contacts,
    }


def search_companies(conn: sqlite3.Connection, query: str, limit: int = 20) -> list[dict]:
    """Search companies by name (case-insensitive LIKE)."""
    rows = conn.execute(
        """SELECT id, name, city, type, sector, website, source
           FROM companies
           WHERE name LIKE ? OR name_ar LIKE ? OR city LIKE ?
           ORDER BY name
           LIMIT ?""",
        (f"%{query}%", f"%{query}%", f"%{query}%", limit),
    ).fetchall()
    return [dict(r) for r in rows]
