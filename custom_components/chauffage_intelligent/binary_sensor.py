"""Capteurs binaires : présence globale (lot 4), heures creuses et problème Tempo (0.20.0)."""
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
    coordinateur = entry.runtime_data
    async_add_entities([
        CapteurPresenceGlobale(coordinateur),
        CapteurTempoHeuresCreuses(coordinateur),  # 0.20.0
        CapteurTempoProbleme(coordinateur),  # 0.20.0
    ])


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


class CapteurTempoHeuresCreuses(EntiteChauffage, BinarySensorEntity):
    """Allumé pendant les heures creuses Tempo (22 h - 6 h par défaut, réglables)."""

    _attr_translation_key = "tempo_heures_creuses"
    _attr_icon = "mdi:weather-night"

    def __init__(self, coordinateur: Coordinateur) -> None:
        """Prépare l'entité."""
        super().__init__(coordinateur, "tempo_heures_creuses")

    @property
    def is_on(self) -> bool | None:
        """Heures creuses, ou None si inconnu (source capteurs indisponible)."""
        return self.coordinateur.tempo[1]


class CapteurTempoProbleme(EntiteChauffage, BinarySensorEntity):
    """Allumé quand la source Tempo ne répond pas (service en ligne, Internet ou capteur).

    Pratique pour une notification : l'intégration continue de fonctionner (couleur en
    mémoire, puis réglage de secours de chaque chauffage).
    """

    _attr_translation_key = "tempo_probleme"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, coordinateur: Coordinateur) -> None:
        """Prépare l'entité."""
        super().__init__(coordinateur, "tempo_probleme")

    @property
    def is_on(self) -> bool:
        """Vrai si la source Tempo n'est pas « ok »."""
        return self.coordinateur.etat_tempo() != "ok"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """État (ok, degrade, panne), erreur, depuis quand, message de la carte."""
        infos = self.coordinateur.infos_tempo()
        return {"etat": infos["etat"], "erreur": infos["erreur"], "depuis": infos["echec_depuis"],
                "message": infos["alerte"]}
