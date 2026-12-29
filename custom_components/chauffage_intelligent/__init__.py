"""Chauffage intelligent : gestion du chauffage pour Home Assistant.

Lot 1 : plannings, programmes saisonniers, modèles, modes (Arrêt, Absent,
Présent, Invité, Présent forcé) et algorithme de décision.
"""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import CLE_RECHARGEMENT, DOMAIN, PLATEFORMES
from .coordinateur import Coordinateur
from .panneau import async_enregistrer_panneau, async_retirer_panneau
from .services import async_enregistrer_services
from .websocket import async_enregistrer_websocket

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type EntreeChauffage = ConfigEntry[Coordinateur]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Services et API WebSocket, disponibles dès le chargement de l'intégration."""
    async_enregistrer_services(hass)
    async_enregistrer_websocket(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: EntreeChauffage) -> bool:
    """Démarre l'intégration : chargement, entités, puis premiers calculs."""
    coordinateur = Coordinateur(hass, entry)
    await coordinateur.async_charger()
    entry.runtime_data = coordinateur
    hass.data[DOMAIN] = coordinateur

    await hass.config_entries.async_forward_entry_setups(entry, PLATEFORMES)
    await async_enregistrer_panneau(hass)
    await coordinateur.async_demarrer()
    entry.async_on_unload(coordinateur.async_arreter)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: EntreeChauffage) -> bool:
    """Arrêt propre de l'intégration."""
    ok = await hass.config_entries.async_unload_platforms(entry, PLATEFORMES)
    if ok:
        # Rechargement demandé par l'intégration (nouveau chauffage…) : le panneau reste
        # affiché ; il n'est retiré qu'au vrai déchargement (suppression, désactivation).
        if not hass.data.pop(CLE_RECHARGEMENT, False):
            async_retirer_panneau(hass)
        hass.data.pop(DOMAIN, None)
    return ok
