"""Native IMAP event -> allowlisted HTTPS download -> IMAP APPEND delivery.

Detection is done by Home Assistant's built-in IMAP integration: this
integration only listens to its ``imap_content`` events and calls its
``imap.fetch`` action for the full body. The native integration has no
append/send action, so delivery reuses the credentials already stored in
the selected native IMAP config entry; nothing is asked twice.
"""
from __future__ import annotations

import asyncio
import base64
import imaplib
import logging
import ssl
from datetime import datetime, timezone
from typing import Any

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store

from .const import (
    CONF_ALLOWED_HOSTS,
    CONF_IMAP_ENTRY,
    CONF_LINK_TEXT,
    CONF_MAX_MB,
    CONF_SENDER,
    CONF_SUBJECT,
    CONF_TARGET_FOLDER,
    DEFAULT_FOLDER,
    DEFAULT_MAX_MB,
    DOMAIN,
    IMAP_DOMAIN,
)
from .logic import (
    allowed_links,
    build_delivery_email,
    find_pdf_link,
    host_allowed,
    is_own_delivery,
    is_pdf,
    KOINE_BACKEND,
    KOINE_BACKEND_HOST,
    link_key,
    koine_api_urls,
    parse_json_object,
    matches_filters,
    normalize_url,
    parse_hosts,
    safe_filename,
)

_LOGGER = logging.getLogger(__name__)


class LinkedBillManager:
    def __init__(self, hass: HomeAssistant, entry) -> None:
        self.hass = hass
        self.entry = entry
        self.cfg = {**entry.data, **entry.options}
        self.store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self.seen: set[str] = set()
        self.status = "waiting"
        self.last_delivery: datetime | None = None
        self.last_subject: str | None = None
        self.last_error: str | None = None
        self.delivered = 0
        self.errors = 0
        self._lock = asyncio.Lock()

    async def async_load(self) -> None:
        data = await self.store.async_load() or {}
        self.seen = set(data.get("seen", []))
        self.delivered = int(data.get("delivered", 0))
        if not self._imap_entry():
            self.status = "imap_missing"

    async def _save(self) -> None:
        await self.store.async_save(
            {"seen": sorted(self.seen)[-1000:], "delivered": self.delivered}
        )

    # -- native IMAP entry -------------------------------------------------
    def _imap_entry(self):
        entry_id = self.cfg.get(CONF_IMAP_ENTRY)
        for candidate in self.hass.config_entries.async_entries(IMAP_DOMAIN):
            if candidate.entry_id == entry_id:
                return candidate
        return None

    def _imap_settings(self) -> dict[str, Any]:
        entry = self._imap_entry()
        if entry is None:
            raise RuntimeError("selected IMAP account not found")
        return {**entry.data, **entry.options}

    # -- event handling ----------------------------------------------------
    @callback
    def async_handle_event(self, event: Event) -> None:
        data = event.data or {}
        if data.get("entry_id") != self.cfg.get(CONF_IMAP_ENTRY):
            return
        # initial=False means a message was removed, not a new bill.
        if data.get("initial") is False:
            return
        if is_own_delivery(
            str(data.get("text", "") or ""), data.get("headers")
        ):
            return
        if not matches_filters(
            str(data.get("sender", "")),
            str(data.get("subject", "")),
            self.cfg.get(CONF_SENDER, ""),
            self.cfg.get(CONF_SUBJECT, ""),
        ):
            return
        self.hass.async_create_task(self._async_process_event(data))

    async def _async_process_event(self, data: dict[str, Any]) -> None:
        sender = str(data.get("sender", ""))
        subject = str(data.get("subject", ""))
        text = str(data.get("text", "") or "")
        html_body = ""
        allowed = parse_hosts(self.cfg.get(CONF_ALLOWED_HOSTS, ""))
        # Normalize before filtering: bill tracking links arrive as HTTP
        # and host_allowed() only accepts HTTPS (Duferco, 01/01/2027).
        links = allowed_links(text, "", allowed)
        uid = data.get("uid")
        if not links and uid is not None:
            fetched = await self._async_fetch(uid)
            if fetched and is_own_delivery(
                str(fetched.get("text") or ""), fetched.get("headers")
            ):
                return
            if fetched:
                sender = str(fetched.get("sender") or sender)
                subject = str(fetched.get("subject") or subject)
                text = str(fetched.get("text") or "")
                links = allowed_links(text, "", allowed)
                if not links:
                    html_body = await self._async_fetch_html(uid, fetched.get("parts") or {})
                    links = allowed_links("", html_body, allowed)
        await self.async_process(sender=sender, subject=subject, links=links)

    async def _async_fetch(self, uid: Any) -> dict[str, Any] | None:
        try:
            return await self.hass.services.async_call(
                IMAP_DOMAIN,
                "fetch",
                {"entry": self.cfg.get(CONF_IMAP_ENTRY), "uid": uid},
                blocking=True,
                return_response=True,
            )
        except Exception as err:  # noqa: BLE001 - logged, status sensor shows it
            _LOGGER.warning("Linked Bill Documents imap.fetch failed: %s", err)
            return None

    async def _async_fetch_html(self, uid: Any, parts: dict[str, Any]) -> str:
        for part_id, meta in parts.items():
            if not isinstance(meta, dict) or meta.get("content_type") != "text/html":
                continue
            try:
                result = await self.hass.services.async_call(
                    IMAP_DOMAIN,
                    "fetch_part",
                    {
                        "entry": self.cfg.get(CONF_IMAP_ENTRY),
                        "uid": uid,
                        "part": str(part_id),
                    },
                    blocking=True,
                    return_response=True,
                )
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Linked Bill Documents imap.fetch_part failed: %s", err)
                return ""
            raw = (result or {}).get("part_data", "")
            if isinstance(raw, bytes):
                return raw.decode("utf-8", "ignore")
            try:
                return base64.b64decode(raw).decode("utf-8", "ignore")
            except Exception:  # noqa: BLE001 - part_data may already be text
                return str(raw)
        return ""

    # -- download + delivery ----------------------------------------------
    async def async_process(
        self, *, sender: str, subject: str, links: list[str]
    ) -> bool:
        """Download the first usable PDF link and deliver it to Billy."""
        if not matches_filters(
            sender,
            subject,
            self.cfg.get(CONF_SENDER, ""),
            self.cfg.get(CONF_SUBJECT, ""),
        ):
            return False
        allowed = parse_hosts(self.cfg.get(CONF_ALLOWED_HOSTS, ""))
        links = [normalize_url(u, allowed) for u in links]
        links = [u for u in links if host_allowed(u, allowed)]
        needle = (self.cfg.get(CONF_LINK_TEXT) or "").lower()
        if needle:
            links = [u for u in links if needle in u.lower()] or links
        if not links:
            self._record_error(
                "no allowlisted bill link found "
                f"(allowed hosts: {', '.join(allowed) or 'none configured'})"
            )
            return False
        async with self._lock:
            max_bytes = int(float(self.cfg.get(CONF_MAX_MB, DEFAULT_MAX_MB)) * 1024 * 1024)
            for link in links:
                key = link_key(subject, link)
                if key in self.seen:
                    return False
                pdf = None
                for attempt in range(2):
                    try:
                        pdf = await self._download(link, allowed, max_bytes)
                        break
                    except Exception as err:  # noqa: BLE001
                        status = getattr(err, "status", None)
                        transient = isinstance(
                            err, (TimeoutError, asyncio.TimeoutError)
                        ) or (isinstance(status, int) and status >= 500)
                        if transient and attempt == 0:
                            _LOGGER.warning(
                                "Linked Bill Documents download transient failure, "
                                "retrying once (%s): %s",
                                type(err).__name__,
                                err,
                            )
                            continue
                        self._record_error(
                            f"download failed ({type(err).__name__}): {err}"
                        )
                        break
                if not pdf:
                    continue
                try:
                    settings = self._imap_settings()
                    payload = build_delivery_email(
                        sender=sender or settings.get("username", ""),
                        recipient=settings.get("username", ""),
                        subject=subject,
                        pdf=pdf,
                        filename=safe_filename(subject),
                    )
                    await self.hass.async_add_executor_job(
                        self._append, settings, payload
                    )
                except Exception as err:  # noqa: BLE001
                    self._record_error(f"delivery failed: {err}")
                    return False
                self.seen.add(key)
                self.delivered += 1
                self.last_subject = subject
                self.last_delivery = datetime.now(timezone.utc)
                self.status = "ok"
                self.last_error = None
                await self._save()
                return True
            return False

    def _record_error(self, message: str) -> None:
        self.status = "error"
        self.errors += 1
        self.last_error = message
        _LOGGER.warning("Linked Bill Documents %s", message)

    async def _download(self, url: str, allowed: list[str], max_bytes: int) -> bytes | None:
        from urllib.parse import quote, urljoin, urlparse

        session = async_get_clientsession(self.hass)
        current = normalize_url(url, allowed)
        headers: dict[str, str] = {}
        for _ in range(8):
            current = normalize_url(current, allowed)
            if not host_allowed(current, allowed):
                raise ValueError(f"host not allowed: {urlparse(current).hostname}")
            async with session.get(
                current, allow_redirects=False, timeout=60, headers=headers
            ) as resp:
                if resp.status in (301, 302, 303, 307, 308):
                    location = resp.headers.get("Location")
                    if not location:
                        raise ValueError("redirect without Location header")
                    current = urljoin(current, location)
                    continue
                resp.raise_for_status()
                chunks = []
                size = 0
                async for chunk in resp.content.iter_chunked(65536):
                    size += len(chunk)
                    if size > max_bytes:
                        raise ValueError("document too large")
                    chunks.append(chunk)
                data = b"".join(chunks)
                if is_pdf(data):
                    return data
                ctype = (resp.headers.get("Content-Type") or "").lower()
                if "html" in ctype or b"<html" in data[:200].lower():
                    nxt = find_pdf_link(
                        current, data.decode(resp.charset or "utf-8", "ignore"), allowed
                    )
                    if nxt:
                        current = nxt
                        continue
                    # Koine interactive bills are a SPA: the PDF is behind
                    # public-access -> document-info -> media API calls.
                    backend = KOINE_BACKEND
                    urls = koine_api_urls(current, backend)
                    if urls:
                        # The bill page itself is allowlisted; its fixed
                        # Koine API backend is trusted for this resolver
                        # even when older configs do not list it yet.
                        if KOINE_BACKEND_HOST not in allowed:
                            allowed = [*allowed, KOINE_BACKEND_HOST]
                        access_url, document_url = urls
                        origin = f"https://{urlparse(current).hostname}"
                        api_headers = {
                            "Accept": "application/json, text/plain, */*",
                            "Origin": origin,
                            "Referer": current,
                        }
                        async with session.get(
                            access_url, timeout=60, headers=api_headers
                        ) as access_resp:
                            access_resp.raise_for_status()
                            token = parse_json_object(
                                await access_resp.read()
                            ).get("token")
                        if not token:
                            raise ValueError("interactive bill access token missing")
                        auth = {
                            **api_headers,
                            "Authorization": f"Bearer {token}",
                            "FromCrypto": "true",
                        }
                        async with session.get(
                            document_url, timeout=60, headers=auth
                        ) as document_resp:
                            document_resp.raise_for_status()
                            detail = parse_json_object(
                                await document_resp.read()
                            ).get("detail")
                        if not detail:
                            raise ValueError("interactive bill document detail missing")
                        current = f"{backend}/api/media/{quote(str(detail), safe='')}"
                        headers = {**auth, "Accept": "application/pdf,*/*"}
                        continue
                    raise ValueError(
                        "no PDF link or supported interactive-bill API found "
                        f"at {urlparse(current).hostname}{urlparse(current).path}"
                    )
                raise ValueError(
                    "downloaded document is not a PDF "
                    f"({ctype or 'unknown content type'}, {len(data)} bytes)"
                )
        raise ValueError("too many redirects")

    def _append(self, settings: dict[str, Any], payload: bytes) -> None:
        server = settings.get("server") or settings.get("host")
        port = int(settings.get("port") or 993)
        context = ssl.create_default_context()
        if settings.get("verify_ssl") is False:
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
        if port == 993 or settings.get("ssl", True):
            box = imaplib.IMAP4_SSL(server, port, ssl_context=context, timeout=30)
        else:
            box = imaplib.IMAP4(server, port, timeout=30)
            box.starttls(context)
        try:
            box.login(settings.get("username", ""), settings.get("password", ""))
            folder = self.cfg.get(CONF_TARGET_FOLDER) or settings.get("folder") or DEFAULT_FOLDER
            typ, _ = box.append(
                folder,
                None,
                imaplib.Time2Internaldate(datetime.now(timezone.utc)),
                payload,
            )
            if typ != "OK":
                raise RuntimeError("IMAP APPEND failed")
        finally:
            try:
                box.logout()
            except Exception:  # noqa: BLE001
                pass
