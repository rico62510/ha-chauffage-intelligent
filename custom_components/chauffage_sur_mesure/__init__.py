"""Chauffage intelligent sur mesure : gestion du chauffage pour Home Assistant.

Lot 1 : plannings, programmes saisonniers, modèles, modes (Arrêt, Absent,
Présent, Invité, Présent forcé) et algorithme de décision.
"""
from __future__ import annotations

import json
from pathlib import Path

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType

from .const import CLE_RECHARGEMENT, DOMAIN, PLATEFORMES, VERSION_STOCKAGE
from .logique.textes import code_langue, definir_langue
from .coordinateur import Coordinateur
from .migration import CLE_REPRISE, FICHIERS, async_migrer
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


async def async_choisir_langue(hass: HomeAssistant) -> None:
    """Langue des messages de l'intégration = langue du système Home Assistant (0.21.0).

    Les raisons, le journal, les avertissements et les noms d'entités sont fabriqués une fois
    pour tous ; ils suivent Paramètres → Système → Général → Langue. Le catalogue est celui du
    panneau (frontend/langues/<code>.json). Changer de langue demande un redémarrage.
    """
    langue = code_langue(hass.config.language)
    catalogue: dict[str, str] = {}
    if langue != "fr":
        fichier = Path(__file__).parent / "frontend" / "langues" / f"{langue}.json"

        def _lire() -> dict[str, str]:
            try:
                return json.loads(fichier.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return {}

        catalogue = await hass.async_add_executor_job(_lire)
    definir_langue(langue, catalogue)


async def async_setup_entry(hass: HomeAssistant, entry: EntreeChauffage) -> bool:
    """Démarre l'intégration : chargement, entités, puis premiers calculs."""
    await async_choisir_langue(hass)  # 0.21.0 : messages dans la langue du système
    # 0.25.0 : reprise de l'ancienne version, seulement si l'utilisateur l'a choisie dans
    # l'assistant d'ajout (jamais automatique) ; faite une fois, avant de lire les fichiers
    if ancien_id := entry.data.get(CLE_REPRISE):
        try:
            await async_migrer(hass, entry, ancien_id)
        finally:
            hass.config_entries.async_update_entry(
                entry, data={k: v for k, v in entry.data.items() if k != CLE_REPRISE}
            )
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


async def async_remove_entry(hass: HomeAssistant, entry: EntreeChauffage) -> None:
    """Suppression de l'intégration (0.25.1) : ses fichiers de stockage sont effacés.

    Configuration, état, journal, enregistreur, détail et bilan
    (``.storage/chauffage_sur_mesure.*``). Les thermostats gardent leur dernier réglage.
    Pour garder la configuration, l'exporter avant (service exporter_configuration).
    """
    for nom in FICHIERS:
        await Store(hass, VERSION_STOCKAGE, f"{DOMAIN}.{nom}").async_remove()
