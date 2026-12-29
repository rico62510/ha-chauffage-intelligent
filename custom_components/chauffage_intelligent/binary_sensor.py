"""Capteur binaire de présence globale de la maison (lot 4)."""
from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import EntreeChauffage
from .coordinateur import Coordinateur
from .entite import EntiteChauffage


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EntreeChauffage,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Crée le capteur de présence globale."""
    async_add_entities([CapteurPresenceGlobale(entry.runtime_data)])


class CapteurPresenceGlobale(EntiteChauffage, BinarySensorEntity):
    """Allumé quand au moins une personne est présente (après le délai d'absence).

    C'est la présence telle que l'intégration la voit : elle passe à « absent »
    seulement quand tout le monde est hors de son rayon depuis le délai réglé.
    Inconnue si aucune personne n'est suivie.
    """

    _attr_translation_key = "presence_globale"
    _attr_device_class = BinarySensorDeviceClass.PRESENCE

    def __init__(self, coordinateur: Coordinateur) -> None:
        """Prépare l'entité."""
        super().__init__(coordinateur, "presence_globale")

    @property
    def is_on(self) -> bool | None:
        """Présence globale, ou None si inconnue."""
        return self.coordinateur.presence

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Personnes présentes, par leur nom d'affichage."""
        return {"presents": [m.nom for m in self.coordinateur.mesures_personnes if m.present]}
