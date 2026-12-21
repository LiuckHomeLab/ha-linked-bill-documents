from homeassistant.components.sensor import SensorEntity

from .const import DOMAIN


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([LinkedBillSensor(hass.data[DOMAIN][entry.entry_id], entry)])


class LinkedBillSensor(SensorEntity):
    _attr_icon = "mdi:file-link"
    _attr_suggested_object_id = "linked_bill_documents"

    def __init__(self, manager, entry):
        self.manager = manager
        self._attr_unique_id = f"{entry.entry_id}_status"
        self._attr_name = entry.title

    @property
    def native_value(self):
        return self.manager.status

    @property
    def extra_state_attributes(self):
        m = self.manager
        return {
            "delivered": m.delivered,
            "errors": m.errors,
            "last_delivery": m.last_delivery.isoformat() if m.last_delivery else None,
            "last_subject": m.last_subject,
            "last_error": m.last_error,
        }
