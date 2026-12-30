"""Énergie, étape 1 : stock de pellets consommé par le poêle, capteurs du stock."""
from __future__ import annotations

from datetime import timedelta

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.chauffage_sur_mesure.const import DOMAIN
from homeassistant.core import HomeAssistant

from .test_integration import POELE
from .test_lot2 import avancer, configuration_lot2, demarrer, lundi


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


async def test_stock_de_pellets_consomme_par_le_poele(hass: HomeAssistant, hass_storage, freezer, hass_ws_client):
    client = await hass_ws_client(hass)
    freezer.move_to(lundi(10))
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    config = configuration_lot2()
    config["stocks"] = [{
        "id": "pellets", "nom": "Pellets", "energie": "pellets", "conditionnement": "sac",
        "conditionnement_qte": 15, "quantite_depart": 150, "date_depart": "2026-12-01",
        "consomme_avant": 10, "moyenne_initiale": 12, "fin_saison": "2027-05-03", "prix_unitaire": 0.4,
        "consommateurs": [{"entity_id": POELE, "mode": "taux", "taux_h": 2, "declencheur": "thermostat"}],
    }]
    entree = await demarrer(hass, hass_storage, config)
    coordinateur = entree.runtime_data
    etat = hass.states.get(POELE)
    hass.states.async_set(POELE, etat.state, {**etat.attributes, "hvac_action": "heating"})
    await avancer(hass, freezer, 5)
    await avancer(hass, freezer, 3600)  # 1 h en chauffe à 2 kg/h
    hass.states.async_set(POELE, etat.state, {**etat.attributes, "hvac_action": "idle"})
    await avancer(hass, freezer, 5)
    await avancer(hass, freezer, 3600)  # au repos : rien de plus
    bilan = coordinateur.infos_stocks()[0]
    assert bilan["consomme_jour"] == pytest.approx(2.0, abs=0.1)
    assert bilan["restant"] == pytest.approx(150 - 10 - 2, abs=0.1)
    assert bilan["moyenne_jour"] == 12 and bilan["moyenne_estimee"]
    restant = hass.states.get("sensor.chauffage_sur_mesure_pellets_restant")
    assert restant is not None and float(restant.state) == pytest.approx(138, abs=0.1)
    assert restant.attributes["unite"] == "kg"
    # 0.13.2 : valeurs publiées au pas de 0,1 ; les valeurs qui bougent sans cesse ne sont
    # plus des attributs (chaque changement d'attribut écrit une ligne d'historique)
    assert "consomme_jour" not in restant.attributes and "cout_saison" not in restant.attributes
    conso = float(hass.states.get("sensor.chauffage_sur_mesure_pellets_consommation_du_jour").state)
    assert conso == pytest.approx(round(conso, 1))
    assert hass.states.get("sensor.chauffage_sur_mesure_pellets_cout_de_la_saison").state == str(round(12 * 0.4, 2))
    await client.send_json_auto_id({"type": f"{DOMAIN}/lire"})
    reponse = await client.receive_json()
    assert reponse["result"]["stocks"][0]["id"] == "pellets"


async def test_poele_lu_sur_son_capteur_d_etat(hass: HomeAssistant, hass_storage, freezer):
    """Un poêle pour plusieurs thermostats, lu sur sensor.etat_du_poele : compté une seule fois."""
    freezer.move_to(lundi(10))
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    hass.states.async_set("sensor.etat_du_poele", "pause")
    config = configuration_lot2()
    config["stocks"] = [{
        "id": "pellets", "nom": "Pellets", "energie": "pellets", "conditionnement": "sac",
        "conditionnement_qte": 15, "quantite_depart": 150, "date_depart": "2026-12-01",
        "consommateurs": [{"entity_id": "sensor.etat_du_poele", "nom": "Poêle", "declencheur": "etat",
                           "etats": {"chauffe": 1.6, "modulation": 0.8}}],
    }]
    entree = await demarrer(hass, hass_storage, config)
    coordinateur = entree.runtime_data
    hass.states.async_set("sensor.etat_du_poele", "chauffe")
    await avancer(hass, freezer, 5)
    await avancer(hass, freezer, 3600)
    hass.states.async_set("sensor.etat_du_poele", "modulation")
    await avancer(hass, freezer, 5)
    await avancer(hass, freezer, 3600)
    hass.states.async_set("sensor.etat_du_poele", "pause")
    await avancer(hass, freezer, 5)
    await avancer(hass, freezer, 3600)
    assert coordinateur.infos_stocks()[0]["consomme_jour"] == pytest.approx(1.6 + 0.8, abs=0.05)


async def test_gain_du_surplus_solaire_au_prix_tempo(hass: HomeAssistant, hass_storage, freezer):
    """Chauffe-eau activé par la cascade 1 h (2 kW) un jour bleu en heures pleines à 0,15 €/kWh."""
    freezer.move_to(lundi(10))
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    config = configuration_lot2()
    config["relais"] = [{"entity_id": "switch.chauffe_eau", "nom": "Chauffe-eau",
                         "solaire": {"participe": True, "rang": 1, "puissance_w": 2000}}]
    config["reglages"]["solaire"] = {
        "actif": True, "source": "injection", "entite_reseau": "sensor.reseau",
        "reseau_positif_soutirage": True, "marge_w": 100, "delai_activation_min": 1,
        "delai_desactivation_min": 3, "intervalle_activation_min": 1, "repos_min": 5,
    }
    config["electricite"] = {"tarifs": {"bleu": {"hc": 0.12, "hp": 0.15}}, "prix_base": 0.25}
    hass.states.async_set("switch.chauffe_eau", "off")
    hass.states.async_set("sensor.reseau", "-3000")
    entree = await demarrer(hass, hass_storage, config)
    async_mock_service(hass, "switch", "turn_on")
    async_mock_service(hass, "switch", "turn_off")
    coordinateur = entree.runtime_data
    for _ in range(3):
        await avancer(hass, freezer, 60)
    assert coordinateur.cascade.actifs == ["switch.chauffe_eau"]
    hass.states.async_set("switch.chauffe_eau", "on")  # le relais suit la commande
    await avancer(hass, freezer, 5)
    for _ in range(60):
        await avancer(hass, freezer, 60)
    jour = coordinateur.infos_solaire()["jour"]
    assert jour["solaire_kwh"] == pytest.approx(2.0, abs=0.1)
    assert jour["solaire_eur"] == pytest.approx(0.30, abs=0.02)
    assert coordinateur.infos_solaire()["prix_kwh"] == 0.15
    gain = hass.states.get("sensor.chauffage_sur_mesure_solar_savings_today")  # banc de test en anglais
    assert gain is not None and float(gain.state) == pytest.approx(0.30, abs=0.02)
    assert gain.attributes["equipements"][0]["entity_id"] == "switch.chauffe_eau"


async def test_cout_d_un_radiateur_electrique_et_vue_couts(hass: HomeAssistant, hass_storage, freezer, hass_ws_client):
    """Radiateur électrique hors cascade : 1 500 W en chauffe 1 h au prix de base 0,25 €/kWh."""
    client = await hass_ws_client(hass)
    freezer.move_to(lundi(10))
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    config = configuration_lot2()
    radiateur = config["chauffages"][1]["entity_id"]
    config["electricite"] = {"prix_base": 0.25, "appareils": [{"entity_id": radiateur, "puissance_w": 1500}]}
    entree = await demarrer(hass, hass_storage, config)
    coordinateur = entree.runtime_data
    etat = hass.states.get(radiateur)
    hass.states.async_set(radiateur, "heat", {**etat.attributes, "hvac_action": "heating"})
    await avancer(hass, freezer, 5)
    await avancer(hass, freezer, 3600)
    hass.states.async_set(radiateur, "heat", {**etat.attributes, "hvac_action": "idle"})
    await avancer(hass, freezer, 60)  # prochain recalcul de la minute
    await avancer(hass, freezer, 3600)
    jour = coordinateur.infos_solaire()["jour"]
    assert jour["chauffage_kwh"] == pytest.approx(1.5, abs=0.05)
    assert jour["chauffage_eur"] == pytest.approx(0.375, abs=0.02)
    await client.send_json_auto_id({"type": f"{DOMAIN}/couts", "periode": "31j"})
    reponse = await client.receive_json()
    assert reponse["success"] and len(reponse["result"]["barres"]) == 31
    assert reponse["result"]["barres"][-1]["chauffage"] == pytest.approx(0.38, abs=0.02)


async def test_cout_reel_avec_batterie_et_solaire(hass: HomeAssistant, hass_storage, freezer):
    """0.18.0 : radiateur alimenté en journée par la batterie (chargée la nuit à 0,13 €/kWh)
    et les panneaux : coût au prix réel, l'écart avec le réseau compté comme économie."""
    freezer.move_to(lundi(10))
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    config = configuration_lot2()
    radiateur = config["chauffages"][1]["entity_id"]
    config["electricite"] = {"prix_base": 0.25, "appareils": [{"entity_id": radiateur, "puissance_w": 1500}],
                             "entite_batterie": "sensor.batterie_w", "entite_pv": "sensor.pv_w",
                             "entite_reseau": "sensor.reseau_w", "rendement_batterie": 1.0}
    unite = {"unit_of_measurement": "W"}
    hass.states.async_set("sensor.batterie_w", "-1500", unite)
    hass.states.async_set("sensor.pv_w", "500", unite)
    hass.states.async_set("sensor.reseau_w", "0", unite)
    hass_storage["chauffage_sur_mesure.etat"] = {"version": 1, "key": "chauffage_sur_mesure.etat",
                                                  "data": {"origine": {"stock_kwh": 8, "prix_stock": 0.13}}}
    entree = await demarrer(hass, hass_storage, config)
    coordinateur = entree.runtime_data
    etat = hass.states.get(radiateur)
    hass.states.async_set(radiateur, "heat", {**etat.attributes, "hvac_action": "heating"})
    await avancer(hass, freezer, 5)
    await avancer(hass, freezer, 3600)
    hass.states.async_set(radiateur, "heat", {**etat.attributes, "hvac_action": "idle"})
    await avancer(hass, freezer, 60)
    jour = coordinateur.infos_solaire()["jour"]
    # 75 % batterie à 0,13 + 25 % solaire gratuit = 0,0975 €/kWh au lieu de 0,25
    assert jour["chauffage_kwh"] == pytest.approx(1.5, abs=0.05)
    assert jour["chauffage_eur"] == pytest.approx(1.5 * 0.0975, abs=0.01)
    assert jour["solaire_eur"] == pytest.approx(1.5 * (0.25 - 0.0975), abs=0.01)
    assert coordinateur.infos_origine()["parts"]["batterie"] == pytest.approx(0.75)


async def test_vacances_du_calendrier_hors_gel(hass: HomeAssistant, hass_storage, freezer):
    """Événement en cours dans calendar.vacances : chauffages à leur action d'arrêt (hors-gel)."""
    freezer.move_to(lundi(10))
    modes = async_mock_service(hass, "climate", "set_hvac_mode")
    temperatures = async_mock_service(hass, "climate", "set_temperature")
    config = configuration_lot2()
    config["vacances"] = {"actif": True, "source": "calendrier", "entite_calendrier": "calendar.vacances",
                          "anticipation_h": 6}
    hass.states.async_set("calendar.vacances", "on", {
        "message": "Marrakech", "start_time": "2026-12-01 12:00:00", "end_time": "2027-01-31 12:00:00"})
    entree = await demarrer(hass, hass_storage, config)
    coordinateur = entree.runtime_data
    await avancer(hass, freezer, 65)
    decisions = [d for d in coordinateur.decisions.values() if d is not None]
    assert decisions and all(d.arret and "Vacances « Marrakech »" in d.raison for d in decisions)
    assert coordinateur.vacances is not None
    # Fin de l'événement : retour au fonctionnement normal
    hass.states.async_set("calendar.vacances", "off", {})
    await avancer(hass, freezer, 65)
    assert coordinateur.vacances is None
    assert not any("Vacances" in d.raison for d in coordinateur.decisions.values() if d is not None)


async def test_prevision_conso_puissance_duree_du_jour(hass: HomeAssistant, hass_storage, freezer):
    """0.12.1 : sans mesure, durée de production = lever → coucher du soleil ; la
    consommation de la maison vaut puissance de fond × cette durée."""
    freezer.move_to(lundi(20))  # le soir : journée visée = demain
    config = configuration_lot2()
    config["prevision"] = {"actif": True, "entite_prevision_demain": "sensor.prevision_demain",
                           "mode_conso": "puissance", "conso_maison_w": 600, "batterie_kwh": 2}
    hass.states.async_set("sensor.prevision_demain", "20", {"unit_of_measurement": "kWh"})
    entree = await demarrer(hass, hass_storage, config)
    infos = entree.runtime_data.infos_prevision()
    assert infos["journee"] == "demain" and infos["source_heures"] == "soleil"
    assert 6 < infos["heures_production"] < 18
    assert infos["conso_maison_kwh"] == pytest.approx(0.6 * infos["heures_production"], abs=0.1)
    assert infos["surplus_kwh"] == pytest.approx(20 - 2 - infos["conso_maison_kwh"], abs=0.1)


async def test_prevision_courte_et_enregistreur(hass: HomeAssistant, hass_storage, freezer, hass_ws_client):
    """0.14.0 : prévision +4 h calculée chaque minute, capteurs, enregistreur et export CSV."""
    client = await hass_ws_client(hass)
    freezer.move_to(lundi(10))
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    config = configuration_lot2()
    config["reglages"]["solaire"] = {
        "actif": True, "source": "production", "entite_production": "sensor.production",
        "entite_consommation": "sensor.conso",
    }
    config["prevision_courte"] = {"actif": True, "entite_courbe": "sensor.courbe_meteo"}
    config["enregistreur_jours"] = 3
    hass.states.async_set("sensor.production", "1500", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.conso", "600", {"unit_of_measurement": "W"})
    debut = lundi(10)
    hass.states.async_set("sensor.courbe_meteo", "5", {
        "watts": {(debut + timedelta(minutes=15 * i)).isoformat(): 1000 for i in range(0, 40)},
    })
    entree = await demarrer(hass, hass_storage, config)
    coordinateur = entree.runtime_data
    for _ in range(5):
        await avancer(hass, freezer, 60)
    p = coordinateur.prevision_courte
    assert p["source"] in ("météo", "mesure + météo") and p["kwh_4h"] is not None
    assert len(p["courbe"]) == 16
    capteur = next(e for e in hass.states.async_all("sensor") if e.entity_id.endswith("forecast_4_h"))
    assert float(capteur.state) == pytest.approx(round(p["kwh_4h"], 1), abs=0.11)
    assert "courbe" in capteur.attributes
    assert any(e.entity_id.endswith("forecast_accuracy") for e in hass.states.async_all("sensor"))
    # Enregistreur : une ligne par minute, production et consommation relevées
    assert len(coordinateur.enregistreur.lignes) >= 4
    derniere = coordinateur.enregistreur.lignes[-1]
    assert derniere[1] == 1500 and derniere[2] == 600
    await client.send_json_auto_id({"type": f"{DOMAIN}/exporter", "jours": 1})
    reponse = await client.receive_json()
    assert reponse["success"], reponse
    assert reponse["result"]["csv"].startswith("instant;production_w")
    assert reponse["result"]["lignes"] >= 4
    await client.send_json_auto_id({"type": f"{DOMAIN}/lire"})
    lu = (await client.receive_json())["result"]
    assert lu["enregistreur"]["lignes"] >= 4 and lu["prevision_courte"]["courbe"]


async def test_bilan_energetique_heure_et_evenements(hass: HomeAssistant, hass_storage, freezer, hass_ws_client):
    """0.14.1 : bilan horaire en kWh (radiateur 1 500 W), détail 5 min, fenêtre ouverte, sauvegarde."""
    client = await hass_ws_client(hass)
    freezer.move_to(lundi(10))
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    config = configuration_lot2()
    radiateur = config["chauffages"][1]["entity_id"]
    config["chauffages"][1]["ouvertures"] = ["binary_sensor.fenetre_bureau"]
    config["electricite"] = {"prix_base": 0.25, "appareils": [{"entity_id": radiateur, "puissance_w": 1500}]}
    config["bilan"] = {"surface_m2": 100, "pieces": [
        {"id": "salon", "nom": "Salon", "surface_m2": 30, "chauffages": [radiateur]}],
        "auxiliaires": [{"entite": "sensor.prise_poele_energie", "chauffage": radiateur}],
        "entite_conso_maison": "sensor.conso_maison", "demandes": {radiateur: "binary_sensor.demande"}}
    hass.states.async_set("sensor.prise_poele_energie", "100.0", {"unit_of_measurement": "kWh"})
    hass.states.async_set("sensor.conso_maison", "2100", {"unit_of_measurement": "W"})
    hass.states.async_set("binary_sensor.demande", "on")
    hass.states.async_set("binary_sensor.fenetre_bureau", "off")
    entree = await demarrer(hass, hass_storage, config)
    coordinateur = entree.runtime_data
    etat = hass.states.get(radiateur)
    hass.states.async_set(radiateur, "heat", {**etat.attributes, "hvac_action": "heating", "current_temperature": 19.5})
    for minute in range(62):
        hass.states.async_set("sensor.prise_poele_energie", f"{100 + 0.001 * (minute + 1):.3f}", {"unit_of_measurement": "kWh"})
        if minute == 20:
            hass.states.async_set("binary_sensor.fenetre_bureau", "on")
        if minute == 30:
            hass.states.async_set("binary_sensor.fenetre_bureau", "off")
        await avancer(hass, freezer, 60)
    bilan = coordinateur.bilan
    assert len(bilan.heures) == 1
    piece = bilan.heures[0]["pieces"][radiateur]
    assert piece[3] == pytest.approx(1.5, abs=0.05)  # kWh électriques sur l'heure
    assert piece[10] == pytest.approx(0.375, abs=0.02)  # € au prix de base
    assert piece[0] == 19.5
    assert bilan.heures[0]["pieces_t"] == {"salon": 19.5}  # moyenne de ses chauffages (0.14.2)
    # 0.16.1 : prise du poêle (1 Wh par minute), électroménager = 2100 − 1500 − 60 W, demande de chaleur
    assert bilan.heures[0]["aux"]["sensor.prise_poele_energie"][0] == pytest.approx(0.06, abs=0.004)
    assert bilan.heures[0]["electromenager_kwh"] == pytest.approx(0.54, abs=0.03)
    assert piece[11] == pytest.approx(60, abs=2)
    assert len(bilan.detail[radiateur]) >= 12
    fenetres = [e for e in bilan.evenements if e["type"] == "fenetre"]
    assert len(fenetres) == 1 and 9 <= fenetres[0]["minutes"] <= 11
    await client.send_json_auto_id({"type": f"{DOMAIN}/bilan", "jours": 2})
    reponse = await client.receive_json()
    assert reponse["success"] and reponse["result"]["evenements"][0]["type"] == "fenetre"
    await client.send_json_auto_id({"type": f"{DOMAIN}/lire"})
    lu = (await client.receive_json())["result"]
    assert radiateur in lu["zones"] and lu["temperatures_pieces"] == {"salon": 19.5}
    # 0.16.0 : analyse à la demande (aujourd'hui comparé à hier : référence vide)
    await client.send_json_auto_id({"type": f"{DOMAIN}/analyse", "debut": "2024-01-01T00:00",
                                    "fin": "2030-01-01T00:00"})
    analyse = await client.receive_json()
    assert analyse["success"], analyse
    r = analyse["result"]
    assert r["etudiee"]["chaleur_kwh"] == pytest.approx(1.5, abs=0.1)
    assert r["decomposition"]["possible"] is False and r["pourquoi"]
    assert any(e["type"] == "fenetre" for e in r["evenements"])
    fen = next(e for e in r["evenements"] if e["type"] == "fenetre")
    await client.send_json_auto_id({"type": f"{DOMAIN}/analyse_evenement", "evenement": fen})
    serie = await client.receive_json()
    assert serie["success"] and serie["result"]["chauffages"][radiateur]
    await client.send_json_auto_id({"type": f"{DOMAIN}/analyse", "debut": "2026-01-02T00:00", "fin": "2026-01-01T00:00"})
    assert (await client.receive_json())["error"]["code"] == "periode"
    # 0.23.0 : simulateur de coût (réponse complète, même si la période est trop courte)
    await client.send_json_auto_id({"type": f"{DOMAIN}/simuler", "debut": "2024-01-01T00:00",
                                    "fin": "2030-01-01T00:00", "ecart": -1})
    sim = await client.receive_json()
    assert sim["success"], sim
    assert "possible" in sim["result"] and sim["result"]["debut"].startswith("2024-01-01")
    await client.send_json_auto_id({"type": f"{DOMAIN}/simuler", "debut": "2024-01-01T00:00",
                                    "fin": "2030-01-01T00:00", "ecart": 9})
    assert not (await client.receive_json())["success"]
    # Entités sobres : consigne prévue en diagnostic
    from homeassistant.helpers import entity_registry as er
    registre = er.async_get(hass)
    diagnostics = [e for e in registre.entities.values() if e.platform == DOMAIN and e.entity_category == "diagnostic"]
    assert diagnostics
    # Sauvegarde différée : le fichier du bilan est écrit (au plus tous les quarts d'heure)
    await avancer(hass, freezer, 10)
    assert "chauffage_sur_mesure.bilan" in hass_storage
    assert hass_storage["chauffage_sur_mesure.bilan"]["data"]["heures"]


async def test_zone_de_poele_chauffe_pendant_sa_demande(hass: HomeAssistant, hass_storage, freezer):
    """0.18.7 : le thermostat d'une zone publie l'état du poêle (commun aux zones) ;
    la zone ne compte en chauffe que pendant sa propre demande de chaleur."""
    freezer.move_to(lundi(10))
    async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    config = configuration_lot2()
    zone = config["chauffages"][1]["entity_id"]
    config["bilan"] = {"surface_m2": 100, "pieces": [
        {"id": "salon", "nom": "Salon", "surface_m2": 30, "chauffages": [zone]}],
        "demandes": {zone: "binary_sensor.demande_zone"}}
    hass.states.async_set("binary_sensor.demande_zone", "off")
    entree = await demarrer(hass, hass_storage, config)
    coordinateur = entree.runtime_data
    etat = hass.states.get(zone)
    hass.states.async_set(zone, "heat", {**etat.attributes, "hvac_action": "heating", "current_temperature": 20.0})
    for minute in range(62):
        if minute == 40:
            hass.states.async_set("binary_sensor.demande_zone", "on")
        await avancer(hass, freezer, 60)
    piece = coordinateur.bilan.heures[0]["pieces"][zone]
    # chauffe_min (index 7) et demande_min (index 11) : seulement les 20 dernières minutes
    assert piece[7] == pytest.approx(20, abs=2)
    assert piece[11] == pytest.approx(20, abs=2)
