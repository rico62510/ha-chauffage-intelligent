"""Tests du bilan énergétique (0.14.1) : détail 5 min, heures, jours, événements."""
from datetime import datetime, timedelta

import pytest

from logique.bilan import (
    COLONNES_PIECE_HEURE,
    Bilan,
    ReglagesBilan,
    ReleveeMaison,
    ReleveePiece,
)
from logique.modeles import Configuration

I = {c: n for n, c in enumerate(COLONNES_PIECE_HEURE)}
DEBUT = datetime(2026, 12, 23, 10, 0)


def _piece(**k):
    base = dict(t_int=20.0, consigne_prevue=20.0, consigne=20.0, elec_w=1000.0, chauffe=True)
    base.update(k)
    return ReleveePiece(**base)


def _derouler(bilan, minutes, maison=None, pieces=None, reglages=None, debut=DEBUT):
    reglages = reglages or ReglagesBilan()
    for m in range(minutes + 1):
        t = debut + timedelta(minutes=m)
        p = pieces(t) if callable(pieces) else (pieces or {"salon": _piece()})
        mai = maison(t) if callable(maison) else (maison or ReleveeMaison(t_ext=5.0, mode="present", prix_kwh=0.2))
        bilan.ajouter(t, mai, p, reglages)


def test_heure_kwh_chaleur_euros():
    """1 kW pendant 1 h : 1 kWh acheté, 1 kWh de chaleur, 0,20 €."""
    b = Bilan()
    _derouler(b, 60)
    assert len(b.heures) == 1
    h = b.heures[0]
    salon = h["pieces"]["salon"]
    assert salon[I["elec_kwh"]] == pytest.approx(1.0)
    assert salon[I["achat_kwh"]] == pytest.approx(1.0)
    assert salon[I["chaleur_kwh"]] == pytest.approx(1.0)
    assert salon[I["eur"]] == pytest.approx(0.2)
    assert salon[I["chauffe_min"]] == pytest.approx(60)
    assert h["t_ext"] == 5.0 and h["mode"] == "present" and h["min"] == 60


def test_part_solaire_et_rendement_clim():
    """Activé par la cascade : rien d'acheté ; une clim (×3) fournit 3 kWh de chaleur."""
    b = Bilan()
    _derouler(b, 60, pieces={"bureau": _piece(solaire=True, rendement=3.0)})
    bureau = b.heures[0]["pieces"]["bureau"]
    assert bureau[I["solaire_kwh"]] == pytest.approx(1.0)
    assert bureau[I["achat_kwh"]] == pytest.approx(0.0)
    assert bureau[I["chaleur_kwh"]] == pytest.approx(3.0)
    assert bureau[I["eur"]] == 0


def test_stocks_pellets_convertis_en_kwh():
    """2 kg/h de pellets : 9,6 kWh achetés, 8,35 kWh de chaleur (rendement 0,87)."""
    b = Bilan()
    maison = ReleveeMaison(t_ext=2.0, stocks={"pellets": ("pellets", 2 / 60)})
    _derouler(b, 60, maison=maison, pieces={"salon": _piece(elec_w=None)})
    s = b.heures[0]["stocks"]["pellets"]
    assert s[0] == pytest.approx(2.0, abs=0.04)
    assert s[1] == pytest.approx(9.6, abs=0.2)
    assert s[2] == pytest.approx(9.6 * 0.87, abs=0.2)


def test_detail_cinq_minutes_et_purge():
    """Une ligne par tranche de 5 min et par pièce ; purge après la durée gardée."""
    b = Bilan()
    reglages = ReglagesBilan(detail_jours=1)
    _derouler(b, 30, reglages=reglages)
    lignes = b.detail["salon"]
    assert len(lignes) == 6
    assert lignes[0][0] == DEBUT.isoformat() and lignes[0][1] == 20.0 and lignes[0][3] == 1000
    _derouler(b, 10, reglages=reglages, debut=DEBUT + timedelta(days=1, minutes=10))
    assert all(l[0] >= (DEBUT + timedelta(minutes=20)).isoformat() for l in b.detail["salon"])


def test_fenetre_evenement_et_detail():
    """Fenêtre ouverte 25 min : événement avec températures de début et de fin."""
    def pieces(t):
        ouverte = DEBUT + timedelta(minutes=10) <= t < DEBUT + timedelta(minutes=35)
        return {"chambre": _piece(fenetre=ouverte, t_int=17.4 if ouverte else 20.1)}
    b = Bilan()
    _derouler(b, 60, pieces=pieces)
    ev = [e for e in b.evenements if e["type"] == "fenetre"]
    assert len(ev) == 1
    assert ev[0]["piece"] == "chambre" and ev[0]["minutes"] == 25
    assert ev[0]["t_debut"] == 17.4 and ev[0]["t_fin"] == 20.1
    assert b.heures[0]["pieces"]["chambre"][I["fenetre_min"]] == pytest.approx(25)
    assert any(l[4] == 1 for l in b.detail["chambre"])


def test_reglage_manuel_et_mode():
    """Réglage manuel : consignes prévue et appliquée ; changement de mode : événement."""
    def pieces(t):
        manuel = t >= DEBUT + timedelta(minutes=30)
        return {"salon": _piece(consigne=22.0 if manuel else 20.0, source="manuelle" if manuel else "planning")}
    def maison(t):
        return ReleveeMaison(t_ext=5.0, mode="absent" if t >= DEBUT + timedelta(minutes=45) else "present")
    b = Bilan()
    _derouler(b, 61, pieces=pieces, maison=maison)
    salon = b.heures[0]["pieces"]["salon"]
    assert salon[I["consigne_prevue"]] == 20.0
    assert salon[I["consigne"]] == pytest.approx(21.0, abs=0.05)
    assert salon[I["manuel_min"]] == pytest.approx(30)
    modes = [e for e in b.evenements if e["type"] == "mode"]
    assert modes and modes[0]["de"] == "present" and modes[0]["vers"] == "absent"
    assert "manuelle|salon" in b.en_cours["evenements"]  # toujours en cours


def test_journee_degres_jours_et_relecture():
    """À minuit : bilan du jour (DJU base 18), puis relecture des deux fichiers."""
    b = Bilan()
    debut = datetime(2026, 12, 23, 22, 0)
    _derouler(b, 125, debut=debut)
    assert len(b.jours) == 1
    j = b.jours[0]
    assert j["j"] == "2026-12-23" and j["dju"] == 13.0
    assert j["elec_kwh"] == pytest.approx(2.0, abs=0.02) and j["achat_total_kwh"] == pytest.approx(2.0, abs=0.02)
    assert j["pieces"]["salon"]["eur"] == pytest.approx(0.4, abs=0.01)
    relu = Bilan.depuis_dicts(b.detail_vers_dict(), b.bilan_vers_dict())
    assert relu.heures == b.heures and relu.jours == b.jours and relu.detail == b.detail
    # La reprise continue l'heure en cours sans perte
    _derouler(relu, 60, debut=debut + timedelta(minutes=126))
    assert len(relu.heures) == len(b.heures) + 1


def test_redemarrage_long_non_compte():
    """Un trou de plus de 5 min (Home Assistant arrêté) n'est pas compté."""
    b = Bilan()
    _derouler(b, 10)
    _derouler(b, 80, debut=DEBUT + timedelta(minutes=40))  # jusqu'à 12 h
    total = sum(h["pieces"]["salon"][I["elec_kwh"]] for h in b.heures)
    assert total == pytest.approx(90 / 60, abs=0.02)  # 10 + 20 + 60 min


def test_reglages_bornes_dans_la_configuration():
    """Réglages relus, bornés, gardés par la configuration."""
    r = ReglagesBilan.depuis_dict({"surface_m2": 120, "rendements": {"pellets": 2}, "detail_jours": 500,
                                   "rendements_chauffages": {"climate.clim": 3.5}})
    assert r.surface_m2 == 120 and r.rendements["pellets"] == 1.0 and r.detail_jours == 90
    assert r.pci["pellets"] == 4.8 and r.rendements_chauffages["climate.clim"] == 3.5
    config = Configuration.depuis_dict({"bilan": {"surface_m2": 95}})
    assert Configuration.depuis_dict(config.vers_dict()).bilan.surface_m2 == 95


# --- 0.14.2 : pièces ---------------------------------------------------------------------

from logique.bilan import Piece, proposer_pieces  # noqa: E402


def test_pieces_proposees_depuis_les_zones():
    """Un salon à trois chauffages, un chauffage sans zone : pièce à lui seul."""
    pieces = proposer_pieces({
        "climate.poele_salon": "Salon", "climate.radiateur_salon_1": "Salon",
        "climate.radiateur_entree": "Entrée", "climate.radiateur_seul": None,
    })
    par_id = {p.id: p for p in pieces}
    assert par_id["salon"].chauffages == ["climate.poele_salon", "climate.radiateur_salon_1"]
    assert par_id["entree"].nom == "Entrée"
    assert "radiateur_seul" in par_id


def test_pieces_relues_un_chauffage_une_piece():
    """Un chauffage rangé deux fois ne compte que dans la première pièce ; ids uniques."""
    r = ReglagesBilan.depuis_dict({"pieces": [
        {"id": "couloir", "nom": "Couloir", "surface_m2": 12, "chauffages": ["climate.a", "climate.b"]},
        {"id": "couloir", "nom": "Couloir bis", "chauffages": ["climate.b", "climate.c"]},
    ]})
    assert [p.id for p in r.pieces] == ["couloir", "couloir_2"]
    assert r.pieces[1].chauffages == ["climate.c"]
    assert r.piece_de("climate.b").id == "couloir"
    assert ReglagesBilan.depuis_dict(r.vers_dict()).pieces == r.pieces


def test_temperature_interieure_ponderee_par_les_pieces():
    """Moyenne de la maison pondérée par la surface des pièces ; détail 5 min par pièce."""
    reglages = ReglagesBilan(pieces=[Piece("salon", "Salon", 30, ["a"]), Piece("bureau", "Bureau", 10, ["b"])])
    b = Bilan()
    debut = datetime(2026, 12, 23, 23, 0)
    maison = ReleveeMaison(t_ext=5.0, pieces_t={"salon": 21.0, "bureau": 17.0})
    _derouler(b, 61, maison=maison, pieces={"a": _piece(), "b": _piece()}, reglages=reglages, debut=debut)
    assert b.heures[0]["pieces_t"] == {"salon": 21.0, "bureau": 17.0}
    assert b.jours[0]["t_int"] == 20.0  # (21 × 30 + 17 × 10) / 40
    assert b.detail["piece|salon"][0][1] == 21.0
