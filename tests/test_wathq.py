#!/usr/bin/env python3
"""Tests for sources/wathq.py"""

import sys
from pathlib import Path

# Ensure project root is on sys.path when running directly
sys.path.insert(0, str(Path(__file__).parent.parent))


def test_wathq_parse_cr_response():
    from sources.wathq import parse_cr_record

    record = {
        "crNumber": "1010123456",
        "crName": "شركة التطوير العقاري",
        "crMainActivity": "Real Estate Development",
        "location": {"city": "Riyadh"},
        "capital": 10000000,
        "status": {"name": "Active"},
    }
    result = parse_cr_record(record)

    assert result["name_ar"] == "شركة التطوير العقاري"
    assert result["city"] == "Riyadh"
    assert result["source"] == "wathq"
    assert result["type"] == "developer"


def test_wathq_parse_cr_infers_reit():
    from sources.wathq import parse_cr_record

    record = {
        "crNumber": "2050000001",
        "crName": "صندوق الاستثمار العقاري",
        "crMainActivity": "Real Estate Investment Trust Fund management",
        "location": {"city": "Jeddah"},
        "capital": 1_000_000_000,
        "status": {"name": "Active"},
    }
    result = parse_cr_record(record)
    assert result["type"] == "reit_fund"
    assert result["size_estimate"] == "large"
    assert result["city"] == "Jeddah"


def test_wathq_parse_cr_infers_broker():
    from sources.wathq import parse_cr_record

    record = {
        "crNumber": "3050000001",
        "crName": "وساطة عقارية",
        "crMainActivity": "Real estate brokerage and marketing services",
        "location": {"city": "Dammam"},
        "capital": 500_000,
        "status": {"name": "Active"},
    }
    result = parse_cr_record(record)
    assert result["type"] == "broker"
    assert result["size_estimate"] == "micro"


def test_wathq_parse_cr_size_estimates():
    from sources.wathq import _estimate_size

    assert _estimate_size(None) == "unknown"
    assert _estimate_size(0) == "micro"
    assert _estimate_size(999_999) == "micro"
    assert _estimate_size(1_000_000) == "small"
    assert _estimate_size(49_999_999) == "small"
    assert _estimate_size(50_000_000) == "medium"
    assert _estimate_size(499_999_999) == "medium"
    assert _estimate_size(500_000_000) == "large"
    assert _estimate_size(5_000_000_000) == "large"


def test_wathq_parse_cr_missing_fields():
    from sources.wathq import parse_cr_record

    # Minimal record with missing optional fields
    record = {"crNumber": "1010000000"}
    result = parse_cr_record(record)
    assert result["source"] == "wathq"
    assert result["type"] == "real_estate"
    assert result["size_estimate"] == "unknown"
    assert result["city"] == ""
    assert result["name"] == ""


def test_wathq_no_api_key_returns_empty(monkeypatch):
    """query_companies() must return [] when no API key is set."""
    import sources.wathq as wathq_mod
    original_key = wathq_mod.WATHQ_API_KEY

    try:
        monkeypatch.setattr(wathq_mod, "WATHQ_API_KEY", "")
        result = wathq_mod.query_companies()
        assert result == []
    finally:
        monkeypatch.setattr(wathq_mod, "WATHQ_API_KEY", original_key)


if __name__ == "__main__":
    # Run tests directly (without pytest)
    import traceback

    tests = [
        test_wathq_parse_cr_response,
        test_wathq_parse_cr_infers_reit,
        test_wathq_parse_cr_infers_broker,
        test_wathq_parse_cr_size_estimates,
        test_wathq_parse_cr_missing_fields,
    ]

    passed = 0
    failed = 0
    for test_fn in tests:
        try:
            test_fn()
            print(f"  PASS  {test_fn.__name__}")
            passed += 1
        except Exception as e:
            print(f"  FAIL  {test_fn.__name__}: {e}")
            traceback.print_exc()
            failed += 1

    print(f"\n{passed} passed, {failed} failed")
