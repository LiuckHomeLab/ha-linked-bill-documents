from __future__ import annotations

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_NAME
from homeassistant.helpers import selector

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
from .logic import parse_hosts


def _imap_options(hass) -> list[selector.SelectOptionDict]:
    options = []
    for entry in hass.config_entries.async_entries(IMAP_DOMAIN):
        settings = {**entry.data, **entry.options}
        label = entry.title or settings.get("username") or entry.entry_id
        folder = settings.get("folder")
        if folder:
            label = f"{label} · {folder}"
        options.append(selector.SelectOptionDict(value=entry.entry_id, label=label))
    return options


def _schema(hass, defaults=None):
    d = defaults or {}
    options = _imap_options(hass)
    default_entry = d.get(CONF_IMAP_ENTRY) or (options[0]["value"] if options else "")
    return vol.Schema(
        {
            vol.Required(CONF_NAME, default=d.get(CONF_NAME, "Linked bills")): str,
            vol.Required(CONF_IMAP_ENTRY, default=default_entry): selector.SelectSelector(
                selector.SelectSelectorConfig(options=options, mode=selector.SelectSelectorMode.DROPDOWN)
            ),
            vol.Required(
                CONF_TARGET_FOLDER, default=d.get(CONF_TARGET_FOLDER, DEFAULT_FOLDER)
            ): str,
            vol.Optional(CONF_SENDER, default=d.get(CONF_SENDER, "")): str,
            vol.Optional(CONF_SUBJECT, default=d.get(CONF_SUBJECT, "")): str,
            vol.Required(CONF_ALLOWED_HOSTS, default=d.get(CONF_ALLOWED_HOSTS, "")): str,
            vol.Optional(CONF_LINK_TEXT, default=d.get(CONF_LINK_TEXT, "")): str,
            vol.Required(
                CONF_MAX_MB, default=float(d.get(CONF_MAX_MB, DEFAULT_MAX_MB))
            ): vol.All(vol.Coerce(float), vol.Range(1, 25)),
        }
    )


def _valid(hass, data) -> bool:
    if not parse_hosts(data.get(CONF_ALLOWED_HOSTS, "")):
        return False
    return any(
        entry.entry_id == data.get(CONF_IMAP_ENTRY)
        for entry in hass.config_entries.async_entries(IMAP_DOMAIN)
    )


class LinkedBillConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 2

    async def async_step_user(self, user_input=None):
        if not _imap_options(self.hass):
            return self.async_abort(reason="no_imap")
        errors = {}
        if user_input is not None:
            if not _valid(self.hass, user_input):
                errors["base"] = "invalid"
            else:
                await self.async_set_unique_id(
                    f"{user_input[CONF_IMAP_ENTRY]}:{user_input.get(CONF_SENDER, '')}"
                    f":{user_input.get(CONF_SUBJECT, '')}"
                )
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=user_input[CONF_NAME], data=user_input)
        return self.async_show_form(
            step_id="user", data_schema=_schema(self.hass, user_input), errors=errors
        )

    @staticmethod
    def async_get_options_flow(entry):
        return LinkedBillOptionsFlow(entry)


class LinkedBillOptionsFlow(config_entries.OptionsFlow):
    def __init__(self, entry):
        self.entry = entry

    async def async_step_init(self, user_input=None):
        current = {**self.entry.data, **self.entry.options}
        errors = {}
        if user_input is not None:
            if not _valid(self.hass, user_input):
                errors["base"] = "invalid"
            else:
                return self.async_create_entry(title="", data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=_schema(self.hass, user_input or current),
            errors=errors,
        )
