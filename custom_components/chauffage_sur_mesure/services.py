"""Services de Chauffage intelligent sur mesure (utilisables dans les automatisations et scripts)."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .const import (
    DOMAIN,
    SERVICE_ACTIVER_INVITE,
    SERVICE_ANNULER_FORCAGE,
    SERVICE_FORCER,
    SERVICE_QUITTER_ARRET,
    SERVICE_ANNULER_MANUEL,
    SERVICE_ARRETER_INVITE,
    SERVICE_DEFINIR_MODE,
    SERVICE_DEFINIR_MODELE,
    SERVICE_EXPORTER,
    SERVICE_IMPORTER,
    SERVICE_RECALCULER,
)
from .acces import async_verifier
from .coordinateur import Coordinateur
from .logique.modes import MODES_DEMANDABLES
from .logique.textes import tr

SCHEMA_DEFINIR_MODE = vol.Schema(
    {
        vol.Required("mode"): vol.In(MODES_DEMANDABLES),
        vol.Optional("duree"): vol.All(vol.Coerce(float), vol.Range(min=0.25, max=72)),
        vol.Optional("heure_fin"): cv.datetime,
        vol.Optional("chauffages"): cv.entity_ids,
    }
)
SCHEMA_ACTIVER_INVITE = vol.Schema(
    {
        vol.Optional("chauffages"): cv.entity_ids,
        vol.Optional("consigne"): vol.All(vol.Coerce(float), vol.Range(min=5, max=30)),
        vol.Optional("duree"): vol.All(vol.Coerce(float), vol.Range(min=0.25, max=72)),
        vol.Optional("heure_fin"): cv.datetime,
    }
)
SCHEMA_ENTITE = vol.Schema({vol.Required("entity_id"): cv.entity_id})
SCHEMA_MODELE = vol.Schema(
    {vol.Required("entity_id"): cv.entity_id, vol.Optional("modele_id"): vol.Any(None, cv.string)}
)
SCHEMA_IMPORT = vol.Schema({vol.Required("configuration"): dict})
SCHEMA_FORCER = vol.Schema({
    vol.Required("entity_id"): cv.entity_id,
    vol.Optional("duree"): vol.All(vol.Coerce(float), vol.Range(min=5, max=720)),
})


def _coordinateur(hass: HomeAssistant) -> Coordinateur:
    """Coordinateur actif, ou erreur claire si l'intégration n'est pas configurée."""
    coordinateur = hass.data.get(DOMAIN)
    if coordinateur is None:
        raise HomeAssistantError(tr("Chauffage intelligent sur mesure n'est pas encore configuré."))
    return coordinateur


def async_enregistrer_services(hass: HomeAssistant) -> None:
    """Déclare les services une seule fois, au chargement de l'intégration."""

    async def definir_mode(appel: ServiceCall) -> None:
        """Service definir_mode : change le mode de la maison."""
        await async_verifier(hass, appel.context, "modes")  # 0.19.0 : droits
        heure_fin = appel.data.get("heure_fin")
        if heure_fin is not None and heure_fin.tzinfo is None:
            heure_fin = dt_util.as_local(heure_fin.replace(tzinfo=dt_util.get_default_time_zone()))
        await _coordinateur(hass).async_definir_mode(
            appel.data["mode"],
            utilisateur_identifie=appel.context.user_id is not None,
            duree_h=appel.data.get("duree"),
            heure_fin=heure_fin,
            chauffages=appel.data.get("chauffages"),
        )

    async def activer_invite(appel: ServiceCall) -> None:
        """Service activer_invite : mode Invité sur des chauffages, avec consigne et durée choisies."""
        await async_verifier(hass, appel.context, "modes")  # 0.19.0 : droits
        heure_fin = appel.data.get("heure_fin")
        if heure_fin is not None and heure_fin.tzinfo is None:
            heure_fin = dt_util.as_local(heure_fin.replace(tzinfo=dt_util.get_default_time_zone()))
        await _coordinateur(hass).async_definir_mode(
            "invite",
            utilisateur_identifie=appel.context.user_id is not None,
            duree_h=appel.data.get("duree"),
            heure_fin=heure_fin,
            chauffages=appel.data.get("chauffages"),
            consigne=appel.data.get("consigne"),
        )

    async def quitter_arret(appel: ServiceCall) -> None:
        """Service quitter_arret : retour en Automatique, seulement par un utilisateur identifié."""
        await async_verifier(hass, appel.context, "modes")  # 0.19.0 : droits
        if appel.context.user_id is None:
            raise ServiceValidationError(
                tr("Le mode Arrêt ne peut être quitté que par une action manuelle (utilisateur identifié).")
            )
        await _coordinateur(hass).async_definir_mode("automatique", utilisateur_identifie=True)

    async def arreter_invite(appel: ServiceCall) -> None:
        """Service arreter_invite : termine le mode Invité."""
        await async_verifier(hass, appel.context, "modes")  # 0.19.0 : droits
        await _coordinateur(hass).async_arreter_invite()

    async def recalculer(appel: ServiceCall) -> None:
        """Service recalculer : recalcul immédiat."""
        await async_verifier(hass, appel.context, "modes")  # 0.19.0 : droits
        await _coordinateur(hass).async_recalculer(tr("Recalcul demandé"))

    async def annuler_manuel(appel: ServiceCall) -> None:
        """Service annuler_reglage_manuel."""
        await async_verifier(hass, appel.context, "modes")  # 0.19.0 : droits
        await _coordinateur(hass).async_annuler_manuel(appel.data["entity_id"])

    async def definir_modele(appel: ServiceCall) -> None:
        """Service definir_modele."""
        await async_verifier(hass, appel.context, "plannings")  # 0.19.0 : droits
        await _coordinateur(hass).async_definir_modele(
            appel.data["entity_id"], appel.data.get("modele_id")
        )

    async def importer(appel: ServiceCall) -> None:
        """Service importer_configuration (utilisateur identifié obligatoire)."""
        await async_verifier(hass, appel.context, "reglages")  # 0.19.0 : droits
        if appel.context.user_id is None:
            raise ServiceValidationError(tr("L'import de configuration demande un utilisateur identifié."))
        await _coordinateur(hass).async_remplacer_configuration(appel.data["configuration"])

    async def exporter(appel: ServiceCall) -> ServiceResponse:
        """Service exporter_configuration : renvoie la configuration complète."""
        await async_verifier(hass, appel.context, "panneau")  # 0.19.0 : droits
        donnees: dict[str, Any] = _coordinateur(hass).config.vers_dict()
        return {"configuration": donnees}

    hass.services.async_register(DOMAIN, SERVICE_DEFINIR_MODE, definir_mode, SCHEMA_DEFINIR_MODE)
    hass.services.async_register(DOMAIN, SERVICE_ARRETER_INVITE, arreter_invite)
    hass.services.async_register(
        DOMAIN, SERVICE_ACTIVER_INVITE, activer_invite, SCHEMA_ACTIVER_INVITE
    )
    hass.services.async_register(DOMAIN, SERVICE_QUITTER_ARRET, quitter_arret)
    hass.services.async_register(DOMAIN, SERVICE_RECALCULER, recalculer)
    hass.services.async_register(DOMAIN, SERVICE_ANNULER_MANUEL, annuler_manuel, SCHEMA_ENTITE)
    hass.services.async_register(DOMAIN, SERVICE_DEFINIR_MODELE, definir_modele, SCHEMA_MODELE)
    async def forcer(appel: ServiceCall) -> None:
        """Service forcer_chauffe : chauffe-eau en marche pendant une durée (min), sans attendre le solaire."""
        await async_verifier(hass, appel.context, "modes")  # 0.19.0 : droits
        await _coordinateur(hass).async_forcer(appel.data["entity_id"], appel.data.get("duree"))

    async def annuler_forcage(appel: ServiceCall) -> None:
        """Service annuler_forcage : le chauffe-eau reprend la cascade et les heures creuses."""
        await async_verifier(hass, appel.context, "modes")  # 0.19.0 : droits
        await _coordinateur(hass).async_annuler_forcage(appel.data["entity_id"])

    hass.services.async_register(DOMAIN, SERVICE_FORCER, forcer, SCHEMA_FORCER)
    hass.services.async_register(DOMAIN, SERVICE_ANNULER_FORCAGE, annuler_forcage, SCHEMA_ENTITE)
    hass.services.async_register(DOMAIN, SERVICE_IMPORTER, importer, SCHEMA_IMPORT)
    hass.services.async_register(
        DOMAIN, SERVICE_EXPORTER, exporter, supports_response=SupportsResponse.ONLY
    )
