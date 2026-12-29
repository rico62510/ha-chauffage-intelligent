"""Tests de la logique du lot 2 : présence, Tempo, température extérieure, cycles, chute.

Les numéros « Scénario n » renvoient au tableau de recette du cahier des charges.
"""
from datetime import datetime, timedelta

from logique.conditions import (
    EvaluateurPresence,
    EvaluateurTempExt,
    MesurePersonne,
    SurveillanceChute,
    attente_cycle,
    condition_tempo,
    distance_en_km,
    normaliser_couleur,
)
from logique.decision import Decision, decider, retenir
from logique.modeles import Chauffage, Configuration, Interrupteur, Personne, Reglages
from logique.modes import EFFECTIF_ABSENT, EFFECTIF_PRESENT, GestionnaireModes

from test_logique import LUNDI, config_test

# ----- Présence ----------------------------------------------------------------------


def test_conversion_des_distances():
    assert distance_en_km(2500, "m") == 2.5
    assert distance_en_km(12.4, "km") == 12.4
    assert round(distance_en_km(10, "mi"), 3) == 16.093


def test_scenario_2_et_3_absence_apres_30_minutes_puis_retour_immediat():
    evaluateur = EvaluateurPresence()
    modes = GestionnaireModes()
    absents = [MesurePersonne("Eric", False, 25), MesurePersonne("Camille", False, 40)]
    depart = LUNDI + timedelta(hours=8)
    assert evaluateur.evaluer(absents, depart, 30) is True
    assert evaluateur.evaluer(absents, depart + timedelta(minutes=29), 30) is True
    presence = evaluateur.evaluer(absents, depart + timedelta(minutes=30), 30)
    modes.mettre_a_jour(depart + timedelta(minutes=30), presence)
    assert modes.etat(depart + timedelta(minutes=30)).effectif == EFFECTIF_ABSENT

    retour = LUNDI + timedelta(hours=17)
    presence = evaluateur.evaluer([MesurePersonne("Eric", True, 3), absents[1]], retour, 30)
    modes.mettre_a_jour(retour, presence)
    assert modes.etat(retour).effectif == EFFECTIF_PRESENT


def test_presence_inconnue_si_aucun_capteur_ne_repond():
    assert EvaluateurPresence().evaluer([MesurePersonne("Eric", None)], LUNDI, 30) is None


def test_personnes_et_interrupteurs_sont_sauvegardes():
    reglages = Reglages(
        personnes=[Personne("person.eric", "Eric", "sensor.maison_distance_avec_eric", 19)],
        interrupteurs=[Interrupteur("event.bouton", {"single": "present_force", "long": "arret"})],
    )
    relu = Reglages.depuis_dict(reglages.vers_dict())
    assert relu.personnes[0].rayon_km == 19
    # Le mode Arrêt ne peut jamais être affecté à un interrupteur
    assert relu.interrupteurs[0].actions == {"single": "present_force"}


# ----- Tempo ---------------------------------------------------------------------------


def test_normalisation_des_couleurs():
    assert normaliser_couleur("Bleu") == "bleu"
    assert normaliser_couleur("RED") == "rouge"
    assert normaliser_couleur("inconnu") is None


def test_scenario_4_rouge_heures_pleines_coupe_le_radiateur():
    config = config_test()
    radiateur = config.chauffages["climate.radiateur_salon_1"]
    radiateur.tempo_actif = True
    radiateur.tempo_grille["rouge"]["hp"] = False
    vraie, raison = condition_tempo(radiateur, "rouge", False, ignorer=False, indisponible_vrai=True)
    assert not vraie and raison == "Tempo rouge HP"
    instant = LUNDI + timedelta(hours=10)
    decision = decider(config, radiateur, GestionnaireModes().etat(instant), "winter", instant,
                       condition_fausse=raison)
    assert (decision.hvac_mode, decision.consigne) == ("heat", 7.0)  # hors-gel, jamais off
    assert "Tempo rouge HP" in decision.raison
    # À 22h00 (heures creuses) le radiateur repart
    assert condition_tempo(radiateur, "rouge", True, False, True)[0]


def test_tempo_ignore_ou_indisponible():
    chauffage = Chauffage("climate.x", tempo_actif=True)
    chauffage.tempo_grille["blanc"]["hp"] = False
    assert condition_tempo(chauffage, "blanc", False, ignorer=True, indisponible_vrai=True)[0]
    assert condition_tempo(chauffage, None, None, ignorer=False, indisponible_vrai=True)[0]
    assert not condition_tempo(chauffage, None, None, ignorer=False, indisponible_vrai=False)[0]
    chauffage.tempo_actif = False
    assert condition_tempo(chauffage, "blanc", False, False, True)[0]


# ----- Température extérieure ----------------------------------------------------------


def test_scenario_5_hysteresis_et_delai_de_confirmation():
    chauffage = Chauffage("climate.x", temp_ext={"winter": {"critere": "inferieur", "seuil": 15}})
    evaluateur = EvaluateurTempExt()
    t0 = LUNDI + timedelta(hours=10)

    def condition(temp, minutes):
        return evaluateur.evaluer(chauffage, "winter", temp, t0 + timedelta(minutes=minutes), 0.5, 10, True)[0]

    assert condition(14.8, 0) is True
    assert condition(15.3, 1) is True  # dans l'hystérésis : aucun changement
    assert condition(15.6, 2) is True  # au-dessus de 15,5 : en attente de confirmation
    assert condition(15.7, 12) is False  # confirmé 10 minutes après le début (2 -> 12)
    assert condition(15.2, 13) is False  # pas encore sous 15 °C
    assert condition(14.9, 14) is False  # sous 15 °C : en attente de confirmation
    assert condition(14.8, 24) is True  # confirmé après 10 minutes


def test_retour_avant_la_fin_du_delai_annule_le_changement():
    chauffage = Chauffage("climate.x", temp_ext={"winter": {"critere": "inferieur", "seuil": 15}})
    evaluateur = EvaluateurTempExt()
    t0 = LUNDI
    evaluateur.evaluer(chauffage, "winter", 14, t0, 0.5, 10, True)
    evaluateur.evaluer(chauffage, "winter", 16, t0 + timedelta(minutes=1), 0.5, 10, True)
    evaluateur.evaluer(chauffage, "winter", 14, t0 + timedelta(minutes=5), 0.5, 10, True)
    assert evaluateur.evaluer(chauffage, "winter", 16, t0 + timedelta(minutes=12), 0.5, 10, True)[0]


def test_clim_ete_au_dessus_de_26_et_entre_deux_seuils():
    clim = Chauffage("climate.clim", temp_ext={
        "summer": {"critere": "superieur", "seuil": 26},
        "spring": {"critere": "entre", "seuil": 5, "seuil2": 15},
    })
    evaluateur = EvaluateurTempExt()
    vraie, raison = evaluateur.evaluer(clim, "summer", 24.0, LUNDI, 0.5, 10, True)
    assert not vraie and raison == "Température extérieure 24,0 °C"
    assert EvaluateurTempExt().evaluer(clim, "summer", 28, LUNDI, 0.5, 10, True)[0]
    assert EvaluateurTempExt().evaluer(clim, "spring", 10, LUNDI, 0.5, 10, True)[0]
    assert not EvaluateurTempExt().evaluer(clim, "spring", 18, LUNDI, 0.5, 10, True)[0]
    # Saison sans critère : toujours vraie
    assert EvaluateurTempExt().evaluer(clim, "winter", -5, LUNDI, 0.5, 10, True)[0]


# ----- Cycles et chute brutale -----------------------------------------------------------


def test_scenario_6_poele_arrete_ne_redemarre_qu_apres_son_cycle_d_arret():
    poele = Chauffage("climate.poele_salon", duree_demarrage=15, duree_arret=10)
    arret = LUNDI + timedelta(hours=6)
    attente = attente_cycle(poele, allume=False, depuis=arret, veut_allumer=True,
                            maintenant=arret + timedelta(minutes=5))
    assert attente == "En attente : cycle d'arrêt (5 min)"
    assert attente_cycle(poele, False, arret, True, arret + timedelta(minutes=10)) is None
    # Pendant le démarrage, pas d'arrêt avant 15 minutes
    assert attente_cycle(poele, True, arret, False, arret + timedelta(minutes=3))
    # Changer seulement la consigne n'est jamais bloqué
    assert attente_cycle(poele, True, arret, True, arret + timedelta(minutes=1)) is None


def test_duree_minimale_plus_longue_que_le_cycle():
    poele = Chauffage("climate.p", duree_arret=10, arret_min=30)
    assert "arrêt minimal" in attente_cycle(poele, False, LUNDI, True, LUNDI + timedelta(minutes=20))


def test_scenario_7_chute_brutale_gele_les_decisions_15_minutes():
    surveillance = SurveillanceChute()
    t0 = LUNDI + timedelta(hours=10)
    surveillance.ajouter("climate.x", 20.0, t0, 1.5, 15)
    surveillance.ajouter("climate.x", 19.6, t0 + timedelta(minutes=2), 1.5, 15)
    assert surveillance.gel_jusqua("climate.x", t0 + timedelta(minutes=2)) is None
    surveillance.ajouter("climate.x", 18.2, t0 + timedelta(minutes=4), 1.5, 15)
    assert surveillance.gel_jusqua("climate.x", t0 + timedelta(minutes=5)) == t0 + timedelta(minutes=19)
    assert surveillance.gel_jusqua("climate.x", t0 + timedelta(minutes=19)) is None


def test_retenir_garde_l_etat_et_explique():
    decision = Decision("off", None, "Coupé : Tempo rouge HP", arret=True)
    retenue = retenir(decision, "heat", 20.0, "En attente : cycle de démarrage (8 min)")
    assert (retenue.hvac_mode, retenue.consigne) == ("heat", 20.0)
    assert "prévu ensuite : Coupé : Tempo rouge HP" in retenue.raison


def test_configuration_lot2_relue():
    config = config_test()
    chauffage = config.chauffages["climate.poele_salon"]
    chauffage.tempo_actif = True
    chauffage.tempo_grille["rouge"]["hp"] = False
    chauffage.temp_ext = {"winter": {"critere": "inferieur", "seuil": 15.0, "seuil2": None}}
    chauffage.duree_demarrage = 15
    assert Configuration.depuis_dict(config.vers_dict()).vers_dict() == config.vers_dict()
