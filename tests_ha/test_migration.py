"""Reprise de l'ancienne version « Chauffage intelligent » (0.22.0, revue en 0.25.0).

Situation de départ : une installation 0.21.0 (nom technique ``chauffage_intelligent``) avec
ses réglages, ses entités rangées dans une pièce et son appareil. La reprise n'a lieu que si
l'utilisateur la choisit dans l'assistant d'ajout ; une autre intégration qui utilise le même
nom technique n'est jamais proposée ni touchée.
"""
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.chauffage_sur_mesure import coordinateur as module_coordinateur
from custom_components.chauffage_sur_mesure.const import DOMAIN
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er

from .test_lot2 import POELE, RADIATEUR, configuration_lot2

ANCIEN = "chauffage_intelligent"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
def sans_delai_entre_commandes():
    with patch.object(module_coordinateur, "DELAI_ENTRE_COMMANDES_S", 0):
        yield


def _ancienne_version(hass, hass_storage):
    """Installation 0.21.0 : fichiers, entrée, appareil (dans une pièce, renommé), entités."""
    config = configuration_lot2()
    hass_storage[f"{ANCIEN}.configuration"] = {"version": 1, "key": f"{ANCIEN}.configuration", "data": config}
    hass_storage[f"{ANCIEN}.journal"] = {"version": 1, "key": f"{ANCIEN}.journal", "data": {"evenements": []}}
    ancienne = MockConfigEntry(domain=ANCIEN, title="Chauffage intelligent")
    ancienne.add_to_hass(hass)
    piece = ar.async_get(hass).async_create("Chaufferie")
    appareils = dr.async_get(hass)
    ancien_appareil = appareils.async_get_or_create(
        config_entry_id=ancienne.entry_id, identifiers={(ANCIEN, ANCIEN)}, name="Chauffage intelligent",
        manufacturer="Chauffage intelligent",
    )
    appareils.async_update_device(ancien_appareil.id, area_id=piece.id, name_by_user="Mon chauffage")
    entites = er.async_get(hass)
    mode = entites.async_get_or_create(
        "select", ANCIEN, f"{ANCIEN}_mode", config_entry=ancienne, device_id=ancien_appareil.id,
        suggested_object_id="chauffage_intelligent_mode",
    )
    entites.async_get_or_create(
        "sensor", ANCIEN, f"{ANCIEN}_mode_effectif", config_entry=ancienne, device_id=ancien_appareil.id,
        suggested_object_id="chauffage_intelligent_mode_effectif",
    )
    periode = entites.async_get_or_create(
        "sensor", ANCIEN, f"{ANCIEN}_periode_tempo", config_entry=ancienne, device_id=ancien_appareil.id,
        suggested_object_id="chauffage_intelligent_periode_tempo",
    )
    entites.async_update_entity(periode.entity_id, icon="mdi:palette")
    for entite, etat in ((POELE, "heat"), (RADIATEUR, "heat")):
        hass.states.async_set(entite, etat, {"temperature": 15, "hvac_modes": ["heat", "off"]})
    hass.states.async_set("sensor.saison", "winter")
    return config, ancienne, piece, ancien_appareil, mode, periode


async def _assistant(hass, choix=None):
    """Passe l'assistant d'ajout ; choix = entrée à reprendre (None : étape attendue absente)."""
    resultat = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert resultat["step_id"] == "user"
    resultat = await hass.config_entries.flow.async_configure(resultat["flow_id"], {})
    if choix is not None:
        assert resultat["type"] is FlowResultType.FORM and resultat["step_id"] == "reprise"
        resultat = await hass.config_entries.flow.async_configure(resultat["flow_id"], {"reprise": choix})
    assert resultat["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    return resultat["result"]


async def test_reprise_de_l_ancienne_integration(hass: HomeAssistant, hass_storage):
    config, ancienne, piece, ancien_appareil, mode, periode = _ancienne_version(hass, hass_storage)
    appareils, entites = dr.async_get(hass), er.async_get(hass)

    # Ajout de la nouvelle intégration : l'assistant propose l'ancienne version, l'utilisateur confirme
    nouvelle = await _assistant(hass, ancienne.entry_id)
    assert "reprise" not in nouvelle.data  # faite une fois, puis oubliée

    # Ancienne entrée supprimée, réglages et journal repris (les anciens fichiers restent)
    assert hass.config_entries.async_entries(ANCIEN) == []
    assert hass_storage[f"{DOMAIN}.configuration"]["data"]["chauffages"][-1]["entity_id"] == RADIATEUR
    assert f"{DOMAIN}.journal" in hass_storage
    assert f"{ANCIEN}.configuration" in hass_storage
    coordinateur = nouvelle.runtime_data
    assert len(coordinateur.config.chauffages) == len(config["chauffages"])

    # Mêmes identifiants d'entités (donc même historique), réglages de l'utilisateur gardés
    entree_mode = entites.async_get(mode.entity_id)
    assert entree_mode.platform == DOMAIN and entree_mode.unique_id == f"{DOMAIN}_mode"
    assert entree_mode.config_entry_id == nouvelle.entry_id
    assert entites.async_get(periode.entity_id).icon == "mdi:palette"
    assert hass.states.get("select.chauffage_intelligent_mode") is not None
    assert hass.states.get("sensor.chauffage_intelligent_periode_tempo") is not None
    # Aucun doublon créé à côté
    assert entites.async_get_entity_id("select", DOMAIN, f"{DOMAIN}_mode") == "select.chauffage_intelligent_mode"
    assert not [e for e in entites.entities.values() if e.platform == ANCIEN]

    # Appareil : pièce et nom choisi repris, ancien appareil supprimé
    appareil = appareils.async_get_device(identifiers={(DOMAIN, DOMAIN)})
    assert appareil.area_id == piece.id and appareil.name_by_user == "Mon chauffage"
    assert appareils.async_get(ancien_appareil.id) is None

    # Second démarrage : rien n'est refait ni écrasé
    assert await hass.config_entries.async_reload(nouvelle.entry_id)
    await hass.async_block_till_done()
    assert entites.async_get(mode.entity_id).platform == DOMAIN


async def test_pas_de_reprise_sans_accord(hass: HomeAssistant, hass_storage):
    """Ni au démarrage, ni avec « Ne rien reprendre » : l'ancienne entrée reste intacte."""
    _config, ancienne, *_ = _ancienne_version(hass, hass_storage)
    nouvelle = MockConfigEntry(domain=DOMAIN, title="Chauffage intelligent sur mesure")
    nouvelle.add_to_hass(hass)
    assert await hass.config_entries.async_setup(nouvelle.entry_id)
    await hass.async_block_till_done()
    assert hass.config_entries.async_get_entry(ancienne.entry_id) is not None
    assert all(e.platform == ANCIEN for e in er.async_get(hass).entities.values() if e.config_entry_id == ancienne.entry_id)
    assert er.async_get(hass).async_get("select.chauffage_intelligent_mode").platform == ANCIEN
    assert f"{DOMAIN}.journal" not in hass_storage


async def test_refus_dans_l_assistant(hass: HomeAssistant, hass_storage):
    _config, ancienne, *_ = _ancienne_version(hass, hass_storage)
    await _assistant(hass, "aucune")
    assert hass.config_entries.async_get_entry(ancienne.entry_id) is not None
    assert er.async_get(hass).async_get("select.chauffage_intelligent_mode").platform == ANCIEN


async def test_autre_integration_du_meme_nom_jamais_touchee(hass: HomeAssistant, hass_storage):
    """Une autre intégration « chauffage_intelligent » n'est ni proposée, ni arrêtée, ni reprise."""
    hass_storage[f"{ANCIEN}.configuration"] = {"version": 1, "key": f"{ANCIEN}.configuration", "data": {"zones": []}}
    autre = MockConfigEntry(domain=ANCIEN, title="Chauffage Intelligent")
    autre.add_to_hass(hass)
    appareil = dr.async_get(hass).async_get_or_create(
        config_entry_id=autre.entry_id, identifiers={(ANCIEN, "salon")}, name="Salon", manufacturer="Autre",
    )
    entites = er.async_get(hass)
    entites.async_get_or_create("climate", ANCIEN, "salon_climate", config_entry=autre, device_id=appareil.id)
    nouvelle = await _assistant(hass)  # pas d'étape de reprise
    assert nouvelle.data == {}
    assert hass.config_entries.async_get_entry(autre.entry_id) is not None
    assert entites.async_get_entity_id("climate", ANCIEN, "salon_climate") is not None
    assert hass_storage[f"{ANCIEN}.configuration"]["data"] == {"zones": []}
    assert f"{DOMAIN}.configuration" not in hass_storage or hass_storage[f"{DOMAIN}.configuration"]["data"].get("zones") is None
    # même avec une demande de reprise forgée, l'empreinte est revérifiée : rien n'est touché
    from custom_components.chauffage_sur_mesure.migration import async_migrer
    assert await async_migrer(hass, nouvelle, autre.entry_id) is False
    assert hass.config_entries.async_get_entry(autre.entry_id) is not None


async def test_sans_ancienne_integration_rien_ne_change(hass: HomeAssistant, hass_storage):
    nouvelle = MockConfigEntry(domain=DOMAIN, title="Chauffage intelligent sur mesure")
    nouvelle.add_to_hass(hass)
    assert await hass.config_entries.async_setup(nouvelle.entry_id)
    await hass.async_block_till_done()
    assert not any(cle.startswith(ANCIEN) for cle in hass_storage)
    assert hass.states.get("select.chauffage_sur_mesure_mode") is not None
