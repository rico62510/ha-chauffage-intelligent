"""Tests d'intégration dans un vrai Home Assistant (bac à sable de test).

Lancement : pytest tests_ha (nécessite pytest-homeassistant-custom-component).
Les thermostats sont simulés : on enregistre les commandes reçues.
"""
from datetime import datetime
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.chauffage_sur_mesure import coordinateur as module_coordinateur
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

DOMAIN = "chauffage_sur_mesure"
POELE = "climate.poele_salon"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


def configuration_test() -> dict:
    plages = [
        {"debut": 0, "temperature": 17},
        {"debut": 390, "temperature": 20},
        {"debut": 495, "temperature": 18},
        {"debut": 1080, "temperature": 20},
    ]
    return {
        "plannings": [
            {"id": "tous", "nom": "Tous les jours", "jours": list(range(7)),
             "plages": {str(j): plages for j in range(7)}}
        ],
        "programmes": [
            {"id": "hiver", "nom": "Hiver", "saison": "winter",
             "jours": {str(j): "tous" for j in range(7)}}
        ],
        "modeles": [{"id": "normal", "nom": "Normal", "programmes": {"winter": "hiver"}}],
        "chauffages": [{"entity_id": POELE, "modele_id": "normal"}],
        "reglages": {},
    }


async def demarrer(hass: HomeAssistant, hass_storage) -> MockConfigEntry:
    hass_storage[f"{DOMAIN}.configuration"] = {
        "version": 1, "key": f"{DOMAIN}.configuration", "data": configuration_test()
    }
    hass.states.async_set("sensor.saison", "winter")
    hass.states.async_set(
        POELE, "heat",
        {"temperature": 15, "hvac_modes": ["heat", "off"], "min_temp": 10,
         "max_temp": 40, "target_temp_step": 0.5},
    )
    entree = MockConfigEntry(domain=DOMAIN, title="Chauffage intelligent sur mesure")
    entree.add_to_hass(hass)
    with patch.object(module_coordinateur, "DELAI_ENTRE_COMMANDES_S", 0):
        assert await hass.config_entries.async_setup(entree.entry_id)
        await hass.async_block_till_done()
    return entree


async def test_planning_applique_et_mode_arret_verrouille(
    hass: HomeAssistant, hass_storage, freezer, hass_admin_user
):
    freezer.move_to(dt_util.as_utc(datetime(2026, 12, 14, 7, 0, tzinfo=dt_util.get_default_time_zone())))
    appels_mode = async_mock_service(hass, "climate", "set_hvac_mode")
    appels_temp = async_mock_service(hass, "climate", "set_temperature")
    await demarrer(hass, hass_storage)

    # Lundi 07h00 : plage de 06h30 à 20 °C
    assert appels_temp and appels_temp[-1].data["temperature"] == 20
    assert hass.states.get("sensor.chauffage_sur_mesure_effective_mode").state == "Présent"

    # Mode Arrêt par un utilisateur
    with patch.object(module_coordinateur, "DELAI_ENTRE_COMMANDES_S", 0):
        await hass.services.async_call(
            "select", "select_option",
            {"entity_id": "select.chauffage_sur_mesure_mode", "option": "Arrêt"},
            blocking=True, context=Context(user_id=hass_admin_user.id),
        )
        await hass.async_block_till_done()
    assert appels_mode[-1].data["hvac_mode"] == "off"

    # Une automatisation (sans utilisateur) ne peut pas quitter le mode Arrêt
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            DOMAIN, "definir_mode", {"mode": "automatique"}, blocking=True, context=Context()
        )
    assert hass.states.get("select.chauffage_sur_mesure_mode").state == "Arrêt"


async def test_reglage_manuel_garde_jusqu_a_la_plage_suivante(hass: HomeAssistant, hass_storage, freezer):
    freezer.move_to(dt_util.as_utc(datetime(2026, 12, 14, 10, 0, tzinfo=dt_util.get_default_time_zone())))
    async_mock_service(hass, "climate", "set_hvac_mode")
    appels_temp = async_mock_service(hass, "climate", "set_temperature")
    entree = await demarrer(hass, hass_storage)
    assert appels_temp[-1].data["temperature"] == 18
    hass.states.async_set(POELE, "heat", {"temperature": 18, "hvac_modes": ["heat", "off"],
                                          "target_temp_step": 0.5})
    await hass.async_block_till_done()

    # 0.16.9 : juste après notre commande, un changement est un retour de l'appareil
    hass.states.async_set(POELE, "heat", {"temperature": 16, "hvac_modes": ["heat", "off"],
                                          "target_temp_step": 0.5}, context=Context())
    await hass.async_block_till_done()
    assert POELE not in entree.runtime_data.manuelles
    hass.states.async_set(POELE, "heat", {"temperature": 18, "hvac_modes": ["heat", "off"],
                                          "target_temp_step": 0.5})
    await hass.async_block_till_done()
    freezer.tick(150)  # au-delà du délai de retour de l'appareil (120 s)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    # Quelqu'un règle 21,5 °C à la main à 10h02 : gardé jusqu'à 18h00
    nombre = len(appels_temp)
    hass.states.async_set(POELE, "heat", {"temperature": 21.5, "hvac_modes": ["heat", "off"],
                                          "target_temp_step": 0.5}, context=Context())
    await hass.async_block_till_done()
    freezer.tick(5)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    coordinateur = entree.runtime_data
    assert coordinateur.manuelles[POELE].temperature == 21.5
    assert coordinateur.manuelles[POELE].jusqua.hour == 18
    assert len(appels_temp) == nombre  # aucune commande contraire envoyée
    assert "manuel" in hass.states.get("sensor.chauffage_sur_mesure_poele_salon_consigne_prevue").attributes["raison"]


async def test_arret_reimpose_apres_rallumage(hass: HomeAssistant, hass_storage, freezer, hass_admin_user):
    freezer.move_to(dt_util.as_utc(datetime(2026, 12, 14, 10, 0, tzinfo=dt_util.get_default_time_zone())))
    appels_mode = async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    await demarrer(hass, hass_storage)
    with patch.object(module_coordinateur, "DELAI_ENTRE_COMMANDES_S", 0):
        await hass.services.async_call(
            DOMAIN, "definir_mode", {"mode": "arret"}, blocking=True,
            context=Context(user_id=hass_admin_user.id),
        )
        await hass.async_block_till_done()
        hass.states.async_set(POELE, "off", {"temperature": 18, "hvac_modes": ["heat", "off"]})
        await hass.async_block_till_done()
        nombre = len(appels_mode)
        # Quelqu'un rallume le poêle pendant la maintenance : rééteint 3 s plus tard
        hass.states.async_set(POELE, "heat", {"temperature": 18, "hvac_modes": ["heat", "off"]},
                              context=Context())
        await hass.async_block_till_done()
        assert len(appels_mode) == nombre
        freezer.tick(4)
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    assert appels_mode[-1].data["hvac_mode"] == "off"


async def test_panneau_et_api_websocket(hass: HomeAssistant, hass_storage, hass_ws_client):
    # Pas de déplacement de l'horloge ici : le jeton d'accès de test expirerait.
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    await demarrer(hass, hass_storage)
    assert "chauffage-sur-mesure" in hass.data["frontend_panels"]

    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": f"{DOMAIN}/lire"})
    reponse = await client.receive_json()
    assert reponse["success"] and reponse["result"]["decisions"][POELE]["hvac_mode"] == "heat"

    # Configuration invalide (plage qui ne commence pas à 00h00) : refusée
    config = configuration_test()
    config["plannings"][0]["plages"]["0"][0]["debut"] = 60
    await client.send_json({"id": 2, "type": f"{DOMAIN}/enregistrer", "configuration": config})
    reponse = await client.receive_json()
    assert not reponse["success"] and "00h00" in reponse["error"]["message"]


async def test_panneau_garde_pendant_le_rechargement(hass: HomeAssistant, hass_storage):
    """0.16.10 : ajouter un chauffage recharge l'intégration sans retirer le panneau
    (sinon Home Assistant renvoie au tableau de bord par défaut)."""
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    entree = await demarrer(hass, hass_storage)
    retraits = []
    from homeassistant.components import frontend
    original = frontend.async_remove_panel
    with patch.object(frontend, "async_remove_panel", lambda h, p, **k: (retraits.append(p), original(h, p, **k))):
        hass.states.async_set("climate.bureau", "heat", {"temperature": 15, "hvac_modes": ["heat", "off"]})
        config = configuration_test()
        config["chauffages"].append({"entity_id": "climate.bureau", "modele_id": "normal"})
        await entree.runtime_data.async_remplacer_configuration(config)
        await hass.async_block_till_done()
    assert retraits == []
    assert "chauffage-sur-mesure" in hass.data["frontend_panels"]
    assert "climate.bureau" in hass.data[DOMAIN].config.chauffages


async def test_diagnostic_masque_les_donnees_personnelles(hass: HomeAssistant, hass_storage):
    """0.25.1 : diagnostic téléchargeable, sans noms de personnes ni droits."""
    from custom_components.chauffage_sur_mesure.diagnostics import async_get_config_entry_diagnostics

    config = configuration_test()
    config["reglages"]["personnes"] = [{"entity_id": "person.camille", "nom": "Camille", "capteur_distance": "sensor.d", "rayon_km": 1}]
    entree = await demarrer(hass, hass_storage)
    await entree.runtime_data.async_remplacer_configuration(config)
    diag = await async_get_config_entry_diagnostics(hass, entree)
    texte = str(diag)
    assert diag["version_integration"] and diag["version_home_assistant"]
    assert POELE in diag["decisions"] and diag["configuration"]["chauffages"]
    assert "Camille" not in texte and "person.camille" not in texte
    assert diag["configuration"]["reglages"]["personnes"] == "**REDACTED**"


async def test_erreur_de_saisie_est_une_erreur_de_validation(hass: HomeAssistant, hass_storage):
    """0.25.1 : une demande impossible (modèle inconnu) est signalée comme erreur de saisie."""
    from homeassistant.exceptions import ServiceValidationError

    await demarrer(hass, hass_storage)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "definir_modele", {"entity_id": POELE, "modele_id": "inexistant"}, blocking=True)


async def test_suppression_efface_les_fichiers(hass: HomeAssistant, hass_storage):
    """0.25.1 : supprimer l'intégration efface ses fichiers de stockage (désinstallation propre)."""
    entree = await demarrer(hass, hass_storage)
    hass_storage[f"{DOMAIN}.journal"] = {"version": 1, "key": f"{DOMAIN}.journal", "data": {"lignes": []}}
    assert await hass.config_entries.async_remove(entree.entry_id)
    await hass.async_block_till_done()
    assert not [cle for cle in hass_storage if cle.startswith(f"{DOMAIN}.")]
