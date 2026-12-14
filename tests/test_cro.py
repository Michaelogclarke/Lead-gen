from leadgen.sources.cro import _col, county_and_town, split_address

HEADERS = ["company_num", "company_name", "company_status_code", "company_status",
           "company_type_code", "company_type", "company_reg_date", "company_address_1"]


def test_columns_prefer_real_fields_over_codes():
    assert _col(HEADERS, "status", avoid=("date",), exact="company_status") == "company_status"
    assert _col(HEADERS, "status", avoid=("date",)) == "company_status"  # keyword fallback skips *_code
    assert _col(HEADERS, "type", avoid=("date",)) == "company_type"


def test_address_parsing():
    parts = split_address(["CURRAN FOODS LIMITED", "NORTHERN INDUSTRIAL PARK",
                           "CO WATERFORD,WATERFORD", "CO WATERFORD, WATERFORD, IRELAND"])
    assert parts == ["CURRAN FOODS LIMITED", "NORTHERN INDUSTRIAL PARK", "CO WATERFORD", "WATERFORD"]
    assert county_and_town(parts) == ("Waterford", "Waterford")


def test_dublin_postal_district():
    parts = split_address(["12 MAIN STREET", "RATHMINES", "DUBLIN 6"])
    county, town = county_and_town(parts)
    assert county == "Dublin"
    assert town == "Dublin 6"
