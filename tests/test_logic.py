import importlib.util
import pathlib
import sys

spec = importlib.util.spec_from_file_location(
    "logic",
    pathlib.Path(__file__).parents[1]
    / "custom_components/linked_bill_documents/logic.py",
)
logic = importlib.util.module_from_spec(spec)
sys.modules["logic"] = logic
spec.loader.exec_module(logic)
from logic import *  # noqa: E402,F403


def test_allowlist():
    a = parse_hosts("example.com, docs.test")
    assert host_allowed("https://bill.example.com/x", a)
    assert not host_allowed("http://bill.example.com/x", a)
    assert not host_allowed("https://example.com.evil.test/x", a)


def test_extract_and_pdf_link():
    assert extract_links(
        "see https://example.com/bill.", '<a href="https://example.com/a">x</a>'
    ) == ["https://example.com/bill", "https://example.com/a"]
    page = '<a href="/x">Home</a><a href="/bill.pdf">Scarica PDF</a>'
    assert find_pdf_link("https://example.com/page", page, ["example.com"]) == (
        "https://example.com/bill.pdf"
    )


def test_filters_and_link_key():
    assert matches_filters(
        "noreply@dufercoenergia.com", "Fattura Nr. 123", "dufercoenergia", "Fattura Nr."
    )
    assert not matches_filters("promo@example.com", "Fattura Nr. 123", "duferco", "")
    assert matches_filters("anyone@example.com", "anything", "", "")
    assert link_key("Fattura 1", "https://example.com/a") != link_key(
        "Fattura 2", "https://example.com/a"
    )


def test_pdf_dedup_email():
    pdf = b"%PDF-1.4\n%%EOF"
    assert is_pdf(pdf)
    assert not is_pdf(b"<html>")
    assert dedup_key("1", "Fattura 123456", pdf) != dedup_key("2", "Fattura 123456", pdf)
    raw = build_delivery_email(
        sender="a@example.com",
        recipient="b@example.com",
        subject="Fattura Nr. 123456",
        pdf=pdf,
        filename="123456.pdf",
    )
    assert b"X-Linked-Bill-Documents: 1" in raw and b"application/pdf" in raw
    # No link in the delivered body: it must not retrigger the download.
    assert b"http" not in raw.split(b"application/pdf")[0].lower().split(b"\r\n\r\n", 1)[-1]


def test_normalize_and_koine_urls():
    allowed = parse_hosts("dufercoenergia.com, backendebp.koinesolutions.it")
    assert normalize_url("http://url.dufercoenergia.com/x", allowed) == (
        "https://url.dufercoenergia.com/x"
    )
    assert normalize_url("http://evil.test/x", allowed) == "http://evil.test/x"
    urls = koine_api_urls(
        "https://bollettadigitale.dufercoenergia.com/bollettainterattiva?id=abc..",
        "https://backendebp.koinesolutions.it",
    )
    assert urls[0].endswith("/api/public/access?id=abc..")
    assert urls[1].endswith("/api/bollettainterattiva/document/abc..?noTrack=1")
    assert koine_api_urls("https://example.com/page", "https://backend.test") is None


def test_allowed_links_upgrades_http_tracking_links():
    # Regression 01/01/2027: the real Duferco mail carries an HTTP
    # tracking link; filtering before the HTTPS upgrade dropped it and
    # the first real delivery failed with "no allowlisted bill link".
    allowed = parse_hosts("dufercoenergia.com, mailing-lists.it")
    html = (
        '<a href="http://url4377.dufercoenergia.com/ls/click?upn=abc">'
        "Clicca qui</a>"
        '<a href="http://evil.test/x">x</a>'
    )
    assert allowed_links("", html, allowed) == [
        "https://url4377.dufercoenergia.com/ls/click?upn=abc"
    ]
    assert allowed_links(
        "bolletta http://url4377.dufercoenergia.com/ls/click?upn=abc fine",
        "",
        allowed,
    ) == ["https://url4377.dufercoenergia.com/ls/click?upn=abc"]


def test_parse_json_object_without_content_type():
    # Koine returns JSON bodies without a JSON Content-Type.
    assert parse_json_object(b'{"token":"x","detail":"y"}') == {
        "token": "x",
        "detail": "y",
    }
    try:
        parse_json_object(b"[]")
    except ValueError:
        pass
    else:
        raise AssertionError("non-object JSON must be rejected")
