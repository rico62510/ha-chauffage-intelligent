"""Tests de la logique du lot 3 : ouvertures, surplus solaire en cascade, anticipation du retour."""
import pytest
from datetime import datetime, timedelta

from logique.anticipation import HistoriqueRetours, SuiviRapprochement, raison_prechauffage
from logique.decision import decider
from logique.modeles import (
    Configuration,
    Personne,
    Relais,
    ReglagesAnticipation,
    ReglagesSolaire,
)
from logique.modes import GestionnaireModes
from logique.ouvertures import EtatCapteur, SuiviOuvertures
from logique.solaire import Cascade, Equipement, MesureSurplus, mesurer_surplus

from test_logique import LUNDI, config_test

T0 = LUNDI + timedelta(hours=14)


# ----- Ouvertures --------------------------------------------------------------------


def capteur(ouvert, minutes_avant, nom="Fenêtre salon"):
    return EtatCapteur("binary_sensor.fenetre", nom, ouvert, T0 - timedelta(minutes=minutes_avant))


def test_fenetre_ouverte_2_minutes_coupe_puis_reprise_1_minute_apres_fermeture():
    suivi = SuiviOuvertures()
    assert suivi.evaluer("climate.x", [capteur(True, 1)], T0, 2, 1) is None
    assert suivi.evaluer("climate.x", [capteur(True, 2)], T0, 2, 1) == "Coupé : Fenêtre salon ouvert"
    # Refermée depuis 30 s : toujours coupé
    raison = suivi.evaluer("climate.x", [capteur(False, 0.5)], T0, 2, 1)
    assert raison and "reprise imminente" in raison
    assert suivi.evaluer("climate.x", [capteur(False, 1)], T0, 2, 1) is None


def test_capteur_indisponible_ignore():
    assert SuiviOuvertures().evaluer("climate.x", [capteur(None, 10)], T0, 2, 1) is None


def test_decision_fenetre_ouverte_eteint_meme_un_radiateur_en_hors_gel():
    config = config_test()
    radiateur = config.chauffages["climate.radiateur_salon_1"]
    decision = decider(config, radiateur, GestionnaireModes().etat(T0), "winter", T0,
                       ouverture="Coupé : Fenêtre salon ouvert")
    assert (decision.hvac_mode, decision.consigne) == ("heat", 7.0)
    assert decision.raison.startswith("Coupé : Fenêtre salon ouvert")


# ----- Surplus solaire ---------------------------------------------------------------


def reglages_solaire(**kwargs) -> ReglagesSolaire:
    return ReglagesSolaire(actif=True, **kwargs)


def test_mesure_injection_victron_positif_soutirage():
    r = reglages_solaire()
    assert mesurer_surplus(r, -1800, None, None, None, 95).surplus_w == 1800
    m = mesurer_surplus(r, 400, None, None, None, 95)
    assert (m.surplus_w, m.deficit_w) == (0, 400)
    assert not mesurer_surplus(r, -1800, None, None, None, 80).soc_ok


def test_mesure_estimation_injection_interdite():
    r = reglages_solaire(source="estimation", facteur_production=0.95)
    m = mesurer_surplus(r, None, 4000, 1500, 300, 96)
    assert m.surplus_w == 4000 * 0.95 - 1500  # 2300 W, plus que la charge batterie
    m = mesurer_surplus(r, None, 1000, 1500, -600, 96)
    assert (m.surplus_w, m.deficit_w) == (0, 600)  # la batterie se décharge


def equipements():
    return [
        Equipement("select.salon", "Salon", 1, 1500),
        Equipement("select.sam", "Salle à manger", 2, 1500),
        Equipement("select.entree", "Entrée", 3, 1250),
    ]


def test_cascade_active_un_par_un_apres_le_delai_et_coupe_sur_deficit():
    r = reglages_solaire(delai_activation_min=5, delai_desactivation_min=3, intervalle_activation_min=1,
                         repos_min=5, marge_w=200)
    cascade = Cascade()
    surplus = MesureSurplus(3500, 0, True, "injection 3500 W")
    t = T0
    assert cascade.evaluer(equipements(), surplus, True, r, t) == []
    evts = cascade.evaluer(equipements(), surplus, True, r, t + timedelta(minutes=5))
    assert cascade.actifs == ["select.salon"] and "Salon activé" in evts[0]
    # Le surplus restant (2000 W) couvre Salle à manger (1500 + 200) : 5 min plus tard
    reste = MesureSurplus(2000, 0, True, "injection 2000 W")
    cascade.evaluer(equipements(), reste, True, r, t + timedelta(minutes=6))
    cascade.evaluer(equipements(), reste, True, r, t + timedelta(minutes=11))
    assert cascade.actifs == ["select.salon", "select.sam"]
    # 500 W ne suffisent pas pour Entrée (1250 + 200)
    cascade.evaluer(equipements(), MesureSurplus(500, 0, True, ""), True, r, t + timedelta(minutes=20))
    assert len(cascade.actifs) == 2
    # Un nuage : soutirage de 800 W pendant 3 min -> le dernier allumé est coupé
    nuage = MesureSurplus(0, 800, True, "soutirage 800 W")
    cascade.evaluer(equipements(), nuage, True, r, t + timedelta(minutes=21))
    assert len(cascade.actifs) == 2  # pas encore confirmé
    evts = cascade.evaluer(equipements(), nuage, True, r, t + timedelta(minutes=24))
    assert cascade.actifs == ["select.salon"] and "Salle à manger coupé" in evts[0]
    # Repos de 5 min avant de pouvoir réactiver Salle à manger
    gros = MesureSurplus(5000, 0, True, "")
    cascade.evaluer(equipements(), gros, True, r, t + timedelta(minutes=25))
    cascade.evaluer(equipements(), gros, True, r, t + timedelta(minutes=27))
    assert cascade.actifs == ["select.salon"]


def test_gros_deficit_coupe_plusieurs_equipements_d_un_coup():
    r = reglages_solaire(delai_desactivation_min=1)
    cascade = Cascade(actifs=["select.salon", "select.sam", "select.entree"])
    deficit = MesureSurplus(0, 2500, True, "soutirage 2500 W")
    cascade.evaluer(equipements(), deficit, True, r, T0)
    cascade.evaluer(equipements(), deficit, True, r, T0 + timedelta(minutes=1))
    assert cascade.actifs == ["select.salon"]  # Entrée 1250 + Salle à manger 1500 ≥ 2500


def test_cascade_non_autorisee_coupe_tout_et_equipement_non_eligible_sort():
    r = reglages_solaire()
    cascade = Cascade(actifs=["select.salon", "select.sam"])
    liste = equipements()
    liste[1].eligible = False  # par exemple fenêtre ouverte
    cascade.evaluer(liste, MesureSurplus(0, 0, True, ""), True, r, T0)
    assert cascade.actifs == ["select.salon"]
    cascade.evaluer(liste, MesureSurplus(3000, 0, True, ""), False, r, T0)
    assert cascade.actifs == []


def test_bonus_solaire_borne_et_raison():
    config = config_test()
    poele = config.chauffages["climate.poele_salon"]
    poele.solaire.participe = True
    poele.solaire.bonus = 2
    poele.solaire.consigne_max = 21
    instant = LUNDI + timedelta(hours=7)  # plage 20 °C
    decision = decider(config, poele, GestionnaireModes().etat(instant), "winter", instant, bonus_solaire=True)
    assert decision.consigne == 21  # 20 + 2, borné à 21
    assert "surplus solaire" in decision.raison


def test_relais_et_participation_sauvegardes():
    config = Configuration()
    config.relais["switch.chauffe_eau"] = Relais("switch.chauffe_eau", "Chauffe-eau")
    config.reglages.solaire = reglages_solaire(source="estimation", entite_production="sensor.solarsense")
    relue = Configuration.depuis_dict(config.vers_dict())
    assert relue.relais["switch.chauffe_eau"].solaire.participe
    assert relue.reglages.solaire.source == "estimation"
    assert relue.vers_dict() == config.vers_dict()


# ----- Anticipation du retour ----------------------------------------------------------


def eric(**kwargs) -> Personne:
    return Personne("person.eric", "Eric", "sensor.distance", 19, anticipation=True, **kwargs)


def test_heure_habituelle_mediane_des_trois_derniers_lundis():
    historique = HistoriqueRetours()
    for semaines, heure in ((1, (17, 40)), (2, (17, 50)), (3, (18, 30))):
        historique.retours.setdefault("person.eric", []).append(
            LUNDI - timedelta(weeks=semaines) + timedelta(hours=heure[0], minutes=heure[1])
        )
    prevue = historique.heure_prevue(eric(), 0, LUNDI + timedelta(hours=8), ReglagesAnticipation())
    assert prevue.minutes == 17 * 60 + 50 and "3 retours" in prevue.source


def test_heure_manuelle_si_historique_insuffisant():
    historique = HistoriqueRetours()
    personne = eric(heures_retour={"0": 18 * 60})
    prevue = historique.heure_prevue(personne, 0, LUNDI, ReglagesAnticipation())
    assert (prevue.minutes, prevue.source) == (1080, "manuelle")


def test_enregistrement_d_un_retour_apres_au_moins_15_minutes_d_absence():
    historique = HistoriqueRetours()
    historique.mettre_a_jour("person.eric", True, T0)
    historique.mettre_a_jour("person.eric", False, T0 + timedelta(minutes=1))
    assert not historique.mettre_a_jour("person.eric", True, T0 + timedelta(minutes=5))  # trop court
    historique.mettre_a_jour("person.eric", False, T0 + timedelta(minutes=10))
    assert historique.mettre_a_jour("person.eric", True, T0 + timedelta(hours=3))
    relu = HistoriqueRetours.depuis_dict(historique.vers_dict())
    assert relu.retours["person.eric"] == [T0 + timedelta(hours=3)]


def test_scenario_prechauffage_60_minutes_avant_puis_abandon_60_minutes_apres():
    historique = HistoriqueRetours()
    personne = eric(heures_retour={"0": 18 * 60})
    r = ReglagesAnticipation()

    def raison(heure, minute=0):
        instant = LUNDI + timedelta(hours=heure, minutes=minute)
        return raison_prechauffage([personne], historique, {}, {}, 60, instant, r)

    assert raison(16, 59) is None
    assert "retour de Eric prévu à 18h00" in raison(17, 0)
    assert raison(18, 59) is not None
    assert raison(19, 0) is None  # pas de retour 60 min après : consigne z


def test_rapprochement_sous_le_seuil_declenche_le_prechauffage():
    personne = eric()  # seuil = 19 + 10 = 29 km
    suivi = SuiviRapprochement()
    assert not suivi.mettre_a_jour(personne, 40)
    assert suivi.mettre_a_jour(personne, 28)  # passe sous le seuil en se rapprochant (40 -> 28)
    assert suivi.mettre_a_jour(personne, 25)
    assert suivi.mettre_a_jour(personne, 25.3)  # petit écart GPS toléré
    assert not suivi.mettre_a_jour(personne, 27)  # elle repart
    assert not suivi.mettre_a_jour(personne, 10)  # dans le rayon : arrivée, plus d'anticipation


def test_decision_absent_avec_prechauffage_reprend_le_planning():
    config = config_test()
    modes = GestionnaireModes()
    instant = LUNDI + timedelta(hours=18, minutes=30)
    modes.mettre_a_jour(instant, False)
    poele = config.chauffages["climate.poele_salon"]
    decision = decider(config, poele, modes.etat(instant), "winter", instant,
                       prechauffage="Préchauffage : Eric se rapproche (12 km)")
    assert decision.consigne == 20 and decision.raison.startswith("Préchauffage")
    sans = decider(config, poele, modes.etat(instant), "winter", instant)
    assert sans.consigne == 16


def test_saison_en_francais_reconnue():
    from logique.modeles import normaliser_saison
    assert normaliser_saison("hivers") == "winter"
    assert normaliser_saison("Été") == "summer"
    assert normaliser_saison("autumn") == "autumn"
    assert normaliser_saison("n'importe quoi") is None


def test_version_du_panneau_egale_a_celle_du_manifeste():
    """Le panneau compare sa version à celle installée : elles doivent être identiques."""
    import json
    import re
    from pathlib import Path

    dossier = Path(__file__).parent.parent / "custom_components" / "chauffage_intelligent"
    manifeste = json.loads((dossier / "manifest.json").read_text(encoding="utf-8"))
    panneau = (dossier / "frontend" / "panneau.js").read_text(encoding="utf-8")
    assert re.search(r'const VERSION_PANNEAU = "([^"]+)"', panneau).group(1) == manifeste["version"]


def test_scenario_banc_production_en_baisse_coupe_le_dernier_active():
    """Injection interdite : consommation (équipements compris) > production -> déficit."""
    r = reglages_solaire(source="estimation", delai_desactivation_min=1)
    # Production 3750 W, consommation 800 W + 4500 W d'équipements activés
    mesure = mesurer_surplus(r, None, 3750, 5300, 150, 95)
    assert (mesure.surplus_w, mesure.deficit_w) == (150, 1550)
    liste = equipements()[:2] + [Equipement("input_boolean.cumulus", "Cumulus", 3, 2500)]
    cascade = Cascade(actifs=["select.salon", "select.sam", "input_boolean.cumulus"])
    cascade.evaluer(liste, mesure, True, r, T0)
    cascade.evaluer(liste, mesure, True, r, T0 + timedelta(minutes=1))
    assert cascade.actifs == ["select.salon", "select.sam"]  # le cumulus (2500 W) couvre le déficit


def test_chauffage_qui_ne_suit_pas_le_mode_absent_garde_son_planning():
    config = config_test()
    modes = GestionnaireModes()
    instant = LUNDI + timedelta(hours=18, minutes=30)  # plage 20 °C
    modes.mettre_a_jour(instant, False)
    bureau = config.chauffages["climate.radiateur_bureau"]
    assert decider(config, bureau, modes.etat(instant), "winter", instant).consigne == 16
    bureau.suit_absence = False
    decision = decider(config, bureau, modes.etat(instant), "winter", instant)
    assert decision.consigne == 20 and "ne suit pas le mode Absent" in decision.raison
    # Hors service : arrêt forcé, même s'il ne suit pas le mode Absent
    bureau.zone_active = False
    assert decider(config, bureau, modes.etat(instant), "winter", instant).raison.startswith("Hors service")
    relu = Configuration.depuis_dict(config.vers_dict()).chauffages["climate.radiateur_bureau"]
    assert relu.suit_absence is False


# --- 0.13.0 : priorité avec saut et retour ---------------------------------------------

def cascade_hiver():
    """Ta situation : cumulus 2500 W au rang 1, radiateurs 1500 / 1250 W derrière."""
    return [
        Equipement("switch.cumulus", "Cumulus", 1, 2500),
        Equipement("select.salon", "Radiateur salon", 2, 1500),
        Equipement("select.entree", "Radiateur entrée", 3, 1250),
    ]


R_SAUT = dict(delai_activation_min=1, delai_desactivation_min=1, intervalle_activation_min=1,
              repos_min=5, marge_w=300, delai_retour_min=5, marche_min_delogement_min=10)


def test_saut_le_cumulus_trop_gros_laisse_passer_le_radiateur():
    r = reglages_solaire(**R_SAUT)
    cascade = Cascade()
    m = MesureSurplus(2082, 0, True, "charge batterie 2082 W")
    cascade.evaluer(cascade_hiver(), m, True, r, T0)
    evts = cascade.evaluer(cascade_hiver(), m, True, r, T0 + timedelta(minutes=1))
    assert cascade.actifs == ["select.salon"]
    assert "Radiateur salon activé" in evts[0] and "Cumulus sauté (2082 W < 2800 W)" in evts[0]


def test_ordre_strict_attend_le_cumulus():
    r = reglages_solaire(mode_cascade="strict", **R_SAUT)
    cascade = Cascade()
    m = MesureSurplus(2082, 0, True, "")
    cascade.evaluer(cascade_hiver(), m, True, r, T0)
    cascade.evaluer(cascade_hiver(), m, True, r, T0 + timedelta(minutes=5))
    assert cascade.actifs == []


def test_retour_le_radiateur_est_deloge_au_profit_du_cumulus():
    r = reglages_solaire(**R_SAUT)
    cascade = Cascade(actifs=["select.salon"], actif_depuis={"select.salon": T0})
    # Radiateur en marche (1500 W) + 1400 W mesurés = 2900 W ≥ 2800 W pour le cumulus
    m = MesureSurplus(1400, 0, True, "")
    t = T0 + timedelta(minutes=12)  # marche minimale de 10 min écoulée
    assert cascade.evaluer(cascade_hiver(), m, True, r, t) == []
    assert cascade.retour_cle == "switch.cumulus"
    cascade.evaluer(cascade_hiver(), m, True, r, t + timedelta(minutes=3))
    assert cascade.actifs == ["select.salon"]  # délai de retour pas encore écoulé
    evts = cascade.evaluer(cascade_hiver(), m, True, r, t + timedelta(minutes=5))
    assert cascade.actifs == ["switch.cumulus"]
    assert "Radiateur salon délogé au profit de Cumulus (surplus possible 2900 W ≥ 2800 W)" in evts[0]
    # Délogé, le radiateur du salon respecte le temps de repos : pendant ce temps le
    # surplus sert au suivant qui tient (entrée) ; le salon repart ensuite derrière.
    gros = MesureSurplus(3500, 0, True, "")
    cascade.evaluer(cascade_hiver(), gros, True, r, t + timedelta(minutes=6))
    cascade.evaluer(cascade_hiver(), gros, True, r, t + timedelta(minutes=7))
    assert cascade.actifs == ["switch.cumulus", "select.entree"]
    cascade.evaluer(cascade_hiver(), gros, True, r, t + timedelta(minutes=10))
    cascade.evaluer(cascade_hiver(), gros, True, r, t + timedelta(minutes=11))
    assert cascade.actifs == ["switch.cumulus", "select.entree", "select.salon"]


def test_pas_de_retour_avant_la_marche_minimale_ni_sous_les_nuages():
    r = reglages_solaire(**R_SAUT)
    cascade = Cascade(actifs=["select.salon"], actif_depuis={"select.salon": T0})
    # Marche minimale pas atteinte : pas de retour
    cascade.evaluer(cascade_hiver(), MesureSurplus(1400, 0, True, ""), True, r, T0 + timedelta(minutes=2))
    assert cascade.retour_cle is None
    # Surplus possible qui fluctue (nuages) : le délai de retour repart à zéro
    t = T0 + timedelta(minutes=11)
    cascade.evaluer(cascade_hiver(), MesureSurplus(1400, 0, True, ""), True, r, t)
    cascade.evaluer(cascade_hiver(), MesureSurplus(900, 0, True, ""), True, r, t + timedelta(minutes=3))
    cascade.evaluer(cascade_hiver(), MesureSurplus(1400, 0, True, ""), True, r, t + timedelta(minutes=4))
    cascade.evaluer(cascade_hiver(), MesureSurplus(1400, 0, True, ""), True, r, t + timedelta(minutes=6))
    assert cascade.actifs == ["select.salon"]
    cascade.evaluer(cascade_hiver(), MesureSurplus(1400, 0, True, ""), True, r, t + timedelta(minutes=9))
    assert cascade.actifs == ["switch.cumulus"]


def test_deficit_coupe_le_moins_prioritaire_meme_active_en_premier():
    r = reglages_solaire(**R_SAUT)
    # Entrée (rang 3) activée avant Salon (rang 2) : en déficit, Entrée part d'abord
    cascade = Cascade(actifs=["select.entree", "select.salon"])
    d = MesureSurplus(0, 500, True, "soutirage 500 W")
    cascade.evaluer(cascade_hiver(), d, True, r, T0)
    cascade.evaluer(cascade_hiver(), d, True, r, T0 + timedelta(minutes=1))
    assert cascade.actifs == ["select.salon"]


def test_cumulus_satisfait_ne_compte_plus_pour_le_retour():
    """Cumulus chaud : relais fermé mais 0 W ; il ne bloque pas la cascade."""
    r = reglages_solaire(**R_SAUT)
    eq = cascade_hiver()
    cascade = Cascade(actifs=["switch.cumulus"], actif_depuis={"switch.cumulus": T0})
    m = MesureSurplus(2000, 0, True, "")
    eq[0].puissance_reelle_w = 2450.0  # il a chauffé…
    cascade.evaluer(eq, MesureSurplus(0, 0, True, ""), True, r, T0 - timedelta(minutes=1))
    eq[0].puissance_reelle_w = 15.0  # … puis moins de 10 % de 2500 W : eau chaude
    cascade.evaluer(eq, m, True, r, T0)
    evts = cascade.evaluer(eq, m, True, r, T0 + timedelta(minutes=5))
    assert "switch.cumulus" in cascade.satisfaits and any("Cumulus satisfait" in e for e in evts)
    assert cascade.actifs == ["switch.cumulus", "select.salon"]
    # Il rechauffe : il redevient « non satisfait »
    eq[0].puissance_reelle_w = 2400.0
    cascade.evaluer(eq, MesureSurplus(0, 0, True, ""), True, r, T0 + timedelta(minutes=6))
    assert "switch.cumulus" not in cascade.satisfaits


# --- 0.13.1 : surplus lissé et batterie tampon ----------------------------------------

from logique.solaire import LissageSurplus  # noqa: E402


def test_lissage_un_nuage_d_une_minute_ne_compte_pas():
    """Relevés du 22/12 : 3 800 W de surplus, une minute à 1 000 W de déficit, puis 3 800 W."""
    l = LissageSurplus()
    m = lambda s, d=0.0: MesureSurplus(s, d, True, "x")  # noqa: E731
    l.lisser(m(3800), T0, 3)
    l.lisser(m(3800), T0 + timedelta(minutes=2), 3)
    nuage = l.lisser(m(0, 1000), T0 + timedelta(minutes=3), 3)
    assert nuage.deficit_w == 0 and nuage.surplus_w == 3800  # moyenne : toujours positive
    apres = l.lisser(m(3800), T0 + timedelta(minutes=4), 3)
    # 2 min à 3800 W et 1 min à −1000 W : solde ≈ 2200 W
    assert apres.surplus_w == pytest.approx(2200, abs=1) and "moyenne 3 min" in apres.detail
    l.vider()
    assert l.lisser(m(500), T0 + timedelta(minutes=5), 3).surplus_w == 500
    assert l.lisser(m(500), T0, 0).surplus_w == 500  # 0 : instantané


def test_batterie_tampon_absorbe_un_nuage_puis_coupe_si_ca_dure():
    r = reglages_solaire(**R_SAUT, tampon_soc=85, tampon_max_w=1500, tampon_duree_min=15)
    cascade = Cascade(actifs=["switch.cumulus"], actif_depuis={"switch.cumulus": T0})
    nuage = MesureSurplus(0, 1200, True, "déficit 1200 W", 89)
    evts = cascade.evaluer(cascade_hiver(), nuage, True, r, T0)
    assert any("pris sur la batterie (89 %)" in e for e in evts)
    cascade.evaluer(cascade_hiver(), nuage, True, r, T0 + timedelta(minutes=10))
    assert cascade.actifs == ["switch.cumulus"]  # le nuage est absorbé
    # Au-delà de 15 min, la coupure normale reprend (délai de désactivation 1 min)
    cascade.evaluer(cascade_hiver(), nuage, True, r, T0 + timedelta(minutes=16))
    cascade.evaluer(cascade_hiver(), nuage, True, r, T0 + timedelta(minutes=17))
    assert cascade.actifs == []


def test_batterie_tampon_inactive_sous_le_seuil_ou_au_dela_de_la_puissance():
    r = reglages_solaire(**R_SAUT, tampon_soc=85, tampon_max_w=1500)
    for mesure in (MesureSurplus(0, 1200, True, "", 80), MesureSurplus(0, 2000, True, "", 95)):
        cascade = Cascade(actifs=["switch.cumulus"], actif_depuis={"switch.cumulus": T0})
        cascade.evaluer(cascade_hiver(), mesure, True, r, T0)
        cascade.evaluer(cascade_hiver(), mesure, True, r, T0 + timedelta(minutes=1))
        assert cascade.actifs == []
    # Tampon désactivé (0 %) : coupure comme avant
    r0 = reglages_solaire(**R_SAUT, tampon_soc=0)
    cascade = Cascade(actifs=["switch.cumulus"])
    m = MesureSurplus(0, 800, True, "", 99)
    cascade.evaluer(cascade_hiver(), m, True, r0, T0)
    cascade.evaluer(cascade_hiver(), m, True, r0, T0 + timedelta(minutes=1))
    assert cascade.actifs == []



# --- 0.13.3 : activation sans effet, charge de la batterie depuis le réseau --------------

def test_activation_sans_effet_libere_la_place_et_ecarte_une_heure():
    """Relevés du 22/12 : radiateur « activé » mais 0 W (consigne restée à 7 °C)."""
    r = reglages_solaire(**R_SAUT)
    eq = cascade_hiver()
    eq[1].puissance_reelle_w = 0.0
    cascade = Cascade(actifs=["select.salon"], actif_depuis={"select.salon": T0})
    m = MesureSurplus(1000, 0, True, "")
    cascade.evaluer(eq, m, True, r, T0)
    evts = cascade.evaluer(eq, m, True, r, T0 + timedelta(minutes=5))
    assert cascade.actifs == [] and "select.salon" not in cascade.satisfaits
    assert any("Radiateur salon activé sans effet" in e and "écarté 60 min" in e for e in evts)
    # Écarté : même avec un gros surplus il ne revient pas avant une heure (l'entrée passe)
    gros = MesureSurplus(2000, 0, True, "")
    cascade.evaluer(eq, gros, True, r, T0 + timedelta(minutes=20))
    cascade.evaluer(eq, gros, True, r, T0 + timedelta(minutes=21))
    assert cascade.actifs == ["select.entree"]


def test_la_charge_de_la_batterie_depuis_le_reseau_n_est_pas_du_surplus():
    """22/12 à 22 h 10 : heures creuses, production 0 W, chargeur 2 263 W depuis le réseau."""
    r = reglages_solaire(source="estimation", facteur_production=0.95)
    nuit = mesurer_surplus(r, None, 0.0, 3164.0, 2263.0, 63.0)
    assert nuit.surplus_w == 0 and nuit.deficit_w == pytest.approx(3164)
    assert "dont 0 W solaire" in nuit.detail
    # Le jour, la charge solaire compte toujours (bornée par la production)
    jour = mesurer_surplus(r, None, 4806.0, 620.0, 2605.0, 88.0)
    assert jour.surplus_w == pytest.approx(4806 * 0.95 - 620)
    faible = mesurer_surplus(r, None, 1000.0, 2000.0, 1500.0, 88.0)
    assert faible.surplus_w == pytest.approx(950)


def test_consigne_fixe_pendant_le_surplus():
    """0.13.3 : radiateur dédié au surplus (planning à 7 °C) : 22 °C imposés pendant le surplus."""
    config = config_test()
    poele = config.chauffages["climate.poele_salon"]
    poele.solaire.participe = True
    poele.solaire.mode_consigne = "fixe"
    poele.solaire.consigne_surplus = 22
    poele.solaire.bonus = 0
    instant = LUNDI + timedelta(hours=7)  # plage 20 °C
    decision = decider(config, poele, GestionnaireModes().etat(instant), "winter", instant, bonus_solaire=True)
    assert decision.consigne == 22 and "surplus solaire : consigne 22 °C" in decision.raison
    # Jamais en dessous du planning
    poele.solaire.consigne_surplus = 18
    decision = decider(config, poele, GestionnaireModes().etat(instant), "winter", instant, bonus_solaire=True)
    assert decision.consigne == 20
    # Sans activation par la cascade : planning normal
    assert decider(config, poele, GestionnaireModes().etat(instant), "winter", instant).consigne == 20
