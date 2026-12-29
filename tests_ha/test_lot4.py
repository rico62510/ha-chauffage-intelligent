"""Tests d'intégration du lot 4 dans un Home Assistant de test.

Nouvelles entités (température moyenne, présence globale, fin du mode Invité),
services activer_invite et quitter_arret, journal conservé au redémarrage.
Note : le Home Assistant de test est en anglais (identifiants « average_temperature »…).
"""
from datetime import timedelta
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.chauffage_intelligent import coordinateur as module_coordinateur
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .test_lot2 import DOMAIN, POELE, RADIATEUR, avancer, configuration_lot2, demarrer, lundi


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
def sans_delai_entre_commandes():
    with patch.object(module_coordinateur, "DELAI_ENTRE_COMMANDES_S", 0):
        yield


async def test_entites_du_lot4(hass: HomeAssistant, hass_storage, freezer):
    freezer.move_to(lundi(10))
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    await demarrer(hass, hass_storage, configuration_lot2())
    attributs = {"temperature": 19, "hvac_modes": ["heat", "off"], "target_temp_step": 0.5}
    hass.states.async_set(POELE, "heat", {**attributs, "current_temperature": 20})
    hass.states.async_set(RADIATEUR, "heat", {**attributs, "current_temperature": 18.5})
    await avancer(hass, freezer, 5)

    moyenne = hass.states.get("sensor.chauffage_intelligent_average_temperature")
    assert float(moyenne.state) == pytest.approx(19.25, abs=0.06)
    assert set(moyenne.attributes["chauffages"]) == {POELE, RADIATEUR}
    presence = hass.states.get("binary_sensor.chauffage_intelligent_home_presence")
    assert presence.state == "on"
    assert presence.attributes["presents"] == ["Eric"]
    assert hass.states.get("sensor.chauffage_intelligent_guest_mode_end").state == "unknown"


async def test_activer_invite_avec_consigne_et_duree(hass: HomeAssistant, hass_storage, freezer):
    freezer.move_to(lundi(10))
    async_mock_service(hass, "climate", "set_hvac_mode")
    temperatures = async_mock_service(hass, "climate", "set_temperature")
    config = configuration_lot2()
    # Eric absent : sans Invité, le radiateur serait à la consigne d'absence
    hass.states.async_set("sensor.distance_eric", "50", {"unit_of_measurement": "km"})
    config["reglages"]["delai_absence_min"] = 0
    entree = await demarrer(hass, hass_storage, config)
    hass.states.async_set("sensor.distance_eric", "50", {"unit_of_measurement": "km"})
    await avancer(hass, freezer, 65)

    await hass.services.async_call(
        DOMAIN, "activer_invite", {"chauffages": [RADIATEUR], "consigne": 20.5, "duree": 2},
        blocking=True, context=Context(),
    )
    await avancer(hass, freezer, 5)
    assert [a.data for a in temperatures if a.data["entity_id"] == RADIATEUR][-1]["temperature"] == 20.5
    fin = dt_util.parse_datetime(hass.states.get("sensor.chauffage_intelligent_guest_mode_end").state)
    assert abs((fin - lundi(12, 1)).total_seconds()) < 60  # 10:01 + 2 h
    assert entree.runtime_data.modes.etat(lundi(10, 30)).invite_consigne == 20.5

    # Fin du mode Invité : consigne effacée
    await hass.services.async_call(DOMAIN, "arreter_invite", {}, blocking=True)
    await avancer(hass, freezer, 5)
    assert entree.runtime_data.modes.invite_consigne is None
    assert hass.states.get("sensor.chauffage_intelligent_guest_mode_end").state == "unknown"


async def test_quitter_arret_reserve_aux_utilisateurs(
    hass: HomeAssistant, hass_storage, freezer, hass_admin_user
):
    freezer.move_to(lundi(10))
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    entree = await demarrer(hass, hass_storage, configuration_lot2())
    await hass.services.async_call(
        DOMAIN, "definir_mode", {"mode": "arret"}, blocking=True, context=Context()
    )
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(DOMAIN, "quitter_arret", {}, blocking=True, context=Context())
    assert entree.runtime_data.modes.arret is True
    await hass.services.async_call(
        DOMAIN, "quitter_arret", {}, blocking=True, context=Context(user_id=hass_admin_user.id)
    )
    assert entree.runtime_data.modes.arret is False


async def test_journal_conserve_au_redemarrage(hass: HomeAssistant, hass_storage, freezer):
    freezer.move_to(lundi(10))
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    entree = await demarrer(hass, hass_storage, configuration_lot2())
    entree.runtime_data._journaliser(None, "Ligne de test conservée")
    await avancer(hass, freezer, 20)  # écriture regroupée après 15 s
    await avancer(hass, freezer, 20)
    lignes = hass_storage[f"{DOMAIN}.journal"]["data"]["lignes"]
    assert any(l["texte"] == "Ligne de test conservée" for l in lignes)

    assert await hass.config_entries.async_reload(entree.entry_id)
    await hass.async_block_till_done()
    assert any(l["texte"] == "Ligne de test conservée" for l in entree.runtime_data.journal)


async def test_commande_carte_et_script_charge(hass: HomeAssistant, hass_storage, freezer, hass_ws_client):
    client = await hass_ws_client(hass)  # connexion avant de figer l'horloge (jeton valide)
    freezer.move_to(lundi(10))
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    await demarrer(hass, hass_storage, configuration_lot2())
    await client.send_json_auto_id({"type": f"{DOMAIN}/carte"})
    reponse = await client.receive_json()
    assert reponse["success"], reponse
    donnees = reponse["result"]
    assert donnees["modes"]["effectif"] == "present"
    assert donnees["personnes_presentes"] == ["Eric"]
    assert {c["entity_id"] for c in donnees["chauffages"]} == {POELE, RADIATEUR}
    assert all("prochaine" in c and "modele" in c for c in donnees["chauffages"])
    # Carte v2 : action en cours du thermostat et plages prévues pour la frise
    assert all("hvac_action" in c and set(c["plages"]) == {"aujourdhui", "demain"} for c in donnees["chauffages"])
    plages = next(c["plages"] for c in donnees["chauffages"] if c["plages"]["aujourdhui"])
    assert plages["aujourdhui"][0][0] == 0 and all(len(p) == 2 for p in plages["aujourdhui"])
    from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL
    assert any("carte.js" in url for url in hass.data[DATA_EXTRA_MODULE_URL].urls)


async def test_interrupteur_bascule_present_force_jusqu_a_minuit_puis_repos(
    hass: HomeAssistant, hass_storage, freezer
):
    """Bascule : Présent forcé jusqu'à minuit (même si quelqu'un rentre), puis remise sur « off »."""
    freezer.move_to(lundi(22))
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    remises = async_mock_service(hass, "input_boolean", "turn_off")
    config = configuration_lot2()
    config["reglages"]["delai_absence_min"] = 0
    config["reglages"]["interrupteurs"] = [
        {"entity_id": "input_boolean.bascule", "type": "bascule", "etat_repos": "off",
         "actions": {"on": "present_force", "off": "automatique"}}
    ]
    hass.states.async_set("input_boolean.bascule", "off")
    entree = await demarrer(hass, hass_storage, config)
    coordinateur = entree.runtime_data
    hass.states.async_set("sensor.distance_eric", "50", {"unit_of_measurement": "km"})
    await avancer(hass, freezer, 65)
    assert coordinateur.presence is False

    hass.states.async_set("input_boolean.bascule", "on")
    await avancer(hass, freezer, 2)
    assert coordinateur.modes.etat(dt_util.now()).present_force is True
    # Eric revient puis repart : le Présent forcé d'un interrupteur continue jusqu'à minuit
    hass.states.async_set("sensor.distance_eric", "0", {"unit_of_measurement": "km"})
    await avancer(hass, freezer, 5)
    hass.states.async_set("sensor.distance_eric", "50", {"unit_of_measurement": "km"})
    await avancer(hass, freezer, 65)
    assert coordinateur.modes.etat(dt_util.now()).present_force is True
    assert remises == []

    freezer.move_to(lundi(23, 59))
    await avancer(hass, freezer, 62)  # 00h00 passé
    assert coordinateur.modes.etat(dt_util.now()).present_force is False
    assert remises and remises[-1].data == {"entity_id": "input_boolean.bascule"}


async def test_interrupteur_impulsion_ne_se_remet_pas_au_repos(hass: HomeAssistant, hass_storage, freezer):
    freezer.move_to(lundi(23))
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    selections = async_mock_service(hass, "input_select", "select_option")
    entree = await demarrer(hass, hass_storage, configuration_lot2())  # input_select.bouton, impulsion
    hass.states.async_set("input_select.bouton", "force")
    await avancer(hass, freezer, 2)
    assert entree.runtime_data.modes.etat(dt_util.now()).present_force is True
    freezer.move_to(lundi(23, 59))
    await avancer(hass, freezer, 62)
    assert entree.runtime_data.modes.etat(dt_util.now()).present_force is False
    assert selections == []


async def test_cumulus_rattrape_sa_duree_quotidienne_en_heures_creuses(
    hass: HomeAssistant, hass_storage, freezer
):
    """Chauffe-eau : 2,5 h par jour ; 1 h faite, rattrapage 30 min après le début des HC,
    puis arrêt dès que la sonde du ballon atteint la température maximale."""
    freezer.move_to(lundi(20))
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    config = configuration_lot2()
    config["relais"] = [{
        "entity_id": "switch.cumulus", "nom": "Cumulus",
        "solaire": {"participe": False},
        "quotidien": {"chauffe_eau": True, "duree_h": 2.5, "heure_debut_journee": "06:00",
                      "decalage_hc_min": 30, "indicateur": "sensor.temperature_ballon",
                      "temperature_max": 60, "hysteresis": 5},
    }]
    config["reglages"]["entite_tempo_hc"] = "binary_sensor.rte_tempo_heures_creuses"
    hass.states.async_set("binary_sensor.rte_tempo_heures_creuses", "off")
    hass.states.async_set("switch.cumulus", "off")
    hass.states.async_set("sensor.temperature_ballon", "45")
    entree = await demarrer(hass, hass_storage, config)
    # Après le démarrage : le composant switch (chargé par l'intégration) a ses vrais services
    marches = async_mock_service(hass, "switch", "turn_on")
    arrets = async_mock_service(hass, "switch", "turn_off")
    coordinateur = entree.runtime_data
    # 1 h en marche dans la journée (par exemple le solaire)
    hass.states.async_set("switch.cumulus", "on")
    await avancer(hass, freezer, 3600)
    hass.states.async_set("switch.cumulus", "off")
    await avancer(hass, freezer, 5)
    assert coordinateur.infos_quotidien()["switch.cumulus"]["heures"] == pytest.approx(1.0, abs=0.02)
    # Début des heures creuses : le rattrapage attend 30 min
    hass.states.async_set("binary_sensor.rte_tempo_heures_creuses", "on")
    await avancer(hass, freezer, 5)
    assert not marches
    assert coordinateur.infos_quotidien()["switch.cumulus"]["rattrapage_a_partir"] is not None
    await avancer(hass, freezer, 30 * 60)
    assert marches and marches[-1].data["entity_id"] == "switch.cumulus"
    assert coordinateur.infos_quotidien()["switch.cumulus"]["rattrapage"] is True
    hass.states.async_set("switch.cumulus", "on")
    await avancer(hass, freezer, 3600)
    # La sonde atteint 60 °C : eau chaude, arrêt sans attendre la fin de la durée
    nb_arrets = len(arrets)
    hass.states.async_set("sensor.temperature_ballon", "60.5")
    await avancer(hass, freezer, 65)
    assert len(arrets) > nb_arrets and arrets[-1].data["entity_id"] == "switch.cumulus"
    infos = coordinateur.infos_quotidien()["switch.cumulus"]
    assert infos["atteint"] and infos["eau_chaude"] and not infos["rattrapage"]
    assert any("Rattrapage en heures creuses" in l["texte"] for l in coordinateur.journal)
    assert any("Eau chaude" in l["texte"] for l in coordinateur.journal)


async def test_commande_a_propos(hass: HomeAssistant, hass_storage, freezer, hass_ws_client):
    """Onglet « À propos » : version du manifeste, lignes de code par langage, installation."""
    client = await hass_ws_client(hass)
    freezer.move_to(lundi(10))
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    await demarrer(hass, hass_storage, configuration_lot2())
    await client.send_json_auto_id({"type": f"{DOMAIN}/a_propos"})
    reponse = await client.receive_json()
    assert reponse["success"], reponse
    donnees = reponse["result"]
    assert donnees["version"] and donnees["version_home_assistant"]
    assert donnees["langages"]["Python"]["code"] > 1000 and donnees["langages"]["JavaScript"]["fichiers"] == 2
    assert donnees["total"]["code"] == sum(v["code"] for v in donnees["langages"].values())
    assert donnees["installation"]["chauffages"] == 2
    # 0.19.1 : inventaire des entités, chacune avec son groupe et son commentaire
    entites = {e["entity_id"]: e for e in donnees["entites"]}
    assert len(entites) >= 10 and all(e["commentaire"] and e["groupe"] for e in entites.values())
    assert not any(e["groupe"] == "Autres" for e in entites.values()), [e for e in entites.values() if e["groupe"] == "Autres"]
    mode = next(e for e in entites.values() if e["domaine"] == "select" and e["groupe"] == "Maison")
    assert mode["etat"] and "Automatique" in mode["commentaire"]
    assert sum(1 for e in entites.values() if e["groupe"] == "Chauffages") == 3 * 2  # consigne, prochaine, modèle


async def test_rattrapage_garde_son_heure_apres_un_redemarrage_en_heures_creuses(
    hass: HomeAssistant, hass_storage, freezer
):
    """0.18.1 : Home Assistant redémarre à 1 h 34 pendant les heures creuses (Tempo, 22 h - 6 h).
    Le « last_changed » du capteur HC vaut alors 1 h 34 ; le rattrapage (4 h après le début
    des HC) doit partir à 2 h, et non à 5 h 34."""
    freezer.move_to(lundi(1, 34) + timedelta(days=1))  # mardi 1 h 34
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    config = configuration_lot2()
    config["relais"] = [{
        "entity_id": "switch.cumulus", "nom": "Cumulus", "solaire": {"participe": False},
        "quotidien": {"chauffe_eau": True, "duree_h": 2.5, "decalage_hc_min": 240},
    }]
    config["reglages"]["entite_tempo_hc"] = "binary_sensor.rte_tempo_heures_creuses"
    config["reglages"]["entite_tempo_couleur"] = "sensor.rte_tempo_couleur_actuelle"
    hass.states.async_set("sensor.rte_tempo_couleur_actuelle", "Bleu")
    hass.states.async_set("binary_sensor.rte_tempo_heures_creuses", "on")
    hass.states.async_set("switch.cumulus", "off")
    entree = await demarrer(hass, hass_storage, config)
    marches = async_mock_service(hass, "switch", "turn_on")
    # Les capteurs Tempo reviennent juste après le démarrage (last_changed = maintenant)
    hass.states.async_set("sensor.rte_tempo_couleur_actuelle", "Bleu")
    hass.states.async_set("binary_sensor.rte_tempo_heures_creuses", "on")
    await avancer(hass, freezer, 5)
    infos = entree.runtime_data.infos_quotidien()["switch.cumulus"]
    assert dt_util.parse_datetime(infos["rattrapage_a_partir"]).hour == 2
    assert not marches
    await avancer(hass, freezer, 27 * 60)  # 2 h 01
    assert marches and marches[-1].data["entity_id"] == "switch.cumulus"
    # 0.18.2 : créneau 2 h 00 → 4 h 30, garde-fou : le relais (simulé) ne passe pas à « on »
    debut, fin = (dt_util.as_local(dt_util.parse_datetime(x))
                  for x in entree.runtime_data.infos_quotidien()["switch.cumulus"]["creneau"])
    assert (debut.hour, debut.minute, fin.hour, fin.minute) == (2, 0, 4, 30)
    await avancer(hass, freezer, 6 * 60)
    assert any("Garde-fou" in l["texte"] for l in entree.runtime_data.journal)
    assert len(marches) >= 2  # commande renvoyée
