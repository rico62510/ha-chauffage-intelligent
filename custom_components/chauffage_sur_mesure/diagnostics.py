"""Diagnostic téléchargeable (0.25.1) : Paramètres → Appareils et services → intégration → ⋮ → Télécharger le diagnostic.

Sert à joindre à une *issue* GitHub tout ce qui aide à comprendre un comportement : versions,
configuration, décisions en cours et dernières lignes du journal. Les données personnelles
sont masquées : personnes (noms, capteurs de distance), utilisateurs et droits, adresses de
services en ligne. Le journal peut citer le nom d'un chauffage ou d'une personne : relire le
fichier avant de le partager.
"""
from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import __version__ as VERSION_HA
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

from .const import DOMAIN

# Clés masquées partout où elles apparaissent (configuration, état)
A_MASQUER = {"personnes", "droits", "utilisateurs", "user_id", "url", "tempo_url", "latitude", "longitude"}
LIGNES_JOURNAL = 50


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: Any) -> dict[str, Any]:
    """Diagnostic de l'entrée : versions, configuration masquée, décisions, journal récent."""
    coordinateur = getattr(entry, "runtime_data", None) or hass.data.get(DOMAIN)
    integration = await async_get_integration(hass, DOMAIN)
    donnees: dict[str, Any] = {
        "version_integration": str(integration.version),
        "version_home_assistant": VERSION_HA,
        "langue": hass.config.language,
    }
    if coordinateur is None:
        return {**donnees, "etat": "non chargée"}
    decisions = {
        entite: (asdict(decision) if decision is not None else None)
        for entite, decision in coordinateur.decisions.items()
    }
    return {
        **donnees,
        "configuration": async_redact_data(coordinateur.config.vers_dict(), A_MASQUER),
        "decisions": decisions,
        "journal": list(coordinateur.journal)[:LIGNES_JOURNAL],
    }
