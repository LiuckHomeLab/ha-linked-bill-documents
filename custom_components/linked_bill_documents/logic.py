"""Pure helpers: link extraction, allowlist, PDF checks, email building."""
from __future__ import annotations

import hashlib
import html
import json
import re
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import format_datetime
from urllib.parse import parse_qs, quote, urljoin, urlparse, urlunparse

URL_RE = re.compile(r"https?://[^\s<>\"')]+", re.I)
HREF_RE = re.compile(r"<a\b[^>]*href=[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", re.I | re.S)
TAG_RE = re.compile(r"<[^>]+>")


def parse_hosts(value: str) -> list[str]:
    return [
        h.strip().lower().removeprefix("*.")
        for h in re.split(r"[,\s]+", value or "")
        if h.strip()
    ]


def host_allowed(url: str, allowed: list[str]) -> bool:
    p = urlparse(url)
    if p.scheme != "https" or not p.hostname:
        return False
    host = p.hostname.lower()
    return any(host == a or host.endswith("." + a) for a in allowed)


def extract_links(text: str, html_body: str = "") -> list[str]:
    found = []
    for raw in URL_RE.findall(text or ""):
        found.append(html.unescape(raw).rstrip(".,;"))
    for href, _label in HREF_RE.findall(html_body or ""):
        found.append(html.unescape(href).strip())
    return list(dict.fromkeys(u for u in found if u.startswith(("http://", "https://"))))


def find_pdf_link(page_url: str, page_html: str, allowed: list[str]) -> str | None:
    candidates = []
    for href, label in HREF_RE.findall(page_html or ""):
        url = urljoin(page_url, html.unescape(href).strip())
        label_text = TAG_RE.sub(" ", label).lower()
        score = 0
        if ".pdf" in urlparse(url).path.lower():
            score += 3
        if any(x in label_text for x in ("scarica pdf", "download pdf", "pdf")):
            score += 2
        if "scarica" in label_text or "download" in label_text:
            score += 1
        if score and host_allowed(url, allowed):
            candidates.append((score, url))
    return max(candidates)[1] if candidates else None


def is_pdf(data: bytes) -> bool:
    return data.startswith(b"%PDF-") and b"%%EOF" in data[-2048:]


def matches_filters(
    sender: str, subject: str, sender_contains: str, subject_contains: str
) -> bool:
    if sender_contains and sender_contains.lower() not in (sender or "").lower():
        return False
    if subject_contains and subject_contains.lower() not in (subject or "").lower():
        return False
    return True


def link_key(subject: str, url: str) -> str:
    """Dedup key known before downloading, so repeats cost no download."""
    return hashlib.sha256(f"{subject}\0{url}".encode()).hexdigest()


def dedup_key(message_id: str, subject: str, pdf: bytes) -> str:
    return hashlib.sha256(
        f"{message_id}\0{subject}\0".encode() + hashlib.sha256(pdf).digest()
    ).hexdigest()


def safe_filename(subject: str) -> str:
    m = re.search(r"([A-Za-z0-9_-]{6,})", subject or "")
    return f"{m.group(1) if m else 'bill'}.pdf"


DELIVERY_MARKER = "Bill document downloaded by Linked Bill Documents"
DELIVERY_HEADER = "x-linked-bill-documents"


def is_own_delivery(text: str = "", headers=None) -> bool:
    """True for a copy we delivered: it must never retrigger processing.

    The delivered copy keeps the original sender/subject, so it matches
    the filters again; without this guard it ends in a spurious
    "no allowlisted bill link" error (Duferco, 01/01/2027). The header
    is checked when the IMAP event/fetch exposes headers; the body
    marker is always present in the event text.
    """
    if DELIVERY_MARKER.lower() in (text or "").lower():
        return True
    if isinstance(headers, dict):
        return any(str(k).lower() == DELIVERY_HEADER for k in headers)
    if isinstance(headers, str):
        return DELIVERY_HEADER in headers.lower()
    return False


def build_delivery_email(
    *, sender: str, recipient: str, subject: str, pdf: bytes, filename: str
) -> bytes:
    """Email Billy imports. Body carries no link, so it cannot retrigger us."""
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = recipient
    msg["Subject"] = subject
    msg["Date"] = format_datetime(datetime.now(timezone.utc))
    msg["X-Linked-Bill-Documents"] = "1"
    msg.set_content(
        DELIVERY_MARKER + " from the link in the original email. PDF attached."
    )
    msg.add_attachment(pdf, maintype="application", subtype="pdf", filename=filename)
    return msg.as_bytes()


def normalize_url(url: str, allowed: list[str]) -> str:
    """Upgrade an allowlisted HTTP tracking link to HTTPS."""
    p = urlparse(url)
    if p.scheme == "http" and p.hostname:
        candidate = urlunparse(p._replace(scheme="https"))
        if host_allowed(candidate, allowed):
            return candidate
    return url


def allowed_links(text: str, html_body: str, allowed: list[str]) -> list[str]:
    """Extract links, upgrading allowlisted HTTP tracking links first.

    Filtering before the upgrade drops real bill links: Duferco sends
    http://urlNNNN.dufercoenergia.com/... tracking links, and
    host_allowed() only accepts HTTPS.
    """
    return [
        url
        for url in (normalize_url(u, allowed) for u in extract_links(text, html_body))
        if host_allowed(url, allowed)
    ]


KOINE_BACKEND = "https://backendebp.koinesolutions.it"
KOINE_BACKEND_HOST = "backendebp.koinesolutions.it"


def parse_json_object(data: bytes | str) -> dict:
    """Parse a JSON object regardless of the response Content-Type.

    Koine's public-access/document endpoints return JSON without a JSON
    Content-Type, so aiohttp's ``response.json()`` rejects valid bodies.
    """
    if isinstance(data, bytes):
        data = data.decode("utf-8", "ignore")
    parsed = json.loads(data)
    if not isinstance(parsed, dict):
        raise ValueError("expected a JSON object")
    return parsed


def koine_api_urls(page_url: str, backend: str) -> tuple[str, str] | None:
    """Public-access and document-info URLs for a Koine interactive bill."""
    p = urlparse(page_url)
    crypto_id = (parse_qs(p.query).get("id") or [""])[0]
    if not p.path.rstrip("/").endswith("/bollettainterattiva") or not crypto_id:
        return None
    query = p.query
    return (
        f"{backend}/api/public/access?{query}",
        f"{backend}/api/bollettainterattiva/document/{quote(crypto_id, safe='')}?noTrack=1",
    )
