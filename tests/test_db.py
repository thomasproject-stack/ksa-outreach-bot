import os
import sys
import sqlite3
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import db


@pytest.fixture
def test_db(tmp_path):
    """Create a fresh in-memory-like DB for each test."""
    db_path = tmp_path / "test.db"
    conn = db.init_db(str(db_path))
    yield conn
    conn.close()


def test_init_creates_tables(test_db):
    cursor = test_db.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables = {row[0] for row in cursor.fetchall()}
    assert "companies" in tables
    assert "contacts" in tables
    assert "outreach" in tables
    assert "sequences" in tables


def test_insert_company(test_db):
    cid = db.insert_company(test_db, {
        "name": "Dar Al Arkan",
        "name_ar": "دار الأركان",
        "city": "Riyadh",
        "type": "developer",
        "sector": "residential",
        "website": "https://daralarkan.com",
        "size_estimate": "large",
        "source": "eye_of_riyadh",
        "description": "Major Saudi developer",
    })
    assert cid is not None
    row = test_db.execute("SELECT name, city, type FROM companies WHERE id = ?", (cid,)).fetchone()
    assert row[0] == "Dar Al Arkan"
    assert row[1] == "Riyadh"
    assert row[2] == "developer"


def test_deduplicate_same_name_city(test_db):
    c1 = db.insert_company(test_db, {"name": "Dar Al Arkan", "city": "Riyadh", "source": "eye_of_riyadh"})
    c2 = db.insert_company(test_db, {"name": "DAR ALARKAN", "city": "Riyadh", "source": "bayut"})
    assert c1 == c2  # Should return same ID, not create duplicate


def test_deduplicate_different_city_creates_new(test_db):
    c1 = db.insert_company(test_db, {"name": "Emaar", "city": "Riyadh", "source": "eye_of_riyadh"})
    c2 = db.insert_company(test_db, {"name": "Emaar", "city": "Jeddah", "source": "bayut"})
    assert c1 != c2  # Different cities = different entries


def test_insert_contact(test_db):
    cid = db.insert_company(test_db, {"name": "TestCo", "city": "Riyadh", "source": "test"})
    contact_id = db.insert_contact(test_db, {
        "company_id": cid,
        "name": "Ahmed Al-Rashid",
        "title": "CEO",
        "email": "ahmed@testco.com",
        "phone_whatsapp": "+966501234567",
    })
    assert contact_id is not None
    row = test_db.execute("SELECT name, title FROM contacts WHERE id = ?", (contact_id,)).fetchone()
    assert row[0] == "Ahmed Al-Rashid"
    assert row[1] == "CEO"


def test_get_companies_without_contacts(test_db):
    c1 = db.insert_company(test_db, {"name": "WithContact", "city": "Riyadh", "source": "test"})
    c2 = db.insert_company(test_db, {"name": "NoContact", "city": "Jeddah", "source": "test"})
    db.insert_contact(test_db, {"company_id": c1, "name": "Someone", "email": "a@b.com"})
    pending = db.get_companies_without_contacts(test_db)
    assert len(pending) == 1
    assert pending[0]["name"] == "NoContact"


def test_get_stats(test_db):
    db.insert_company(test_db, {"name": "Co1", "city": "Riyadh", "source": "test"})
    db.insert_company(test_db, {"name": "Co2", "city": "Jeddah", "source": "test"})
    stats = db.get_stats(test_db)
    assert stats["total_companies"] == 2
    assert stats["total_contacts"] == 0
    assert stats["companies_without_contacts"] == 2


def test_search_companies(test_db):
    db.insert_company(test_db, {"name": "ROSHN Real Estate", "city": "Riyadh", "source": "pif", "type": "developer"})
    db.insert_company(test_db, {"name": "Sumou Investment", "city": "Jeddah", "source": "tadawul", "type": "investor"})
    results = db.search_companies(test_db, "roshn")
    assert len(results) == 1
    assert results[0]["name"] == "ROSHN Real Estate"
