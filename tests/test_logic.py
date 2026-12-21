import sys,pathlib
import importlib.util
spec=importlib.util.spec_from_file_location("logic",pathlib.Path(__file__).parents[1]/"custom_components/linked_bill_documents/logic.py")
logic=importlib.util.module_from_spec(spec); sys.modules["logic"]=logic; spec.loader.exec_module(logic)
from logic import *
def test_allowlist():
    a=parse_hosts("example.com, docs.test")
    assert host_allowed("https://bill.example.com/x",a)
    assert not host_allowed("http://bill.example.com/x",a)
    assert not host_allowed("https://example.com.evil.test/x",a)
def test_extract_and_pdf_link():
    assert extract_links("see https://example.com/bill.",'<a href="https://example.com/a">x</a>')==["https://example.com/bill","https://example.com/a"]
    page='<a href="/x">Home</a><a href="/bill.pdf">Scarica PDF</a>'
    assert find_pdf_link("https://example.com/page",page,["example.com"])=="https://example.com/bill.pdf"
def test_pdf_dedup_email():
    pdf=b"%PDF-1.4\n%%EOF"; assert is_pdf(pdf); assert not is_pdf(b"<html>")
    assert dedup_key("1","Fattura 123456",pdf)!=dedup_key("2","Fattura 123456",pdf)
    raw=build_delivery_email(sender="a@example.com",recipient="b@example.com",subject="Fattura Nr. 123456",body="x",pdf=pdf,filename="123456.pdf")
    assert b"X-Linked-Bill-Documents: 1" in raw and b"application/pdf" in raw
