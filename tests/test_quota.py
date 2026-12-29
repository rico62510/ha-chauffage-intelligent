"""Tests du chauffe-eau : durée quotidienne, indicateur d'eau, rattrapage décalé en HC, cycles."""
from datetime import datetime, timedelta

from logique.quota import (
    CompteurQuotidien,
    ReglagesDureeQuotidienne,
    commande_cycles,
    debut_journee,
    eau_chaude_indicateur,
    eligible_cascade,
    rattrapage_hc,
)

JOUR = datetime(2026, 12, 21, 6, 0)  # début de journée de comptage


def reglages(**valeurs):
    return ReglagesDureeQuotidienne(chauffe_eau=True, duree_h=2.5, **valeurs)


def test_debut_de_journee():
    assert debut_journee(JOUR + timedelta(hours=3), "06:00") == JOUR
    assert debut_journee(JOUR - timedelta(minutes=1), "06:00") == JOUR - timedelta(days=1)


def test_compte_le_temps_en_marche():
    r = reglages()
    c = CompteurQuotidien()
    c.mettre_a_jour(r, JOUR + timedelta(hours=10), en_marche=True)
    c.mettre_a_jour(r, JOUR + timedelta(hours=11), en_marche=False)  # 1 h comptée
    c.mettre_a_jour(r, JOUR + timedelta(hours=11, minutes=5), en_marche=False)
    assert c.heures() == 1.0
    assert not c.atteint(r)
    assert eligible_cascade(r, c)


def test_plafond_et_rattrapage_hc():
    r = reglages()
    c = CompteurQuotidien()
    c.mettre_a_jour(r, JOUR + timedelta(hours=9), en_marche=True)
    c.mettre_a_jour(r, JOUR + timedelta(hours=10), en_marche=False)  # 1 h de solaire
    assert rattrapage_hc(r, c, heures_creuses=True)  # il manque 1,5 h
    assert not rattrapage_hc(r, c, heures_creuses=False)
    assert c.restant_s(r) == 1.5 * 3600
    c.mettre_a_jour(r, JOUR + timedelta(hours=16), en_marche=True)
    c.mettre_a_jour(r, JOUR + timedelta(hours=17, minutes=30), en_marche=True)
    assert c.atteint(r)
    assert not rattrapage_hc(r, c, heures_creuses=True)
    assert not eligible_cascade(r, c)
    assert eligible_cascade(reglages(plafonner_solaire=False), c)


def test_rattrapage_decale_apres_le_debut_des_hc():
    r = reglages(decalage_hc_min=90)
    c = CompteurQuotidien()
    debut_hc = JOUR + timedelta(hours=16)  # 22h00
    assert not rattrapage_hc(r, c, True, debut_hc + timedelta(minutes=89), debut_hc)
    assert rattrapage_hc(r, c, True, debut_hc + timedelta(minutes=90), debut_hc)
    assert rattrapage_hc(r, c, True)  # début des HC inconnu : pas d'attente


def test_nouvelle_journee_remet_a_zero():
    r = reglages()
    c = CompteurQuotidien()
    c.mettre_a_jour(r, JOUR + timedelta(hours=20), en_marche=True)
    c.mettre_a_jour(r, JOUR + timedelta(hours=22), en_marche=True)
    assert c.heures() == 2.0
    evenements = c.mettre_a_jour(r, JOUR + timedelta(days=1, minutes=30), en_marche=True)
    assert c.debut == JOUR + timedelta(days=1)
    assert c.heures() == 0.5
    assert "Nouvelle journée" in evenements[0]


def test_indicateur_contact_sec():
    r = reglages(indicateur="binary_sensor.thermostat_cumulus", indicateur_eau_chaude="off")
    c = CompteurQuotidien()
    assert not c.evaluer_eau(r, "on") and not c.eau_chaude
    assert c.evaluer_eau(r, "off") and c.eau_chaude  # « off » = eau chaude pour ce contact
    assert c.atteint(r) and not rattrapage_hc(r, c, True) and not eligible_cascade(reglages(plafonner_solaire=False), c)
    assert c.evaluer_eau(r, "unavailable") == [] and c.eau_chaude  # indisponible : état conservé


def test_indicateur_sonde_avec_hysteresis():
    r = reglages(indicateur="sensor.temperature_ballon", temperature_max=60, hysteresis=5)
    assert eau_chaude_indicateur(r, "60", False)
    assert eau_chaude_indicateur(r, "57", True)  # entre 55 et 60 : on garde « chaude »
    assert not eau_chaude_indicateur(r, "57", False)
    assert not eau_chaude_indicateur(r, "55", True)
    assert not eau_chaude_indicateur(reglages(), "70", False)  # pas d'indicateur


def test_cycles_minimaux_thermodynamique():
    r = reglages(type_chauffe_eau="thermodynamique", marche_min_min=30, arret_min_min=15)
    t = JOUR + timedelta(hours=8)
    assert commande_cycles(r, False, True, t, t + timedelta(minutes=10)) == (True, t + timedelta(minutes=30))
    assert commande_cycles(r, False, True, t, t + timedelta(minutes=30)) == (False, None)
    assert commande_cycles(r, True, False, t, t + timedelta(minutes=5)) == (False, t + timedelta(minutes=15))
    assert commande_cycles(r, False, True, t, t + timedelta(minutes=1), force=True) == (False, None)


def test_persistance_et_reprise_ancienne_config():
    r = ReglagesDureeQuotidienne.depuis_dict({"duree_h": 2.5, "entite_chauffe": "binary_sensor.rte_tempo_heures_creuses"})
    assert r.chauffe_eau and r.indicateur == "" and r.type_chauffe_eau == "electrique"
    assert ReglagesDureeQuotidienne.depuis_dict(r.vers_dict()) == r
    c = CompteurQuotidien()
    c.mettre_a_jour(r, JOUR + timedelta(hours=1), en_marche=True)
    c.mettre_a_jour(r, JOUR + timedelta(hours=1, minutes=30), en_marche=True)
    relu = CompteurQuotidien.depuis_dict(c.vers_dict())
    assert relu.heures() == 0.5 and relu.debut == c.debut
    relu.mettre_a_jour(r, JOUR + timedelta(hours=3), en_marche=True)
    assert relu.heures() == 0.5  # temps d'arrêt de Home Assistant non compté


def test_inactif_si_duree_nulle():
    r = ReglagesDureeQuotidienne()
    c = CompteurQuotidien()
    assert not r.actif
    assert not rattrapage_hc(r, c, heures_creuses=True)
    assert eligible_cascade(r, c)


def test_comptage_exact_meme_avec_une_mise_a_jour_en_retard():
    r = reglages()
    c = CompteurQuotidien()
    c.mettre_a_jour(r, JOUR + timedelta(hours=3), en_marche=False)
    c.mettre_a_jour(r, JOUR + timedelta(hours=5), en_marche=True, depuis=JOUR + timedelta(hours=4))
    assert c.heures() == 1.0
    c.mettre_a_jour(r, JOUR + timedelta(hours=7), en_marche=False, depuis=JOUR + timedelta(hours=6))
    assert c.heures() == 2.0
