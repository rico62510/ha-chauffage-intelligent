"""Tests du forçage du chauffe-eau (0.14.3)."""
from datetime import datetime, timedelta

from logique.forcage import Forcage
from logique.modeles import Relais

T0 = datetime(2026, 12, 25, 12, 0)


def test_duree_bornee_et_fin_a_l_echeance():
    """Durée bornée entre 5 min et 12 h ; fin quand la durée est écoulée."""
    assert Forcage.demarrer(T0, 1, False).fin == T0 + timedelta(minutes=5)
    assert Forcage.demarrer(T0, 5000, False).fin == T0 + timedelta(hours=12)
    f = Forcage.demarrer(T0, 60, False)
    assert f.evaluer(T0 + timedelta(minutes=59)) is None
    assert f.evaluer(T0 + timedelta(minutes=60)) == "durée écoulée"
    assert f.restant_min(T0 + timedelta(minutes=45)) == 15


def test_fin_anticipee_par_l_indicateur():
    """L'indicateur passe à chaud pendant le forçage : fin ; déjà chaud au départ : ignoré."""
    f = Forcage.demarrer(T0, 60, False)
    assert f.evaluer(T0 + timedelta(minutes=10), eau_chaude=True) == "eau chaude (indicateur)"
    g = Forcage.demarrer(T0, 60, True)
    assert g.evaluer(T0 + timedelta(minutes=10), eau_chaude=True) is None
    assert g.evaluer(T0 + timedelta(minutes=20), eau_chaude=False) is None
    assert g.evaluer(T0 + timedelta(minutes=30), eau_chaude=True) == "eau chaude (indicateur)"
    h = Forcage.demarrer(T0, 60, False)
    assert h.evaluer(T0 + timedelta(minutes=10), eau_chaude=True, fin_si_chaud=False) is None


def test_fin_anticipee_par_la_puissance():
    """Plus de consommation pendant le délai « satisfait », après 5 min de chauffe."""
    f = Forcage.demarrer(T0, 120, False)
    regle = {"puissance_nominale_w": 2500, "seuil_pct": 10, "delai_min": 5}
    assert f.evaluer(T0 + timedelta(minutes=2), puissance_w=0, **regle) is None  # démarrage
    assert f.evaluer(T0 + timedelta(minutes=10), puissance_w=2400, **regle) is None
    assert f.evaluer(T0 + timedelta(minutes=30), puissance_w=50, **regle) is None
    assert f.evaluer(T0 + timedelta(minutes=33), puissance_w=2400, **regle) is None  # reprise : remise à zéro
    assert f.evaluer(T0 + timedelta(minutes=40), puissance_w=20, **regle) is None
    assert f.evaluer(T0 + timedelta(minutes=45), puissance_w=20, **regle) == "eau chaude (le cumulus ne consomme plus)"


def test_relu_et_reglages_du_relais():
    """Forçage repris au redémarrage ; réglages du relais bornés."""
    f = Forcage.demarrer(T0, 90, True)
    f.bas_depuis = T0 + timedelta(minutes=8)
    assert Forcage.depuis_dict(f.vers_dict()) == f
    assert Forcage.depuis_dict({"debut": "x"}) is None
    r = Relais.depuis_dict({"entity_id": "switch.cumulus", "forcage_min": 2, "forcage_fin_chaude": False})
    assert r.forcage_min == 5 and r.forcage_fin_chaude is False
    assert Relais.depuis_dict(r.vers_dict()).forcage_min == 5
    assert Relais.depuis_dict({"entity_id": "switch.cumulus"}).forcage_min == 60
