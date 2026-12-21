from __future__ import annotations
from datetime import timedelta
import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_time_interval
from .const import CONF_POLL_MINUTES, DEFAULT_POLL, DOMAIN, PLATFORMS
from .manager import LinkedBillManager
CONFIG_SCHEMA=cv.config_entry_only_config_schema(DOMAIN)
async def async_setup(hass,config): return True
async def async_setup_entry(hass:HomeAssistant,entry:ConfigEntry):
    manager=LinkedBillManager(hass,entry); await manager.async_load()
    hass.data.setdefault(DOMAIN,{})[entry.entry_id]=manager
    await hass.config_entries.async_forward_entry_setups(entry,PLATFORMS)
    minutes=max(5,int(manager.cfg.get(CONF_POLL_MINUTES,DEFAULT_POLL)))
    entry.async_on_unload(async_track_time_interval(hass,lambda _now: hass.async_create_task(manager.async_scan()),timedelta(minutes=minutes)))
    entry.async_on_unload(entry.add_update_listener(_reload))
    hass.async_create_task(manager.async_scan())
    if not hass.services.has_service(DOMAIN,"scan_now"):
        async def _scan(call:ServiceCall):
            for m in list(hass.data.get(DOMAIN,{}).values()): await m.async_scan()
        hass.services.async_register(DOMAIN,"scan_now",_scan)
    return True
async def _reload(hass,entry): await hass.config_entries.async_reload(entry.entry_id)
async def async_unload_entry(hass,entry):
    ok=await hass.config_entries.async_unload_platforms(entry,PLATFORMS)
    if ok: hass.data[DOMAIN].pop(entry.entry_id,None)
    return ok
