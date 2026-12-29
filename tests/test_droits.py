"""Tests des droits des utilisateurs (0.19.0)."""
from logique.droits import (
    ReglagesDroits,
    a_le_droit,
    droits_du_profil,
    fusionner_plannings,
)
from logique.modeles import Configuration


def test_profils_cumulatifs():
    assert a_le_droit("lecture", "carte") and not a_le_droit("lecture", "modes")
    assert a_le_droit("utilisateur", "modes") and a_le_droit("utilisateur", "couts")
    assert not a_le_droit("utilisateur", "panneau")
    assert a_le_droit("superviseur", "panneau") and not a_le_droit("superviseur", "plannings")
    assert a_le_droit("gestionnaire", "plannings") and not a_le_droit("gestionnaire", "reglages")
    assert all(a_le_droit("administrateur", d) for d in ("carte", "modes", "couts", "panneau", "plannings", "reglages"))
    assert not a_le_droit("gestionnaire", "droit_inconnu")  # inconnu : administrateur seulement
    assert droits_du_profil("superviseur") == {
        "profil": "superviseur", "nom": "Superviseur", "carte": True, "modes": True, "couts": True,
        "panneau": True, "plannings": False, "reglages": False}


def test_profil_d_un_utilisateur():
    droits = ReglagesDroits(defaut="lecture", utilisateurs={"u1": "gestionnaire"})
    assert droits.profil("u1") == "gestionnaire"
    assert droits.profil("u2") == "lecture"  # non listé : profil par défaut
    assert droits.profil("u2", est_admin=True) == "administrateur"  # administrateur HA
    assert droits.profil(None) == "administrateur"  # automatisation, script
    assert droits.peut("u1", False, "plannings") and not droits.peut("u2", False, "modes")
    assert droits.panneau_pour_non_admins()
    assert not ReglagesDroits().panneau_pour_non_admins()  # défaut : panneau réservé aux admins


def test_stockage_et_valeurs_refusees():
    droits = ReglagesDroits.depuis_dict(
        {"defaut": "administrateur", "utilisateurs": {"a": "superviseur", "b": "pirate"}})
    assert droits.defaut == "utilisateur"  # « administrateur » n'est jamais un profil par défaut
    assert droits.utilisateurs == {"a": "superviseur"}  # profil inconnu ignoré
    config = Configuration.depuis_dict({"droits": droits.vers_dict()})
    assert Configuration.depuis_dict(config.vers_dict()).droits == droits
    assert Configuration.depuis_dict({}).droits == ReglagesDroits()  # anciennes configurations


def test_gestionnaire_ne_change_que_les_plannings():
    actuelle = {"plannings": [1], "programmes": [2], "modeles": [3], "reglages": {"x": 1}, "droits": {"defaut": "lecture"}}
    proposee = {"plannings": [9], "programmes": [8], "modeles": [7], "reglages": {"x": 99}, "droits": {"defaut": "gestionnaire"}}
    assert fusionner_plannings(actuelle, proposee) == {
        "plannings": [9], "programmes": [8], "modeles": [7], "reglages": {"x": 1}, "droits": {"defaut": "lecture"}}


def test_catalogue_des_entites():
    """0.19.1 : chaque clé d'entité trouve son groupe et son commentaire."""
    from logique.entites import DEFAUT, decrire
    assert decrire("mode").groupe == "Maison"
    assert decrire("consigne_climate.poele_salon").groupe == "Chauffages"
    assert decrire("prochaine_climate.poele_salon").commentaire.startswith("Prochaine consigne")
    assert decrire("modele_climate.x").groupe == "Chauffages"
    assert decrire("forcage_switch.cumulus").groupe == "Chauffe-eau et relais"
    assert decrire("stock_pellets_restant").groupe == "Stocks"
    assert decrire("stock_pellets_cout_saison").commentaire.startswith("Coût")
    assert decrire("prevision_4h").groupe == "Solaire et prévision"
    assert decrire("inconnue") == DEFAUT
