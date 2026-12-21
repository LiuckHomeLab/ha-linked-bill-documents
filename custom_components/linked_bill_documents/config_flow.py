from __future__ import annotations
import imaplib, ssl
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_NAME
from homeassistant.helpers import selector
from .const import *
from .logic import parse_hosts

def _schema(defaults=None, require_password=True):
    d=defaults or {}
    fields={
      vol.Required(CONF_NAME,default=d.get(CONF_NAME,"Linked bills")):str,
      vol.Required(CONF_HOST,default=d.get(CONF_HOST,"")):str,
      vol.Required(CONF_PORT,default=int(d.get(CONF_PORT,DEFAULT_PORT))):vol.All(vol.Coerce(int),vol.Range(1,65535)),
      vol.Required(CONF_USERNAME,default=d.get(CONF_USERNAME,"")):str,
      vol.Required(CONF_SSL,default=bool(d.get(CONF_SSL,True))):bool,
      vol.Required(CONF_SOURCE_FOLDER,default=d.get(CONF_SOURCE_FOLDER,DEFAULT_FOLDER)):str,
      vol.Required(CONF_TARGET_FOLDER,default=d.get(CONF_TARGET_FOLDER,DEFAULT_FOLDER)):str,
      vol.Optional(CONF_SENDER,default=d.get(CONF_SENDER,"")):str,
      vol.Optional(CONF_SUBJECT,default=d.get(CONF_SUBJECT,"")):str,
      vol.Required(CONF_ALLOWED_HOSTS,default=d.get(CONF_ALLOWED_HOSTS,"")):str,
      vol.Optional(CONF_LINK_TEXT,default=d.get(CONF_LINK_TEXT,"")):str,
      vol.Required(CONF_POLL_MINUTES,default=int(d.get(CONF_POLL_MINUTES,DEFAULT_POLL))):vol.All(vol.Coerce(int),vol.Range(5,1440)),
      vol.Required(CONF_MAX_MB,default=float(d.get(CONF_MAX_MB,DEFAULT_MAX_MB))):vol.All(vol.Coerce(float),vol.Range(1,25)),
    }
    pw=vol.Required(CONF_PASSWORD) if require_password else vol.Optional(CONF_PASSWORD,default="")
    fields[pw]=selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD))
    return vol.Schema(fields)

def _validate(data):
    if not parse_hosts(data.get(CONF_ALLOWED_HOSTS,"")): raise ValueError("allowed_hosts")
    ctx=ssl.create_default_context()
    box=imaplib.IMAP4_SSL(data[CONF_HOST],int(data[CONF_PORT]),ssl_context=ctx,timeout=20) if data.get(CONF_SSL,True) else imaplib.IMAP4(data[CONF_HOST],int(data[CONF_PORT]),timeout=20)
    try:
        if not data.get(CONF_SSL,True): box.starttls(ctx)
        box.login(data[CONF_USERNAME],data[CONF_PASSWORD])
        for folder in {data.get(CONF_SOURCE_FOLDER) or DEFAULT_FOLDER,data.get(CONF_TARGET_FOLDER) or DEFAULT_FOLDER}:
            typ,_=box.select(folder,readonly=True)
            if typ!="OK": raise ValueError("folder")
    finally:
        try: box.logout()
        except Exception: pass

class LinkedBillConfigFlow(config_entries.ConfigFlow,domain=DOMAIN):
    VERSION=1
    async def async_step_user(self,user_input=None):
        errors={}
        if user_input is not None:
            try: await self.hass.async_add_executor_job(_validate,user_input)
            except Exception: errors["base"]="cannot_connect"
            else:
                await self.async_set_unique_id(f"{user_input[CONF_USERNAME]}:{user_input[CONF_SOURCE_FOLDER]}:{user_input.get(CONF_SENDER,'')}")
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=user_input[CONF_NAME],data=user_input)
        return self.async_show_form(step_id="user",data_schema=_schema(user_input),errors=errors)
    @staticmethod
    def async_get_options_flow(entry): return LinkedBillOptionsFlow(entry)
class LinkedBillOptionsFlow(config_entries.OptionsFlow):
    def __init__(self,entry): self.entry=entry
    async def async_step_init(self,user_input=None):
        current={**self.entry.data,**self.entry.options}; errors={}
        if user_input is not None:
            data=dict(user_input)
            if not data.get(CONF_PASSWORD): data[CONF_PASSWORD]=current.get(CONF_PASSWORD,"")
            try: await self.hass.async_add_executor_job(_validate,data)
            except Exception: errors["base"]="cannot_connect"
            else: return self.async_create_entry(title="",data=data)
        return self.async_show_form(step_id="init",data_schema=_schema(current,require_password=False),errors=errors)
