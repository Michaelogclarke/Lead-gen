from leadgen import geo


def test_bt_postcode_is_ni():
    assert geo.detect_country(address="12 Hill St, Newry BT34 1AB") == "NI"


def test_eircode_is_ie():
    assert geo.detect_country(address="Main St, Dundalk, Co. Louth A91 X2Y3") == "IE"


def test_county_and_phone():
    assert geo.detect_country(county="Co. Tyrone") == "NI"
    assert geo.detect_country(county="Kerry") == "IE"
    assert geo.detect_country(phone="028 9012 3456") == "NI"
    assert geo.detect_country(phone="+353 87 123 4567") == "IE"


def test_town_from_config():
    towns = {"IE": ["Sligo"], "NI": ["Omagh"]}
    assert geo.detect_country(town="omagh", towns=towns) == "NI"
    assert geo.detect_country(town="Nowhere", towns=towns) is None


def test_normalise_phone():
    assert geo.normalise_phone("028 9012 3456") == "+442890123456"
    assert geo.normalise_phone("07700 900123") == "+447700900123"
    assert geo.normalise_phone("087 123 4567") == "+353871234567"
    assert geo.normalise_phone("00353 1 234 5678") == "+35312345678"
    assert geo.normalise_phone("123") is None


def test_company_and_names():
    assert geo.is_company_name("Murphy Plumbing Ltd") is True
    assert geo.is_company_name("Seán's Barbers") is None
    assert geo.normalise_name("O'Neill & Sons Limited") == "o neill and sons"


def test_social_urls():
    assert geo.is_social_url("https://www.facebook.com/joesplumbing")
    assert geo.is_social_url("linktr.ee/salon")
    assert not geo.is_social_url("https://joesplumbing.ie")
    assert geo.domain("https://www.Example.ie/about") == "example.ie"
