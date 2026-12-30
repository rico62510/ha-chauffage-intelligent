"""Énergie et coûts, étape 1 : stocks de combustible (pellets, fuel) et consommation.

Principe (demande du 21/12/2026) :

* un stock (par exemple les pellets, en sacs de 15 kg) est commun à un ou
  plusieurs consommateurs (les poêles) ;
* la consommation de chaque consommateur (un appareil : un poêle, une chaudière)
  est estimée :
  - au **taux horaire** (ex. 1,6 kg par heure) multiplié par le temps de
    fonctionnement, signalé par son thermostat (« en chauffe »), par l'un de
    plusieurs thermostats (un seul appareil pour plusieurs zones : compté une
    seule fois), par une entité à « on » ou un capteur de puissance au-dessus
    d'un seuil ;
  - par l'**état d'un capteur** de l'appareil (ex. ``sensor.etat_du_poele`` à
    « chauffe »), avec un taux par état (« chauffe » 1,6 kg/h, « modulation »
    0,8 kg/h…) ;
  - ou lue sur un **compteur** existant (kg, litres), dont on additionne les
    hausses ;
* le stock restant est : quantité de départ + livraisons − consommation
  (y compris ce qui était déjà consommé à la reprise d'un suivi existant) ;
* un **inventaire** (stock compté, par exemple chaque mois) remplace l'estimation :
  le restant repart de la quantité comptée. L'écart entre la consommation estimée
  et la consommation réelle depuis l'inventaire précédent donne un **facteur de
  correction** de la période écoulée (0.16.6), appliqué par l'analyse aux kWh de
  combustible de cette période seulement ; le comptage en direct n'est pas modifié ;
* la moyenne des 7 derniers jours complets donne l'autonomie, la date où le
  stock sera vide et la quantité à commander pour finir la saison ;
* le coût de la saison est la consommation multipliée par le prix unitaire.

Ce module est pur (pas de Home Assistant) : le coordinateur lui passe les
états et l'heure.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from .textes import tr

ENERGIES_STOCK = {"pellets": "kg", "fuel": "L"}  # énergie -> unité
MODES_CONSOMMATION = ("taux", "compteur")
# thermostat : le sien ; thermostats : l'un de plusieurs (compté une fois) ;
# entite : « on » ou puissance > seuil ; etat : état texte d'un capteur, avec un taux par état
DECLENCHEURS = ("thermostat", "thermostats", "entite", "etat")
JOURS_MOYENNE = 7  # jours complets pris pour la moyenne
JOURS_GARDES = 400  # historique journalier conservé


def _flottant(valeur: Any, defaut: float = 0.0) -> float:
    """Nombre décimal, ou la valeur par défaut si vide ou invalide."""
    try:
        return float(valeur) if valeur not in (None, "") else defaut
    except (TypeError, ValueError):
        return defaut


def lire_date(texte: str | None) -> date | None:
    """« 2026-12-10 » -> date ; vide ou invalide -> None."""
    try:
        return date.fromisoformat(str(texte)[:10]) if texte else None
    except ValueError:
        return None


@dataclass
class Livraison:
    """Une livraison ajoutée au stock (quantité dans l'unité du stock)."""

    date: str = ""
    quantite: float = 0.0
    prix_total: float = 0.0

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON."""
        return {"date": self.date, "quantite": self.quantite, "prix_total": self.prix_total}

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any]) -> Livraison:
        """Reconstruit la livraison."""
        return cls(str(donnees.get("date") or ""), _flottant(donnees.get("quantite")),
                   _flottant(donnees.get("prix_total")))


@dataclass
class Inventaire:
    """Stock compté à une date (quantité dans l'unité du stock), saisi le soir de préférence.

    La consommation du jour de l'inventaire est rattachée à la période qui se termine
    ce jour-là ; celle des jours suivants, à la période suivante.
    """

    date: str = ""
    quantite: float = 0.0

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON."""
        return {"date": self.date, "quantite": self.quantite}

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any]) -> Inventaire:
        """Reconstruit l'inventaire."""
        return cls(str(donnees.get("date") or ""), max(0.0, _flottant(donnees.get("quantite"))))


@dataclass
class Consommateur:
    """Un appareil qui puise dans le stock, et la façon d'estimer sa consommation.

    Un appareil = un consommateur : un poêle qui chauffe trois zones (trois
    thermostats) se déclare une seule fois, avec le déclencheur « thermostats »
    ou « etat », pour ne pas compter sa consommation trois fois.
    """

    entity_id: str = ""  # entité principale : identifie le consommateur (thermostat, capteur d'état…)
    nom: str = ""  # nom affiché (ex. « Poêle Dielle ») ; vide = nom de l'entité
    mode: str = "taux"  # taux | compteur
    taux_h: float = 1.6  # quantité par heure de fonctionnement (mode taux)
    declencheur: str = "thermostat"  # voir DECLENCHEURS
    thermostats: list[str] = field(default_factory=list)  # declencheur « thermostats »
    entite: str = ""  # entité qui signale le fonctionnement (declencheur « entite »)
    seuil_w: float = 0.0  # capteur de puissance : en marche au-dessus de ce seuil
    etats: dict[str, float] = field(default_factory=dict)  # declencheur « etat » : état -> taux par heure
    compteur: str = ""  # compteur cumulé (mode compteur)

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON."""
        return {
            "entity_id": self.entity_id, "nom": self.nom, "mode": self.mode, "taux_h": self.taux_h,
            "declencheur": self.declencheur, "thermostats": list(self.thermostats),
            "entite": self.entite, "seuil_w": self.seuil_w, "etats": dict(self.etats),
            "compteur": self.compteur,
        }

    def sources(self) -> list[str]:
        """Entités lues pour mesurer la consommation (suivies par le coordinateur)."""
        if self.mode == "compteur":
            return [self.compteur]
        if self.declencheur == "thermostats":
            return list(self.thermostats)
        if self.declencheur == "entite":
            return [self.entite or self.entity_id]
        return [self.entity_id]

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any]) -> Consommateur:
        """Reconstruit le consommateur (valeurs par défaut si absentes)."""
        mode = str(donnees.get("mode") or "taux")
        declencheur = str(donnees.get("declencheur") or "thermostat")
        return cls(
            entity_id=str(donnees.get("entity_id") or ""),
            nom=str(donnees.get("nom") or ""),
            mode=mode if mode in MODES_CONSOMMATION else "taux",
            taux_h=max(0.0, _flottant(donnees.get("taux_h"), 1.6)),
            declencheur=declencheur if declencheur in DECLENCHEURS else "thermostat",
            thermostats=[str(t) for t in donnees.get("thermostats") or [] if t],
            entite=str(donnees.get("entite") or ""),
            seuil_w=max(0.0, _flottant(donnees.get("seuil_w"))),
            etats={str(e).strip(): max(0.0, _flottant(t)) for e, t in (donnees.get("etats") or {}).items()
                   if str(e).strip()},
            compteur=str(donnees.get("compteur") or ""),
        )


@dataclass
class Stock:
    """Stock de combustible (pellets en kg, fuel en litres) et ses consommateurs."""

    id: str = "pellets"
    nom: str = "Pellets"
    energie: str = "pellets"  # pellets | fuel
    conditionnement: str = "sac"  # nom du conditionnement affiché (sac, palette…), vide = aucun
    conditionnement_qte: float = 15.0  # quantité par conditionnement (15 kg par sac) ; 0 = aucun
    quantite_depart: float = 0.0  # stock au début du suivi, dans l'unité (kg, L)
    date_depart: str = ""  # début du suivi / de la saison (AAAA-MM-JJ)
    consomme_avant: float = 0.0  # déjà consommé depuis le départ à la reprise d'un suivi existant
    moyenne_initiale: float = 0.0  # consommation par jour utilisée tant que l'historique manque
    fin_saison: str = ""  # fin de la saison de chauffe (AAAA-MM-JJ), pour la quantité à commander
    seuil_alerte: float = 0.0  # alerte quand le stock restant descend à ce niveau (unité)
    prix_unitaire: float = 0.0  # € par kg ou par litre
    livraisons: list[Livraison] = field(default_factory=list)
    consommateurs: list[Consommateur] = field(default_factory=list)
    inventaires: list[Inventaire] = field(default_factory=list)  # stocks comptés (0.16.6)

    @property
    def unite(self) -> str:
        """kg pour les pellets, L pour le fuel."""
        return ENERGIES_STOCK.get(self.energie, "kg")

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON."""
        return {
            "id": self.id, "nom": self.nom, "energie": self.energie,
            "conditionnement": self.conditionnement, "conditionnement_qte": self.conditionnement_qte,
            "quantite_depart": self.quantite_depart, "date_depart": self.date_depart,
            "consomme_avant": self.consomme_avant, "moyenne_initiale": self.moyenne_initiale,
            "fin_saison": self.fin_saison, "seuil_alerte": self.seuil_alerte,
            "prix_unitaire": self.prix_unitaire,
            "livraisons": [l.vers_dict() for l in self.livraisons],
            "consommateurs": [c.vers_dict() for c in self.consommateurs],
            "inventaires": [i.vers_dict() for i in self.inventaires],
        }

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any]) -> Stock:
        """Reconstruit le stock (valeurs par défaut si absentes)."""
        energie = str(donnees.get("energie") or "pellets")
        return cls(
            id=str(donnees.get("id") or "pellets"),
            nom=str(donnees.get("nom") or "Pellets"),
            energie=energie if energie in ENERGIES_STOCK else "pellets",
            conditionnement=str(donnees.get("conditionnement") or ""),
            conditionnement_qte=max(0.0, _flottant(donnees.get("conditionnement_qte"))),
            quantite_depart=max(0.0, _flottant(donnees.get("quantite_depart"))),
            date_depart=str(donnees.get("date_depart") or ""),
            consomme_avant=max(0.0, _flottant(donnees.get("consomme_avant"))),
            moyenne_initiale=max(0.0, _flottant(donnees.get("moyenne_initiale"))),
            fin_saison=str(donnees.get("fin_saison") or ""),
            seuil_alerte=max(0.0, _flottant(donnees.get("seuil_alerte"))),
            prix_unitaire=max(0.0, _flottant(donnees.get("prix_unitaire"))),
            livraisons=[Livraison.depuis_dict(l) for l in donnees.get("livraisons") or []],
            consommateurs=[Consommateur.depuis_dict(c) for c in donnees.get("consommateurs") or []
                           if c.get("entity_id")],
            inventaires=[Inventaire.depuis_dict(i) for i in donnees.get("inventaires") or []],
        )


def en_marche(consommateur: Consommateur, etat: str | None, hvac_action: str | None) -> bool:
    """Le consommateur fonctionne-t-il ? (déclencheurs thermostat et entité)

    Thermostat : action « heating » ; entité : « on », ou valeur numérique
    au-dessus du seuil (capteur de puissance).
    """
    if consommateur.declencheur == "thermostat":
        return hvac_action == "heating"
    if etat in ("on", "heat", "heating"):
        return True
    try:
        return float(etat) > consommateur.seuil_w  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False


def _normaliser_etat(texte: str) -> str:
    """État comparé sans majuscules ni espaces autour."""
    return texte.strip().lower()


def taux_actuel(consommateur: Consommateur, lectures: list[tuple[str | None, str | None]]) -> float:
    """Consommation par heure en ce moment (mode taux) ; 0 à l'arrêt.

    ``lectures`` : (état, hvac_action) de chaque source, dans l'ordre de ``sources()``.
    « thermostats » : en marche si l'un d'eux est en chauffe (compté une seule fois) ;
    « etat » : taux de l'état courant du capteur (0 pour un état non listé).
    """
    if not lectures:
        return 0.0
    if consommateur.declencheur == "thermostats":
        return consommateur.taux_h if any(action == "heating" for _, action in lectures) else 0.0
    etat, action = lectures[0]
    if consommateur.declencheur == "etat":
        if etat is None:
            return 0.0
        taux = {_normaliser_etat(e): t for e, t in consommateur.etats.items()}
        return taux.get(_normaliser_etat(etat), 0.0)
    return consommateur.taux_h if en_marche(consommateur, etat, action) else 0.0


@dataclass
class SuiviStock:
    """Consommation mesurée d'un stock : par jour, et dernières lectures des consommateurs."""

    jours: dict[str, float] = field(default_factory=dict)  # « AAAA-MM-JJ » -> quantité
    lectures: dict[str, tuple[datetime, float]] = field(default_factory=dict)  # taux : (heure, taux par heure)
    compteurs: dict[str, float] = field(default_factory=dict)  # compteur : dernière valeur lue
    debut_mesure: str = ""  # premier jour de mesure (partiel) : seuls les jours suivants font la moyenne

    def ajouter(self, jour: date, quantite: float) -> None:
        """Ajoute une consommation au jour donné ; oublie les jours trop anciens."""
        if not self.debut_mesure:
            self.debut_mesure = jour.isoformat()
        if quantite <= 0:
            return
        cle = jour.isoformat()
        self.jours[cle] = self.jours.get(cle, 0.0) + quantite
        limite = (jour - timedelta(days=JOURS_GARDES)).isoformat()
        for ancien in [j for j in self.jours if j < limite]:
            del self.jours[ancien]

    def mettre_a_jour(
        self, consommateur: Consommateur, maintenant: datetime, etat: str | None,
        hvac_action: str | None = None, lectures: list[tuple[str | None, str | None]] | None = None,
    ) -> float:
        """Compte la consommation depuis la dernière lecture ; renvoie la quantité ajoutée.

        ``lectures`` : (état, hvac_action) de chaque source (``Consommateur.sources()``) ;
        sans elles, une seule source décrite par ``etat`` et ``hvac_action``. Le taux en
        vigueur depuis la lecture précédente s'applique jusqu'à maintenant.
        """
        cle = consommateur.entity_id
        if not self.debut_mesure:
            self.debut_mesure = maintenant.date().isoformat()
        if consommateur.mode == "compteur":
            try:
                valeur = float(etat)  # type: ignore[arg-type]
            except (TypeError, ValueError):
                return 0.0  # compteur indisponible : on attend la prochaine lecture
            precedente = self.compteurs.get(cle)
            self.compteurs[cle] = valeur
            if precedente is None or valeur < precedente:
                return 0.0  # première lecture ou compteur remis à zéro
            quantite = valeur - precedente
        else:
            taux = taux_actuel(consommateur, lectures if lectures is not None else [(etat, hvac_action)])
            precedente_lecture = self.lectures.get(cle)
            self.lectures[cle] = (maintenant, taux)
            if precedente_lecture is None:
                return 0.0
            depuis, taux_precedent = precedente_lecture
            if taux_precedent <= 0 or maintenant <= depuis:
                return 0.0
            quantite = taux_precedent * (maintenant - depuis).total_seconds() / 3600
        self.ajouter(maintenant.date(), quantite)
        return quantite

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON (les lectures ne sont pas gardées : pas de
        comptage pendant que Home Assistant est arrêté)."""
        return {"jours": dict(self.jours), "compteurs": dict(self.compteurs), "debut_mesure": self.debut_mesure}

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any] | None) -> SuiviStock:
        """Reconstruit le suivi."""
        donnees = donnees or {}
        return cls(
            jours={str(j): _flottant(q) for j, q in (donnees.get("jours") or {}).items()},
            compteurs={str(e): _flottant(v) for e, v in (donnees.get("compteurs") or {}).items()},
            debut_mesure=str(donnees.get("debut_mesure") or ""),
        )


def periodes_inventaire(stock: Stock, suivi: SuiviStock) -> list[dict[str, Any]]:
    """Périodes entre inventaires : consommation estimée, réelle et facteur de correction.

    Première période : du départ (inclus) au premier inventaire (inclus) ; les suivantes :
    du lendemain de l'inventaire précédent à l'inventaire. Réel = stock au début +
    livraisons de la période − stock compté ; estimé = consommation comptée (taux ×
    temps de marche, compteur), plus le « déjà consommé » repris pour la première.
    Facteur = réel / estimé (None si rien d'estimé ou un réel négatif : saisie à vérifier).
    """
    depart = lire_date(stock.date_depart)
    inventaires = sorted(
        ((d, i.quantite) for i in stock.inventaires if (d := lire_date(i.date)) and (not depart or d >= depart)),
        key=lambda x: x[0])
    periodes: list[dict[str, Any]] = []
    debut, restant_debut, inclus = depart, stock.quantite_depart, True
    for jour, quantite in inventaires:
        def dans(j: date | None) -> bool:
            if j is None:
                return False
            if debut is None:
                return j <= jour
            return (j >= debut if inclus else j > debut) and j <= jour
        estime = sum(q for j, q in suivi.jours.items() if dans(lire_date(j)))
        if inclus:
            estime += stock.consomme_avant
        livre = sum(l.quantite for l in stock.livraisons if dans(lire_date(l.date)))
        reel = restant_debut + livre - quantite
        facteur = reel / estime if estime > 0 and reel >= 0 else None
        premier = debut if (inclus or debut is None) else debut + timedelta(days=1)
        periodes.append({
            "debut": premier.isoformat() if premier else "", "fin": jour.isoformat(),
            "estime": round(estime, 1), "reel": round(reel, 1), "compte": round(quantite, 1),
            "restant_estime": round(restant_debut + livre - estime, 1),
            "facteur": round(facteur, 4) if facteur is not None else None,
            "ecart_pct": round(100 * (facteur - 1), 1) if facteur is not None else None,
        })
        debut, restant_debut, inclus = jour, quantite, False
    return periodes


def corrections_stock(stock: Stock, suivi: SuiviStock) -> list[tuple[str, str, float]]:
    """(premier jour, dernier jour, facteur) des périodes closes par un inventaire, pour l'analyse."""
    return [(p["debut"], p["fin"], p["facteur"]) for p in periodes_inventaire(stock, suivi)
            if p["facteur"] is not None]


def bilan(stock: Stock, suivi: SuiviStock, aujourd_hui: date) -> dict[str, Any]:
    """Stock restant, consommation, moyenne, autonomie, quantité à commander et coût.

    Quantités dans l'unité du stock ; ``*_cond`` : en conditionnements (sacs)
    quand un conditionnement est défini.
    """
    depart = lire_date(stock.date_depart)
    debut = depart.isoformat() if depart else ""
    consomme = stock.consomme_avant + sum(q for j, q in suivi.jours.items() if j >= debut)
    livre = sum(l.quantite for l in stock.livraisons if not depart or (lire_date(l.date) or depart) >= depart)
    restant = max(0.0, stock.quantite_depart + livre - consomme)
    periodes = periodes_inventaire(stock, suivi)
    if periodes:
        # Le dernier stock compté fait foi : restant = compté + livré depuis − consommé depuis ;
        # la consommation de la saison devient départ + livraisons − restant (réelle).
        dernier = periodes[-1]["fin"]
        apres = sum(q for j, q in suivi.jours.items() if j > dernier)
        livre_apres = sum(l.quantite for l in stock.livraisons if (lire_date(l.date) or date.min).isoformat() > dernier)
        restant = max(0.0, periodes[-1]["compte"] + livre_apres - apres)
        consomme = max(0.0, stock.quantite_depart + livre - restant)
    # Moyenne : jours complets mesurés (après le premier jour de mesure, depuis le départ), au plus 7 ;
    # moins de 3 jours : moyenne initiale saisie.
    premier = lire_date(suivi.debut_mesure)
    jours = [aujourd_hui - timedelta(days=n) for n in range(1, JOURS_MOYENNE + 1)]
    jours = [j for j in jours if (not depart or j >= depart) and premier is not None and j > premier]
    mesures = [suivi.jours.get(j.isoformat(), 0.0) for j in jours]
    moyenne = sum(mesures) / len(mesures) if len(mesures) >= 3 else (stock.moyenne_initiale or None)
    autonomie = restant / moyenne if moyenne else None
    fin = lire_date(stock.fin_saison)
    jours_fin = max(0, (fin - aujourd_hui).days) if fin else None
    besoin = moyenne * jours_fin if moyenne and jours_fin is not None else None
    a_commander = max(0.0, besoin - restant) if besoin is not None else None
    cond = stock.conditionnement_qte if stock.conditionnement_qte > 0 else None

    def en_cond(quantite: float | None, arrondi_sup: bool = False) -> float | None:
        if quantite is None or not cond:
            return None
        valeur = quantite / cond
        return float(math.ceil(valeur - 1e-9)) if arrondi_sup else round(valeur, 1)

    return {
        "id": stock.id,
        "nom": stock.nom,
        "unite": stock.unite,
        "conditionnement": stock.conditionnement if cond else "",
        "restant": round(restant, 1),
        "restant_cond": en_cond(restant),
        "consomme_saison": round(consomme, 1),
        "consomme_jour": round(suivi.jours.get(aujourd_hui.isoformat(), 0.0), 2),
        "moyenne_jour": round(moyenne, 2) if moyenne else None,
        "moyenne_estimee": len(mesures) < 3,
        "autonomie_jours": math.floor(autonomie) if autonomie is not None else None,
        "date_epuisement": (aujourd_hui + timedelta(days=math.floor(autonomie))).isoformat()
        if autonomie is not None else None,
        "jours_fin_saison": jours_fin,
        "a_commander": round(a_commander, 1) if a_commander is not None else None,
        "a_commander_cond": en_cond(a_commander, arrondi_sup=True),
        "alerte": stock.seuil_alerte > 0 and restant <= stock.seuil_alerte,
        "cout_saison": round(consomme * stock.prix_unitaire, 2) if stock.prix_unitaire else None,
        "prix_unitaire": stock.prix_unitaire or None,
        "inventaires": periodes,
    }


# ----- Étape « gains du surplus solaire » (0.10.0) -------------------------------------

COULEURS_TEMPO = ("bleu", "blanc", "rouge")


def tarifs_defaut() -> dict[str, dict[str, float]]:
    """Grille Tempo vide (0 = non renseigné) : couleur -> {hc, hp} en € par kWh."""
    return {c: {"hc": 0.0, "hp": 0.0} for c in COULEURS_TEMPO}


@dataclass
class AppareilElectrique:
    """Chauffage électrique dont on compte le coût : puissance × temps de chauffe réel."""

    entity_id: str = ""  # thermostat (climate)
    puissance_w: float = 0.0  # puissance déclarée
    entite_puissance: str = ""  # capteur de puissance réel (W ou kW), facultatif

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON."""
        return {"entity_id": self.entity_id, "puissance_w": self.puissance_w, "entite_puissance": self.entite_puissance}

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any]) -> AppareilElectrique:
        """Reconstruit l'appareil."""
        return cls(str(donnees.get("entity_id") or ""), max(0.0, _flottant(donnees.get("puissance_w"))),
                   str(donnees.get("entite_puissance") or ""))


@dataclass
class PrixElectricite:
    """Prix du kWh : capteur de prix s'il existe, sinon grille Tempo saisie, sinon prix de base.

    ``appareils`` : chauffages électriques dont le coût est compté (0.11.0).
    """

    entite_prix: str = ""  # capteur qui donne le prix du kWh en cours (€/kWh)
    tarifs: dict[str, dict[str, float]] = field(default_factory=tarifs_defaut)
    prix_base: float = 0.0  # couleur ou période inconnue (0 = non renseigné)
    appareils: list[AppareilElectrique] = field(default_factory=list)
    # 0.18.0 : origine de l'électricité (installation avec batterie). Puissances en W :
    # réseau (importé > 0), batterie (charge > 0, décharge < 0), production solaire.
    entite_reseau: str = ""
    entite_batterie: str = ""
    entite_pv: str = ""
    rendement_batterie: float = 0.85  # rendement aller-retour (charge puis décharge)

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON."""
        return {"entite_prix": self.entite_prix, "tarifs": {c: dict(p) for c, p in self.tarifs.items()},
                "prix_base": self.prix_base, "appareils": [a.vers_dict() for a in self.appareils],
                "entite_reseau": self.entite_reseau, "entite_batterie": self.entite_batterie,
                "entite_pv": self.entite_pv, "rendement_batterie": self.rendement_batterie}

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any] | None) -> PrixElectricite:
        """Reconstruit les prix (valeurs par défaut si absentes)."""
        donnees = donnees or {}
        lus = donnees.get("tarifs") or {}
        tarifs = {
            c: {p: max(0.0, _flottant((lus.get(c) or {}).get(p))) for p in ("hc", "hp")} for c in COULEURS_TEMPO
        }
        appareils = [AppareilElectrique.depuis_dict(a) for a in donnees.get("appareils") or [] if a.get("entity_id")]
        return cls(str(donnees.get("entite_prix") or ""), tarifs, max(0.0, _flottant(donnees.get("prix_base"))),
                   appareils, str(donnees.get("entite_reseau") or ""), str(donnees.get("entite_batterie") or ""),
                   str(donnees.get("entite_pv") or ""),
                   min(1.0, max(0.5, _flottant(donnees.get("rendement_batterie"), 0.85))))


def prix_kwh(prix: PrixElectricite, couleur: str | None, heures_creuses: bool | None,
             valeur_capteur: str | None = None) -> float | None:
    """Prix du kWh en ce moment (€), ou None s'il n'est pas connu.

    Ordre : capteur de prix (valeur > 0), grille Tempo (couleur et période connues,
    prix renseigné), prix de base.
    """
    if prix.entite_prix:
        valeur = _flottant(valeur_capteur, -1.0)
        if valeur > 0:
            return valeur
    if couleur in prix.tarifs and heures_creuses is not None:
        tarif = prix.tarifs[couleur]["hc" if heures_creuses else "hp"]
        if tarif > 0:
            return tarif
    return prix.prix_base or None


# ----- Origine de l'électricité : réseau, batterie, solaire (0.18.0) ---------------------


@dataclass
class OrigineElectricite:
    """D'où vient l'électricité consommée en ce moment, et ce qu'elle coûte vraiment.

    Avec une batterie, l'électricité du jour vient surtout de la batterie (chargée la nuit en
    heures creuses, ou par le soleil) et des panneaux : la payer au prix du réseau du moment
    (heures pleines) la surestime. Bilan instantané des puissances :

    * charge = max(0, batterie), décharge = max(0, −batterie) ;
    * solaire vers la batterie = min(charge, production), réseau vers la batterie = le reste ;
    * consommation = (production − solaire vers batterie) + (réseau − réseau vers batterie) + décharge.

    La batterie est suivie comme un stock : son prix moyen ``prix_stock`` (€ par kWh stocké)
    mélange le prix du réseau au moment de chaque charge et 0 pour le solaire. L'énergie
    rendue coûte ``prix_stock / rendement`` (pertes de charge et de décharge).
    """

    stock_kwh: float = 0.0
    prix_stock: float | None = None
    derniere: datetime | None = None
    parts: dict[str, float] = field(default_factory=lambda: {"reseau": 1.0, "batterie": 0.0, "solaire": 0.0})
    _precedente: tuple | None = field(default=None, repr=False)

    def mettre_a_jour(self, maintenant: datetime, reseau_w: float, batterie_w: float, pv_w: float,
                      prix_reseau: float | None, prix_defaut_stock: float | None = None) -> dict[str, float]:
        """Met à jour le stock de la batterie et renvoie les parts de la consommation."""
        reseau = max(0.0, reseau_w)
        pv = max(0.0, pv_w)
        charge, decharge = max(0.0, batterie_w), max(0.0, -batterie_w)
        solaire_batt = min(charge, pv)
        reseau_batt = min(reseau, charge - solaire_batt)
        vers_conso = {"solaire": pv - solaire_batt, "reseau": reseau - reseau_batt, "batterie": decharge}
        # L'intervalle écoulé est compté avec les puissances de la lecture précédente
        # (elles valaient jusqu'à maintenant) ; au-delà de 15 min sans lecture, rien n'est compté.
        if self.derniere is not None and self._precedente is not None:
            heures = (maintenant - self.derniere).total_seconds() / 3600
            if 0 < heures <= 0.25:
                p_sol, p_res, p_dech, p_prix, p_defaut = self._precedente
                e_sol, e_res, e_dech = p_sol * heures / 1000, p_res * heures / 1000, p_dech * heures / 1000
                if e_sol + e_res > 0:
                    ancien = self.prix_stock if self.prix_stock is not None else (p_defaut or p_prix or 0.0)
                    valeur = self.stock_kwh * ancien + e_res * (p_prix or 0.0)
                    self.stock_kwh += e_sol + e_res
                    self.prix_stock = valeur / self.stock_kwh
                self.stock_kwh = max(0.0, self.stock_kwh - e_dech)
        self.derniere = maintenant
        self._precedente = (solaire_batt, reseau_batt, decharge, prix_reseau, prix_defaut_stock)
        total = sum(vers_conso.values())
        self.parts = {k: v / total for k, v in vers_conso.items()} if total > 0 else {"reseau": 1.0, "batterie": 0.0, "solaire": 0.0}
        return self.parts

    def prix_batterie(self, rendement: float, prix_defaut: float | None) -> float | None:
        """Prix d'un kWh rendu par la batterie (pertes comprises)."""
        base = self.prix_stock if self.prix_stock is not None else prix_defaut
        return base / max(rendement, 0.5) if base is not None else None

    def prix_effectif(self, prix_reseau: float | None, rendement: float, prix_defaut: float | None) -> float | None:
        """Prix moyen du kWh consommé en ce moment : réseau, batterie et solaire (gratuit)."""
        if prix_reseau is None:
            return None
        p_bat = self.prix_batterie(rendement, prix_defaut)
        return (self.parts["reseau"] * prix_reseau
                + self.parts["batterie"] * (p_bat if p_bat is not None else prix_reseau))

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON (stock de la batterie et son prix moyen)."""
        return {"stock_kwh": round(self.stock_kwh, 4), "prix_stock": self.prix_stock}

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any] | None) -> OrigineElectricite:
        """Reconstruit le suivi de la batterie."""
        donnees = donnees or {}
        prix = donnees.get("prix_stock")
        return cls(stock_kwh=max(0.0, _flottant(donnees.get("stock_kwh"))),
                   prix_stock=_flottant(prix) if prix is not None else None)


# solaire : énergie solaire utilisée (gain) ; hc : rattrapage du chauffe-eau en heures creuses (coût) ;
# chauffage : chauffages électriques sur le réseau (coût, 0.11.0)
# force : chauffe-eau forcé à la demande (0.14.3, coût)
# auxiliaire : électricité auxiliaire des chauffages, prise du poêle… (0.16.4, coût)
CATEGORIES = ("solaire", "hc", "chauffage", "force", "auxiliaire")


@dataclass
class SuiviSolaire:
    """Énergie utilisée par équipement et par jour : solaire (gain) et rattrapage HC (coût).

    ``jours`` : « AAAA-MM-JJ » -> catégorie -> équipement -> [kWh, €].
    ``lectures`` : équipement -> (heure, puissance W, catégorie, prix €/kWh) de la
    dernière lecture ; cette puissance et ce prix valent jusqu'à la lecture suivante.
    """

    jours: dict[str, dict[str, dict[str, list[float]]]] = field(default_factory=dict)
    lectures: dict[str, tuple[datetime, list[tuple[float, str, float | None]]]] = field(default_factory=dict)
    total_kwh: float = 0.0  # énergie solaire utilisée depuis le début (ne diminue jamais)

    def mettre_a_jour(self, maintenant: datetime, utilisations: dict[str, tuple[float, str, float | None]]) -> bool:
        """Compte l'énergie depuis la dernière lecture ; ``utilisations`` : équipement ->
        (puissance W, catégorie, prix €/kWh) en ce moment (absent = n'utilise rien).
        Renvoie vrai si de l'énergie a été comptée."""
        compte = False
        for cle, (depuis, lignes) in list(self.lectures.items()):
            heures = (maintenant - depuis).total_seconds() / 3600
            for watts, categorie, prix in lignes:
                if watts > 0 and heures > 0:
                    kwh = watts * heures / 1000
                    jour = self.jours.setdefault(depuis.date().isoformat(), {})
                    cumul = jour.setdefault(categorie, {}).setdefault(cle, [0.0, 0.0])
                    cumul[0] += kwh
                    cumul[1] += kwh * prix if prix else 0.0
                    if categorie == "solaire":
                        self.total_kwh += kwh
                    compte = True
        # 0.18.0 : un équipement peut avoir plusieurs lignes (coût réel + économie)
        self.lectures = {cle: (maintenant, list(v) if isinstance(v, list) else [v]) for cle, v in utilisations.items()}
        limite = (maintenant.date() - timedelta(days=JOURS_GARDES)).isoformat()
        for ancien in [j for j in self.jours if j < limite]:
            del self.jours[ancien]
        return compte

    def ajouter_energie(self, jour: date, categorie: str, cle: str, kwh: float, prix: float | None) -> None:
        """Ajoute une énergie déjà mesurée (compteur), sans passer par une puissance."""
        if kwh <= 0:
            return
        cumul = self.jours.setdefault(jour.isoformat(), {}).setdefault(categorie, {}).setdefault(cle, [0.0, 0.0])
        cumul[0] += kwh
        cumul[1] += kwh * prix if prix else 0.0

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON (sans les lectures : pas de comptage HA arrêté)."""
        return {"jours": self.jours, "total_kwh": self.total_kwh}

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any] | None) -> SuiviSolaire:
        """Reconstruit le suivi."""
        donnees = donnees or {}
        jours = {
            str(j): {
                str(cat): {str(e): [_flottant(v[0]), _flottant(v[1])] for e, v in eqs.items()}
                for cat, eqs in (cats or {}).items()
            }
            for j, cats in (donnees.get("jours") or {}).items()
        }
        return cls(jours=jours, total_kwh=_flottant(donnees.get("total_kwh")))


def bilan_solaire(suivi: SuiviSolaire, aujourd_hui: date, noms: dict[str, str] | None = None,
                  chauffe_eau: str | None = None) -> dict[str, Any]:
    """Énergie et euros par période (jour, mois, année), au total et par équipement.

    Solaire : gain (électricité réseau évitée) ; HC : coût du rattrapage en heures
    creuses. ``couverture_chauffe_eau`` : part solaire de l'énergie du chauffe-eau
    sur le mois.
    """
    noms = noms or {}
    periodes = {
        "jour": lambda j: j == aujourd_hui.isoformat(),
        "mois": lambda j: j[:7] == aujourd_hui.isoformat()[:7],
        "annee": lambda j: j[:4] == aujourd_hui.isoformat()[:4],
    }
    resultat: dict[str, Any] = {"total_kwh": round(suivi.total_kwh, 3)}
    for nom_periode, dans in periodes.items():
        somme: dict[str, dict[str, list[float]]] = {cat: {} for cat in CATEGORIES}
        for jour, cats in suivi.jours.items():
            if not dans(jour):
                continue
            for cat, eqs in cats.items():
                for eq, (kwh, eur) in eqs.items():
                    cumul = somme.setdefault(cat, {}).setdefault(eq, [0.0, 0.0])
                    cumul[0] += kwh
                    cumul[1] += eur
        bloc: dict[str, Any] = {}
        for cat in CATEGORIES:
            eqs = somme.get(cat, {})
            bloc[f"{cat}_kwh"] = round(sum(v[0] for v in eqs.values()), 3)
            bloc[f"{cat}_eur"] = round(sum(v[1] for v in eqs.values()), 2)
            bloc[f"{cat}_equipements"] = [
                {"entity_id": eq, "nom": noms.get(eq, eq), "kwh": round(v[0], 3), "eur": round(v[1], 2)}
                for eq, v in sorted(eqs.items(), key=lambda x: -x[1][0])
            ]
        resultat[nom_periode] = bloc
    if chauffe_eau:
        mois = resultat["mois"]
        sol = next((e["kwh"] for e in mois["solaire_equipements"] if e["entity_id"] == chauffe_eau), 0.0)
        hc = next((e["kwh"] for e in mois["hc_equipements"] if e["entity_id"] == chauffe_eau), 0.0)
        resultat["couverture_chauffe_eau"] = round(100 * sol / (sol + hc)) if sol + hc > 0 else None
    return resultat


# ----- Historique des coûts (vue « Coûts » de la carte, 0.11.0) --------------------------

PERIODES_COUTS = {"7j": 7, "31j": 31, "12m": 12}


def historique_couts(
    suivi: SuiviSolaire, stocks: list[tuple[Stock, SuiviStock]], aujourd_hui: date, periode: str = "7j",
) -> dict[str, Any]:
    """Coûts par jour (7 ou 31 jours) ou par mois (12 mois), par poste, et total comparé.

    Postes : ``chauffage`` (électricité réseau des chauffages), ``auxiliaire`` (prise du
    poêle…), ``hc`` (rattrapage du chauffe-eau en heures creuses), ``force`` (chauffe-eau
    forcé), un poste par stock (consommation × prix unitaire), et ``solaire`` (gain).

    0.16.4 : ``total`` est le **coût réel** (ce qui a été payé). L'énergie solaire n'est
    jamais dans les postes de coût — un équipement alimenté par le surplus est compté en
    « solaire », pas en « chauffage » : retrancher le gain du coût le comptait deux fois.
    ``sans_solaire`` = coût réel + gain : ce qu'aurait coûté la même énergie sans panneaux.
    """
    n = PERIODES_COUTS.get(periode, 7)
    mensuel = periode == "12m"

    def cle_de(jour: str) -> str:
        return jour[:7] if mensuel else jour

    if mensuel:
        cles, annee, mois = [], aujourd_hui.year, aujourd_hui.month
        for _ in range(2 * n):
            cles.append(f"{annee:04d}-{mois:02d}")
            mois -= 1
            if mois == 0:
                annee, mois = annee - 1, 12
        cles.reverse()
    else:
        cles = [(aujourd_hui - timedelta(days=k)).isoformat() for k in range(2 * n - 1, -1, -1)]
    postes_stock = [(s.id, s.nom) for s, _ in stocks]
    seaux = {c: {"chauffage": 0.0, "auxiliaire": 0.0, "hc": 0.0, "force": 0.0, "solaire": 0.0,
                 **{i: 0.0 for i, _ in postes_stock}} for c in cles}
    kwh = {c: {"chauffage": 0.0, "auxiliaire": 0.0, "hc": 0.0, "force": 0.0, "solaire": 0.0} for c in cles}
    for jour, cats in suivi.jours.items():
        cle = cle_de(jour)
        if cle not in seaux:
            continue
        for cat, eqs in cats.items():
            if cat in ("chauffage", "auxiliaire", "hc", "force", "solaire"):
                seaux[cle][cat] += sum(v[1] for v in eqs.values())
                kwh[cle][cat] += sum(v[0] for v in eqs.values())
    for stock, suivi_stock in stocks:
        for jour, quantite in suivi_stock.jours.items():
            cle = cle_de(jour)
            if cle in seaux:
                seaux[cle][stock.id] += quantite * stock.prix_unitaire

    def total(liste: list[str]) -> float:
        """Coût réel : tous les postes sauf le gain solaire (qui n'a rien coûté)."""
        return round(sum(sum(v for p, v in seaux[c].items() if p != "solaire") for c in liste), 2)

    courantes, precedentes = cles[n:], cles[:n]
    return {
        "periode": periode,
        "postes": [["chauffage", tr("Électricité chauffage")], ["auxiliaire", tr("Électricité auxiliaire (poêle…)")],
                   *[[i, nom] for i, nom in postes_stock],
                   ["hc", tr("Chauffe-eau en heures creuses")], ["force", tr("Chauffe-eau forcé")], ["solaire", tr("Gain solaire")]],
        "barres": [
            {"cle": c, **{p: round(v, 2) for p, v in seaux[c].items()},
             "kwh": {p: round(v, 2) for p, v in kwh[c].items()}}
            for c in courantes
        ],
        "total": total(courantes),
        "total_precedent": total(precedentes),
        "gain_solaire": round(sum(seaux[c]["solaire"] for c in courantes), 2),
        "sans_solaire": round(total(courantes) + sum(seaux[c]["solaire"] for c in courantes), 2),
    }

