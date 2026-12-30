"""Contrôle des droits des utilisateurs (0.19.0), côté Home Assistant.

Les règles sont dans ``logique/droits.py`` ; ce module les applique aux trois portes
d'entrée de l'intégration :

* les commandes WebSocket du panneau et de la carte (décorateur :func:`exiger`) ;
* les services (``chauffage_intelligent.definir_mode``…) : :func:`async_verifier` ;
* les entités pilotables (sélecteurs, interrupteurs) : :func:`async_verifier` avec le
  contexte de l'appel.

Un appel sans utilisateur (automatisation, script) n'est jamais limité.
"""
from __future__ import annotations

from collections.abc import Callable
import functools
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN
from .logique.droits import NOMS_PROFILS, ReglagesDroits
from .logique.textes import n_, tr

# Ce que chaque droit permet, pour les messages de refus
DESCRIPTIONS: dict[str, str] = {
    "carte": n_("voir le chauffage"),
    "modes": n_("changer le mode du chauffage ou forcer un équipement"),
    "couts": n_("voir les coûts"),
    "panneau": n_("ouvrir le panneau Chauffage"),
    "plannings": n_("modifier les plannings, les saisons et les modèles"),
    "reglages": n_("modifier les réglages de l'intégration"),
}


def reglages_droits(hass: HomeAssistant) -> ReglagesDroits:
    """Droits de la configuration en cours (par défaut si l'intégration n'est pas chargée)."""
    coordinateur = hass.data.get(DOMAIN)
    return coordinateur.config.droits if coordinateur is not None else ReglagesDroits()


def message_refus(profil: str, droit: str) -> str:
    """Message affiché quand un droit manque."""
    return tr("Droit insuffisant : le profil « {profil} » ne permet pas de {action}. Demandez à un administrateur de Home Assistant.",
              profil=tr(NOMS_PROFILS.get(profil, profil)), action=tr(DESCRIPTIONS.get(droit, droit)))


def exiger(droit: str) -> Callable:
    """Décorateur de commande WebSocket : refuse la commande si le profil n'a pas ``droit``.

    Se place à l'endroit de ``websocket_api.require_admin`` (sous ``websocket_command``).
    """

    def decorateur(fonction: Callable) -> Callable:
        @functools.wraps(fonction)
        def enveloppe(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> Any:
            utilisateur = connection.user
            droits = reglages_droits(hass)
            profil = droits.profil(utilisateur.id, utilisateur.is_admin)
            if not droits.peut(utilisateur.id, utilisateur.is_admin, droit):
                connection.send_error(msg["id"], websocket_api.ERR_UNAUTHORIZED, message_refus(profil, droit))
                return None
            return fonction(hass, connection, msg)

        return enveloppe

    return decorateur


def profil_connexion(hass: HomeAssistant, connection: websocket_api.ActiveConnection) -> str:
    """Profil de l'utilisateur d'une connexion WebSocket."""
    return reglages_droits(hass).profil(connection.user.id, connection.user.is_admin)


async def async_verifier(hass: HomeAssistant, context: Context | None, droit: str) -> None:
    """Lève une erreur si l'utilisateur à l'origine de l'appel n'a pas ``droit``.

    Sans utilisateur (automatisation, script, appel interne) : toujours autorisé.
    """
    user_id = context.user_id if context is not None else None
    if user_id is None:
        return
    utilisateur = await hass.auth.async_get_user(user_id)
    if utilisateur is None or utilisateur.system_generated:
        return  # utilisateur technique (intégration, Supervisor…)
    droits = reglages_droits(hass)
    if not droits.peut(user_id, utilisateur.is_admin, droit):
        raise HomeAssistantError(message_refus(droits.profil(user_id, utilisateur.is_admin), droit))
