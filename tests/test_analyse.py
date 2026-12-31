"""Tests de l'analyse énergétique (0.16.0)."""
from datetime import datetime, timedelta

import pytest

from logique.analyse import (
    agreger,
    analyser,
    decomposer,
    deperditions,
    estimer_fenetre,
    heures_entre,
    periode_reference,
    regrouper_evenements,
    serie_evenement,
)
from logique.bilan import Piece, ReglagesBilan

REGLAGES = ReglagesBilan(surface_m2=100, pieces=[
    Piece("salon", "Salon", 60, ["climate.salon"]), Piece("bureau", "Bureau", 40, ["climate.bureau"]),
])
H = 0.2  # kWh par degré-heure (200 W/°C)


def heure(t, t_ext, t_int=20.0, manuel=0.0, consigne=20.0, prevue=20.0, solaire=0.0, prix=0.2, pellets=0.0, mode="present"):
    """Une heure du bilan où la chaleur suit exactement le modèle H × (int − ext)."""
    chaleur = H * (t_int - t_ext)
    elec = chaleur - pellets
    ligne = [t_int, prevue, consigne, elec / 2, solaire / 2, (elec - solaire) / 2, elec / 2, 30.0, 0.0, manuel, (elec - solaire) / 2 * prix]
    return {
        "h": t.isoformat(), "min": 60, "t_ext": t_ext, "mode": mode, "tempo": "bleu", "hc_min": 0,
        "stocks": {"pellets": [pellets / 4.8, pellets, pellets]} if pellets else {},
        "pieces_t": {"salon": t_int, "bureau": t_int},
        "pieces": {"climate.salon": list(ligne), "climate.bureau": list(ligne)},
    }


def semaine(debut, t_ext, **k):
    return [heure(debut + timedelta(hours=n), t_ext, **k) for n in range(24 * 7)]


DEBUT = datetime(2026, 12, 14, 0, 0)


def test_selection_et_reference():
    heures = semaine(DEBUT, 5.0)
    assert len(heures_entre(heures, DEBUT + timedelta(days=1), DEBUT + timedelta(days=2))) == 24
    a, b = periode_reference(DEBUT + timedelta(days=7), DEBUT + timedelta(days=14), "precedente")
    assert (a, b) == (DEBUT, DEBUT + timedelta(days=7))
    assert periode_reference(DEBUT, DEBUT + timedelta(days=7), "annee")[0].year == 2025


def test_agreger_totaux_dju_et_jours():
    t = agreger(semaine(DEBUT, 8.0, pellets=1.0), REGLAGES)
    assert t["chaleur_kwh"] == pytest.approx(H * 12 * 168)
    assert t["combustibles_kwh"] == pytest.approx(168)
    assert t["dju"] == pytest.approx(70)
    assert t["kwh_par_dju"] == pytest.approx(H * 12 * 168 / 70, rel=1e-3)
    assert len(t["jours"]) == 7 and t["jours"][0]["dju"] == 10.0


def test_ecart_explique_par_le_climat():
    """Une semaine plus froide de 3 °C : tout l'écart est climatique, reste nul."""
    b = agreger(semaine(DEBUT, 8.0), REGLAGES)
    a = agreger(semaine(DEBUT + timedelta(days=7), 5.0), REGLAGES)
    d = decomposer(a, b, 0.0, 0.0)
    effets = {e["cause"]: e["kwh"] for e in d["effets"]}
    assert d["deperdition_w_par_c"] == 200
    assert effets["climat"] == pytest.approx(H * 3 * 168, rel=1e-3)
    assert abs(effets["reste"]) < 0.01 and abs(effets["planning"]) < 0.01


def test_reglage_manuel_et_interieur():
    """Consigne montée à 22 °C à la main 2 h par jour : effet « manuel », reste nul."""
    b = semaine(DEBUT, 6.0)
    a = []
    for n in range(24 * 7):
        t = DEBUT + timedelta(days=7, hours=n)
        if t.hour in (18, 19):
            a.append(heure(t, 6.0, t_int=22.0, manuel=60.0, consigne=22.0, prevue=20.0))
        else:
            a.append(heure(t, 6.0))
    d = decomposer(agreger(a, REGLAGES), agreger(b, REGLAGES), 0.0, 0.0)
    effets = {e["cause"]: e["kwh"] for e in d["effets"]}
    assert effets["manuel"] == pytest.approx(H * 2 * 14, rel=1e-3)
    assert abs(effets["planning"]) < 0.01 and abs(effets["reste"]) < 0.01


def test_pourquoi_classe_et_solaire():
    b = semaine(DEBUT, 8.0)
    a = semaine(DEBUT + timedelta(days=7), 4.0, solaire=0.5)
    r = analyser(a, b, a, [], [], {}, REGLAGES)
    pourquoi = r["pourquoi"]
    assert pourquoi[0]["cause"] == "climat" and "Plus froid" in pourquoi[0]["texte"]
    assert any(p["cause"] == "reste" and "rien à signaler" in p["texte"] for p in pourquoi)
    assert any(p["cause"] == "solaire" for p in pourquoi)
    assert r["deperditions"]["jours"] == 7 and r["deperditions"]["w_par_c"] == 200
    assert r["deperditions"]["w_par_c_m2"] == 2.0


def test_reference_vide():
    r = analyser(semaine(DEBUT, 5.0), [], [], [], [], {}, REGLAGES)
    assert r["decomposition"]["possible"] is False
    assert r["pourquoi"][0]["cause"] == "aucune"


def test_fenetre_estimee_et_regroupee():
    """Radiateur à 200 W avant, 1500 W pendant l'ouverture et l'heure suivante."""
    t0 = datetime(2026, 12, 22, 14, 0)
    lignes = []
    for m in range(0, 240, 5):
        t = t0 + timedelta(minutes=m)
        w = 1500 if 60 <= m < 60 + 25 + 60 else 200
        lignes.append([t.isoformat(), 19.0, 20.0, w, 1 if 60 <= m < 85 else 0, "planning"])
    detail = {"climate.salon": lignes, "piece|salon": [[l[0], l[1], None, None, 0, None] for l in lignes]}
    ev = {"type": "fenetre", "piece": "climate.salon", "debut": (t0 + timedelta(minutes=60)).isoformat(),
          "fin": (t0 + timedelta(minutes=85)).isoformat(), "minutes": 25}
    kwh = estimer_fenetre(ev, detail)
    assert kwh == pytest.approx(1.3 * 85 / 60, rel=0.05)
    groupes = regrouper_evenements([ev, {"type": "mode", "debut": t0.isoformat(), "de": "present", "vers": "absent"}], REGLAGES, detail)
    fen = next(g for g in groupes if g["type"] == "fenetre")
    assert fen["piece_nom"] == "Salon" and fen["kwh"] == kwh
    serie = serie_evenement(fen, detail, [], REGLAGES)
    assert serie["piece"] and serie["chauffages"]["climate.salon"]
    assert estimer_fenetre({**ev, "piece": "climate.poele"}, detail) is None


def test_deperditions_sans_ecart_de_temperature():
    assert deperditions(semaine(DEBUT, 25.0), REGLAGES, 100)["jours"] == 0


def test_deperditions_maison_qui_refroidit_la_nuit():
    """Poêle éteint la nuit (aucune chaleur de 0 h à 6 h) : la journée entière donne H."""
    heures = []
    for n in range(24 * 3):
        t = DEBUT + timedelta(hours=n)
        hh = heure(t, 5.0)
        facteur = 0.0 if t.hour < 6 else 24 / 18  # même énergie, concentrée de 6 h à 24 h
        for v in hh["pieces"].values():
            v[6] *= facteur
        heures.append(hh)
    dep = deperditions(heures, REGLAGES, 100)
    assert dep["jours"] == 3 and dep["w_par_c"] == 200


# --- 0.16.1 : apports gratuits, auxiliaires, répartition, fiabilité ---------------------

from logique.analyse import repartition  # noqa: E402


def test_apports_internes_expliquent_l_ecart():
    """Électroménager en plus : moins de chauffe, attribuée aux apports gratuits (reste nul)."""
    b = semaine(DEBUT, 6.0)
    a = semaine(DEBUT + timedelta(days=7), 6.0)
    for h in b:
        h["electromenager_kwh"] = 0.25
    for h in a:
        h["electromenager_kwh"] = 0.5
        # la chauffe baisse d'autant que l'électroménager restitué en plus (0,25 × 0,8)
        for v in h["pieces"].values():
            v[6] -= 0.1
    reglages = ReglagesBilan(surface_m2=100, pieces=REGLAGES.pieces, part_electromenager=0.8)
    r = analyser(a, b, a, [], [], {}, reglages)
    effets = {e["cause"]: e["kwh"] for e in r["decomposition"]["effets"]}
    assert effets["gratuits"] == pytest.approx(-0.2 * 168, rel=1e-3)
    assert abs(effets["reste"]) < 0.05
    assert any(p["cause"] == "gratuits" for p in r["pourquoi"])


def test_cout_des_combustibles_et_reference_29_fevrier():
    h = heure(DEBUT, 5.0, pellets=4.8)  # 1 kg
    t = agreger([h], REGLAGES, prix_stocks={"pellets": 0.45})
    assert t["eur_combustibles"] == pytest.approx(0.45) and t["eur_total"] == pytest.approx(t["eur_elec"] + 0.45, abs=0.01)
    a, b = periode_reference(datetime(2028, 2, 29), datetime(2028, 3, 7), "annee")
    assert a == datetime(2027, 2, 28)


def test_auxiliaire_compte_en_chaleur_et_euros():
    h = heure(DEBUT, 5.0)
    h["aux"] = {"sensor.poele_energie": [0.05, 0.01]}
    t = agreger([h], REGLAGES)
    assert t["aux_kwh"] == pytest.approx(0.05)
    assert t["chaleur_kwh"] == pytest.approx(H * 15 + 0.05)
    assert t["eur_elec"] == pytest.approx(H * 15 / 2 * 0.2 * 2 + 0.01)


def test_deperditions_fiables_apres_dix_jours_et_soleil_appris():
    heures = []
    for n in range(24 * 17):
        t = DEBUT + timedelta(hours=n)
        ensoleille = n // 24 >= 11  # 11 jours couverts, puis 6 ensoleillés
        pv = 1.0 if ensoleille and 11 <= t.hour < 14 else 0.0
        hh = heure(t, 5.0)
        hh["pv_kwh"] = pv
        for v in hh["pieces"].values():
            v[6] -= 0.3 * pv / 2  # 0,3 kWh de chaleur gratuite par kWh produit
        heures.append(hh)
    dep = deperditions(heures, REGLAGES, 100)
    assert dep["statut"] == "fiable" and dep["jours"] == 11
    assert dep["soleil_kwh_par_kwh"] == pytest.approx(0.3, abs=0.01) and dep["jours_soleil"] == 6
    assert deperditions(heures[:24 * 5], REGLAGES, 100)["statut"] == "apprentissage"


def test_repartition_par_piece_et_poele_partage():
    reglages = ReglagesBilan(surface_m2=100, pieces=[
        Piece("salon", "Salon", 60, ["climate.salon", "climate.poele_salon"]),
        Piece("bureau", "Bureau", 40, ["climate.bureau", "climate.poele_bureau"]),
    ], zones_combustible={"pellets": ["climate.poele_salon", "climate.poele_bureau"]},
        auxiliaires=[{"entite": "sensor.prise_poele", "chauffage": "climate.poele_salon"}])
    h = heure(DEBUT, 5.0, pellets=3.0)  # 3 kWh de chaleur du poêle
    ligne_vide = [None, None, None, 0, 0, 0, 0, 0, 0, 0, 0, 0]
    h["pieces"]["climate.poele_salon"] = ligne_vide[:-1] + [45.0]
    h["pieces"]["climate.poele_bureau"] = ligne_vide[:-1] + [15.0]
    h["aux"] = {"sensor.prise_poele": [0.1, 0.02]}
    r = repartition([h], reglages)
    salon = next(p for p in r["pieces"] if p["id"] == "salon")
    bureau = next(p for p in r["pieces"] if p["id"] == "bureau")
    elec = (H * 15 - 3.0) / 2
    part = 60 * 45 / (60 * 45 + 40 * 15)  # surface × minutes de demande
    assert salon["kwh"] == pytest.approx(elec + 3.0 * part + 0.1, abs=0.01)
    assert bureau["kwh"] == pytest.approx(elec + 3.0 * (1 - part), abs=0.01)
    # sans capteur de demande : au prorata des surfaces
    for z in ("climate.poele_salon", "climate.poele_bureau"):
        h["pieces"][z][-1] = 0.0
    r = repartition([h], reglages)
    assert next(p for p in r["pieces"] if p["id"] == "bureau")["kwh"] == pytest.approx(elec + 3.0 * 0.4, abs=0.01)
    assert salon["pct"] + bureau["pct"] == pytest.approx(100, abs=0.2)
    assert r["kwh_m2"] == pytest.approx(r["total_kwh"] / 100, abs=0.01)
    assert r["kwh_m2_jour"] == pytest.approx(r["total_kwh"] / 100 * 24, rel=0.01)  # une heure = 1/24 de jour


def test_ouverture_vue_par_deux_chauffages_regroupee():
    """0.16.3 : la porte d'entrée rattachée à l'entrée et au couloir = un seul événement ;
    radiateurs à l'arrêt : surcroît non chiffré (et non 0 kWh)."""
    reglages = ReglagesBilan(pieces=[Piece("entree", "Entrée", 5, ["climate.entree"]),
                                     Piece("couloir", "Couloir", 8, ["climate.couloir"])])
    t0 = datetime(2026, 12, 25, 12, 0)
    lignes = [[(t0 + timedelta(minutes=m)).isoformat(), 18.5, None, 0, 0, "arret"] for m in range(0, 180, 5)]
    detail = {"climate.entree": lignes, "climate.couloir": lignes}
    base = {"type": "fenetre", "debut": (t0 + timedelta(minutes=60)).isoformat(),
            "fin": (t0 + timedelta(minutes=62)).isoformat(), "minutes": 2, "capteurs": ["binary_sensor.porte"]}
    groupes = regrouper_evenements([{**base, "piece": "climate.entree"}, {**base, "piece": "climate.couloir"}], reglages, detail)
    assert len(groupes) == 1
    g = groupes[0]
    assert g["piece_nom"] == "Entrée, Couloir" and g["chauffages"] == ["climate.entree", "climate.couloir"]
    assert g["capteurs"] == ["binary_sensor.porte"] and g["kwh"] == 0.0  # 2 min : négligeable
    longue = {**base, "fin": (t0 + timedelta(minutes=90)).isoformat(), "minutes": 30, "piece": "climate.entree"}
    assert estimer_fenetre(longue, detail) is None  # radiateur à l'arrêt : non chiffré


def test_repere_performance_projection_et_classe():
    """0.24.0 : projection par les degrés-jours, énergie primaire, classe A à G."""
    from logique.analyse import repere_performance
    from logique.bilan import ReglagesBilan, coef_ep_elec_du_jour

    reglages = ReglagesBilan(dju_saison=2300)
    totaux = {"dju": 27.0, "chaleur_kwh": 192.65, "achat_elec_kwh": 7.96, "combustibles_kwh": 211.42}
    r = repere_performance(totaux, 168.0, reglages, "2026-12-31")
    facteur = 2300 / 27 / 168
    assert r["possible"] and r["coef_ep_elec"] == 1.9 and r["coef_ep_elec_auto"]
    assert r["chaleur_kwh_m2"] == pytest.approx(192.65 * facteur, abs=0.1)
    assert r["primaire_kwh_m2"] == pytest.approx((7.96 * 1.9 + 211.42) * facteur, abs=0.1)
    assert r["classe"] == "C"  # ≈ 117 kWh/m²/an
    # le coefficient de l'électricité suit la date, ou la valeur choisie
    assert coef_ep_elec_du_jour("2027-01-01") == 1.7 and coef_ep_elec_du_jour("2025-06-01") == 2.3
    assert repere_performance(totaux, 168.0, reglages, "2027-01-02")["coef_ep_elec"] == 1.7
    assert repere_performance(totaux, 168.0, ReglagesBilan(coef_ep_elec=2.5), "2026-12-31")["coef_ep_elec"] == 2.5
    # bornes : classe A sous le premier seuil, G au-delà du dernier
    assert repere_performance({**totaux, "combustibles_kwh": 0, "achat_elec_kwh": 0}, 168.0, reglages)["classe"] == "A"
    assert repere_performance({**totaux, "combustibles_kwh": 2000}, 168.0, reglages)["classe"] == "G"
    # pas de projection sans surface ni sur une période trop douce
    assert repere_performance(totaux, 0.0, reglages)["raison"] == "surface"
    assert repere_performance({**totaux, "dju": 4.0}, 168.0, reglages)["raison"] == "dju"


def test_reglages_performance_lus_et_bornes():
    from logique.bilan import SEUILS_CLASSES_DEFAUT, ReglagesBilan

    r = ReglagesBilan.depuis_dict({"dju_saison": 1800, "coef_ep_elec": 1.7, "seuils_classes": [50, 90, 150, 230, 330, 450]})
    assert r.dju_saison == 1800 and r.coef_ep_elec == 1.7 and r.seuils_classes == [50, 90, 150, 230, 330, 450]
    assert ReglagesBilan.depuis_dict(r.vers_dict()).seuils_classes == r.seuils_classes
    # grille incohérente (non croissante, incomplète) : grille du DPE
    assert ReglagesBilan.depuis_dict({"seuils_classes": [70, 60, 180, 250, 330, 420]}).seuils_classes == list(SEUILS_CLASSES_DEFAUT)
    assert ReglagesBilan.depuis_dict({"seuils_classes": "x"}).seuils_classes == list(SEUILS_CLASSES_DEFAUT)
    assert ReglagesBilan.depuis_dict({}).dju_saison == 2300
