"""Reprise automatique de l'ancienne intégration « Chauffage intelligent » (0.22.0).

Jusqu'à la version 0.21.0, l'intégration s'appelait « Chauffage intelligent » et son nom
technique était ``chauffage_intelligent``. D'autres intégrations publiées utilisent ce même nom :
elle a donc été renommée « Chauffage intelligent sur mesure » (``chauffage_sur_mesure``).

Au premier démarrage de la nouvelle intégration, tout ce qui appartenait à l'ancienne est repris,
sans rien perdre :

1. l'ancienne intégration est arrêtée (elle enregistre ses données), pour qu'il n'y ait jamais
   deux intégrations qui pilotent les chauffages en même temps ;
2. ses fichiers de stockage (``.storage/chauffage_intelligent.*`` : réglages, état, journal,
   enregistreur, détail, bilans) sont copiés sous le nouveau nom ; les originaux restent en place ;
3. ses entités passent à la nouvelle intégration en gardant leur identifiant (``sensor.…``) :
   l'historique, les statistiques, les cartes et les automatisations continuent de fonctionner ;
4. l'appareil garde sa pièce, ses étiquettes et le nom éventuellement choisi par l'utilisateur ;
5. l'ancienne entrée est supprimée, puis une notification explique ce qui a été fait.

La migration ne fait rien s'il n'y a pas d'ancienne intégration, et ne recopie jamais un fichier
déjà présent sous le nouveau nom : elle peut être relancée sans risque.
"""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry, ConfigEntryDisabler, ConfigEntryState
from homeassistant.exceptions import ConfigEntryError
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType
from homeassistant.helpers.storage import Store

from .const import ANCIEN_DOMAINE, DOMAIN, NOM_APPAREIL, VERSION_STOCKAGE
from .logique.textes import tr

_LOGGER = logging.getLogger(__name__)


# Fichiers de stockage de l'intégration (.storage/<domaine>.<nom>)
FICHIERS = ("configuration", "etat", "journal", "enregistreur", "detail", "bilan")


async def _copier_stockage(hass: HomeAssistant) -> list[str]:
    """Copie ``chauffage_intelligent.<nom>`` en ``chauffage_sur_mesure.<nom>`` (sans écraser).

    La copie passe par le stockage de Home Assistant (même format, même version) ;
    les anciens fichiers restent en place, comme copie de secours.
    """
    copies: list[str] = []
    for nom in FICHIERS:
        nouveau: Store[Any] = Store(hass, VERSION_STOCKAGE, f"{DOMAIN}.{nom}")
        if await nouveau.async_load() is not None:
            continue  # déjà repris (migration relancée) : on ne touche à rien
        donnees = await Store(hass, VERSION_STOCKAGE, f"{ANCIEN_DOMAINE}.{nom}").async_load()
        if donnees is None:
            continue
        await nouveau.async_save(donnees)
        copies.append(nom)
    return copies


def _ancien_appareil(registre: dr.DeviceRegistry) -> dr.DeviceEntry | None:
    """Appareil de l'ancienne intégration (avec la fonction de recherche non dépréciée)."""
    identifiant = (ANCIEN_DOMAINE, ANCIEN_DOMAINE)
    # Home Assistant 2026.12 et suivants : recherche par identifiant ; avant : async_get_device
    if hasattr(registre, "async_get_device_by_identifier"):
        return registre.async_get_device_by_identifier(identifiant)
    return registre.async_get_device(identifiers={identifiant})


def nouvel_identifiant(ancien: str) -> str:
    """``chauffage_intelligent_mode`` → ``chauffage_sur_mesure_mode`` (identifiant unique)."""
    if ancien.startswith(ANCIEN_DOMAINE):
        return DOMAIN + ancien[len(ANCIEN_DOMAINE):]
    return ancien


async def async_migrer(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Reprend l'ancienne intégration ; renvoie True si une migration a eu lieu."""
    anciennes = hass.config_entries.async_entries(ANCIEN_DOMAINE)
    registre_entites = er.async_get(hass)
    restantes = [e for e in registre_entites.entities.values() if e.platform == ANCIEN_DOMAINE]
    if not anciennes and not restantes:
        return False
    _LOGGER.warning("Reprise de l'ancienne intégration %s", ANCIEN_DOMAINE)

    # 1. Arrêt de l'ancienne intégration (elle enregistre ses fichiers en s'arrêtant).
    #    Si elle refuse de s'arrêter, on la désactive ; si elle tourne encore, on ne touche à
    #    rien (deux intégrations ne doivent jamais piloter les mêmes chauffages).
    for ancienne in anciennes:
        if ancienne.state is not ConfigEntryState.LOADED:
            continue
        try:
            await hass.config_entries.async_unload(ancienne.entry_id)
        except Exception:  # noqa: BLE001 - erreur de l'ancien code : on la consigne et on insiste
            _LOGGER.exception("Arrêt de l'ancienne intégration : erreur")
        if ancienne.state is ConfigEntryState.LOADED:
            await hass.config_entries.async_set_disabled_by(
                ancienne.entry_id, ConfigEntryDisabler.USER
            )
        if ancienne.state is ConfigEntryState.LOADED:
            raise ConfigEntryError(
                "L'ancienne intégration « Chauffage intelligent » refuse de s'arrêter : reprise annulée"
            )

    # 2. Fichiers de stockage
    copies = await _copier_stockage(hass)

    # 3. Appareil : nouveau, avec la pièce, les étiquettes et le nom choisi par l'utilisateur
    registre_appareils = dr.async_get(hass)
    ancien_appareil = _ancien_appareil(registre_appareils)
    appareil = registre_appareils.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, DOMAIN)},
        name=NOM_APPAREIL,
        manufacturer=NOM_APPAREIL,
        entry_type=DeviceEntryType.SERVICE,
    )
    if ancien_appareil is not None:
        registre_appareils.async_update_device(
            appareil.id,
            area_id=ancien_appareil.area_id,
            labels=set(ancien_appareil.labels),
            name_by_user=ancien_appareil.name_by_user,
            disabled_by=ancien_appareil.disabled_by,
        )

    # 4. Entités : même identifiant (entity_id), donc même historique
    deplacees = 0
    for ancienne_entite in restantes:
        uid = nouvel_identifiant(ancienne_entite.unique_id)
        if registre_entites.async_get_entity_id(ancienne_entite.domain, DOMAIN, uid):
            continue  # déjà reprise
        if hass.states.get(ancienne_entite.entity_id) is not None:
            hass.states.async_remove(ancienne_entite.entity_id)
        try:
            registre_entites.async_update_entity_platform(
                ancienne_entite.entity_id,
                DOMAIN,
                new_config_entry_id=entry.entry_id,
                new_unique_id=uid,
                new_device_id=appareil.id,
            )
        except Exception:  # noqa: BLE001 - une entité en échec ne bloque pas les autres
            _LOGGER.exception("Reprise de l'entité %s : échec", ancienne_entite.entity_id)
            continue
        deplacees += 1

    # 5. Suppression de l'ancienne entrée (et de son appareil, désormais vide)
    for ancienne in anciennes:
        try:
            await hass.config_entries.async_remove(ancienne.entry_id)
        except Exception:  # noqa: BLE001 - l'entrée reste visible mais n'est plus chargée
            _LOGGER.exception("Suppression de l'ancienne entrée %s : échec", ancienne.entry_id)
    if ancien_appareil is not None and registre_appareils.async_get(ancien_appareil.id) is not None:
        registre_appareils.async_remove_device(ancien_appareil.id)

    _LOGGER.warning(
        "Reprise terminée : %d entités, %d fichiers (%s)", deplacees, len(copies), ", ".join(copies)
    )
    persistent_notification.async_create(
        hass,
        tr(
            "L'ancienne intégration « Chauffage intelligent » a été reprise automatiquement : réglages, historique et {entites} entités (mêmes identifiants : vos cartes et automatisations continuent de fonctionner).\n\nPensez à remplacer, dans vos automatisations et scripts, les actions `chauffage_intelligent.…` par `chauffage_sur_mesure.…`. L'ancien dossier `custom_components/chauffage_intelligent` peut être supprimé.",
            entites=deplacees,
        ),
        title=tr("Chauffage intelligent sur mesure : reprise terminée"),
        notification_id=f"{DOMAIN}_migration",
    )
    return True
