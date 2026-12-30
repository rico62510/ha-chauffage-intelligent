"""Tests du simulateur de coût (0.23.0)."""
from datetime import datetime, timedelta

import pytest

from logique.bilan import Piece, ReglagesBilan
from logique.simulation import simuler

H = 0.2  # kWh par degré-heure (200 W/°C)
PRIX = 0.2  # €/kWh d'électricité
DEBUT = datetime(2026, 12, 14, 0, 0)


def reglages(zones=None):
    return ReglagesBilan(surface_m2=100, pieces=[
        Piece("salon", "Salon", 60, ["climate.salon"]), Piece("bureau", "Bureau", 40, ["climate.bureau"]),
    ], zones_combustible=zones or {})


def heure(t, t_ext=5.0, t_int=20.0, consigne=20.0, pellets=False):
    """Une heure où la chaleur suit exactement H × (int − ext), partagée selon la surface.

    ``pellets`` : la chaleur du salon vient du poêle (stock « pellets », 4,8 kWh par kg
    de chaleur, 0,40 € le kg) au lieu de l'électricité.
    """
    chaleur = H * (t_int - t_ext)
    lignes, stocks = {}, {}
    for e, part in (("climate.salon", 0.6), ("climate.bureau", 0.4)):
        c = chaleur * part
        elec = 0.0 if (pellets and e == "climate.salon") else c
        lignes[e] = [t_int, consigne, consigne, elec, 0.0, elec, elec, 30.0, 0.0, 0.0, elec * PRIX, 30.0]
    if pellets:
        c = chaleur * 0.6
        stocks["pellets"] = [c / 4.8, c, c]
    return {"h": t.isoformat(), "min": 60, "t_ext": t_ext, "mode": "present", "stocks": stocks,
            "pieces_t": {"salon": t_int, "bureau": t_int}, "pieces": lignes}


def semaine(**k):
    return [heure(DEBUT + timedelta(hours=n), **k) for n in range(24 * 7)]


def test_baisse_d_un_degre_toute_la_maison():
    r = simuler(semaine(), reglages(), -1.0, prix_stocks={})
    assert r["possible"]
    assert r["deperdition_w_par_c"] == 200 and r["source_deperdition"] == "periode"
    # 1 °C de moins pendant 168 h : H × 168 kWh de chaleur en moins, payés à 0,20 €
    assert r["simule"]["chaleur_kwh"] == pytest.approx(-H * 168)
    assert r["simule"]["eur"] == pytest.approx(-H * 168 * PRIX)
    assert r["reel"]["eur"] == pytest.approx(H * 15 * 168 * PRIX)
    assert r["pct"] == pytest.approx(-100 / 15, abs=0.1)
    assert {p["id"] for p in r["pieces"]} == {"salon", "bureau"}


def test_une_seule_piece_et_hausse():
    r = simuler(semaine(), reglages(), 0.5, piece="bureau")
    assert r["simule"]["chaleur_kwh"] == pytest.approx(H * 0.4 * 0.5 * 168)
    assert [p["id"] for p in r["pieces"]] == ["bureau"]


def test_piece_deja_plus_fraiche_ou_plus_chaude():
    # Pièce à 18 °C pour une consigne de 20 °C : baisser à 19 °C ne change rien
    r = simuler(semaine(t_int=18.0), reglages(), -1.0)
    assert r["simule"]["chaleur_kwh"] == pytest.approx(0.0)
    # Pièce à 18 °C : monter la consigne ne sert à rien (le chauffage n'y arrivait pas)
    r = simuler(semaine(t_int=18.0), reglages(), 1.0)
    assert r["simule"]["chaleur_kwh"] == pytest.approx(0.0)
    # Pièce à 22 °C alors qu'elle chauffait (dépassement du poêle) : elle suit le décalage
    r = simuler(semaine(t_int=22.0), reglages(), -1.0)
    assert r["simule"]["chaleur_kwh"] < 0


def test_chauffage_arrete_n_economise_rien():
    heures = semaine(consigne=None)
    r = simuler(heures, reglages(), -2.0)
    assert r["simule"]["chaleur_kwh"] == pytest.approx(0.0) and r["heures_touchees"] == 0


def test_combustible_en_kg_et_en_euros():
    r = simuler(semaine(pellets=True), reglages({"pellets": ["climate.salon"]}), -1.0, piece="salon",
                prix_stocks={"pellets": 0.40})
    kwh = -H * 0.6 * 168
    assert r["simule"]["chaleur_kwh"] == pytest.approx(kwh)
    assert r["simule"]["stocks"]["pellets"]["quantite"] == pytest.approx(kwh / 4.8, rel=1e-3)
    assert r["simule"]["eur"] == pytest.approx(kwh / 4.8 * 0.40, rel=1e-3)
    assert r["simule"]["achat_elec_kwh"] == pytest.approx(0.0)


def test_deperdition_apprise_prioritaire_et_donnees_insuffisantes():
    r = simuler(semaine(), reglages(), -1.0, h_appris=0.1)
    assert r["deperdition_w_par_c"] == 100 and r["source_deperdition"] == "apprentissage"
    r = simuler(semaine()[:1], reglages(), -1.0)
    assert not r["possible"]
    assert not simuler(semaine(), reglages(), -1.0, piece="inconnue")["possible"]


def test_plafond_des_economies_par_jour():
    # Chauffage presque à l'arrêt (0,1 kWh par jour) : une baisse ne peut pas économiser plus
    heures = semaine()
    for h in heures:
        for v in h["pieces"].values():
            v[3] = v[6] = 0.1 / 24
            v[5] = 0.1 / 24
            v[10] = v[5] * PRIX
    r = simuler(heures, reglages(), -1.0, h_appris=H)
    assert r["simule"]["chaleur_kwh"] == pytest.approx(-0.1 * 2 * 7)


def test_pieces_jamais_chauffees_ne_portent_pas_de_deperditions():
    # Le bureau n'a jamais chauffé : toute la baisse porte sur le salon, seul à compenser les pertes
    heures = semaine()
    for h in heures:
        v = h["pieces"]["climate.bureau"]
        v[3] = v[5] = v[6] = v[10] = 0.0
    r = simuler(heures, reglages(), -1.0, h_appris=H)
    assert r["simule"]["chaleur_kwh"] == pytest.approx(-H * 168)
    assert [p["id"] for p in r["pieces"]] == ["salon"]


def test_la_consigne_la_plus_haute_de_la_piece_mene():
    # Au salon, un radiateur d'appoint réglé à 16 °C à côté du chauffage principal à 20 °C :
    # la pièce suit 20 °C, la baisse s'applique entièrement
    regl = ReglagesBilan(surface_m2=100, pieces=[
        Piece("salon", "Salon", 60, ["climate.salon", "climate.appoint"]), Piece("bureau", "Bureau", 40, ["climate.bureau"]),
    ])
    heures = semaine()
    for h in heures:
        h["pieces"]["climate.appoint"] = [20.0, 16.0, 16.0, 0.01, 0.0, 0.01, 0.01, 1.0, 0.0, 0.0, 0.002, 1.0]
    r = simuler(heures, regl, -1.0, h_appris=H)
    assert r["simule"]["chaleur_kwh"] == pytest.approx(-H * 168)
    salon = next(p for p in r["pieces"] if p["id"] == "salon")
    assert salon["chaleur_kwh"] == pytest.approx(-H * 0.6 * 168)


def test_ecart_interieur():
    from logique.simulation import ecart_interieur
    assert ecart_interieur(20.0, 20.0, -1.0) == -1.0  # tenue à la consigne : suit
    assert ecart_interieur(20.3, 20.0, 1.0) == 1.0
    assert ecart_interieur(18.0, 20.0, 1.0) == 0.0  # n'atteignait pas sa consigne : monter ne sert à rien
    assert ecart_interieur(18.0, 20.0, -3.0) == pytest.approx(-1.0)  # 17 °C : 1 °C sous la pièce
    assert ecart_interieur(22.0, 20.0, -1.0) == 0.0  # chauffée par ailleurs : baisser ne change rien
    assert ecart_interieur(21.0, 19.0, -1.0, chauffe=True) == -1.0  # dépassement du poêle : suit
    assert ecart_interieur(22.0, 20.0, 3.0) == pytest.approx(1.0)
