"""Tests d'intégration du lot 2 dans un Home Assistant de test.
# Note : le Home Assistant de test est en anglais, d où les identifiants « people_at_home »…

Présence (absence après délai, retour), Tempo (grille par chauffage, « Ignorer
Tempo »), interrupteur physique et cycle d'un poêle.
"""
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.chauffage_sur_mesure import coordinateur as module_coordinateur
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .test_integration import POELE, configuration_test

DOMAIN = "chauffage_sur_mesure"
RADIATEUR = "climate.radiateur_salon_1"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
def sans_delai_entre_commandes():
    with patch.object(module_coordinateur, "DELAI_ENTRE_COMMANDES_S", 0):
        yield


def configuration_lot2() -> dict:
    config = configuration_test()
    grille = {c: {"hc": True, "hp": True} for c in ("bleu", "blanc", "rouge")}
    grille["rouge"]["hp"] = False
    config["chauffages"].append(
        {"entity_id": RADIATEUR, "modele_id": "normal", "action_arret": "hors_gel",
         "tempo_actif": True, "tempo_grille": grille}
    )
    config["reglages"] = {
        "personnes": [
            {"entity_id": "person.eric", "nom": "Eric", "capteur_distance": "sensor.distance_eric",
             "rayon_km": 19}
        ],
        "delai_absence_min": 30,
        "interrupteurs": [
            {"entity_id": "input_select.bouton", "actions": {"force": "present_force",
                                                             "auto": "automatique"}}
        ],
    }
    return config


async def demarrer(hass: HomeAssistant, hass_storage, config: dict) -> MockConfigEntry:
    hass_storage[f"{DOMAIN}.configuration"] = {
        "version": 1, "key": f"{DOMAIN}.configuration", "data": config
    }
    hass.states.async_set("sensor.saison", "winter")
    hass.states.async_set("sensor.rte_tempo_couleur_actuelle", "Bleu")
    hass.states.async_set("binary_sensor.rte_tempo_heures_creuses", "off")
    hass.states.async_set("person.eric", "home")
    hass.states.async_set("sensor.distance_eric", "0", {"unit_of_measurement": "km"})
    hass.states.async_set("input_select.bouton", "auto")
    attributs = {"temperature": 15, "hvac_modes": ["heat", "off"], "min_temp": 7,
                 "max_temp": 35, "target_temp_step": 0.5}
    hass.states.async_set(POELE, "heat", attributs)
    hass.states.async_set(RADIATEUR, "heat", attributs)
    entree = MockConfigEntry(domain=DOMAIN, title="Chauffage intelligent sur mesure")
    entree.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entree.entry_id)
    await hass.async_block_till_done()
    return entree


async def avancer(hass: HomeAssistant, freezer, secondes: float) -> None:
    """Fait avancer l'horloge et laisse les minuteurs se déclencher."""
    await hass.async_block_till_done()  # traite d'abord les changements d'état en attente
    freezer.tick(timedelta(seconds=secondes))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


def lundi(heure: int, minute: int = 0) -> datetime:
    return dt_util.as_utc(datetime(2026, 12, 14, heure, minute, tzinfo=dt_util.get_default_time_zone()))


async def test_absence_apres_delai_puis_retour(hass: HomeAssistant, hass_storage, freezer):
    freezer.move_to(lundi(10))
    async_mock_service(hass, "climate", "set_hvac_mode")
    appels = async_mock_service(hass, "climate", "set_temperature")
    entree = await demarrer(hass, hass_storage, configuration_lot2())
    mode = "sensor.chauffage_sur_mesure_effective_mode"
    assert hass.states.get(mode).state == "Présent"
    assert hass.states.get("sensor.chauffage_sur_mesure_people_at_home").state == "1"

    # Eric part à 25 km : toujours Présent pendant 30 minutes
    hass.states.async_set("sensor.distance_eric", "25", {"unit_of_measurement": "km"})
    await avancer(hass, freezer, 5)
    await avancer(hass, freezer, 20 * 60)
    assert hass.states.get(mode).state == "Présent"
    await avancer(hass, freezer, 11 * 60)
    assert hass.states.get(mode).state == "Absent"
    assert appels[-1].data["temperature"] == 16  # consigne d'absence d'hiver

    # Retour dans le rayon (exprimé en mètres) : Présent tout de suite
    hass.states.async_set("sensor.distance_eric", "800", {"unit_of_measurement": "m"})
    await avancer(hass, freezer, 5)
    assert hass.states.get(mode).state == "Présent"
    assert entree.runtime_data.presence is True


async def test_tempo_rouge_hp_coupe_le_radiateur_et_ignorer_tempo(
    hass: HomeAssistant, hass_storage, freezer
):
    freezer.move_to(lundi(10))
    async_mock_service(hass, "climate", "set_hvac_mode")
    appels = async_mock_service(hass, "climate", "set_temperature")
    entree = await demarrer(hass, hass_storage, configuration_lot2())

    hass.states.async_set("sensor.rte_tempo_couleur_actuelle", "Rouge")
    await avancer(hass, freezer, 5)
    radiateur = [a for a in appels if a.data["entity_id"] == RADIATEUR]
    assert radiateur[-1].data["temperature"] == 7  # hors-gel, jamais off
    assert "Tempo rouge HP" in entree.runtime_data.decisions[RADIATEUR].raison
    assert entree.runtime_data.decisions[POELE].consigne == 18  # pas de condition Tempo
    assert hass.states.get("sensor.chauffage_sur_mesure_tempo_period").state == "rouge HP"

    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.chauffage_sur_mesure_ignore_tempo"}, blocking=True
    )
    await hass.async_block_till_done()
    assert entree.runtime_data.decisions[RADIATEUR].consigne == 18


async def test_interrupteur_physique_change_le_mode(hass: HomeAssistant, hass_storage, freezer):
    freezer.move_to(lundi(10))
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    await demarrer(hass, hass_storage, configuration_lot2())
    hass.states.async_set("input_select.bouton", "force")
    await hass.async_block_till_done()
    assert hass.states.get("select.chauffage_sur_mesure_mode").state == "Présent forcé"


async def test_cycle_d_arret_du_poele_retarde_le_redemarrage(hass: HomeAssistant, hass_storage, freezer):
    freezer.move_to(lundi(10))
    config = configuration_lot2()
    config["chauffages"][0]["duree_arret"] = 10
    config["chauffages"][0]["temp_ext"] = {"winter": {"critere": "inferieur", "seuil": 15}}
    config["reglages"]["temp_ext_delai_min"] = 0
    hass.states.async_set("sensor.temperature_exterieure", "18")
    modes = async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    entree = await demarrer(hass, hass_storage, config)
    assert modes[-1].data == {"entity_id": POELE, "hvac_mode": "off"}
    hass.states.async_set(POELE, "off", {"temperature": 18, "hvac_modes": ["heat", "off"],
                                         "target_temp_step": 0.5})
    await hass.async_block_till_done()

    # Il fait froid 2 minutes plus tard : le poêle attend la fin de son cycle d'arrêt
    await avancer(hass, freezer, 120)
    hass.states.async_set("sensor.temperature_exterieure", "12")
    await avancer(hass, freezer, 5)
    assert "cycle d'arrêt" in entree.runtime_data.decisions[POELE].raison
    assert modes[-1].data["hvac_mode"] == "off"
    await avancer(hass, freezer, 9 * 60)
    assert modes[-1].data == {"entity_id": POELE, "hvac_mode": "heat"}


async def test_reselection_de_la_meme_option_redemande_le_mode(hass: HomeAssistant, hass_storage, freezer):
    """Liste déjà sur « force » : la re-choisir redemande Présent forcé (nouvel appui)."""
    freezer.move_to(lundi(10))
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    entree = await demarrer(hass, hass_storage, configuration_lot2())
    hass.states.async_set("input_select.bouton", "force")
    await hass.async_block_till_done()
    assert hass.states.get("select.chauffage_sur_mesure_mode").state == "Présent forcé"
    # Retour automatique (par exemple quelqu'un rentre), la liste reste sur « force »
    await entree.runtime_data.async_definir_mode("automatique", utilisateur_identifie=False)
    assert hass.states.get("select.chauffage_sur_mesure_mode").state == "Automatique"
    hass.states.async_set("input_select.bouton", "force")  # même valeur : état confirmé
    await hass.async_block_till_done()
    assert hass.states.get("select.chauffage_sur_mesure_mode").state == "Présent forcé"
