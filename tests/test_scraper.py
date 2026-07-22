"""Tests for sources/eye_of_riyadh.py — parse_company_card and _infer_type."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sources.eye_of_riyadh import parse_company_card, _infer_type

# ---------------------------------------------------------------------------
# Sample page text — trimmed from a real Eye of Riyadh detail page scrape
# ---------------------------------------------------------------------------

_SAMPLE_NHC = """\
![Instagram Icon]
![Eye of Riyadh]
![NHC National Housing Company]
17 Shawwal 1447 - 5 April 2026 Sign In/Sign Up
HOME
NEWS
EVENTS
BUSINESS DIRECTORY
عربي
DIRECTORY > REAL ESTATE > REAL ESTATE DEVELOPMENT COMPANIES
Sponsored by:
Share this page:
WhatsApp
X
LinkedIn
Facebook
Email
Share
NHC National Housing Company
Listed in :
Government Sectors > Other
Real Estate > Real Estate Development Companies


Riyadh
 920033499, 966 11 837 2800
info@nhc.sa
beta.nhc.sa
 Profile


NHC was established in 2016 under Royal Decree No. 7262, on 8/2/1437 AH to be the investment arm of the initiatives and programs of the Ministry of Municipal and Rural Affairs and Housing in the real estate, residential and commercial sectors.

Contact NHC National Housing Company
"""

_SAMPLE_LADUN = """\
![Eye of Riyadh]
![Ladun Investment]
17 Shawwal 1447 - 5 April 2026 Sign In/Sign Up
HOME
DIRECTORY > REAL ESTATE > REAL ESTATE DEVELOPMENT COMPANIES
Sponsored by:
Share this page:
WhatsApp
X
LinkedIn
Facebook
Email
Share
Ladun Investment
Listed in :
Real Estate > Real Estate Development Companies


Riyadh
966 9200 11560
info@ladun.sa
ladun.sa

Ladun Investment Company Was Established In 1968, And Its Successes And Achievements Continued Until It Became A Saudi Joint Stock Company.

Contact Ladun Investment
"""

_SAMPLE_RAFEA = """\
![Eye of Riyadh]
![Rafea Development]
HOME
DIRECTORY > REAL ESTATE > REAL ESTATE DEVELOPMENT COMPANIES
Share
Rafea Development
Listed in :
Real Estate > Real Estate Development Companies


Riyadh
920034646
sales@rafeaco-ksa.com
rafeadev.sa

With more than twenty years of experience, we had the forefront in providing distinguished real estate service.

Contact Rafea Development
"""

_SAMPLE_NO_LISTED = """\
Some random page with no Listed in marker.
Just navigation and footers.
"""

_SAMPLE_INVESTOR = """\
HOME
DIRECTORY > REAL ESTATE > REAL ESTATE INVESTMENT
Share
Al Rajhi REIT Fund
Listed in :
Real Estate > Real Estate Investment


Riyadh
info@alrajhi-reit.com
alrajhi-capital.com

Al Rajhi REIT is a Shariah-compliant real estate investment fund focused on income-generating assets.

Contact Al Rajhi REIT Fund
"""

_SAMPLE_BROKER = """\
HOME
DIRECTORY > REAL ESTATE > REAL ESTATE BROKERAGE
Share
Century 21 Riyadh
Listed in :
Real Estate > Real Estate Brokerage Companies


Riyadh
info@century21.sa
century21.sa

Century 21 provides brokerage and property marketing services across Saudi Arabia.

Contact Century 21 Riyadh
"""


# ---------------------------------------------------------------------------
# Tests for parse_company_card
# ---------------------------------------------------------------------------

class TestParseCompanyCard:
    def test_parses_nhc_name(self):
        result = parse_company_card(_SAMPLE_NHC)
        assert result["name"] == "NHC National Housing Company"

    def test_parses_nhc_city(self):
        result = parse_company_card(_SAMPLE_NHC)
        assert result["city"] == "Riyadh"

    def test_parses_nhc_email(self):
        result = parse_company_card(_SAMPLE_NHC)
        assert result["email"] == "info@nhc.sa"

    def test_parses_nhc_website(self):
        result = parse_company_card(_SAMPLE_NHC)
        assert result["website"] == "beta.nhc.sa"

    def test_parses_nhc_categories(self):
        result = parse_company_card(_SAMPLE_NHC)
        assert any("Real Estate" in c for c in result["categories"])

    def test_parses_nhc_description_not_empty(self):
        result = parse_company_card(_SAMPLE_NHC)
        assert len(result["description"]) > 20

    def test_parses_nhc_source(self):
        result = parse_company_card(_SAMPLE_NHC)
        assert result["source"] == "eyeofriyadh"

    def test_parses_ladun_name(self):
        result = parse_company_card(_SAMPLE_LADUN)
        assert result["name"] == "Ladun Investment"

    def test_parses_ladun_phone(self):
        result = parse_company_card(_SAMPLE_LADUN)
        assert "9200" in result["phone"]

    def test_parses_rafea_email(self):
        result = parse_company_card(_SAMPLE_RAFEA)
        assert result["email"] == "sales@rafeaco-ksa.com"

    def test_parses_rafea_website(self):
        result = parse_company_card(_SAMPLE_RAFEA)
        assert result["website"] == "rafeadev.sa"

    def test_returns_empty_dict_on_no_listed_in(self):
        result = parse_company_card(_SAMPLE_NO_LISTED)
        assert result == {}

    def test_returns_empty_dict_on_empty_string(self):
        result = parse_company_card("")
        assert result == {}

    def test_returns_empty_dict_on_none(self):
        result = parse_company_card(None)
        assert result == {}

    def test_has_required_keys(self):
        result = parse_company_card(_SAMPLE_NHC)
        for key in ("name", "city", "type", "sector", "website", "description", "source"):
            assert key in result, f"Missing key: {key}"

    def test_sector_is_real_estate(self):
        result = parse_company_card(_SAMPLE_NHC)
        assert result["sector"] == "real_estate"


# ---------------------------------------------------------------------------
# Tests for _infer_type
# ---------------------------------------------------------------------------

class TestInferType:
    def test_developer_from_category(self):
        t = _infer_type("Real Estate Development Companies", "")
        assert t == "developer"

    def test_investor_from_category(self):
        t = _infer_type("Real Estate Investment", "")
        assert t == "investor"

    def test_broker_from_category(self):
        t = _infer_type("Real Estate Brokerage", "")
        assert t == "broker"

    def test_investor_inferred_for_reit(self):
        result = parse_company_card(_SAMPLE_INVESTOR)
        assert result["type"] == "investor"

    def test_broker_inferred(self):
        result = parse_company_card(_SAMPLE_BROKER)
        assert result["type"] == "broker"

    def test_developer_inferred_for_nhc(self):
        # NHC's description mentions "investment arm" so it correctly resolves to "mixed"
        # (developer + investor signals in text)
        result = parse_company_card(_SAMPLE_NHC)
        assert result["type"] in ("developer", "mixed")

    def test_mixed_when_both_dev_and_inv(self):
        t = _infer_type("Real Estate Development Companies", "investment fund development projects")
        assert t == "mixed"

    def test_unknown_falls_back_to_mixed(self):
        t = _infer_type("", "")
        assert t == "mixed"
