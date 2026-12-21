from __future__ import annotations

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv

from .const import CONF_IMAP_ENTRY, DOMAIN, IMAP_DOMAIN, IMAP_EVENT, PLATFORMS
from .logic import extract_links
from .manager import LinkedBillManager

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PROCESS_SCHEMA = vol.Schema(
    {
        vol.Optional("url"): cv.url,
        vol.Optional("text", default=""): cv.string,
        vol.Optional("subject", default=""): cv.string,
        vol.Optional("sender", default=""): cv.string,
    }
)


async def async_setup(hass: HomeAssistant, config) -> bool:
    return True


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """0.1.0 stored its own IMAP credentials; 0.2.0 uses the native entry."""
    if entry.version == 1:
        data = {**entry.data, **entry.options}
        username = data.get("username", "")
        imap_entry_id = ""
        for candidate in hass.config_entries.async_entries(IMAP_DOMAIN):
            settings = {**candidate.data, **candidate.options}
            if settings.get("username") == username:
                imap_entry_id = candidate.entry_id
                break
        new_data = {
            key: data[key]
            for key in (
                "name",
                "target_folder",
                "sender_contains",
                "subject_contains",
                "allowed_hosts",
                "link_text_contains",
                "max_mb",
            )
            if key in data
        }
        new_data[CONF_IMAP_ENTRY] = imap_entry_id
        hass.config_entries.async_update_entry(
            entry, data=new_data, options={}, version=2
        )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    manager = LinkedBillManager(hass, entry)
    await manager.async_load()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = manager
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(
        hass.bus.async_listen(IMAP_EVENT, manager.async_handle_event)
    )
    entry.async_on_unload(entry.add_update_listener(_reload))
    if not hass.services.has_service(DOMAIN, "process"):
        hass.services.async_register(
            DOMAIN, "process", _make_process(hass), schema=PROCESS_SCHEMA
        )
    return True


def _make_process(hass: HomeAssistant):
    async def _process(call: ServiceCall) -> None:
        links = []
        if call.data.get("url"):
            links.append(call.data["url"])
        links += extract_links(call.data.get("text", ""))
        for manager in list(hass.data.get(DOMAIN, {}).values()):
            if await manager.async_process(
                sender=call.data.get("sender", ""),
                subject=call.data.get("subject", ""),
                links=links,
            ):
                break

    return _process


async def _reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
        if not hass.data[DOMAIN]:
            hass.services.async_remove(DOMAIN, "process")
    return ok
