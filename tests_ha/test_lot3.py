"""Tests d'intégration du lot 3 dans un Home Assistant de test.

Fenêtre ouverte, surplus solaire en cascade (thermostat + relais, levée de
Tempo, actionneur fil pilote), anticipation du retour par rapprochement.
Note : le Home Assistant de test est en anglais (identifiants « solar_surplus »…).
L actionneur de test est un input_select : le service select.select_option réel
remplacerait la simulation, la plateforme select étant chargée par l intégration.
"""
from datetime import timedelta
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.chauffage_intelligent import coordinateur as module_coordinateur
from homeassistant.core import HomeAssistant

from .test_lot2 import POELE, RADIATEUR, avancer, configuration_lot2, demarrer, lundi


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
def sans_delai_entre_commandes():
    with patch.object(module_coordinateur, "DELAI_ENTRE_COMMANDES_S", 0):
        yield


async def test_fenetre_ouverte_met_le_poele_hors_gel(hass: HomeAssistant, hass_storage, freezer):
    """Réglage par défaut : ouverture -> hors-gel (le poêle reste en chauffe), fermeture -> planning."""
    freezer.move_to(lundi(10))
    config = configuration_lot2()
    config["chauffages"][0]["ouvertures"] = ["binary_sensor.fenetre_salon"]
    config["reglages"]["ouvertures"] = {"actif": True, "delai_ouverture_min": 2, "delai_fermeture_min": 1}
    hass.states.async_set("binary_sensor.fenetre_salon", "off", {"friendly_name": "Fenêtre salon"})
    async_mock_service(hass, "climate", "set_hvac_mode")
    temperatures = async_mock_service(hass, "climate", "set_temperature")
    entree = await demarrer(hass, hass_storage, config)
    poele = lambda: [a.data["temperature"] for a in temperatures if a.data["entity_id"] == POELE]
    consigne_planning = poele()[-1]

    hass.states.async_set("binary_sensor.fenetre_salon", "on", {"friendly_name": "Fenêtre salon"})
    await avancer(hass, freezer, 60)
    assert poele()[-1] == consigne_planning
    await avancer(hass, freezer, 70)
    assert poele()[-1] == 7.0
    assert "(hors-gel)" in entree.runtime_data.decisions[POELE].raison
    hass.states.async_set(POELE, "heat", {"temperature": 7, "hvac_modes": ["heat", "off"], "target_temp_step": 0.5})
    hass.states.async_set("binary_sensor.fenetre_salon", "off", {"friendly_name": "Fenêtre salon"})
    await avancer(hass, freezer, 65)
    assert poele()[-1] == consigne_planning


async def test_fenetre_ouverte_coupe_le_poele(hass: HomeAssistant, hass_storage, freezer):
    """Réglage « arret_chauffage » : action d'arrêt du chauffage (off pour le poêle)."""
    freezer.move_to(lundi(10))
    config = configuration_lot2()
    config["chauffages"][0]["ouvertures"] = ["binary_sensor.fenetre_salon"]
    config["reglages"]["ouvertures"] = {"actif": True, "delai_ouverture_min": 2, "delai_fermeture_min": 1,
                                        "action": "arret_chauffage"}
    hass.states.async_set("binary_sensor.fenetre_salon", "off", {"friendly_name": "Fenêtre salon"})
    modes = async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    entree = await demarrer(hass, hass_storage, config)

    hass.states.async_set("binary_sensor.fenetre_salon", "on", {"friendly_name": "Fenêtre salon"})
    await avancer(hass, freezer, 60)
    assert not modes or modes[-1].data.get("hvac_mode") != "off"
    await avancer(hass, freezer, 70)
    assert modes[-1].data == {"entity_id": POELE, "hvac_mode": "off"}
    assert "Fenêtre salon ouvert" in entree.runtime_data.decisions[POELE].raison
    hass.states.async_set(POELE, "off", {"temperature": 18, "hvac_modes": ["heat", "off"], "target_temp_step": 0.5})
    hass.states.async_set("binary_sensor.fenetre_salon", "off", {"friendly_name": "Fenêtre salon"})
    await avancer(hass, freezer, 65)
    assert modes[-1].data == {"entity_id": POELE, "hvac_mode": "heat"}


async def test_cascade_solaire_leve_tempo_et_pilote_fil_pilote_et_relais(
    hass: HomeAssistant, hass_storage, freezer
):
    freezer.move_to(lundi(10))
    config = configuration_lot2()
    radiateur = config["chauffages"][1]
    radiateur["actionneur"] = {"entity_id": "input_select.fil_pilote_salon", "valeur_marche": "comfort",
                               "valeur_arret": "frost_protection"}
    radiateur["solaire"] = {"participe": True, "rang": 1, "puissance_w": 1500, "bonus": 0,
                            "leve_conditions": True}
    config["relais"] = [{"entity_id": "switch.chauffe_eau", "nom": "Chauffe-eau",
                         "solaire": {"participe": True, "rang": 2, "puissance_w": 2000}}]
    config["reglages"]["solaire"] = {
        "actif": True, "source": "injection", "lissage_min": 0, "entite_reseau": "sensor.reseau",
        "reseau_positif_soutirage": True, "entite_batterie_soc": "sensor.soc", "soc_min": 90,
        "marge_w": 200, "delai_activation_min": 5, "delai_desactivation_min": 3,
        "intervalle_activation_min": 1, "repos_min": 5,
    }
    hass.states.async_set("input_select.fil_pilote_salon", "frost_protection", {"options": ["comfort", "frost_protection"]})
    hass.states.async_set("switch.chauffe_eau", "off")
    hass.states.async_set("sensor.reseau", "-1800")  # 1800 W réinjectés
    hass.states.async_set("sensor.soc", "95")
    selects = async_mock_service(hass, "input_select", "select_option")
    switch_on = async_mock_service(hass, "switch", "turn_on")
    switch_off = async_mock_service(hass, "switch", "turn_off")
    async_mock_service(hass, "climate", "set_hvac_mode")
    temperatures = async_mock_service(hass, "climate", "set_temperature")
    entree = await demarrer(hass, hass_storage, config)
    coordinateur = entree.runtime_data
    hass.states.async_set("sensor.rte_tempo_couleur_actuelle", "Rouge")  # rouge HP : radiateur coupé
    await avancer(hass, freezer, 5)
    assert coordinateur.decisions[RADIATEUR].consigne == 7  # coupé par Tempo
    assert hass.states.get("sensor.chauffage_intelligent_solar_surplus").state == "1800"

    for _ in range(5):
        await avancer(hass, freezer, 60)
    assert coordinateur.cascade.actifs == [RADIATEUR]
    assert coordinateur.decisions[RADIATEUR].consigne == 18  # Tempo levé par le surplus
    assert [a for a in temperatures if a.data["entity_id"] == RADIATEUR][-1].data["temperature"] == 18
    assert selects[-1].data == {"entity_id": "input_select.fil_pilote_salon", "option": "comfort"}
    hass.states.async_set("input_select.fil_pilote_salon", "comfort", {"options": ["comfort", "frost_protection"]})

    # Plus de surplus pour le chauffe-eau : la batterie passe sous le seuil -> coupure du radiateur
    hass.states.async_set("sensor.soc", "85")
    for _ in range(4):
        await avancer(hass, freezer, 60)
    assert coordinateur.cascade.actifs == []
    assert coordinateur.decisions[RADIATEUR].consigne == 7
    assert selects[-1].data["option"] == "frost_protection"
    assert not switch_on  # le chauffe-eau n'a jamais été allumé
    assert not switch_off  # déjà éteint : aucune commande inutile


async def test_rapprochement_declenche_le_prechauffage_en_absent(hass: HomeAssistant, hass_storage, freezer):
    freezer.move_to(lundi(10))
    config = configuration_lot2()
    config["reglages"]["personnes"][0]["anticipation"] = True  # seuil 19 + 10 = 29 km
    config["reglages"]["delai_absence_min"] = 0
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    entree = await demarrer(hass, hass_storage, config)
    coordinateur = entree.runtime_data
    hass.states.async_set("sensor.distance_eric", "60", {"unit_of_measurement": "km"})
    await avancer(hass, freezer, 5)
    await avancer(hass, freezer, 60)
    assert coordinateur.decisions[POELE].consigne == 16  # Absent

    hass.states.async_set("sensor.distance_eric", "35", {"unit_of_measurement": "km"})
    await avancer(hass, freezer, 5)
    hass.states.async_set("sensor.distance_eric", "26", {"unit_of_measurement": "km"})
    await avancer(hass, freezer, 5)
    decision = coordinateur.decisions[POELE]
    assert decision.consigne == 18 and decision.raison.startswith("Préchauffage : Eric se rapproche")
    assert coordinateur.infos_retours()["person.eric"]["rapproche"]


async def test_horloge_simulee_du_banc_d_essai(hass: HomeAssistant, hass_storage, freezer):
    freezer.move_to(lundi(10))
    config = configuration_lot2()
    config["reglages"]["entite_heure_simulee"] = "input_datetime.heure_simulee"
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    hass.states.async_set("input_datetime.heure_simulee", "2026-12-14 07:00:00")
    entree = await demarrer(hass, hass_storage, config)
    coordinateur = entree.runtime_data
    assert coordinateur.horloge().strftime("%H:%M") == "07:00"
    # À 7h00 simulées (10h00 réelles) : plage de 06h30, pas celle de 08h15
    assert "plage 06h30" in coordinateur.decisions[POELE].raison
    await avancer(hass, freezer, 75 * 60)  # 1 h 15 plus tard : 8h15 simulées
    assert coordinateur.horloge().strftime("%H:%M") == "08:15"
    assert "plage 08h15" in coordinateur.decisions[POELE].raison


async def test_cascade_respecte_un_delai_d_une_minute(hass: HomeAssistant, hass_storage, freezer):
    """Délais d'une minute : l'activation part 1 min après le surplus, pas 2 (tolérance + suivi des capteurs)."""
    freezer.move_to(lundi(10, 0))
    freezer.tick(timedelta(seconds=20))
    config = configuration_lot2()
    config["chauffages"][1]["solaire"] = {"participe": True, "rang": 1, "puissance_w": 1000, "bonus": 2}
    config["reglages"]["solaire"] = {
        "actif": True, "source": "injection", "lissage_min": 0, "entite_reseau": "sensor.reseau", "reseau_positif_soutirage": True,
        "marge_w": 200, "delai_activation_min": 1, "delai_desactivation_min": 1,
        "intervalle_activation_min": 1, "repos_min": 1,
    }
    hass.states.async_set("sensor.reseau", "0")
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    entree = await demarrer(hass, hass_storage, config)
    coordinateur = entree.runtime_data
    # 10h00m20 : 1500 W réinjectés ; le recalcul suit dans les 10 s
    hass.states.async_set("sensor.reseau", "-1500")
    await avancer(hass, freezer, 11)
    assert coordinateur.cascade.surplus_depuis is not None
    # Aucune autre mise à jour du capteur : l'échéance programmée suffit.
    await avancer(hass, freezer, 25)  # 10h00m56 : pas encore une minute
    assert coordinateur.cascade.actifs == []
    await avancer(hass, freezer, 30)  # 10h01m26 : délai écoulé (+1 s), sans attendre 10h02m05
    assert coordinateur.cascade.actifs == [RADIATEUR]
    # Déficit d'une minute : coupure à l'échéance, pas à la minute suivante
    hass.states.async_set("sensor.reseau", "800")
    await avancer(hass, freezer, 11)  # déficit constaté au recalcul suivant (≤ 10 s)
    assert coordinateur.cascade.deficit_depuis is not None
    await avancer(hass, freezer, 50)
    assert coordinateur.cascade.actifs == [RADIATEUR]  # moins d'une minute
    await avancer(hass, freezer, 12)
    assert coordinateur.cascade.actifs == []


async def test_les_delais_sont_respectes_a_la_seconde_pres(hass: HomeAssistant, hass_storage, freezer):
    """Absence (1 min) et fenêtre (1 min) : action ~1 min après, pas à la vérification de la minute suivante."""
    freezer.move_to(lundi(10, 0))
    freezer.tick(timedelta(seconds=20))  # 10h00m20 : loin des passages de hh:mm:05
    config = configuration_lot2()
    config["reglages"]["delai_absence_min"] = 1
    config["chauffages"][0]["ouvertures"] = ["binary_sensor.fenetre_salon"]
    config["reglages"]["ouvertures"] = {"actif": True, "delai_ouverture_min": 1, "delai_fermeture_min": 1}
    hass.states.async_set("binary_sensor.fenetre_salon", "off")
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    entree = await demarrer(hass, hass_storage, config)
    coordinateur = entree.runtime_data
    mode = "sensor.chauffage_intelligent_effective_mode"

    # Eric part à 10h00m20 (recalcul 3 s plus tard) : Absent attendu vers 10h01m24
    hass.states.async_set("sensor.distance_eric", "25", {"unit_of_measurement": "km"})
    await avancer(hass, freezer, 4)
    await avancer(hass, freezer, 50)  # 10h01m14
    assert hass.states.get(mode).state == "Présent"
    await avancer(hass, freezer, 12)  # 10h01m26 : avant le passage de 10h02m05
    assert hass.states.get(mode).state == "Absent"

    # Fenêtre ouverte à 10h01m26 : coupure du poêle vers 10h02m27
    hass.states.async_set("binary_sensor.fenetre_salon", "on")
    await avancer(hass, freezer, 4)
    await avancer(hass, freezer, 59)  # 10h02m29
    assert "Fenetre" in coordinateur.decisions[POELE].raison or "fenetre" in coordinateur.decisions[POELE].raison


async def test_autorisation_generale_seulement_pour_les_equipements_coches(
    hass: HomeAssistant, hass_storage, freezer
):
    """Interrupteur général à « off » : le radiateur (coché) est retiré de la cascade,
    le chauffe-eau (non coché) continue d'utiliser le surplus."""
    freezer.move_to(lundi(10))
    config = configuration_lot2()
    radiateur = config["chauffages"][1]
    radiateur["solaire"] = {"participe": True, "rang": 1, "puissance_w": 1500, "bonus": 0,
                            "leve_conditions": True, "suit_autorisation": True}
    config["relais"] = [{"entity_id": "switch.chauffe_eau", "nom": "Chauffe-eau",
                         "solaire": {"participe": True, "rang": 2, "puissance_w": 2000,
                                     "suit_autorisation": False}}]
    config["reglages"]["solaire"] = {
        "actif": True, "source": "injection", "lissage_min": 0, "entite_reseau": "sensor.reseau",
        "reseau_positif_soutirage": True, "marge_w": 200, "delai_activation_min": 1,
        "delai_desactivation_min": 3, "intervalle_activation_min": 1, "repos_min": 5,
        "entite_autorisation": "input_boolean.chauffage_solaire_actif",
    }
    hass.states.async_set("input_boolean.chauffage_solaire_actif", "off")
    hass.states.async_set("switch.chauffe_eau", "off")
    hass.states.async_set("sensor.reseau", "-5000")  # 5 kW réinjectés
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    entree = await demarrer(hass, hass_storage, config)
    async_mock_service(hass, "switch", "turn_on")
    async_mock_service(hass, "switch", "turn_off")
    coordinateur = entree.runtime_data
    for _ in range(5):
        await avancer(hass, freezer, 60)
    assert coordinateur.cascade.actifs == ["switch.chauffe_eau"]
    # Interrupteur général remis à « on » : le radiateur peut entrer à son tour
    hass.states.async_set("input_boolean.chauffage_solaire_actif", "on")
    for _ in range(5):
        await avancer(hass, freezer, 60)
    assert RADIATEUR in coordinateur.cascade.actifs


async def test_cascade_saute_le_relais_trop_gros_puis_le_retour_le_remet_en_tete(
    hass: HomeAssistant, hass_storage, freezer
):
    """0.13.0 : cumulus 2500 W au rang 1, radiateur 1000 W au rang 2. Avec 1500 W de
    surplus, le radiateur passe devant ; quand surplus + radiateur couvre le cumulus,
    le radiateur est délogé et le cumulus démarre (journal à l'appui)."""
    freezer.move_to(lundi(10, 0))
    freezer.tick(timedelta(seconds=20))
    config = configuration_lot2()
    config["chauffages"][1]["solaire"] = {"participe": True, "rang": 2, "puissance_w": 1000, "bonus": 2}
    config["relais"] = [{"entity_id": "switch.cumulus", "valeur_marche": "on", "valeur_arret": "off",
                         "solaire": {"participe": True, "rang": 1, "puissance_w": 2500}}]
    config["reglages"]["solaire"] = {
        "actif": True, "source": "injection", "lissage_min": 0, "entite_reseau": "sensor.reseau", "reseau_positif_soutirage": True,
        "marge_w": 200, "delai_activation_min": 1, "delai_desactivation_min": 1, "intervalle_activation_min": 1,
        "repos_min": 1, "delai_retour_min": 2, "marche_min_delogement_min": 3,
    }
    hass.states.async_set("sensor.reseau", "0")
    hass.states.async_set("switch.cumulus", "off")
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    entree = await demarrer(hass, hass_storage, config)
    async_mock_service(hass, "switch", "turn_on")
    async_mock_service(hass, "switch", "turn_off")
    c = entree.runtime_data
    hass.states.async_set("sensor.reseau", "-1500")
    await avancer(hass, freezer, 75)
    await avancer(hass, freezer, 75)
    assert c.cascade.actifs == [RADIATEUR]
    assert any("sauté (1500 W < 2700 W)" in e["texte"] for e in c.journal)
    # Le radiateur consomme : l'injection tombe à 1800 W ; 1800 + 1000 = 2800 ≥ 2700
    hass.states.async_set("sensor.reseau", "-1800")
    await avancer(hass, freezer, 60 * 3 + 5)  # marche minimale (3 min) atteinte
    await avancer(hass, freezer, 60 * 2 + 5)  # délai de retour (2 min)
    assert c.cascade.actifs == ["switch.cumulus"]
    assert any("délogé au profit de" in e["texte"] for e in c.journal)


async def test_modifier_une_partie_de_la_configuration(hass: HomeAssistant, hass_storage, freezer, hass_ws_client):
    """0.13.1 : « modifier » fusionne quelques valeurs sans renvoyer toute la configuration."""
    client = await hass_ws_client(hass)
    freezer.move_to(lundi(10))
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    entree = await demarrer(hass, hass_storage, configuration_lot2())
    await client.send_json({"id": 1, "type": "chauffage_intelligent/modifier", "chemin": "reglages.solaire",
                            "valeurs": {"delai_activation_min": 3, "tampon_soc": 90}})
    reponse = await client.receive_json()
    assert reponse["success"] and reponse["result"]["tampon_soc"] == 90
    assert entree.runtime_data.config.reglages.solaire.delai_activation_min == 3
    assert len(entree.runtime_data.config.chauffages) == len(configuration_lot2()["chauffages"])
    await client.send_json({"id": 2, "type": "chauffage_intelligent/modifier", "chemin": "reglages.solaire",
                            "valeurs": {"bidon": 1}})
    assert (await client.receive_json())["error"]["code"] == "cle_inconnue"
    await client.send_json({"id": 3, "type": "chauffage_intelligent/modifier", "chemin": "inexistant",
                            "valeurs": {}})
    assert (await client.receive_json())["error"]["code"] == "chemin_inconnu"
    # 0.18.4 : élément d'une liste désigné par son entity_id (avec son point)
    chauffage = configuration_lot2()["chauffages"][0]["entity_id"]
    await client.send_json({"id": 4, "type": "chauffage_intelligent/modifier",
                            "chemin": f"chauffages.{chauffage}", "valeurs": {"temperature_hors_gel": 8}})
    reponse = await client.receive_json()
    assert reponse["success"] and reponse["result"]["temperature_hors_gel"] == 8
    assert entree.runtime_data.config.chauffages[chauffage].temperature_hors_gel == 8


def test_arrondi_au_pas_de_publication():
    """0.13.2 : surplus publié à 10 W près, stocks et euros à 0,1 près."""
    from custom_components.chauffage_intelligent.sensor import arrondir_au_pas
    assert arrondir_au_pas(402.0628163461107, 10) == 400 and isinstance(arrondir_au_pas(406.0, 10), int)
    assert arrondir_au_pas(7.79, 0.1) == 7.8 and arrondir_au_pas(None, 0.1) is None
    assert arrondir_au_pas(-0.04, 0.1) == 0.0


async def test_cascade_consigne_fixe_met_le_fil_pilote_en_confort(hass: HomeAssistant, hass_storage, freezer):
    """0.13.3 : radiateur dédié au surplus en « consigne fixe » 22 °C : activé par la cascade,
    il reçoit 22 °C et son fil pilote passe en confort (un jour rouge, Tempo levé)."""
    freezer.move_to(lundi(10))
    config = configuration_lot2()
    radiateur = config["chauffages"][1]
    radiateur["actionneur"] = {"entity_id": "input_select.fil_pilote_salon", "valeur_marche": "comfort",
                               "valeur_arret": "frost_protection"}
    radiateur["solaire"] = {"participe": True, "rang": 1, "puissance_w": 1500, "bonus": 0,
                            "mode_consigne": "fixe", "consigne_surplus": 22, "leve_conditions": True}
    config["reglages"]["solaire"] = {
        "actif": True, "source": "injection", "lissage_min": 0, "entite_reseau": "sensor.reseau",
        "reseau_positif_soutirage": True, "marge_w": 200, "delai_activation_min": 1,
        "delai_desactivation_min": 3, "intervalle_activation_min": 1, "repos_min": 5,
    }
    hass.states.async_set("input_select.fil_pilote_salon", "frost_protection", {"options": ["comfort", "frost_protection"]})
    hass.states.async_set("sensor.reseau", "-1800")
    selects = async_mock_service(hass, "input_select", "select_option")
    async_mock_service(hass, "climate", "set_hvac_mode")
    temperatures = async_mock_service(hass, "climate", "set_temperature")
    entree = await demarrer(hass, hass_storage, config)
    coordinateur = entree.runtime_data
    hass.states.async_set("sensor.rte_tempo_couleur_actuelle", "Rouge")
    for _ in range(3):
        await avancer(hass, freezer, 60)
    assert coordinateur.cascade.actifs == [RADIATEUR]
    assert coordinateur.decisions[RADIATEUR].consigne == 22
    assert "consigne 22 °C" in coordinateur.decisions[RADIATEUR].raison
    assert [a for a in temperatures if a.data["entity_id"] == RADIATEUR][-1].data["temperature"] == 22
    assert selects[-1].data == {"entity_id": "input_select.fil_pilote_salon", "option": "comfort"}


async def test_forcage_du_cumulus(hass: HomeAssistant, hass_storage, freezer, hass_ws_client):
    """0.14.3 : forçage 30 min sans surplus — cumulus allumé, hors cascade, fin à l'échéance ;
    interrupteur « Forçage » ; arrêt anticipé depuis le panneau."""
    client = await hass_ws_client(hass)
    freezer.move_to(lundi(10, 0))
    freezer.tick(timedelta(seconds=20))
    config = configuration_lot2()
    config["relais"] = [{"entity_id": "switch.cumulus", "nom": "Cumulus", "forcage_min": 45,
                         "solaire": {"participe": True, "rang": 1, "puissance_w": 2500}}]
    config["reglages"]["solaire"] = {"actif": True, "source": "injection", "lissage_min": 0,
                                     "entite_reseau": "sensor.reseau", "reseau_positif_soutirage": True}
    hass.states.async_set("sensor.reseau", "800")  # soutirage : aucun surplus
    hass.states.async_set("switch.cumulus", "off")
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    entree = await demarrer(hass, hass_storage, config)
    allumer = async_mock_service(hass, "switch", "turn_on")
    eteindre = async_mock_service(hass, "switch", "turn_off")
    c = entree.runtime_data
    interrupteur = next(e for e in hass.states.async_all("switch") if "forc" in e.entity_id)
    assert interrupteur.state == "off"
    await hass.services.async_call("chauffage_intelligent", "forcer_chauffe",
                                   {"entity_id": "switch.cumulus", "duree": 30}, blocking=True)
    assert any(a.data["entity_id"] == "switch.cumulus" for a in allumer)
    hass.states.async_set("switch.cumulus", "on")
    await avancer(hass, freezer, 60)
    assert "switch.cumulus" in c.forcages and c.cascade.actifs == []
    assert hass.states.get(interrupteur.entity_id).state == "on"
    assert hass.states.get(interrupteur.entity_id).attributes["restant_min"] in (28, 29)
    for _ in range(30):
        await avancer(hass, freezer, 60)
    assert "switch.cumulus" not in c.forcages
    assert any(a.data["entity_id"] == "switch.cumulus" for a in eteindre)
    assert any("Fin du forçage (durée écoulée)" in e["texte"] for e in c.journal)
    # Durée proposée (45 min, celle de l'interrupteur), puis arrêt depuis le panneau
    await c.async_forcer("switch.cumulus")
    assert c.infos_forcages()["switch.cumulus"]["restant_min"] == 45
    await client.send_json_auto_id({"type": "chauffage_intelligent/forcer", "entity_id": "switch.cumulus", "arreter": True})
    reponse = await client.receive_json()
    assert reponse["success"] and reponse["result"]["forcages"] == {}
    assert any("Forçage arrêté à la demande" in e["texte"] for e in c.journal)
