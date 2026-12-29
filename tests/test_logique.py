"""Tests de la logique pure du lot 1 (plannings, modes, décision).

Les numéros « Scénario n » renvoient au tableau des scénarios de recette du
cahier des charges.
"""
from datetime import datetime, timedelta

import pytest

from logique.decision import ConsigneManuelle, EtatThermostat, arrondir, decider
from logique.modeles import (
    ARRET_HORS_GEL,
    Chauffage,
    Configuration,
    Modele,
    Plage,
    Planning,
    Programme,
)
from logique.modes import (
    EFFECTIF_ABSENT,
    EFFECTIF_ARRET,
    EFFECTIF_PRESENT,
    MODE_ARRET,
    MODE_AUTOMATIQUE,
    MODE_INVITE,
    MODE_PRESENT_FORCE,
    ArretVerrouille,
    GestionnaireModes,
)
from logique.planning import plage_a, prochaine_consigne, valider_plages

# Lundi 14 décembre 2026
LUNDI = datetime(2026, 12, 14)


def h(heure: int, minute: int = 0) -> int:
    return heure * 60 + minute


def config_test() -> Configuration:
    """Semaine hiver (lun-ven) + week-end hiver, modèle Normal, 3 chauffages."""
    semaine = Planning(
        "semaine",
        "Semaine hiver",
        jours=[0, 1, 2, 3, 4],
        plages={
            j: [Plage(0, 17), Plage(h(6, 30), 20), Plage(h(8, 15), 18), Plage(h(18), 20), Plage(h(22, 30), 17)]
            for j in range(5)
        },
    )
    weekend = Planning(
        "weekend", "Week-end hiver", jours=[5, 6],
        plages={j: [Plage(0, 17), Plage(h(8), 20), Plage(h(23), 17)] for j in (5, 6)},
    )
    programme = Programme(
        "hiver_normal", "Hiver normal", "winter",
        jours={0: "semaine", 1: "semaine", 2: "semaine", 3: "semaine", 4: "semaine", 5: "weekend", 6: "weekend"},
    )
    modele = Modele("normal", "Normal", programmes={"winter": "hiver_normal"})
    config = Configuration(
        plannings={p.id: p for p in (semaine, weekend)},
        programmes={programme.id: programme},
        modeles={modele.id: modele},
    )
    for chauffage in (
        Chauffage("climate.poele_salon", modele_id="normal", invite=True),
        Chauffage("climate.radiateur_salon_1", modele_id="normal", action_arret=ARRET_HORS_GEL),
        Chauffage("climate.radiateur_bureau", modele_id="normal"),
    ):
        config.chauffages[chauffage.entity_id] = chauffage
    return config


def modes_a(gestionnaire: GestionnaireModes, instant: datetime):
    return gestionnaire.etat(instant)


# ----- Plages -------------------------------------------------------------------


def test_fin_de_plage_est_le_debut_de_la_suivante_et_23h59_pour_la_derniere():
    planning = config_test().plannings["semaine"]
    premiere = plage_a(planning, 0, h(3))
    assert (premiere.debut, premiere.fin, premiere.temperature) == (0, h(6, 30), 17)
    derniere = plage_a(planning, 0, h(23))
    assert (derniere.debut, derniere.fin) == (h(22, 30), h(23, 59))


def test_validation_des_plages():
    assert valider_plages([Plage(0, 17), Plage(h(18), 20)]) == []
    assert "00h00" in valider_plages([Plage(h(6), 17)])[0]
    assert valider_plages([Plage(0, 17), Plage(h(8), 18), Plage(h(8), 19)])
    assert valider_plages([Plage(0, 17), Plage(h(18), 18), Plage(h(8), 19)])


def test_prochaine_consigne_passe_minuit():
    config = config_test()
    chauffage = config.chauffages["climate.poele_salon"]
    # Vendredi 23h00 -> samedi 00h00 (17 °C), 1re plage du week-end
    vendredi = LUNDI + timedelta(days=4, hours=23)
    moment, temperature = prochaine_consigne(config, chauffage, "winter", vendredi)
    assert moment == LUNDI + timedelta(days=5)
    assert temperature == 17


def test_jour_sans_planning_dans_un_programme():
    config = config_test()
    del config.programmes["hiver_normal"].jours[6]  # dimanche non couvert
    dimanche = LUNDI + timedelta(days=6, hours=10)
    decision = decider(config, config.chauffages["climate.poele_salon"],
                       modes_a(GestionnaireModes(), dimanche), "winter", dimanche)
    assert decision.hvac_mode == "off" and "Pas de planning" in decision.raison


# ----- Décision -------------------------------------------------------------------


def test_scenario_1_planning_du_lundi_matin():
    config = config_test()
    instant = LUNDI + timedelta(hours=6, minutes=30)
    decision = decider(config, config.chauffages["climate.poele_salon"],
                       modes_a(GestionnaireModes(), instant), "winter", instant)
    assert (decision.hvac_mode, decision.consigne) == ("heat", 20)
    assert "06h30" in decision.raison


def test_mode_arret_eteint_tout_meme_les_exclus_et_hors_gel_pour_overkiz():
    config = config_test()
    config.chauffages["climate.radiateur_bureau"].exclu = True
    gestion = GestionnaireModes()
    gestion.demander(MODE_ARRET, LUNDI, utilisateur_identifie=True)
    etat = gestion.etat(LUNDI)
    poele = decider(config, config.chauffages["climate.poele_salon"], etat, "winter", LUNDI)
    radiateur = decider(config, config.chauffages["climate.radiateur_salon_1"], etat, "winter", LUNDI)
    exclu = decider(config, config.chauffages["climate.radiateur_bureau"], etat, "winter", LUNDI)
    assert (poele.hvac_mode, poele.consigne) == ("off", None)
    assert (radiateur.hvac_mode, radiateur.consigne) == ("heat", 7.0)
    assert exclu.hvac_mode == "off"


def test_scenario_16_chauffage_exclu_ne_recoit_rien():
    config = config_test()
    config.chauffages["climate.radiateur_bureau"].exclu = True
    assert decider(config, config.chauffages["climate.radiateur_bureau"],
                   GestionnaireModes().etat(LUNDI), "winter", LUNDI) is None


def test_zone_desactivee_et_sans_modele():
    config = config_test()
    chauffage = config.chauffages["climate.radiateur_salon_1"]
    chauffage.zone_active = False
    decision = decider(config, chauffage, GestionnaireModes().etat(LUNDI), "winter", LUNDI)
    assert (decision.hvac_mode, decision.consigne) == ("heat", 7.0)
    chauffage.zone_active = True
    chauffage.modele_id = None
    decision = decider(config, chauffage, GestionnaireModes().etat(LUNDI), "winter", LUNDI)
    assert "Aucun modèle" in decision.raison


def test_saison_sans_programme_arrete_le_chauffage():
    config = config_test()
    decision = decider(config, config.chauffages["climate.poele_salon"],
                       GestionnaireModes().etat(LUNDI), "summer", LUNDI)
    assert decision.hvac_mode == "off"


def test_mode_hvac_ete_climatisation_si_le_thermostat_le_permet():
    config = config_test()
    config.programmes["ete"] = Programme("ete", "Été", "summer", jours={j: "semaine" for j in range(5)})
    config.modeles["normal"].programmes["summer"] = "ete"
    instant = LUNDI + timedelta(hours=10)
    chauffage = config.chauffages["climate.poele_salon"]
    clim = decider(config, chauffage, GestionnaireModes().etat(instant), "summer", instant,
                   EtatThermostat(modes_hvac=("heat", "cool", "off")))
    poele = decider(config, chauffage, GestionnaireModes().etat(instant), "summer", instant,
                    EtatThermostat(modes_hvac=("heat", "off")))
    assert clim.hvac_mode == "cool"
    assert poele.hvac_mode == "heat"


def test_scenario_2_absent_applique_la_consigne_z_de_la_saison():
    config = config_test()
    gestion = GestionnaireModes()
    gestion.mettre_a_jour(LUNDI, presence=False)
    instant = LUNDI + timedelta(hours=10)
    decision = decider(config, config.chauffages["climate.poele_salon"], gestion.etat(instant), "winter", instant)
    assert gestion.etat(instant).effectif == EFFECTIF_ABSENT
    assert decision.consigne == 16.0


def test_scenario_9_invite_seulement_sur_les_chauffages_concernes():
    config = config_test()
    gestion = GestionnaireModes()
    gestion.mettre_a_jour(LUNDI, presence=False)
    debut = LUNDI + timedelta(hours=20)
    gestion.demander(MODE_INVITE, debut, utilisateur_identifie=True, duree_h=4)
    etat = gestion.etat(debut + timedelta(minutes=5))
    poele = decider(config, config.chauffages["climate.poele_salon"], etat, "winter", debut)
    bureau = decider(config, config.chauffages["climate.radiateur_bureau"], etat, "winter", debut)
    assert (poele.consigne, poele.raison) == (22.0, "Mode Invité")
    assert bureau.consigne == 16.0  # les autres restent en Absent
    # Fin à minuit : retour en Absent
    minuit = debut + timedelta(hours=4)
    assert gestion.mettre_a_jour(minuit) is True
    assert gestion.etat(minuit).invite_actif is False
    assert gestion.etat(minuit).effectif == EFFECTIF_ABSENT


def test_scenario_15_arrondi_au_pas_de_1_degre():
    assert arrondir(19.5, 1) == 20
    assert arrondir(19.3, 0.5) == 19.5
    config = config_test()
    config.plannings["semaine"].plages[0][1] = Plage(h(6, 30), 19.5)
    instant = LUNDI + timedelta(hours=7)
    decision = decider(config, config.chauffages["climate.radiateur_bureau"],
                       GestionnaireModes().etat(instant), "winter", instant, EtatThermostat(pas=1))
    assert decision.consigne == 20


def test_limites_de_consigne():
    config = config_test()
    chauffage = config.chauffages["climate.poele_salon"]
    chauffage.consigne_max = 19
    instant = LUNDI + timedelta(hours=7)
    decision = decider(config, chauffage, GestionnaireModes().etat(instant), "winter", instant)
    assert decision.consigne == 19


def test_reglage_manuel_garde_jusqu_a_la_plage_suivante():
    config = config_test()
    chauffage = config.chauffages["climate.poele_salon"]
    instant = LUNDI + timedelta(hours=10)
    manuelle = ConsigneManuelle(21.5, LUNDI + timedelta(hours=18))
    pendant = decider(config, chauffage, GestionnaireModes().etat(instant), "winter", instant, manuelle=manuelle)
    assert pendant.consigne == 21.5 and "manuel" in pendant.raison
    apres = LUNDI + timedelta(hours=18)
    retour = decider(config, chauffage, GestionnaireModes().etat(apres), "winter", apres, manuelle=manuelle)
    assert retour.consigne == 20


# ----- Modes -----------------------------------------------------------------------


def test_scenario_11_arret_ne_peut_etre_quitte_sans_utilisateur():
    gestion = GestionnaireModes()
    gestion.demander(MODE_ARRET, LUNDI, utilisateur_identifie=True)
    with pytest.raises(ArretVerrouille):
        gestion.demander(MODE_AUTOMATIQUE, LUNDI, utilisateur_identifie=False)
    with pytest.raises(ArretVerrouille):
        gestion.demander(MODE_INVITE, LUNDI, utilisateur_identifie=False)
    # Aucun automatisme ne le fait expirer
    gestion.mettre_a_jour(LUNDI + timedelta(days=3), presence=True)
    assert gestion.etat(LUNDI + timedelta(days=3)).effectif == EFFECTIF_ARRET
    gestion.demander(MODE_AUTOMATIQUE, LUNDI, utilisateur_identifie=True)
    assert gestion.etat(LUNDI).effectif == EFFECTIF_PRESENT


def test_scenario_10_present_force_jusqu_a_minuit():
    gestion = GestionnaireModes()
    gestion.mettre_a_jour(LUNDI, presence=False)
    quatorze = LUNDI + timedelta(hours=14)
    gestion.demander(MODE_PRESENT_FORCE, quatorze, utilisateur_identifie=False)
    assert gestion.etat(quatorze).effectif == EFFECTIF_PRESENT
    avant = LUNDI + timedelta(hours=23, minutes=59)
    gestion.mettre_a_jour(avant)
    assert gestion.etat(avant).effectif == EFFECTIF_PRESENT
    fin = LUNDI + timedelta(days=1)  # 00h00
    gestion.mettre_a_jour(fin)
    assert gestion.etat(fin).effectif == EFFECTIF_ABSENT


def test_present_force_prend_fin_au_retour_d_une_personne():
    gestion = GestionnaireModes()
    gestion.mettre_a_jour(LUNDI, presence=False)
    gestion.demander(MODE_PRESENT_FORCE, LUNDI + timedelta(hours=9), utilisateur_identifie=False)
    gestion.mettre_a_jour(LUNDI + timedelta(hours=17), presence=True)
    etat = gestion.etat(LUNDI + timedelta(hours=17))
    assert etat.present_force is False and etat.effectif == EFFECTIF_PRESENT


def test_sauvegarde_et_relecture():
    config = config_test()
    assert Configuration.depuis_dict(config.vers_dict()).vers_dict() == config.vers_dict()
    gestion = GestionnaireModes()
    gestion.demander(MODE_INVITE, LUNDI, utilisateur_identifie=True, duree_h=2,
                     chauffages=["climate.poele_salon"])
    relu = GestionnaireModes.depuis_dict(gestion.vers_dict())
    assert relu.invite_fin == LUNDI + timedelta(hours=2)
    assert relu.invite_chauffages == ["climate.poele_salon"]


def test_arret_manuel_garde_jusqu_a_la_plage_suivante():
    config = config_test()
    chauffage = config.chauffages["climate.poele_salon"]
    instant = LUNDI + timedelta(hours=10)
    manuelle = ConsigneManuelle(None, LUNDI + timedelta(hours=18), hvac_mode="off")
    decision = decider(config, chauffage, GestionnaireModes().etat(instant), "winter", instant, manuelle=manuelle)
    assert decision.hvac_mode == "off"
    relue = ConsigneManuelle.depuis_dict(manuelle.vers_dict())
    assert relue == manuelle


def test_lot4_invite_avec_consigne_imposee_par_service():
    """Service activer_invite : la consigne passée prime, puis s'efface à la fin du mode."""
    config = config_test()
    gestion = GestionnaireModes()
    gestion.mettre_a_jour(LUNDI, presence=False)
    debut = LUNDI + timedelta(hours=20)
    gestion.demander(MODE_INVITE, debut, utilisateur_identifie=False, duree_h=1,
                     chauffages=["climate.radiateur_bureau"], consigne=19.5)
    etat = gestion.etat(debut + timedelta(minutes=5))
    bureau = decider(config, config.chauffages["climate.radiateur_bureau"], etat, "winter", debut)
    assert (bureau.consigne, bureau.raison) == (19.5, "Mode Invité")
    relu = GestionnaireModes.depuis_dict(gestion.vers_dict())
    assert relu.invite_consigne == 19.5
    gestion.mettre_a_jour(debut + timedelta(hours=1))
    assert gestion.etat(debut + timedelta(hours=1)).invite_consigne is None


def test_absent_ne_depasse_jamais_le_planning():
    """Planning plus bas que la consigne z (17 °C la nuit < 18 °C) : le planning est gardé."""
    config = config_test()
    config.reglages.consigne_absence["winter"] = 18.0
    gestion = GestionnaireModes()
    gestion.mettre_a_jour(LUNDI, presence=False)
    nuit = LUNDI + timedelta(hours=3)  # plage de 17 °C
    jour = LUNDI + timedelta(hours=10)
    salon = config.chauffages["climate.poele_salon"]
    assert decider(config, salon, gestion.etat(nuit), "winter", nuit).consigne == 17.0
    assert decider(config, salon, gestion.etat(jour), "winter", jour).consigne == 18.0


# ----- 0.16.7 : plage d'arrêt et réglage manuel prioritaire -------------------------


def test_plage_d_arret_du_planning():
    config = config_test()
    config.plannings["semaine"].plages[0][2] = Plage(h(8, 15), 18, arret=True)
    instant = LUNDI + timedelta(hours=10)
    etat = GestionnaireModes().etat(instant)
    poele = decider(config, config.chauffages["climate.poele_salon"], etat, "winter", instant)
    assert poele.hvac_mode == "off" and poele.arret and poele.leve_par_manuel and "arrêt" in poele.raison
    radiateur = decider(config, config.chauffages["climate.radiateur_salon_1"], etat, "winter", instant)
    assert radiateur.hvac_mode == "heat" and "hors-gel" in radiateur.raison  # son action d'arrêt
    # Prochaine consigne : None pour une plage d'arrêt ; relecture du stockage
    assert prochaine_consigne(config, config.chauffages["climate.poele_salon"], "winter",
                              LUNDI + timedelta(hours=7)) == (LUNDI + timedelta(hours=8, minutes=15), None)
    assert Plage.depuis_dict(Plage(60, 18, arret=True).vers_dict()).arret
    assert "arret" not in Plage(60, 18).vers_dict()


def test_reglage_manuel_leve_plage_d_arret_et_tempo_mais_pas_le_mode_arret():
    config = config_test()
    config.plannings["semaine"].plages[0][2] = Plage(h(8, 15), 18, arret=True)
    poele = config.chauffages["climate.poele_salon"]
    instant = LUNDI + timedelta(hours=10)
    etat = GestionnaireModes().etat(instant)
    manuelle = ConsigneManuelle(20.0, LUNDI + timedelta(hours=18), hvac_mode="heat")
    d = decider(config, poele, etat, "winter", instant, manuelle=manuelle)
    assert d.hvac_mode == "heat" and d.consigne == 20 and "manuel" in d.raison
    d = decider(config, poele, etat, "winter", instant, manuelle=manuelle, condition_fausse="Tempo bleu HP")
    assert d.hvac_mode == "heat" and d.consigne == 20
    # Après la plage suivante : arrêt Tempo de nouveau
    apres = LUNDI + timedelta(hours=18)
    d = decider(config, poele, GestionnaireModes().etat(apres), "winter", apres, manuelle=manuelle,
                condition_fausse="Tempo bleu HP")
    assert d.arret and d.leve_par_manuel
    # Mode Arrêt et ouverture restent prioritaires
    g = GestionnaireModes()
    g.demander(MODE_ARRET, instant, utilisateur_identifie=True)
    assert decider(config, poele, g.etat(instant), "winter", instant, manuelle=manuelle).arret
    d = decider(config, poele, etat, "winter", instant, manuelle=manuelle, ouverture="Fenêtre ouverte")
    assert d.arret and not d.leve_par_manuel


def test_reglage_manuel_garde_sa_periode_tempo():
    m = ConsigneManuelle(20.0, LUNDI + timedelta(hours=18), "heat", tempo="bleu_hc")
    assert ConsigneManuelle.depuis_dict(m.vers_dict()).tempo == "bleu_hc"
    assert ConsigneManuelle.depuis_dict({"temperature": 20, "jusqua": LUNDI.isoformat()}).tempo is None


def test_etape_de_la_chaine_de_decision():
    """0.17.0 : chaque décision dit quelle étape de la chaîne l'a donnée (vue automate)."""
    config = config_test()
    poele = config.chauffages["climate.poele_salon"]
    instant = LUNDI + timedelta(hours=10)
    etat = GestionnaireModes().etat(instant)
    assert decider(config, poele, etat, "winter", instant).etape == "consigne"
    assert decider(config, poele, etat, "winter", instant, condition_fausse="Tempo bleu HP").etape == "tempo"
    assert decider(config, poele, etat, "winter", instant,
                   condition_fausse="Température extérieure 16,0 °C").etape == "exterieur"
    assert decider(config, poele, etat, "winter", instant, ouverture="Fenêtre ouverte").etape == "fenetre"
    manuelle = ConsigneManuelle(20.0, LUNDI + timedelta(hours=18), "heat")
    assert decider(config, poele, etat, "winter", instant, manuelle=manuelle).etape == "manuel"
    g = GestionnaireModes()
    g.demander(MODE_ARRET, instant, utilisateur_identifie=True)
    assert decider(config, poele, g.etat(instant), "winter", instant).etape == "mode"
    assert decider(config, poele, etat, None, instant).etape == "planning"


def test_creneau_de_rattrapage():
    from datetime import datetime
    from logique.quota import CompteurQuotidien, ReglagesDureeQuotidienne, creneau_rattrapage
    q = ReglagesDureeQuotidienne(chauffe_eau=True, duree_h=2.5, decalage_hc_min=240)
    c = CompteurQuotidien(debut=datetime(2026, 12, 27, 6), secondes=1800)  # 0,5 h déjà faite
    hc = datetime(2026, 12, 27, 22)
    assert creneau_rattrapage(q, c, hc, datetime(2026, 12, 27, 22, 1)) == (datetime(2026, 12, 28, 2), datetime(2026, 12, 28, 4))
    assert creneau_rattrapage(q, c, hc, datetime(2026, 12, 27, 22, 1), report_s=3600)[1] == datetime(2026, 12, 28, 3)
    c.secondes = 9000
    assert creneau_rattrapage(q, c, hc, datetime(2026, 12, 27, 22, 1)) is None
