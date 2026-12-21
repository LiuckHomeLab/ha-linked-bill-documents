"""Pure helpers: link extraction, allowlist, PDF checks, email building."""
from __future__ import annotations
import hashlib, html, re
from email.message import EmailMessage
from email.utils import format_datetime
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

URL_RE = re.compile(r"https?://[^\s<>\"')]+", re.I)
HREF_RE = re.compile(r"<a\b[^>]*href=[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", re.I|re.S)
TAG_RE = re.compile(r"<[^>]+>")

def parse_hosts(value: str) -> list[str]:
    return [h.strip().lower().removeprefix("*.") for h in re.split(r"[,\s]+", value or "") if h.strip()]

def host_allowed(url: str, allowed: list[str]) -> bool:
    p=urlparse(url)
    if p.scheme != "https" or not p.hostname: return False
    host=p.hostname.lower()
    return any(host==a or host.endswith("."+a) for a in allowed)

def extract_links(text: str, html_body: str = "") -> list[str]:
    found=[]
    for raw in URL_RE.findall(text or ""):
        found.append(html.unescape(raw).rstrip(".,;"))
    for href,_label in HREF_RE.findall(html_body or ""):
        found.append(html.unescape(href).strip())
    return list(dict.fromkeys(u for u in found if u.startswith(("http://","https://"))))

def find_pdf_link(page_url: str, page_html: str, allowed: list[str]) -> str|None:
    candidates=[]
    for href,label in HREF_RE.findall(page_html or ""):
        url=urljoin(page_url, html.unescape(href).strip())
        label_text=TAG_RE.sub(" ", label).lower()
        score=0
        if ".pdf" in urlparse(url).path.lower(): score+=3
        if any(x in label_text for x in ("scarica pdf","download pdf","pdf")): score+=2
        if "scarica" in label_text or "download" in label_text: score+=1
        if score and host_allowed(url, allowed): candidates.append((score,url))
    return max(candidates)[1] if candidates else None

def is_pdf(data: bytes) -> bool:
    return data.startswith(b"%PDF-") and b"%%EOF" in data[-2048:]

def dedup_key(message_id: str, subject: str, pdf: bytes) -> str:
    return hashlib.sha256(f"{message_id}\0{subject}\0".encode()+hashlib.sha256(pdf).digest()).hexdigest()

def safe_filename(subject: str) -> str:
    m=re.search(r"([A-Za-z0-9_-]{6,})", subject or "")
    return f"{m.group(1) if m else 'bill'}.pdf"

def build_delivery_email(*, sender: str, recipient: str, subject: str, body: str, pdf: bytes, filename: str) -> bytes:
    msg=EmailMessage()
    msg["From"]=sender; msg["To"]=recipient; msg["Subject"]=subject
    msg["Date"]=format_datetime(datetime.now(timezone.utc))
    msg["X-Linked-Bill-Documents"]="1"
    msg.set_content(body or "Bill document downloaded from the linked page in the original email.")
    msg.add_attachment(pdf, maintype="application", subtype="pdf", filename=filename)
    return msg.as_bytes()
