"""IMAP polling + allowlisted HTTPS download + IMAP APPEND delivery."""
from __future__ import annotations
import asyncio, email, imaplib, logging, ssl
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from typing import Any
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from .const import *
from .logic import build_delivery_email, dedup_key, extract_links, find_pdf_link, host_allowed, is_pdf, parse_hosts, safe_filename
_LOGGER=logging.getLogger(__name__)

class LinkedBillManager:
    def __init__(self,hass:HomeAssistant,entry):
        self.hass=hass; self.entry=entry; self.cfg={**entry.data,**entry.options}
        self.store=Store(hass,1,f"{DOMAIN}.{entry.entry_id}")
        self.seen:set[str]=set(); self.status="idle"; self.last_scan=None; self.last_subject=None; self.delivered=0; self.errors=0
        self._lock=asyncio.Lock()
    async def async_load(self):
        data=await self.store.async_load() or {}
        self.seen=set(data.get("seen",[])); self.delivered=int(data.get("delivered",0))
    async def _save(self): await self.store.async_save({"seen":sorted(self.seen)[-1000:],"delivered":self.delivered})
    def _connect(self):
        cfg=self.cfg; ctx=ssl.create_default_context()
        if cfg.get(CONF_SSL,True): box=imaplib.IMAP4_SSL(cfg[CONF_HOST],int(cfg.get(CONF_PORT,DEFAULT_PORT)),ssl_context=ctx,timeout=30)
        else:
            box=imaplib.IMAP4(cfg[CONF_HOST],int(cfg.get(CONF_PORT,143)),timeout=30); box.starttls(ctx)
        box.login(cfg[CONF_USERNAME],cfg[CONF_PASSWORD]); return box
    def _fetch_candidates(self):
        cfg=self.cfg; box=self._connect(); out=[]
        try:
            typ,_=box.select(cfg.get(CONF_SOURCE_FOLDER) or DEFAULT_FOLDER,readonly=True)
            if typ!="OK": raise RuntimeError("source folder unavailable")
            criteria=[]
            if cfg.get(CONF_SENDER): criteria += ["FROM",f'"{cfg[CONF_SENDER]}"']
            if cfg.get(CONF_SUBJECT): criteria += ["SUBJECT",f'"{cfg[CONF_SUBJECT]}"']
            typ,data=box.search(None,*(criteria or ["ALL"]))
            if typ!="OK": return out
            for uid in data[0].split()[-50:]:
                typ,parts=box.fetch(uid,"(BODY.PEEK[])")
                if typ=="OK" and parts and isinstance(parts[0],tuple): out.append(parts[0][1])
            return out
        finally:
            try: box.logout()
            except Exception: pass
    def _append(self,payload:bytes):
        box=self._connect()
        try:
            typ,_=box.append(self.cfg.get(CONF_TARGET_FOLDER) or DEFAULT_FOLDER,None,imaplib.Time2Internaldate(datetime.now(timezone.utc)),payload)
            if typ!="OK": raise RuntimeError("IMAP APPEND failed")
        finally:
            try: box.logout()
            except Exception: pass
    async def _download(self,url:str,allowed:list[str],max_bytes:int)->bytes|None:
        session=async_get_clientsession(self.hass); current=url
        for _ in range(6):
            if not host_allowed(current,allowed): raise ValueError(f"host not allowed: {current}")
            async with session.get(current,allow_redirects=False,timeout=30) as resp:
                if resp.status in (301,302,303,307,308):
                    loc=resp.headers.get("Location")
                    if not loc: return None
                    from urllib.parse import urljoin; current=urljoin(current,loc); continue
                resp.raise_for_status()
                data=await resp.content.read(max_bytes+1)
                if len(data)>max_bytes: raise ValueError("document too large")
                ctype=(resp.headers.get("Content-Type") or "").lower()
                if is_pdf(data): return data
                if "html" in ctype or data[:200].lower().find(b"<html")>=0:
                    nxt=find_pdf_link(current,data.decode(resp.charset or "utf-8","ignore"),allowed)
                    if nxt: current=nxt; continue
                return None
        raise ValueError("too many redirects")
    async def async_scan(self):
        if self._lock.locked(): return
        async with self._lock:
            self.status="scanning"; self.last_scan=datetime.now(timezone.utc)
            try:
                allowed=parse_hosts(self.cfg.get(CONF_ALLOWED_HOSTS,""))
                if not allowed: raise ValueError("allowed hosts empty")
                max_bytes=int(float(self.cfg.get(CONF_MAX_MB,DEFAULT_MAX_MB))*1024*1024)
                raws=await self.hass.async_add_executor_job(self._fetch_candidates)
                for raw in raws:
                    msg=BytesParser(policy=policy.default).parsebytes(raw)
                    if msg.get("X-Linked-Bill-Documents"): continue
                    subject=str(msg.get("Subject","")); sender=str(msg.get("From",""))
                    if self.cfg.get(CONF_SENDER) and self.cfg[CONF_SENDER].lower() not in sender.lower(): continue
                    if self.cfg.get(CONF_SUBJECT) and self.cfg[CONF_SUBJECT].lower() not in subject.lower(): continue
                    text=""; html_body=""
                    for part in msg.walk():
                        if part.get_content_type()=="text/plain": text+=part.get_content()
                        elif part.get_content_type()=="text/html": html_body+=part.get_content()
                    links=[u for u in extract_links(text,html_body) if host_allowed(u,allowed)]
                    needle=(self.cfg.get(CONF_LINK_TEXT) or "").lower()
                    if needle: links=[u for u in links if needle in u.lower()] or links
                    for link in links:
                        try: pdf=await self._download(link,allowed,max_bytes)
                        except Exception as err: _LOGGER.debug("Linked bill download failed: %s",err); continue
                        if not pdf: continue
                        key=dedup_key(str(msg.get("Message-ID","")),subject,pdf)
                        if key in self.seen: break
                        payload=build_delivery_email(sender=sender or self.cfg[CONF_USERNAME],recipient=self.cfg[CONF_USERNAME],subject=subject,body=text,pdf=pdf,filename=safe_filename(subject))
                        await self.hass.async_add_executor_job(self._append,payload)
                        self.seen.add(key); self.delivered+=1; self.last_subject=subject; await self._save(); break
                self.status="ok"
            except Exception as err:
                self.status="error"; self.errors+=1; _LOGGER.warning("Linked Bill Documents scan failed: %s",err)
