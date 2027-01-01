"""Reprise, sur demande, de l'ancienne version « Chauffage intelligent » (0.22.0, revue en 0.25.0).

Jusqu'à la version 0.21.0, l'intégration s'appelait « Chauffage intelligent » et son nom
technique était ``chauffage_intelligent``. D'autres intégrations publiées utilisent ce même nom :
elle a donc été renommée « Chauffage intelligent sur mesure » (``chauffage_sur_mesure``).

0.25.0 : la reprise n'est plus jamais automatique. Elle est proposée dans l'assistant d'ajout
(config_flow), seulement pour une entrée reconnue comme notre propre ancienne version, et faite
après la confirmation de l'utilisateur. Tout le reste du domaine ``chauffage_intelligent``
(par exemple une autre intégration du même nom) n'est jamais touché.

Une entrée est reconnue comme la nôtre quand, à la fois :
- son appareil porte notre identifiant ``(chauffage_intelligent, chauffage_intelligent)`` et notre
  fabricant « Chauffage intelligent » ;
- ses entités ont toutes nos identifiants uniques ``chauffage_intelligent_…`` et comprennent
  nos entités de base (mode, mode effectif) ;
- son fichier de réglages, s'il existe, a notre structure (plannings, modèles, chauffages…).

La reprise de l'entrée choisie :
1. l'arrête (elle enregistre ses données) ;
2. copie ses fichiers de stockage sous le nouveau nom, sans écraser (les originaux restent) ;
3. passe ses entités à la nouvelle intégration en gardant leur identifiant (``sensor.…``) ;
4. reprend la pièce, les étiquettes et le nom de l'appareil ;
5. supprime l'ancienne entrée et son appareil, puis affiche une notification.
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
# Clé des données de l'entrée : identifiant de l'ancienne entrée à reprendre (choisi dans l'assistant)
CLE_REPRISE = "reprise"
# Empreinte de notre ancienne version
ANCIEN_FABRICANT = "Chauffage intelligent"
ANCIEN_IDENTIFIANT = (ANCIEN_DOMAINE, ANCIEN_DOMAINE)
ENTITES_DE_BASE = (f"{ANCIEN_DOMAINE}_mode", f"{ANCIEN_DOMAINE}_mode_effectif")
CLES_REGLAGES = ("plannings", "programmes", "modeles", "chauffages", "reglages")


def _reglages_reconnus(donnees: Any) -> bool:
    """Le fichier de réglages a-t-il notre structure ?"""
    return isinstance(donnees, dict) and all(cle in donnees for cle in CLES_REGLAGES)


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
    # Home Assistant 2026.12 et suivants : recherche par identifiant ; avant : async_get_device
    if hasattr(registre, "async_get_device_by_identifier"):
        return registre.async_get_device_by_identifier(ANCIEN_IDENTIFIANT)
    return registre.async_get_device(identifiers={ANCIEN_IDENTIFIANT})


def _entites_de(hass: HomeAssistant, entry_id: str) -> list[er.RegistryEntry]:
    """Entités enregistrées pour une entrée du domaine ancien."""
    return [
        e for e in er.async_get(hass).entities.values()
        if e.platform == ANCIEN_DOMAINE and e.config_entry_id == entry_id
    ]


async def async_reconnaitre(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Entrées ``chauffage_intelligent`` reconnues comme notre propre ancienne version.

    Renvoie ``[{"entry_id", "titre", "entites"}]`` ; une entrée qui ne porte pas toute notre
    empreinte (appareil, identifiants uniques, structure des réglages) n'y figure jamais.
    """
    appareil = _ancien_appareil(dr.async_get(hass))
    if appareil is None or appareil.manufacturer != ANCIEN_FABRICANT:
        return []
    reglages = await Store(hass, VERSION_STOCKAGE, f"{ANCIEN_DOMAINE}.configuration").async_load()
    if reglages is not None and not _reglages_reconnus(reglages):
        return []
    reconnues = []
    for ancienne in hass.config_entries.async_entries(ANCIEN_DOMAINE):
        if ancienne.entry_id not in appareil.config_entries:
            continue
        entites = _entites_de(hass, ancienne.entry_id)
        uids = {e.unique_id for e in entites}
        if not all(u in uids for u in ENTITES_DE_BASE):
            continue
        if not all(str(u).startswith(f"{ANCIEN_DOMAINE}_") for u in uids):
            continue
        reconnues.append({"entry_id": ancienne.entry_id, "titre": ancienne.title, "entites": len(entites)})
    return reconnues


def nouvel_identifiant(ancien: str) -> str:
    """``chauffage_intelligent_mode`` → ``chauffage_sur_mesure_mode`` (identifiant unique)."""
    if ancien.startswith(ANCIEN_DOMAINE):
        return DOMAIN + ancien[len(ANCIEN_DOMAINE):]
    return ancien


async def async_migrer(hass: HomeAssistant, entry: ConfigEntry, ancien_id: str) -> bool:
    """Reprend l'entrée ``ancien_id`` choisie dans l'assistant ; True si la reprise a eu lieu.

    L'empreinte est vérifiée à nouveau ici : une entrée qui n'est pas reconnue comme notre
    ancienne version n'est ni arrêtée, ni modifiée, ni supprimée.
    """
    if ancien_id not in {r["entry_id"] for r in await async_reconnaitre(hass)}:
        _LOGGER.warning("Reprise refusée : l'entrée %s n'est pas l'ancienne version de cette intégration", ancien_id)
        return False
    ancienne_entree = hass.config_entries.async_get_entry(ancien_id)
    anciennes = [ancienne_entree] if ancienne_entree else []
    registre_entites = er.async_get(hass)
    restantes = _entites_de(hass, ancien_id)
    _LOGGER.warning("Reprise de l'ancienne version (%s)", ancien_id)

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
            "L'ancienne version « Chauffage intelligent » a été reprise : réglages, historique et {entites} entités (mêmes identifiants : vos cartes et automatisations continuent de fonctionner).\n\nPensez à remplacer, dans vos automatisations et scripts, les actions `chauffage_intelligent.…` par `chauffage_sur_mesure.…`. L'ancien dossier `custom_components/chauffage_intelligent` peut être supprimé.",
            entites=deplacees,
        ),
        title=tr("Chauffage intelligent sur mesure : reprise terminée"),
        notification_id=f"{DOMAIN}_migration",
    )
    return True
