from datetime import date

from leadgen.enrich import audit, contacts

GOOD = """<!doctype html><html><head><title>Kelly Electrical | Sligo electricians</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="description" content="Domestic and commercial electricians in Sligo."></head>
<body><h1>Kelly Electrical</h1><p>{filler}</p>
<form><input type="email" name="email"><textarea></textarea></form>
<a href="tel:+353711234567">Call us</a> <a href="mailto:info@kellyelectrical.ie">Email</a>
<a href="https://www.facebook.com/kellyelectrical">Facebook</a>
<footer>&copy; 2026 Kelly Electrical</footer></body></html>""".format(filler="Reliable work. " * 40)

BAD = """<html><head></head><body><p>Welcome to our site</p>
<img src="https://static.wixstatic.com/media/x.jpg">
<footer>© 2017 Joe's Cafe</footer></body></html>"""


def test_good_site_scores_well():
    r = audit.analyse("kellyelectrical.ie", "https://kellyelectrical.ie/", GOOD, 900, today=date(2026, 12, 14))
    assert r.https and r.mobile_viewport and r.has_contact_form
    assert r.copyright_year == 2026
    assert r.issues == []
    assert r.score == 100
    assert audit.website_status(r, "kellyelectrical.ie") == "ok"


def test_bad_site_flags_issues():
    r = audit.analyse("joescafe.ie", "http://joescafe.ie/", BAD, 5200, today=date(2026, 12, 14))
    text = " ".join(r.issues)
    assert "No HTTPS" in text
    assert "Not mobile-friendly" in text
    assert "copyright 2017" in text
    assert "Slow to load" in text
    assert r.builder == "Wix"
    assert r.score < 40
    assert audit.website_status(r, "joescafe.ie") == "poor"


def test_free_subdomain():
    r = audit.analyse("x", "https://joescafe.wixsite.com/home", GOOD, 500, today=date(2026, 12, 14))
    assert r.builder == "Wix (free plan)"
    assert any("free builder" in i for i in r.issues)


def test_booking_detected():
    html = GOOD.replace("Call us", "Book now on Fresha")
    r = audit.analyse("x", "https://x.ie", html, 500, today=date(2026, 12, 14))
    assert r.has_booking


def test_no_site_status():
    assert audit.website_status(None, None) == "none"
    assert audit.website_status(audit.AuditResult(url="x"), "x.ie") == "poor"


def test_contacts_extracted():
    c = contacts.extract(GOOD)
    assert c.email == "info@kellyelectrical.ie"
    assert c.phone == "+353711234567"
    assert c.facebook_url == "https://www.facebook.com/kellyelectrical"


def test_junk_emails_ignored():
    c = contacts.extract("<body>Contact 12345@sentry.wixpress.com or hello@salon.ie</body>")
    assert c.email == "hello@salon.ie"
