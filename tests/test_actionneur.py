"""Tests : quand l'actionneur (fil pilote) est mis en marche (0.7.2)."""

from logique.modeles import Actionneur, actionneur_en_marche


def _a(marche=None):
    donnees = {"entity_id": "select.pilote_salon_pilot_wire_mode"}
    if marche:
        donnees["marche"] = marche
    return Actionneur.depuis_dict(donnees)


def test_par_defaut_planning_hors_gel_laisse_le_fil_pilote_en_arret():
    # Cas de la production : planning « Radiateurs (consigne de nuit) » à 7 °C, pas d'action d'arrêt.
    assert _a().marche == "chauffe"
    assert not actionneur_en_marche(_a(), False, "heat", 7.0, 7.0, False)
    assert actionneur_en_marche(_a(), False, "heat", 22.0, 7.0, True)  # surplus solaire : 22 °C
    assert actionneur_en_marche(_a(), False, "heat", 19.0, 7.0, False)


def test_arret_et_off_toujours_a_l_arret():
    for marche in ("chauffe", "solaire", "decision"):
        assert not actionneur_en_marche(_a(marche), True, "heat", 20.0, 7.0, True)
        assert not actionneur_en_marche(_a(marche), False, "off", None, 7.0, True)


def test_solaire_seulement():
    assert not actionneur_en_marche(_a("solaire"), False, "heat", 20.0, 7.0, False)
    assert actionneur_en_marche(_a("solaire"), False, "heat", 22.0, 7.0, True)


def test_ancien_comportement_decision():
    assert actionneur_en_marche(_a("decision"), False, "heat", 7.0, 7.0, False)


def test_climatisation_en_marche():
    assert actionneur_en_marche(_a(), False, "cool", 26.0, 7.0, False)
