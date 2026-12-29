"""Tests 0.12.0 : prévision solaire calibrée, report du rattrapage, mode vacances."""
import pytest
from datetime import date, datetime, timedelta, timezone

from logique.prevision import ReglagesPrevision, SuiviPrevision, report_rattrapage_s, surplus_prevu
from logique.vacances import PeriodeVacances, ReglagesVacances, vacances_en_cours

PARIS = timezone(timedelta(hours=1))


def test_calibration_sur_la_production_possible():
    s = SuiviPrevision()
    for n in range(1, 4):  # 3 jours : prévision 4 kWh relevée à 5 h, 6 kWh possibles mesurés
        jour = datetime(2026, 12, 21, 5, 0, tzinfo=PARIS) - timedelta(days=n)
        s.mettre_a_jour(jour, 0.0, 4.0)
        s.mettre_a_jour(jour.replace(hour=11), 3000.0, 3.0)  # relevé après 6 h : ignoré
        s.mettre_a_jour(jour.replace(hour=13), 0.0, None)  # 2 h à 3 kW = 6 kWh
    coef, jours = s.coefficient(date(2026, 12, 21))
    assert jours == 3 and round(coef, 2) == 1.5
    assert s.prevue[(date(2026, 12, 20)).isoformat()] == 4.0
    assert SuiviPrevision.depuis_dict(s.vers_dict()).possible == s.possible
    assert SuiviPrevision().coefficient(date(2026, 12, 21)) == (1.0, 0)


def test_surplus_prevu_et_report_du_rattrapage():
    r = ReglagesPrevision(actif=True, conso_maison_kwh=3, batterie_kwh=2, marge_pct=20)
    assert surplus_prevu(r, 10, 1.5) == 10  # 15 − 3 − 2
    # 2 500 W, 2,5 h demain (6,25 kWh) ; surplus utile 8 kWh -> excédent 1,75 kWh = 0,7 h reportées
    assert round(report_rattrapage_s(r, 10, 2500, 2.5, 3 * 3600)) == round(0.7 * 3600)
    assert report_rattrapage_s(r, 5, 2500, 2.5, 3600) == 0  # pas assez de soleil prévu
    assert report_rattrapage_s(r, 100, 2500, 2.5, 1800) == 1800  # au plus le temps manquant
    assert report_rattrapage_s(ReglagesPrevision(), 100, 2500, 2.5, 1800) == 0  # inactif


def test_vacances_calendrier_avec_anticipation_et_mot_cle():
    r = ReglagesVacances(actif=True, entite_calendrier="calendar.vacances", anticipation_h=6)
    cal = ("on", {"message": "Marrakech", "start_time": "2027-04-26 12:00:00", "end_time": "2027-05-31 12:00:00"})
    v = vacances_en_cours(r, datetime(2027, 5, 1, 10, tzinfo=PARIS), cal)
    assert v and v.nom == "Marrakech" and v.fin_mode == datetime(2027, 5, 31, 6, tzinfo=PARIS)
    assert vacances_en_cours(r, datetime(2027, 5, 31, 7, tzinfo=PARIS), cal) is None  # anticipation du retour
    assert vacances_en_cours(r, datetime(2027, 5, 1, tzinfo=PARIS), ("off", {})) is None
    r.mot_cle = "vacances"
    assert vacances_en_cours(r, datetime(2027, 5, 1, tzinfo=PARIS), cal) is None  # « Marrakech » ne contient pas le mot-clé
    assert ReglagesVacances.depuis_dict(r.vers_dict()) == r


def test_vacances_periodes_saisies():
    r = ReglagesVacances(actif=True, source="interne", anticipation_h=0,
                         periodes=[PeriodeVacances("Ski", "2027-02-13T08:00", "2027-02-20T18:00")])
    assert vacances_en_cours(r, datetime(2027, 2, 15, tzinfo=PARIS)).nom == "Ski"
    assert vacances_en_cours(r, datetime(2027, 2, 21, tzinfo=PARIS)) is None
    r.actif = False
    assert vacances_en_cours(r, datetime(2027, 2, 15, tzinfo=PARIS)) is None


# --- 0.12.1 : consommation de la maison en puissance de fond × durée de production ---

def test_conso_puissance_suit_la_duree_de_production():
    """600 W × 8 h = 4,8 kWh ; × 15 h = 9 kWh ; sans durée, valeur en kWh."""
    r = ReglagesPrevision(actif=True, mode_conso="puissance", conso_maison_w=600, conso_maison_kwh=5)
    assert r.conso_journee_kwh(8) == pytest.approx(4.8)
    assert r.conso_journee_kwh(15) == pytest.approx(9.0)
    assert r.conso_journee_kwh(None) == 5
    assert surplus_prevu(r, 20.0, 1.0, 8) == pytest.approx(15.2)


def test_mode_journee_et_migration():
    """Une configuration 0.12.0 (kWh seuls) reste en kWh fixes ; une nouvelle passe en puissance."""
    ancienne = ReglagesPrevision.depuis_dict({"actif": True, "conso_maison_kwh": 5})
    assert ancienne.mode_conso == "journee" and ancienne.conso_journee_kwh(15) == 5
    assert ReglagesPrevision.depuis_dict({}).mode_conso == "puissance"
    assert ReglagesPrevision.depuis_dict({"mode_conso": "bidon"}).mode_conso == "puissance"
    r = ReglagesPrevision.depuis_dict({"mode_conso": "puissance", "conso_maison_w": 700, "conso_maison_kwh": 5})
    assert ReglagesPrevision.depuis_dict(r.vers_dict()) == r


def test_duree_de_production_mesuree():
    """Heures au-dessus de 50 W intégrées par jour ; médiane des derniers jours."""
    from datetime import datetime, timedelta, date
    s = SuiviPrevision()
    debut = datetime(2026, 12, 20, 0, 0)
    for minute in range(0, 24 * 60, 10):  # production de 9 h à 17 h (8 h)
        t = debut + timedelta(minutes=minute)
        s.mettre_a_jour(t, 800.0 if 9 <= t.hour < 17 else 0.0, None)
    s.mettre_a_jour(debut + timedelta(days=1), 0.0, None)
    heures, jours = s.duree_production(date(2026, 12, 21))
    assert jours == 1 and heures == pytest.approx(8.0)
    assert s.duree_production(date(2026, 12, 20)) == (None, 0)
    assert SuiviPrevision.depuis_dict(s.vers_dict()).heures == s.heures
