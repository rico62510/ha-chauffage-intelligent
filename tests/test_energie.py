"""Tests de l'étape 1 « Énergie et coûts » : stock de pellets et consommation."""
from datetime import date, datetime, timedelta

from logique.energie import Consommateur, Livraison, Stock, SuiviStock, bilan, en_marche

DEBUT = datetime(2026, 12, 21, 8, 0)


def stock(**valeurs):
    base = dict(id="pellets", nom="Pellets", energie="pellets", conditionnement="sac", conditionnement_qte=15,
                quantite_depart=138 * 15, date_depart="2026-12-10", fin_saison="2027-05-03", prix_unitaire=0.4)
    base.update(valeurs)
    return Stock(**base)


def test_taux_horaire_avec_le_thermostat():
    c = Consommateur(entity_id="climate.poele_salon", taux_h=1.6)
    s = SuiviStock()
    assert s.mettre_a_jour(c, DEBUT, "heat", "heating") == 0  # première lecture
    assert round(s.mettre_a_jour(c, DEBUT + timedelta(hours=2), "heat", "idle"), 3) == 3.2  # 2 h en chauffe
    assert s.mettre_a_jour(c, DEBUT + timedelta(hours=3), "heat", "idle") == 0  # au repos
    assert s.jours["2026-12-21"] == 3.2


def test_entite_puissance_au_dessus_du_seuil():
    c = Consommateur(entity_id="climate.poele", declencheur="entite", entite="sensor.poele_puissance", seuil_w=100)
    assert en_marche(c, "250", None) and not en_marche(c, "71", None) and en_marche(c, "on", None)


def test_compteur_cumule_et_remise_a_zero():
    c = Consommateur(entity_id="climate.chaudiere", mode="compteur", compteur="sensor.fuel_litres")
    s = SuiviStock()
    s.mettre_a_jour(c, DEBUT, "100")
    assert s.mettre_a_jour(c, DEBUT + timedelta(hours=1), "103.5") == 3.5
    assert s.mettre_a_jour(c, DEBUT + timedelta(hours=2), "1") == 0  # compteur remis à zéro
    assert s.mettre_a_jour(c, DEBUT + timedelta(hours=3), "2") == 1
    assert s.mettre_a_jour(c, DEBUT + timedelta(hours=4), None) == 0  # indisponible


def test_bilan_reprise_moyenne_autonomie_et_commande():
    st = stock(consomme_avant=127.96, moyenne_initiale=12.4, seuil_alerte=150)
    s = SuiviStock()
    b = bilan(st, s, date(2026, 12, 21))
    assert b["restant"] == round(2070 - 127.96, 1) and b["restant_cond"] == 129.5
    assert b["moyenne_jour"] == 12.4 and b["moyenne_estimee"]  # historique trop court : moyenne initiale
    assert b["autonomie_jours"] == int((2070 - 127.96) / 12.4)
    assert b["jours_fin_saison"] == 133 and b["a_commander"] == 0
    assert b["cout_saison"] == round(127.96 * 0.4, 2) and not b["alerte"]
    # 7 jours mesurés à 20 kg/j (mesure commencée il y a 8 jours) : il faudra commander
    s.ajouter(date(2026, 12, 13), 0)
    for n in range(1, 8):
        s.ajouter(date(2026, 12, 21) - timedelta(days=n), 20)
    b = bilan(st, s, date(2026, 12, 21))
    assert b["moyenne_jour"] == 20 and not b["moyenne_estimee"]
    besoin = 20 * 133 - b["restant"]
    assert b["a_commander"] == round(besoin, 1) and b["a_commander_cond"] == -(-besoin // 15)


def test_livraison_et_alerte_et_persistance():
    st = stock(quantite_depart=300, seuil_alerte=100, livraisons=[Livraison("2026-12-20", 150, 60)])
    s = SuiviStock()
    s.ajouter(date(2026, 12, 20), 380)
    b = bilan(st, s, date(2026, 12, 21))
    assert b["restant"] == 70 and b["alerte"]
    assert Stock.depuis_dict(st.vers_dict()) == st
    relu = SuiviStock.depuis_dict(s.vers_dict())
    assert relu.jours == s.jours and relu.lectures == {}


def test_etat_du_poele_avec_un_taux_par_etat():
    """Un seul poêle, lu sur son capteur d'état : « chauffe » 1,6 kg/h, « modulation » 0,8 kg/h."""
    c = Consommateur(entity_id="sensor.etat_du_poele", declencheur="etat", etats={"chauffe": 1.6, "Modulation": 0.8})
    s = SuiviStock()
    s.mettre_a_jour(c, DEBUT, "chauffe")
    assert round(s.mettre_a_jour(c, DEBUT + timedelta(hours=1), "modulation"), 3) == 1.6
    assert round(s.mettre_a_jour(c, DEBUT + timedelta(hours=2), "pause"), 3) == 0.8  # majuscules ignorées
    assert s.mettre_a_jour(c, DEBUT + timedelta(hours=3), "chauffe") == 0  # « pause » : non listé
    assert Consommateur.depuis_dict(c.vers_dict()) == c


def test_un_poele_pour_trois_thermostats_compte_une_seule_fois():
    c = Consommateur(entity_id="climate.poele_salon", declencheur="thermostats", taux_h=1.6,
                     thermostats=["climate.poele_salon", "climate.poele_couloir", "climate.poele_chambre"])
    assert c.sources() == c.thermostats
    s = SuiviStock()
    trois_en_chauffe = [("heat", "heating")] * 3
    s.mettre_a_jour(c, DEBUT, None, lectures=trois_en_chauffe)
    assert round(s.mettre_a_jour(c, DEBUT + timedelta(hours=1), None, lectures=[("heat", "idle")] * 3), 3) == 1.6


from logique.energie import PrixElectricite, SuiviSolaire, bilan_solaire, prix_kwh  # noqa: E402


def test_prix_du_kwh_capteur_puis_tempo_puis_base():
    p = PrixElectricite.depuis_dict({"tarifs": {"rouge": {"hc": 0.15, "hp": 0.7}}, "prix_base": 0.25})
    assert prix_kwh(p, "rouge", False) == 0.7 and prix_kwh(p, "rouge", True) == 0.15
    assert prix_kwh(p, "bleu", False) == 0.25  # tarif bleu non renseigné : prix de base
    assert prix_kwh(p, None, None) == 0.25
    p.entite_prix = "sensor.prix"
    assert prix_kwh(p, "rouge", False, "0.31") == 0.31 and prix_kwh(p, "rouge", False, "unavailable") == 0.7
    assert PrixElectricite.depuis_dict(p.vers_dict()) == p


def test_gains_solaires_et_cout_du_rattrapage():
    s = SuiviSolaire()
    t = DEBUT
    s.mettre_a_jour(t, {"switch.cumulus": (2500, "solaire", 0.2), "climate.radiateur": (1500, "solaire", 0.2)})
    s.mettre_a_jour(t + timedelta(hours=1), {"climate.radiateur": (1500, "solaire", 0.7)})  # cumulus : eau chaude
    s.mettre_a_jour(t + timedelta(hours=2), {"switch.cumulus": (2500, "hc", 0.15)})
    s.mettre_a_jour(t + timedelta(hours=3), {})
    b = bilan_solaire(s, DEBUT.date(), {"switch.cumulus": "Cumulus"}, chauffe_eau="switch.cumulus")
    jour = b["jour"]
    assert jour["solaire_kwh"] == 2.5 + 1.5 + 1.5 and jour["solaire_eur"] == round(0.5 + 0.3 + 1.05, 2)
    assert jour["hc_kwh"] == 2.5 and jour["hc_eur"] == 0.38
    assert jour["solaire_equipements"][0]["nom"] == "Cumulus" or jour["solaire_equipements"][0]["entity_id"] == "climate.radiateur"
    assert b["couverture_chauffe_eau"] == 50 and b["total_kwh"] == 5.5
    relu = SuiviSolaire.depuis_dict(s.vers_dict())
    assert relu.jours == s.jours and relu.total_kwh == 5.5


from logique.energie import historique_couts  # noqa: E402


def test_historique_des_couts_par_jour_et_par_mois():
    s = SuiviSolaire()
    j = DEBUT  # 21/12/2026
    s.mettre_a_jour(j, {"climate.radiateur": (1500, "chauffage", 0.2)})
    s.mettre_a_jour(j + timedelta(hours=2), {"switch.cumulus": (2000, "solaire", 0.2)})
    s.mettre_a_jour(j + timedelta(hours=3), {})
    st = stock()  # 0,40 €/kg
    ss = SuiviStock()
    ss.ajouter(date(2026, 12, 21), 10)
    ss.ajouter(date(2026, 12, 20), 5)
    ss.ajouter(date(2026, 12, 10), 100)  # semaine précédente
    h = historique_couts(s, [(st, ss)], date(2026, 12, 21), "7j")
    assert [b["cle"] for b in h["barres"]][-1] == "2026-12-21" and len(h["barres"]) == 7
    jour = h["barres"][-1]
    assert jour["chauffage"] == 0.6 and jour["pellets"] == 4.0 and jour["solaire"] == 0.4
    assert h["total"] == round(0.6 + 4.0 + 2.0, 2) and h["sans_solaire"] == round(0.6 + 4.0 + 2.0 + 0.4, 2) and h["total_precedent"] == 40.0  # 100 kg le 10/12
    m = historique_couts(s, [(st, ss)], date(2026, 12, 21), "12m")
    assert len(m["barres"]) == 12 and m["barres"][-1]["cle"] == "2026-12" and m["barres"][-1]["pellets"] == 46.0
    assert [p[0] for p in m["postes"]] == ["chauffage", "auxiliaire", "pellets", "hc", "force", "solaire"]


# --- Inventaires (0.16.6) ---------------------------------------------------------------

import pytest  # noqa: E402

from logique.analyse import corriger_combustibles, deperditions  # noqa: E402
from logique.bilan import ReglagesBilan  # noqa: E402
from logique.energie import Inventaire, corrections_stock, periodes_inventaire  # noqa: E402


def test_inventaire_recale_le_restant_et_donne_le_facteur():
    st = Stock(quantite_depart=2070.0, date_depart="2026-12-10", consomme_avant=128.0,
               inventaires=[Inventaire("2026-12-26", 1890.0)])
    suivi = SuiviStock(jours={"2026-12-20": 40.0, "2026-12-25": 41.2, "2026-12-27": 10.0}, debut_mesure="2026-12-19")
    p = periodes_inventaire(st, suivi)
    assert len(p) == 1
    assert p[0]["debut"] == "2026-12-10" and p[0]["fin"] == "2026-12-26"
    assert p[0]["estime"] == pytest.approx(209.2) and p[0]["reel"] == pytest.approx(180.0)
    assert p[0]["ecart_pct"] == pytest.approx(-14.0, abs=0.1)
    b = bilan(st, suivi, date(2026, 12, 27))
    assert b["restant"] == pytest.approx(1880.0)  # compté − consommé le lendemain
    assert b["consomme_saison"] == pytest.approx(190.0)
    assert Stock.depuis_dict(st.vers_dict()).inventaires[0].quantite == 1890.0


def test_deuxieme_inventaire_et_livraison_dans_la_periode():
    st = Stock(quantite_depart=1000.0, date_depart="2026-11-01",
               livraisons=[Livraison("2026-11-20", 300.0)],
               inventaires=[Inventaire("2026-11-30", 900.0), Inventaire("2026-11-10", 950.0)])
    suivi = SuiviStock(jours={"2026-11-05": 60.0, "2026-11-10": 0.0, "2026-11-15": 400.0})
    p = periodes_inventaire(st, suivi)
    assert [x["fin"] for x in p] == ["2026-11-10", "2026-11-30"]
    assert p[1]["debut"] == "2026-11-11"
    assert p[1]["reel"] == pytest.approx(350.0)  # 950 + 300 − 900
    assert p[1]["facteur"] == pytest.approx(0.875)
    assert corrections_stock(st, suivi)[1] == ("2026-11-11", "2026-11-30", pytest.approx(0.875))


def test_correction_appliquee_aux_heures_de_la_periode_seulement():
    heures = [{"h": "2026-12-20T10", "pieces": {}, "stocks": {"pellets": [2.0, 9.0, 8.0]}},
              {"h": "2026-12-28T10", "pieces": {}, "stocks": {"pellets": [2.0, 9.0, 8.0]}}]
    c = corriger_combustibles(heures, {"pellets": [("2026-12-10", "2026-12-26", 0.5)]})
    assert c[0]["stocks"]["pellets"] == [1.0, 4.5, 4.0]
    assert c[1]["stocks"]["pellets"] == [2.0, 9.0, 8.0]
    assert heures[0]["stocks"]["pellets"] == [2.0, 9.0, 8.0]  # original intact


def test_deperdition_ecarte_les_jours_ou_l_interieur_varie():
    reglages = ReglagesBilan(surface_m2=100)
    heures = []
    for jour, (t0, t1) in {"2026-12-01": (19.0, 19.2), "2026-12-02": (18.0, 19.5)}.items():
        for n in range(24):
            t = t0 + (t1 - t0) * n / 23
            heures.append({"h": f"{jour}T{n:02d}", "t_ext": 9.0, "pieces_t": {}, "pieces": {"c": [t] + [0.0] * 5 + [2.0]}})
    d = deperditions(heures, reglages, 100)
    assert d["jours"] == 1 and d["jours_ecartes"] == 1


# --- Origine de l'électricité (0.18.0) ---------------------------------------------------

from datetime import datetime  # noqa: E402

from logique.energie import OrigineElectricite, PrixElectricite  # noqa: E402


def test_batterie_chargee_la_nuit_rendue_le_jour_au_prix_des_heures_creuses():
    o = OrigineElectricite()
    nuit = datetime(2026, 12, 28, 1, 0)
    # Nuit : 5,8 kW pris au réseau, dont 2,6 kW pour charger la batterie, au tarif HC 0,1296
    for minute in range(0, 121):
        parts = o.mettre_a_jour(nuit + timedelta(minutes=minute), 5800, 2600, 0, 0.1296)
    assert parts["reseau"] == pytest.approx(1.0)
    assert o.stock_kwh == pytest.approx(5.2, rel=0.01) and o.prix_stock == pytest.approx(0.1296)
    # Jour : la maison prend 3 kW à la batterie et 1 kW aux panneaux, rien au réseau (HP 0,1609)
    jour = datetime(2026, 12, 28, 11, 0)
    o.mettre_a_jour(jour, 0, -3000, 1000, 0.1609)
    o.mettre_a_jour(jour + timedelta(minutes=1), 0, -3000, 1000, 0.1609)
    assert o.parts["batterie"] == pytest.approx(0.75) and o.parts["solaire"] == pytest.approx(0.25)
    reel = o.prix_effectif(0.1609, 0.85, None)
    assert reel == pytest.approx(0.75 * 0.1296 / 0.85)  # 0,1144 €/kWh au lieu de 0,1609
    assert o.stock_kwh == pytest.approx(5.15, rel=0.01)


def test_charge_solaire_gratuite_fait_baisser_le_prix_de_la_batterie():
    o = OrigineElectricite(stock_kwh=4.0, prix_stock=0.13)
    t = datetime(2026, 12, 28, 13, 0)
    o.mettre_a_jour(t, 0, 2000, 3000, 0.16)
    o.mettre_a_jour(t + timedelta(hours=0.25), 0, 2000, 3000, 0.16)  # 0,5 kWh solaire stocké
    assert o.prix_stock == pytest.approx(4 * 0.13 / 4.5)
    assert o.parts == {"solaire": 1.0, "reseau": 0.0, "batterie": 0.0}
    assert OrigineElectricite.depuis_dict(o.vers_dict()).prix_stock == pytest.approx(o.prix_stock)


def test_reglages_origine_relus():
    p = PrixElectricite.depuis_dict({"entite_batterie": "sensor.b", "entite_pv": "sensor.pv", "rendement_batterie": 0.9})
    assert p.entite_batterie == "sensor.b" and p.rendement_batterie == 0.9
    assert PrixElectricite.depuis_dict({}).rendement_batterie == 0.85


def test_suivi_accepte_plusieurs_lignes_par_equipement():
    s = SuiviSolaire()
    t = datetime(2026, 12, 28, 11, 0)
    s.mettre_a_jour(t, {"climate.r": [(1000, "chauffage", 0.10), (750, "solaire", 0.06)]})
    s.mettre_a_jour(t + timedelta(hours=1), {})
    jour = s.jours["2026-12-28"]
    assert jour["chauffage"]["climate.r"] == pytest.approx([1.0, 0.10])
    assert jour["solaire"]["climate.r"] == pytest.approx([0.75, 0.045])
