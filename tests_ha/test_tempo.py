"""Source Tempo intégrée (0.20.0) dans un Home Assistant de test.

Le service en ligne est simulé : couleurs lues, capteurs créés, panne d'Internet
(couleur gardée en mémoire), puis couleur inconnue → réglage de secours et avertissement.
Note : le Home Assistant de test est en anglais (identifiants « tempo_colour_today »…).
"""
from datetime import timedelta
from unittest.mock import patch

import aiohttp
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed, async_mock_service

from custom_components.chauffage_intelligent import coordinateur as module_coordinateur
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .test_lot2 import RADIATEUR, avancer, configuration_lot2, demarrer, lundi

URL = "https://tempo.exemple/api"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
def sans_delai_entre_commandes():
    with patch.object(module_coordinateur, "DELAI_ENTRE_COMMANDES_S", 0):
        yield


def service_en_ligne(aioclient_mock, aujourdhui: int, demain: int) -> None:
    """Réponses du service : lundi 14 (code ``aujourdhui``) et mardi 15 (code ``demain``)."""
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{URL}/jourTempo/today", json={"dateJour": "2026-12-14", "codeJour": aujourdhui})
    aioclient_mock.get(f"{URL}/jourTempo/tomorrow", json={"dateJour": "2026-12-15", "codeJour": demain})
    aioclient_mock.get(f"{URL}/tarifs", json={"bleuHC": 0.1356, "bleuHP": 0.1654, "rougeHC": 0.1615, "rougeHP": 0.7295})
    aioclient_mock.get(f"{URL}/stats", json={"joursBleusRestants": 204, "joursBlancsRestants": 24, "joursRougesRestants": 16})


async def test_service_en_ligne_puis_panne(hass: HomeAssistant, hass_storage, freezer, aioclient_mock, hass_ws_client):
    client = await hass_ws_client(hass)
    freezer.move_to(lundi(10))
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    service_en_ligne(aioclient_mock, 3, 1)  # rouge aujourd'hui, bleu demain
    config = configuration_lot2()
    config["reglages"]["tempo"] = {"source": "api", "url": URL}
    config["chauffages"][-1]["tempo_secours"] = False  # radiateur : pas de chauffe si Tempo inconnu
    entree = await demarrer(hass, hass_storage, config)
    attributs = {"temperature": 19, "hvac_modes": ["heat", "off"], "current_temperature": 18}
    hass.states.async_set(RADIATEUR, "heat", attributs)
    await avancer(hass, freezer, 60)
    await avancer(hass, freezer, 60)
    coordinateur = entree.runtime_data

    # Capteurs créés par l'intégration (plus besoin de l'intégration RTE Tempo)
    assert hass.states.get("sensor.chauffage_intelligent_tempo_colour_today").state == "rouge"
    assert hass.states.get("sensor.chauffage_intelligent_tempo_colour_tomorrow").state == "bleu"
    assert hass.states.get("binary_sensor.chauffage_intelligent_tempo_off_peak_hours").state == "off"
    assert float(hass.states.get("sensor.chauffage_intelligent_tempo_kwh_price").state) == pytest.approx(0.7295)
    assert hass.states.get("sensor.chauffage_intelligent_tempo_red_days_left").state == "16"
    assert hass.states.get("binary_sensor.chauffage_intelligent_tempo_source_problem").state == "off"
    assert coordinateur.tempo == ("rouge", False)
    # Grille du radiateur : rouge HP coupé
    assert "Tempo" in (coordinateur._condition_fausse(coordinateur.config.chauffages[RADIATEUR], "winter", dt_util.now()) or "")

    # Panne d'Internet : la couleur du jour reste connue (mémoire), avertissement « dégradé »
    aioclient_mock.clear_requests()
    for chemin in ("jourTempo/today", "jourTempo/tomorrow", "tarifs", "stats"):
        aioclient_mock.get(f"{URL}/{chemin}", exc=aiohttp.ClientError("Internet coupé"))
    freezer.tick(timedelta(minutes=61))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    await avancer(hass, freezer, 60)
    assert coordinateur.tempo[0] == "rouge"
    assert coordinateur.etat_tempo() == "degrade"
    assert hass.states.get("binary_sensor.chauffage_intelligent_tempo_source_problem").state == "on"

    # Mercredi 7 h : couleur inconnue → réglage de secours du radiateur et message clair
    freezer.move_to(lundi(7) + timedelta(days=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    await avancer(hass, freezer, 60)
    assert coordinateur.etat_tempo() == "panne"
    raison = coordinateur._condition_fausse(coordinateur.config.chauffages[RADIATEUR], "winter", dt_util.now()) or ""
    assert "secours" in raison
    await client.send_json({"id": 1, "type": "chauffage_intelligent/carte"})
    reponse = await client.receive_json()
    assert "pas une panne de l'intégration" in reponse["result"]["tempo"]["alerte"]

    # Retour du service : tout redevient normal
    service_en_ligne(aioclient_mock, 1, 2)
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{URL}/jourTempo/today", json={"dateJour": "2026-12-16", "codeJour": 2})
    aioclient_mock.get(f"{URL}/jourTempo/tomorrow", json={"dateJour": "2026-12-17", "codeJour": 0})
    aioclient_mock.get(f"{URL}/tarifs", json={})
    aioclient_mock.get(f"{URL}/stats", json={})
    await avancer(hass, freezer, 16 * 60)
    await avancer(hass, freezer, 60)
    assert coordinateur.etat_tempo() == "ok" and coordinateur.tempo[0] == "blanc"
