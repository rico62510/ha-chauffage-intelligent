"""Tests de la prévision courte (+4 h) et de l'enregistreur d'analyse (0.14.0)."""
from datetime import date, datetime, timedelta, timezone

import pytest

from logique.enregistreur import COLONNES, Enregistreur
from logique.modeles import Configuration
from logique.prevision_courte import (
    FACTEUR_DEFAUT,
    ReglagesPrevisionCourte,
    SuiviPrevisionCourte,
    courbe_depuis_attribut,
    position_soleil,
    prevoir,
    puissance_ciel_clair,
    valeur_courbe,
)

LAT, LON = 50.4912, 2.0414
UTC = timezone.utc


def test_position_soleil_midi_hiver():
    """Le 22 décembre vers 12 h UTC, le soleil culmine à ~16° plein sud."""
    elevation, azimut = position_soleil(LAT, LON, datetime(2026, 12, 22, 12, 0, tzinfo=UTC))
    assert elevation == pytest.approx(16.0, abs=0.5)
    assert azimut == pytest.approx(180, abs=5)


def test_position_soleil_ete():
    """Au solstice d'été le soleil monte à ~63°."""
    elevation, _ = position_soleil(LAT, LON, datetime(2026, 6, 21, 11, 50, tzinfo=UTC))
    assert elevation == pytest.approx(63, abs=1)


def test_ciel_clair_jour_et_nuit():
    """Puissance nulle la nuit, de l'ordre de 4 kW à midi en hiver pour 10 kWc à 45°/235°."""
    assert puissance_ciel_clair(LAT, LON, datetime(2026, 12, 22, 20, 0, tzinfo=UTC), 45, 235, 10000) == 0
    midi = puissance_ciel_clair(LAT, LON, datetime(2026, 12, 22, 13, 0, tzinfo=UTC), 45, 235, 10000)
    assert 3000 < midi < 6000


def test_courbe_attribut_et_interpolation():
    """L'attribut « watts » d'Open-Meteo est lu et interpolé."""
    courbe = courbe_depuis_attribut({
        "2026-12-23T12:00:00+01:00": 1000, "2026-12-23T12:15:00+01:00": 2000, "pas une date": 5,
    })
    assert len(courbe) == 2
    milieu = datetime(2026, 12, 23, 11, 7, 30, tzinfo=UTC)
    assert valeur_courbe(courbe, milieu) == pytest.approx(1500)
    assert valeur_courbe(courbe, milieu + timedelta(hours=2)) is None
    assert courbe_depuis_attribut(None) == {}


def test_reglages_bornes():
    """Réglages relus et bornés ; la configuration les garde."""
    r = ReglagesPrevisionCourte.depuis_dict({"actif": True, "inclinaison": 120, "orientation": 400})
    assert r.inclinaison == 90 and r.orientation == 40 and r.actif
    config = Configuration.depuis_dict({"prevision_courte": {"actif": True, "puissance_crete_w": 9000}, "enregistreur_jours": 99})
    assert config.prevision_courte.puissance_crete_w == 9000
    assert config.enregistreur_jours == 60
    relue = Configuration.depuis_dict(config.vers_dict())
    assert relue.prevision_courte.actif and relue.enregistreur_jours == 60


def test_facteur_par_defaut_puis_appris():
    """Sans historique : facteur par défaut ; avec assez de rapports : 95e centile."""
    suivi = SuiviPrevisionCourte()
    assert suivi.facteur(date(2026, 12, 23)) == (FACTEUR_DEFAUT, 0)
    suivi.rapports["2026-12-22"] = [0.5] * 10 + [0.9] * 30
    facteur, jours = suivi.facteur(date(2026, 12, 23))
    assert facteur == pytest.approx(0.9) and jours == 1


def test_indice_et_prevision_mesure_seule():
    """Mesure à la moitié du ciel clair : indice 0,5 et prévision cohérente."""
    suivi = SuiviPrevisionCourte()
    r = ReglagesPrevisionCourte(actif=True)
    debut = datetime(2026, 12, 23, 11, 0, tzinfo=UTC)
    for m in range(10):
        t = debut + timedelta(minutes=m)
        clair = puissance_ciel_clair(LAT, LON, t, 45, 235, 10000)
        suivi.ajouter_mesure(t, 0.5 * clair * 0.85, clair, 10000)
    indice = suivi.indice_mesure(0.85)
    assert indice == pytest.approx(0.5, abs=0.01)
    p = prevoir(r, LAT, LON, debut + timedelta(minutes=10), indice, 0.85, {})
    assert p["source"] == "mesure"
    assert len(p["courbe"]) == 16
    assert 0.5 < p["kwh_1h"] < 2.5
    assert p["kwh_4h"] > p["kwh_2h"] > p["kwh_1h"]


def test_prevision_melange_meteo():
    """À long horizon, la courbe météo pèse davantage que la mesure."""
    r = ReglagesPrevisionCourte(actif=True)
    maintenant = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
    courbe = {maintenant + timedelta(minutes=15 * i): 0.0 for i in range(0, 20)}
    p = prevoir(r, LAT, LON, maintenant, 1.0, 0.85, courbe)
    assert p["source"] == "mesure + météo"
    premier, dernier_jour = p["courbe"][0]["w"], p["courbe"][12]["w"]
    clair_premier = puissance_ciel_clair(LAT, LON, maintenant + timedelta(minutes=15), 45, 235, 10000) * 0.85
    assert premier == pytest.approx(clair_premier * (1 - 0.25 / 8), rel=0.02)
    clair_3h = puissance_ciel_clair(LAT, LON, maintenant + timedelta(hours=3, minutes=15), 45, 235, 10000) * 0.85
    assert dernier_jour < clair_3h * 0.7


def test_prevision_nuit_sans_rien():
    """La nuit, sans mesure ni courbe : aucune valeur."""
    p = prevoir(ReglagesPrevisionCourte(), LAT, LON, datetime(2026, 12, 23, 22, 0, tzinfo=UTC), None, 0.85, {})
    assert p["kwh_1h"] is None and p["source"] == "aucune"


def test_cycle_precision():
    """Prévision mémorisée, énergie mesurée, écart calculé une heure plus tard."""
    suivi = SuiviPrevisionCourte()
    debut = datetime(2026, 12, 23, 11, 0, tzinfo=UTC)
    suivi.memoriser(debut, {"kwh_1h": 2.0, "kwh_4h": 6.0})
    suivi.memoriser(debut + timedelta(minutes=5), {"kwh_1h": 9.0})  # même quart d'heure : ignoré
    assert len(suivi.en_attente) == 2
    for m in range(0, 61):
        suivi.ajouter_mesure(debut + timedelta(minutes=m), 1500.0, 3000.0, 10000)
    suivi.verifier(debut + timedelta(minutes=61))
    assert len(suivi.en_attente) == 1  # celle à +4 h attend encore
    ecart, jours = suivi.ecart(date(2026, 12, 23), 1)
    assert jours == 1
    assert ecart == pytest.approx(100 * 0.5 / 1.5, abs=2)
    relu = SuiviPrevisionCourte.depuis_dict(suivi.vers_dict())
    assert relu.ecart(date(2026, 12, 23), 1) == (ecart, jours)


def test_enregistreur_minute_purge_csv():
    """Une ligne par minute, purge glissante, export CSV, relecture."""
    e = Enregistreur(duree_jours=1)
    t = datetime(2026, 12, 23, 10, 0, 12)
    assert e.ajouter(t, {"production_w": 1234.0, "soc_pct": 71.456, "actifs": ["a", "b"], "mode": "present"})
    assert not e.ajouter(t + timedelta(seconds=30), {"production_w": 1})
    e.ajouter(t + timedelta(minutes=1), {"prix_kwh": 0.1296})
    e.ajouter(t + timedelta(days=1, seconds=48), {})  # 10:01 le lendemain
    assert len(e.lignes) == 2  # la première ligne a dépassé 1 jour
    csv = e.csv()
    entete, premiere = csv.splitlines()[:2]
    assert entete.split(";") == list(COLONNES)
    assert "0,13" in premiere or "0,1296" in premiere
    relu = Enregistreur.depuis_dict(e.vers_dict(), 1)
    assert relu.lignes == e.lignes
    assert relu.resume()["lignes"] == 2


def test_enregistreur_colonnes_autre_version():
    """Des lignes d'une version aux colonnes différentes sont réalignées."""
    e = Enregistreur.depuis_dict({"colonnes": ["instant", "soc_pct", "ancienne"], "lignes": [["x", 50, 1], ["bad"]]})
    assert len(e.lignes) == 1
    assert e.lignes[0][COLONNES.index("soc_pct")] == 50


def test_facteur_ignore_les_jours_couverts():
    """0.14.4 : deux jours gris ne font plus tomber le facteur ; médiane des jours ensoleillés."""
    suivi = SuiviPrevisionCourte()
    suivi.rapports["2026-12-23"] = [0.1] * 40
    suivi.rapports["2026-12-24"] = [0.25] * 40
    assert suivi.facteur(date(2026, 12, 25)) == (FACTEUR_DEFAUT, 0)
    suivi.rapports["2026-12-19"] = [0.8] * 40
    suivi.rapports["2026-12-22"] = [0.9] * 40
    suivi.rapports["2026-12-21"] = [0.7] * 10  # trop peu de mesures : ignoré
    facteur, jours = suivi.facteur(date(2026, 12, 25))
    assert jours == 2 and facteur == pytest.approx(0.85)
