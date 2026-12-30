"""Base commune des entités de Chauffage intelligent sur mesure."""
from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, NOM_APPAREIL, SIGNAL_MISE_A_JOUR
from .coordinateur import Coordinateur


class EntiteChauffage(Entity):
    """Entité rattachée à l'appareil « Chauffage intelligent sur mesure », mise à jour par signal."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, coordinateur: Coordinateur, cle: str) -> None:
        """Identifiant unique et rattachement à l'appareil « Chauffage intelligent sur mesure »."""
        self.coordinateur = coordinateur
        self._attr_unique_id = f"{DOMAIN}_{cle}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, DOMAIN)},
            name=NOM_APPAREIL,
            manufacturer=NOM_APPAREIL,
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self) -> None:
        """S'abonne au signal envoyé après chaque recalcul."""
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_MISE_A_JOUR, self._sur_mise_a_jour)
        )

    @callback
    def _sur_mise_a_jour(self) -> None:
        """Publie le nouvel état de l'entité."""
        self.async_write_ha_state()
