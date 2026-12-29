"""Interrupteurs : « Ignorer Tempo » et forçage de chaque chauffe-eau (0.14.3).

« Ignorer Tempo » allumé : toutes les grilles Tempo des chauffages sont considérées
comme vraies (remplaçant du mode « Manuelle » de l'ancien système Tempo).

« Forçage … » allumé : le chauffe-eau chauffe tout de suite pendant la durée proposée
dans les réglages, sans attendre le surplus solaire ; éteint : arrêt du forçage.
"""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import EntreeChauffage
from .acces import async_verifier
from .coordinateur import Coordinateur
from .entite import EntiteChauffage


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EntreeChauffage,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Crée « Ignorer Tempo » et un interrupteur de forçage par chauffe-eau / relais."""
    coordinateur = entry.runtime_data
    entites: list[SwitchEntity] = [InterrupteurIgnorerTempo(coordinateur)]
    entites.extend(InterrupteurForcage(coordinateur, e) for e in coordinateur.config.relais)
    async_add_entities(entites)


class InterrupteurIgnorerTempo(EntiteChauffage, SwitchEntity):
    """Ignore la couleur Tempo pour tous les chauffages tant qu'il est allumé."""

    _attr_translation_key = "ignorer_tempo"
    _attr_icon = "mdi:flash-off"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinateur: Coordinateur) -> None:
        """Prépare l'entité."""
        super().__init__(coordinateur, "ignorer_tempo")

    @property
    def is_on(self) -> bool:
        """État lu dans la configuration enregistrée."""
        return self.coordinateur.config.reglages.ignorer_tempo

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Ignore Tempo."""
        await async_verifier(self.hass, self._context, "reglages")  # 0.19.0 : droits
        await self.coordinateur.async_definir_ignorer_tempo(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Reprend Tempo en compte."""
        await async_verifier(self.hass, self._context, "reglages")  # 0.19.0 : droits
        await self.coordinateur.async_definir_ignorer_tempo(False)


class InterrupteurForcage(EntiteChauffage, SwitchEntity):
    """Forçage d'un relais de la cascade (chauffe-eau) pendant la durée proposée."""

    _attr_translation_key = "forcage"
    _attr_icon = "mdi:water-boiler-alert"

    def __init__(self, coordinateur: Coordinateur, entity_id: str) -> None:
        """Prépare l'entité ; le nom reprend celui du relais."""
        super().__init__(coordinateur, f"forcage_{entity_id}")
        self._relais_id = entity_id
        relais = coordinateur.config.relais.get(entity_id)
        etat = coordinateur.hass.states.get(entity_id)
        nom = (relais.nom if relais else None) or (etat.name if etat else entity_id.split(".", 1)[-1])
        self._attr_translation_placeholders = {"nom": nom}

    @property
    def is_on(self) -> bool:
        """Vrai pendant le forçage."""
        return self._relais_id in self.coordinateur.forcages

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Fin prévue, minutes restantes et durée proposée."""
        info = self.coordinateur.infos_forcages().get(self._relais_id) or {}
        relais = self.coordinateur.config.relais.get(self._relais_id)
        return {
            "fin": info.get("fin"),
            "restant_min": info.get("restant_min"),
            "duree_min": relais.forcage_min if relais else None,
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Lance le forçage pour la durée proposée."""
        await async_verifier(self.hass, self._context, "modes")  # 0.19.0 : droits
        await self.coordinateur.async_forcer(self._relais_id)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Arrête le forçage."""
        await async_verifier(self.hass, self._context, "modes")  # 0.19.0 : droits
        await self.coordinateur.async_annuler_forcage(self._relais_id)
