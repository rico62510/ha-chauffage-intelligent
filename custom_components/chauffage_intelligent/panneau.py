"""Panneau de configuration dans la barre latérale de Home Assistant.

Le panneau est un composant web (fichier ``frontend/panneau.js``) servi
par Home Assistant. Il lit et enregistre la configuration par l'API
WebSocket de l'intégration (voir ``websocket.py``). Il est réservé aux
administrateurs, sauf si un profil Superviseur ou Gestionnaire est donné à un
utilisateur (0.19.0) : il apparaît alors aussi pour les autres utilisateurs, et
l'intégration vérifie les droits de chacun à chaque commande.
"""
from __future__ import annotations

import json
from pathlib import Path

from homeassistant.components import frontend
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant

from .const import DOMAIN

URL_STATIQUE = f"/{DOMAIN}_static"
CHEMIN_PANNEAU = "chauffage-intelligent"
COMPOSANT_WEB = "chauffage-intelligent-panneau"
_CLE_STATIQUE = f"{DOMAIN}_statique_enregistre"
_CLE_PANNEAU = f"{DOMAIN}_panneau_version"  # version du panneau déclaré (évite de le retirer)


def _version() -> str:
    """Version du manifeste, ajoutée à l'adresse du script pour éviter le cache du navigateur."""
    manifeste = Path(__file__).parent / "manifest.json"
    return json.loads(manifeste.read_text(encoding="utf-8")).get("version", "0")


async def async_enregistrer_panneau(hass: HomeAssistant) -> None:
    """Publie le dossier ``frontend`` et ajoute l'entrée « Chauffage » à la barre latérale."""
    if not hass.data.get(_CLE_STATIQUE):
        # Une adresse statique ne peut être déclarée qu'une fois par démarrage.
        await hass.http.async_register_static_paths(
            [StaticPathConfig(URL_STATIQUE, str(Path(__file__).parent / "frontend"), False)]
        )
        hass.data[_CLE_STATIQUE] = True

    version = await hass.async_add_executor_job(_version)
    hass.data[f"{DOMAIN}_version"] = version  # 0.20.3 : donnée à la carte (rechargement automatique)
    # Lot 4 : carte du tableau de bord chargée sur tous les tableaux de bord
    # (type: custom:chauffage-intelligent-carte), sans ressource à déclarer à la main.
    url_carte = f"{URL_STATIQUE}/carte.js?v={version}"
    if hass.data.get(f"{DOMAIN}_url_carte") != url_carte:
        frontend.add_extra_js_url(hass, url_carte)
        hass.data[f"{DOMAIN}_url_carte"] = url_carte
    # 0.19.0 : visible des non-administrateurs dès que l'un d'eux a le droit d'ouvrir le panneau
    coordinateur = hass.data.get(DOMAIN)
    reserve_admin = not (coordinateur is not None and coordinateur.config.droits.panneau_pour_non_admins())
    cle = f"{version}|{reserve_admin}"
    if hass.data.get(_CLE_PANNEAU) == cle:
        return  # déjà en place (rechargement de l'intégration) : rien à refaire
    # Déclaration « en place » (update=True) : le panneau n'est jamais retiré pendant qu'il
    # est ouvert (0.16.10 : un retrait renvoyait l'utilisateur au tableau de bord par défaut).
    frontend.async_register_built_in_panel(
        hass,
        component_name="custom",
        sidebar_title="Chauffage",
        sidebar_icon="mdi:radiator",
        frontend_url_path=CHEMIN_PANNEAU,
        # La version permet au panneau de signaler qu'il est resté en cache (ancienne version).
        config={
            "version": version,
            "_panel_custom": {
                "name": COMPOSANT_WEB,
                "embed_iframe": False,
                "trust_external": False,
                "module_url": f"{URL_STATIQUE}/panneau.js?v={version}",
            },
        },
        require_admin=reserve_admin,
        update=True,
    )
    hass.data[_CLE_PANNEAU] = cle


def async_retirer_panneau(hass: HomeAssistant) -> None:
    """Retire l'entrée de la barre latérale (déchargement de l'intégration)."""
    frontend.async_remove_panel(hass, CHEMIN_PANNEAU)
    hass.data.pop(_CLE_PANNEAU, None)
    url_carte = hass.data.pop(f"{DOMAIN}_url_carte", None)
    if url_carte:
        frontend.remove_extra_js_url(hass, url_carte)
