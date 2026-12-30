"""Modèle de données de Chauffage intelligent sur mesure.

Hiérarchie (voir le cahier des charges, section « Modèle de données ») :

    Chauffage -> Modèle -> (saison) Programme saisonnier -> (jour) Planning -> Plages

* Un **planning** porte un nom, s'applique à certains jours de la semaine et
  définit pour chacun de ces jours une liste de plages (heure de début +
  température).
* Un **programme saisonnier** affecte à chaque jour de la semaine un seul
  planning, pour une saison donnée.
* Un **modèle** associe à chaque saison un programme saisonnier et un mode
  HVAC (chauffage, climatisation ou arrêt).
* Un **chauffage** est une entité ``climate`` de Home Assistant, avec son
  modèle actif et ses réglages propres.

Toutes les classes savent se convertir en dictionnaire (``vers_dict``) et se
reconstruire depuis un dictionnaire (``depuis_dict``) pour le stockage JSON.
"""
from __future__ import annotations

from dataclasses import MISSING, dataclass, field, fields
import unicodedata
from typing import Any

from .energie import PrixElectricite, Stock
from .prevision import ReglagesPrevision
from .vacances import ReglagesVacances
from .prevision_courte import ReglagesPrevisionCourte
from .bilan import ReglagesBilan
from .droits import ReglagesDroits
from .tempo import ReglagesTempo
from .quota import ReglagesDureeQuotidienne
from .textes import n_

# Index des jours : identique à ``datetime.weekday()`` (0 = lundi).
JOURS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")

# Valeurs renvoyées par ``sensor.saison`` (intégration Saison de Home Assistant).
SAISONS = ("spring", "summer", "autumn", "winter")
NOMS_SAISONS = {
    "spring": n_("Printemps"),
    "summer": n_("Été"),
    "autumn": n_("Automne"),
    "winter": n_("Hiver"),
}  # 0.21.0 : à traduire avec tr() à l'affichage

# Modes HVAC qu'un modèle peut imposer pour une saison.
MODES_HVAC_MODELE = ("heat", "cool", "off")

# Action appliquée quand un chauffage doit être arrêté.
ARRET_OFF = "off"  # hvac_mode = off (poêles, thermostats virtuels)
ARRET_HORS_GEL = "hors_gel"  # hvac_mode = heat à la température hors-gel (radiateurs Overkiz)
ACTIONS_ARRET = (ARRET_OFF, ARRET_HORS_GEL)

MINUTES_PAR_JOUR = 24 * 60

# Couleurs Tempo (valeurs normalisées) et périodes
COULEURS_TEMPO = ("bleu", "blanc", "rouge")
PERIODES_TEMPO = ("hc", "hp")

# Critères de température extérieure
CRITERE_AUCUN = "aucun"
CRITERE_INFERIEUR = "inferieur"  # actif sous le seuil
CRITERE_SUPERIEUR = "superieur"  # actif au-dessus du seuil
CRITERE_ENTRE = "entre"  # actif entre seuil et seuil2
CRITERES_TEMP_EXT = (CRITERE_AUCUN, CRITERE_INFERIEUR, CRITERE_SUPERIEUR, CRITERE_ENTRE)


def grille_tempo_defaut() -> dict[str, dict[str, bool]]:
    """Grille Tempo par défaut : les 6 cases actives."""
    return {couleur: {"hc": True, "hp": True} for couleur in COULEURS_TEMPO}


@dataclass
class Plage:
    """Une plage horaire : heure de début (en minutes depuis minuit) et consigne.

    ``arret`` (0.16.7) : la plage met le chauffage à l'arrêt (action d'arrêt du
    chauffage : « off », ou hors-gel s'il est réglé ainsi) au lieu d'une consigne ;
    utile pour une climatisation ou un poêle qu'on veut éteindre sur un créneau.
    La température est gardée (elle revient si on décoche l'arrêt).
    """

    debut: int
    temperature: float
    arret: bool = False

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON (``arret`` seulement s'il est vrai)."""
        donnees: dict[str, Any] = {"debut": self.debut, "temperature": self.temperature}
        if self.arret:
            donnees["arret"] = True
        return donnees

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any]) -> Plage:
        """Reconstruit l'objet depuis le stockage JSON."""
        return cls(debut=int(donnees["debut"]), temperature=float(donnees["temperature"]),
                   arret=bool(donnees.get("arret", False)))


@dataclass
class Planning:
    """Planning nommé : des plages pour chacun de ses jours d'application."""

    id: str
    nom: str
    jours: list[int] = field(default_factory=list)
    plages: dict[int, list[Plage]] = field(default_factory=dict)

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON."""
        return {
            "id": self.id,
            "nom": self.nom,
            "jours": sorted(self.jours),
            # Les clés JSON sont des chaînes : "0" pour lundi, etc.
            "plages": {
                str(jour): [p.vers_dict() for p in plages]
                for jour, plages in sorted(self.plages.items())
            },
        }

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any]) -> Planning:
        """Reconstruit l'objet depuis le stockage JSON."""
        return cls(
            id=str(donnees["id"]),
            nom=str(donnees["nom"]),
            jours=[int(j) for j in donnees.get("jours", [])],
            plages={
                int(jour): [Plage.depuis_dict(p) for p in plages]
                for jour, plages in donnees.get("plages", {}).items()
            },
        )


@dataclass
class Programme:
    """Programme saisonnier : un planning par jour de la semaine."""

    id: str
    nom: str
    saison: str
    jours: dict[int, str] = field(default_factory=dict)  # jour -> id du planning

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON."""
        return {
            "id": self.id,
            "nom": self.nom,
            "saison": self.saison,
            "jours": {str(j): p for j, p in sorted(self.jours.items())},
        }

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any]) -> Programme:
        """Reconstruit l'objet depuis le stockage JSON."""
        return cls(
            id=str(donnees["id"]),
            nom=str(donnees["nom"]),
            saison=str(donnees["saison"]),
            jours={int(j): str(p) for j, p in donnees.get("jours", {}).items()},
        )


@dataclass
class Modele:
    """Modèle : un programme saisonnier et un mode HVAC par saison."""

    id: str
    nom: str
    programmes: dict[str, str] = field(default_factory=dict)  # saison -> id du programme
    modes_hvac: dict[str, str] = field(default_factory=dict)  # saison -> heat / cool / off

    def mode_hvac(self, saison: str) -> str:
        """Mode HVAC de la saison ; par défaut chauffage, sauf l'été en climatisation."""
        return self.modes_hvac.get(saison, "cool" if saison == "summer" else "heat")

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON."""
        return {
            "id": self.id,
            "nom": self.nom,
            "programmes": dict(self.programmes),
            "modes_hvac": dict(self.modes_hvac),
        }

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any]) -> Modele:
        """Reconstruit l'objet depuis le stockage JSON."""
        return cls(
            id=str(donnees["id"]),
            nom=str(donnees["nom"]),
            programmes={str(s): str(p) for s, p in donnees.get("programmes", {}).items()},
            modes_hvac={str(s): str(m) for s, m in donnees.get("modes_hvac", {}).items()},
        )


_ALIAS_SAISONS = {
    "spring": "spring", "printemps": "spring",
    "summer": "summer", "ete": "summer",
    "autumn": "autumn", "automne": "autumn", "fall": "autumn",
    "winter": "winter", "hiver": "winter", "hivers": "winter",
}


def normaliser_saison(texte: str | None) -> str | None:
    """« winter », « Hiver », « hivers », « Été »… -> clé de saison ; inconnue -> None.

    Le capteur de saison de Home Assistant donne spring / summer / autumn /
    winter, mais un capteur ou une liste de test peut être en français.
    """
    if not texte:
        return None
    simple = unicodedata.normalize("NFD", str(texte)).encode("ascii", "ignore").decode().strip().lower()
    return _ALIAS_SAISONS.get(simple)


def _depuis_simple(cls: type, donnees: dict[str, Any] | None) -> Any:
    """Reconstruit une petite classe « à plat » : chaque champ absent prend sa valeur par défaut.

    Le type de la valeur par défaut sert à convertir la valeur lue (float,
    int, bool, str) ; un champ dont le défaut est None garde la valeur telle quelle.
    """
    donnees = donnees or {}
    valeurs: dict[str, Any] = {}
    for champ in fields(cls):
        if champ.name not in donnees:
            continue
        valeur = donnees[champ.name]
        if champ.default is not MISSING and champ.default is not None and valeur is not None:
            type_defaut = type(champ.default)
            if type_defaut in (float, int, bool, str):
                valeur = type_defaut(valeur)
        valeurs[champ.name] = valeur
    return cls(**valeurs)


def _vers_simple(objet: Any) -> dict[str, Any]:
    """Dictionnaire des champs d'une petite classe « à plat »."""
    return {champ.name: getattr(objet, champ.name) for champ in fields(objet)}


@dataclass
class Actionneur:
    """Actionneur associé à un chauffage (lot 3), par exemple un module fil pilote NodOn.

    Le thermostat reçoit la consigne (Overkiz) ; l'actionneur commande la marche
    réelle : ``valeur_marche`` quand le chauffage doit chauffer (voir ``marche``),
    ``valeur_arret`` sinon. Pour un ``switch`` ou un
    ``input_boolean``, les valeurs sont « on » et « off ».
    """

    entity_id: str = ""
    valeur_marche: str = "comfort"
    valeur_arret: str = "frost_protection"
    # Quand mettre l'actionneur en marche :
    #  - "chauffe"  : seulement si la consigne décidée dépasse la température hors-gel
    #                 (une plage de planning à 7 °C laisse donc le fil pilote en hors-gel) ;
    #  - "solaire"  : seulement quand la cascade du surplus solaire active ce chauffage ;
    #  - "decision" : dès que la décision n'est pas une action d'arrêt (comportement
    #                 des versions ≤ 0.7.1).
    marche: str = "chauffe"

    vers_dict = _vers_simple

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any] | None) -> Actionneur | None:
        """Reconstruit l'actionneur ; None si aucune entité n'est choisie."""
        if not donnees or not donnees.get("entity_id"):
            return None
        return _depuis_simple(cls, donnees)


@dataclass
class ParticipationSolaire:
    """Participation d'un équipement à la cascade du surplus solaire (lot 3)."""

    participe: bool = False
    rang: int = 1  # ordre d'activation : 1 en premier
    puissance_w: float = 1000.0  # puissance nominale, comparée au surplus
    # 0.13.3 : « fixe » = consigne_surplus imposée pendant le surplus (radiateurs dédiés,
    # planning en hors-gel) ; « bonus » = planning + bonus, borné par consigne_max/min.
    mode_consigne: str = "bonus"
    consigne_surplus: float = 22.0
    bonus: float = 2.0  # thermostats : +bonus en chauffage, -bonus en climatisation
    consigne_max: float = 24.0  # jamais dépassée en chauffage avec le bonus
    consigne_min: float = 22.0  # jamais dépassée en climatisation avec le bonus
    leve_conditions: bool = False  # activé par le surplus : Tempo et température extérieure ignorés
    # Soumis à l'autorisation générale de la cascade (entité « Seulement si cette entité est on ») :
    # entité à « off » -> cet équipement est retiré de la cascade, les autres continuent.
    suit_autorisation: bool = True
    # Gains du surplus solaire : capteur de puissance réelle (W) ; vide = puissance_w déclarée
    entite_puissance: str = ""

    vers_dict = _vers_simple

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any] | None) -> ParticipationSolaire:
        """Reconstruit la participation (valeurs par défaut si absente)."""
        return _depuis_simple(cls, donnees)


@dataclass
class Relais:
    """Relais en marche / arrêt piloté par la cascade solaire (lot 3).

    Exemples : radiateur sur prise, chauffe-eau, module fil pilote seul.
    Un relais est allumé quand la cascade l'active, éteint sinon, et toujours
    éteint en mode Arrêt.
    """

    entity_id: str
    nom: str | None = None
    valeur_marche: str = "on"
    valeur_arret: str = "off"
    solaire: ParticipationSolaire = field(
        default_factory=lambda: ParticipationSolaire(participe=True)
    )
    # Durée de chauffe quotidienne (cumulus) : plafond solaire et rattrapage en HC
    quotidien: ReglagesDureeQuotidienne = field(default_factory=ReglagesDureeQuotidienne)
    # Forçage (0.14.3) : durée proposée et fin anticipée quand l'eau est chaude
    forcage_min: float = 60.0
    forcage_fin_chaude: bool = True

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON."""
        return {
            "entity_id": self.entity_id,
            "nom": self.nom,
            "valeur_marche": self.valeur_marche,
            "valeur_arret": self.valeur_arret,
            "solaire": self.solaire.vers_dict(),
            "quotidien": self.quotidien.vers_dict(),
            "forcage_min": self.forcage_min,
            "forcage_fin_chaude": self.forcage_fin_chaude,
        }

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any]) -> Relais:
        """Reconstruit le relais depuis le stockage JSON."""
        return cls(
            entity_id=str(donnees["entity_id"]),
            nom=donnees.get("nom"),
            valeur_marche=str(donnees.get("valeur_marche", "on")),
            valeur_arret=str(donnees.get("valeur_arret", "off")),
            solaire=ParticipationSolaire.depuis_dict(
                donnees.get("solaire") or {"participe": True}
            ),
            quotidien=ReglagesDureeQuotidienne.depuis_dict(donnees.get("quotidien")),
            forcage_min=_duree_forcage(donnees.get("forcage_min")),
            forcage_fin_chaude=bool(donnees.get("forcage_fin_chaude", True)),
        )


@dataclass
class ReglagesOuvertures:
    """Réglages généraux de la détection d'ouverture (lot 3)."""

    actif: bool = False
    delai_ouverture_min: float = 2.0  # ouvert depuis plus de X min -> chauffage éteint
    delai_fermeture_min: float = 1.0  # fermé depuis plus de Y min -> reprise
    # Action à l'ouverture : « hors_gel » (thermostat en chauffe à sa température
    # hors-gel, par défaut) ou « arret_chauffage » (action d'arrêt du chauffage)
    action: str = "hors_gel"

    vers_dict = _vers_simple

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any] | None) -> ReglagesOuvertures:
        """Reconstruit les réglages (valeurs par défaut si absents)."""
        return _depuis_simple(cls, donnees)


SOURCE_INJECTION = "injection"  # la puissance réinjectée sur le réseau est mesurée
SOURCE_ESTIMATION = "estimation"  # injection interdite : production estimée - consommation


@dataclass
class ReglagesSolaire:
    """Réglages généraux du surplus solaire en cascade (lot 3).

    Deux façons de mesurer le surplus :

    * ``injection`` : capteur de puissance réseau ; le surplus est la puissance
      réinjectée. ``reseau_positif_soutirage`` dit si une valeur positive
      signifie soutirage (cas Victron) ou injection.
    * ``estimation`` (injection interdite) : production potentielle
      (capteur de production ou d'irradiance × facteur) moins la consommation
      réelle ; la puissance de charge de la batterie compte aussi comme surplus.
    """

    actif: bool = False
    source: str = SOURCE_INJECTION
    entite_reseau: str = ""  # puissance réseau (W)
    reseau_positif_soutirage: bool = True
    entite_production: str = ""  # production estimée (W) ou irradiance (W/m²)
    facteur_production: float = 1.0  # irradiance : W/m² × facteur ; production : × 0,95...
    entite_consommation: str = ""  # consommation de la maison (W)
    entite_batterie_puissance: str = ""  # positive = charge, négative = décharge (W)
    entite_batterie_soc: str = ""  # état de charge (%)
    soc_min: float = 90.0  # rien n'est activé sous ce seuil
    marge_w: float = 200.0
    delai_activation_min: float = 5.0  # surplus confirmé avant d'activer le suivant
    delai_desactivation_min: float = 3.0  # déficit confirmé avant de couper le dernier
    intervalle_activation_min: float = 1.0  # au plus une activation par intervalle
    repos_min: float = 5.0  # un équipement coupé attend ce délai avant d'être réactivé
    autoriser_absent: bool = False  # actif aussi en mode Absent (sinon Présent seul)
    entite_autorisation: str = ""  # optionnel : cascade active seulement si « on »
    # 0.13.0 : priorité avec saut et retour (ou ordre strict des rangs)
    mode_cascade: str = "saut"  # saut | strict
    delai_retour_min: float = 5.0  # surplus possible confirmé avant de déloger un moins prioritaire
    marche_min_delogement_min: float = 10.0  # un équipement n'est pas délogé avant ce temps de marche
    seuil_satisfait_pct: float = 10.0  # en marche sous ce % de sa puissance : « satisfait »
    delai_satisfait_min: float = 5.0  # durée sous le seuil avant d'être considéré satisfait
    # 0.13.1 : surplus lissé et batterie tampon
    lissage_min: float = 3.0  # décisions sur la moyenne du surplus des N dernières minutes (0 : instantané)
    tampon_soc: float = 85.0  # au-dessus, un déficit passager est pris sur la batterie (0 : désactivé)
    tampon_max_w: float = 1500.0  # décharge de la batterie tolérée au plus
    tampon_duree_min: float = 15.0  # durée d'affilée au plus ; au-delà, la coupure reprend

    vers_dict = _vers_simple

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any] | None) -> ReglagesSolaire:
        """Reconstruit les réglages (valeurs par défaut si absents)."""
        return _depuis_simple(cls, donnees)


@dataclass
class ReglagesAnticipation:
    """Réglages généraux de l'anticipation du retour (lot 3)."""

    historique_jours: int = 21  # retours pris en compte (jours glissants)
    retours_min: int = 3  # en dessous, l'heure manuelle est utilisée
    retard_max_min: float = 60.0  # pas de retour X min après l'heure prévue -> consigne z

    vers_dict = _vers_simple

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any] | None) -> ReglagesAnticipation:
        """Reconstruit les réglages (valeurs par défaut si absents)."""
        return _depuis_simple(cls, donnees)


@dataclass
class Chauffage:
    """Un chauffage piloté (entité ``climate``) et ses réglages propres."""

    entity_id: str
    nom: str | None = None  # nom d'affichage local, visible seulement dans l'intégration
    modele_id: str | None = None
    exclu: bool = False  # exclu de la gestion : aucune commande, sauf en mode Arrêt
    zone_active: bool = True  # zone désactivée = action d'arrêt, sans sortir de la gestion
    action_arret: str = ARRET_OFF
    temperature_hors_gel: float = 7.0
    consigne_min: float | None = None
    consigne_max: float | None = None
    invite: bool = False  # concerné par le mode Invité
    consigne_invite: float | None = None  # vide = consigne invité générale
    # Lot 2 : condition Tempo (grille couleur x heures creuses / pleines)
    tempo_actif: bool = False
    tempo_grille: dict[str, dict[str, bool]] = field(default_factory=grille_tempo_defaut)
    # 0.20.0 : chauffe permise si Tempo est indisponible (panne d'Internet, du service ou
    # du capteur) ; None = réglage général « Tempo indisponible » de l'onglet Général
    tempo_secours: bool | None = None
    # Lot 2 : condition de température extérieure, par saison :
    # {"winter": {"critere": "inferieur", "seuil": 15, "seuil2": None}, ...}
    temp_ext: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Lot 2 : cycles propres à l'appareil, en minutes
    duree_demarrage: float = 0.0  # cycle de démarrage (poêle : chargement, allumage)
    duree_arret: float = 0.0  # cycle d'arrêt (poêle : nettoyage, refroidissement)
    marche_min: float = 0.0  # durée minimale de marche
    arret_min: float = 0.0  # durée minimale d'arrêt
    # Lot 3 : capteurs d'ouverture (binary_sensor) qui coupent ce chauffage
    ouvertures: list[str] = field(default_factory=list)
    # Lot 3 : actionneur associé (fil pilote), ou None
    actionneur: Actionneur | None = None
    # Lot 3 : participation à la cascade du surplus solaire
    solaire: ParticipationSolaire = field(default_factory=ParticipationSolaire)
    # Lot 3 : préchauffage avant le retour prévu (inertie du chauffage), en minutes
    preavance_min: float = 60.0
    # Suit le mode Absent (consigne d'absence) ; décoché : garde son planning quand tout le monde est absent
    suit_absence: bool = True

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON."""
        return {
            "entity_id": self.entity_id,
            "nom": self.nom,
            "modele_id": self.modele_id,
            "exclu": self.exclu,
            "zone_active": self.zone_active,
            "action_arret": self.action_arret,
            "temperature_hors_gel": self.temperature_hors_gel,
            "consigne_min": self.consigne_min,
            "consigne_max": self.consigne_max,
            "invite": self.invite,
            "consigne_invite": self.consigne_invite,
            "tempo_actif": self.tempo_actif,
            "tempo_grille": {c: dict(p) for c, p in self.tempo_grille.items()},
            "tempo_secours": self.tempo_secours,
            "temp_ext": {s: dict(c) for s, c in self.temp_ext.items()},
            "duree_demarrage": self.duree_demarrage,
            "duree_arret": self.duree_arret,
            "marche_min": self.marche_min,
            "arret_min": self.arret_min,
            "ouvertures": list(self.ouvertures),
            "actionneur": self.actionneur.vers_dict() if self.actionneur else None,
            "solaire": self.solaire.vers_dict(),
            "preavance_min": self.preavance_min,
            "suit_absence": self.suit_absence,
        }

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any]) -> Chauffage:
        """Reconstruit l'objet depuis le stockage JSON."""
        def flottant(cle: str) -> float | None:
            """Valeur décimale du champ, ou None s'il est vide."""
            valeur = donnees.get(cle)
            return None if valeur is None else float(valeur)

        return cls(
            entity_id=str(donnees["entity_id"]),
            nom=donnees.get("nom"),
            modele_id=donnees.get("modele_id"),
            exclu=bool(donnees.get("exclu", False)),
            zone_active=bool(donnees.get("zone_active", True)),
            action_arret=str(donnees.get("action_arret", ARRET_OFF)),
            temperature_hors_gel=float(donnees.get("temperature_hors_gel", 7.0)),
            consigne_min=flottant("consigne_min"),
            consigne_max=flottant("consigne_max"),
            invite=bool(donnees.get("invite", False)),
            consigne_invite=flottant("consigne_invite"),
            tempo_actif=bool(donnees.get("tempo_actif", False)),
            tempo_grille=_lire_grille(donnees.get("tempo_grille")),
            tempo_secours=(None if donnees.get("tempo_secours") is None else bool(donnees.get("tempo_secours"))),
            temp_ext={
                str(saison): {
                    "critere": str(c.get("critere", CRITERE_AUCUN)),
                    "seuil": None if c.get("seuil") is None else float(c["seuil"]),
                    "seuil2": None if c.get("seuil2") is None else float(c["seuil2"]),
                }
                for saison, c in (donnees.get("temp_ext") or {}).items()
            },
            duree_demarrage=float(donnees.get("duree_demarrage", 0) or 0),
            duree_arret=float(donnees.get("duree_arret", 0) or 0),
            marche_min=float(donnees.get("marche_min", 0) or 0),
            arret_min=float(donnees.get("arret_min", 0) or 0),
            ouvertures=[str(e) for e in donnees.get("ouvertures") or []],
            actionneur=Actionneur.depuis_dict(donnees.get("actionneur")),
            solaire=ParticipationSolaire.depuis_dict(donnees.get("solaire")),
            preavance_min=float(donnees.get("preavance_min", 60) or 0),
            suit_absence=bool(donnees.get("suit_absence", True)),
        )


def _lire_grille(donnees: dict[str, Any] | None) -> dict[str, dict[str, bool]]:
    """Grille Tempo relue depuis le stockage ; les cases absentes sont actives."""
    grille = grille_tempo_defaut()
    for couleur, periodes in (donnees or {}).items():
        if couleur in grille:
            for periode, actif in periodes.items():
                if periode in PERIODES_TEMPO:
                    grille[couleur][periode] = bool(actif)
    return grille


@dataclass
class Personne:
    """Personne suivie pour la présence (lot 2).

    La distance au domicile est lue sur ``capteur_distance`` (intégration
    Proximité, en m ou km) ; à défaut, l'état de l'entité ``person`` (home /
    not_home) est utilisé.
    """

    entity_id: str  # person.xxx
    nom: str | None = None
    capteur_distance: str | None = None
    rayon_km: float = 19.0
    # Lot 3 : anticipation du retour
    anticipation: bool = False
    seuil_anticipation_km: float | None = None  # vide = rayon + 10 km
    # Heure de retour manuelle par jour ("0" = lundi), en minutes depuis minuit
    heures_retour: dict[str, int] = field(default_factory=dict)
    preferer_manuel: bool = False  # utiliser l'heure manuelle même avec un historique suffisant

    @property
    def seuil_km(self) -> float:
        """Seuil d'anticipation effectif, toujours plus grand que le rayon de présence."""
        seuil = self.seuil_anticipation_km
        if seuil is None or seuil <= self.rayon_km:
            return self.rayon_km + 10.0
        return seuil

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON."""
        return {
            "entity_id": self.entity_id,
            "nom": self.nom,
            "capteur_distance": self.capteur_distance,
            "rayon_km": self.rayon_km,
            "anticipation": self.anticipation,
            "seuil_anticipation_km": self.seuil_anticipation_km,
            "heures_retour": dict(self.heures_retour),
            "preferer_manuel": self.preferer_manuel,
        }

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any]) -> Personne:
        """Reconstruit l'objet depuis le stockage JSON."""
        return cls(
            entity_id=str(donnees["entity_id"]),
            nom=donnees.get("nom"),
            capteur_distance=donnees.get("capteur_distance") or None,
            rayon_km=float(donnees.get("rayon_km", 19.0)),
            anticipation=bool(donnees.get("anticipation", False)),
            seuil_anticipation_km=(
                None
                if donnees.get("seuil_anticipation_km") in (None, "")
                else float(donnees["seuil_anticipation_km"])
            ),
            heures_retour={
                str(j): int(m) for j, m in (donnees.get("heures_retour") or {}).items() if m is not None
            },
            preferer_manuel=bool(donnees.get("preferer_manuel", False)),
        )


@dataclass
class Interrupteur:
    """Interrupteur physique qui commande un mode (lot 2).

    ``actions`` associe une valeur remontée par l'entité (type d'événement,
    valeur d'action, « on » / « off ») à un mode : automatique, present_force
    ou invite. Le mode Arrêt ne peut jamais être commandé par un interrupteur.

    ``type`` :

    * ``impulsion`` : chaque appui envoie une valeur ; le Présent forcé dure
      jusqu'à minuit ;
    * ``bascule`` : l'interrupteur reste dans sa position ; à minuit, fin du
      Présent forcé et l'intégration remet l'interrupteur dans la position
      ``etat_repos`` (« off » par défaut, ou une option de liste).

    ``fin_au_retour`` : le Présent forcé demandé par cet interrupteur se
    termine aussi au retour d'une personne (non par défaut : jusqu'à minuit).
    """

    entity_id: str
    actions: dict[str, str] = field(default_factory=dict)
    type: str = "impulsion"  # impulsion / bascule
    etat_repos: str = "off"
    fin_au_retour: bool = False

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON."""
        return {
            "entity_id": self.entity_id,
            "actions": dict(self.actions),
            "type": self.type,
            "etat_repos": self.etat_repos,
            "fin_au_retour": self.fin_au_retour,
        }

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any]) -> Interrupteur:
        """Reconstruit l'objet depuis le stockage JSON (mode Arrêt écarté)."""
        actions = {
            str(valeur): str(mode)
            for valeur, mode in (donnees.get("actions") or {}).items()
            if mode in ("automatique", "present_force", "invite")
        }
        type_inter = donnees.get("type", "impulsion")
        return cls(
            entity_id=str(donnees["entity_id"]),
            actions=actions,
            type=type_inter if type_inter in ("impulsion", "bascule") else "impulsion",
            etat_repos=str(donnees.get("etat_repos") or "off"),
            fin_au_retour=bool(donnees.get("fin_au_retour", False)),
        )


@dataclass
class Reglages:
    """Réglages généraux."""

    # Consigne z du mode Absent, par saison (été : consigne de climatisation).
    consigne_absence: dict[str, float] = field(
        default_factory=lambda: {"spring": 16.0, "summer": 28.0, "autumn": 16.0, "winter": 16.0}
    )
    consigne_invite: float = 22.0  # consigne y générale du mode Invité
    duree_invite_h: float = 4.0  # durée X par défaut du mode Invité
    pas_consigne: float = 0.5  # pas utilisé si le thermostat n'en déclare pas
    reimposer_arret: bool = True  # rééteindre un thermostat rallumé pendant le mode Arrêt
    entite_saison: str = "sensor.saison"  # capteur de saison (valeurs spring / summer / autumn / winter)
    # Banc d'essai : input_datetime donnant l'heure du planning (vide = heure réelle)
    entite_heure_simulee: str = ""
    # Lot 2 : présence
    personnes: list[Personne] = field(default_factory=list)
    delai_absence_min: float = 30.0  # tout le monde hors rayon depuis ce délai -> Absent
    interrupteurs: list[Interrupteur] = field(default_factory=list)
    # Lot 2 : Tempo
    entite_tempo_couleur: str = "sensor.rte_tempo_couleur_actuelle"
    entite_tempo_hc: str = "binary_sensor.rte_tempo_heures_creuses"
    ignorer_tempo: bool = False  # interrupteur général : toutes les grilles vraies
    tempo_indisponible_vrai: bool = True  # capteur indisponible : condition vraie
    tempo: ReglagesTempo = field(default_factory=ReglagesTempo)  # 0.20.0 : source Tempo
    # Lot 2 : température extérieure
    entite_temp_ext: str = "sensor.temperature_exterieure"
    temp_ext_hysteresis: float = 0.5
    temp_ext_delai_min: float = 10.0
    temp_ext_indisponible_vrai: bool = True
    # Lot 2 : chute brutale de température dans une pièce (porte ouverte...)
    chute_seuil: float = 1.5  # °C perdus en 5 minutes
    chute_gel_min: float = 15.0  # aucune décision pendant ce délai
    # 0.16.9 : un changement du thermostat dans ce délai après une commande de l'intégration
    # est un retour de l'appareil (climatisation par le cloud…), pas un réglage manuel
    delai_echo_s: float = 120.0
    # Lot 3
    ouvertures: ReglagesOuvertures = field(default_factory=ReglagesOuvertures)
    solaire: ReglagesSolaire = field(default_factory=ReglagesSolaire)
    anticipation: ReglagesAnticipation = field(default_factory=ReglagesAnticipation)

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON."""
        return {
            "consigne_absence": dict(self.consigne_absence),
            "consigne_invite": self.consigne_invite,
            "duree_invite_h": self.duree_invite_h,
            "pas_consigne": self.pas_consigne,
            "reimposer_arret": self.reimposer_arret,
            "entite_saison": self.entite_saison,
            "entite_heure_simulee": self.entite_heure_simulee,
            "personnes": [p.vers_dict() for p in self.personnes],
            "delai_absence_min": self.delai_absence_min,
            "interrupteurs": [i.vers_dict() for i in self.interrupteurs],
            "entite_tempo_couleur": self.entite_tempo_couleur,
            "entite_tempo_hc": self.entite_tempo_hc,
            "ignorer_tempo": self.ignorer_tempo,
            "tempo_indisponible_vrai": self.tempo_indisponible_vrai,
            "tempo": self.tempo.vers_dict(),
            "entite_temp_ext": self.entite_temp_ext,
            "temp_ext_hysteresis": self.temp_ext_hysteresis,
            "temp_ext_delai_min": self.temp_ext_delai_min,
            "temp_ext_indisponible_vrai": self.temp_ext_indisponible_vrai,
            "chute_seuil": self.chute_seuil,
            "chute_gel_min": self.chute_gel_min,
            "delai_echo_s": self.delai_echo_s,
            "ouvertures": self.ouvertures.vers_dict(),
            "solaire": self.solaire.vers_dict(),
            "anticipation": self.anticipation.vers_dict(),
        }

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any]) -> Reglages:
        """Reconstruit l'objet depuis le stockage JSON."""
        defaut = cls()
        absence = dict(defaut.consigne_absence)
        absence.update({str(s): float(t) for s, t in donnees.get("consigne_absence", {}).items()})
        return cls(
            consigne_absence=absence,
            consigne_invite=float(donnees.get("consigne_invite", defaut.consigne_invite)),
            duree_invite_h=float(donnees.get("duree_invite_h", defaut.duree_invite_h)),
            pas_consigne=float(donnees.get("pas_consigne", defaut.pas_consigne)),
            reimposer_arret=bool(donnees.get("reimposer_arret", defaut.reimposer_arret)),
            entite_saison=str(donnees.get("entite_saison", defaut.entite_saison)),
            entite_heure_simulee=str(donnees.get("entite_heure_simulee") or ""),
            personnes=[Personne.depuis_dict(p) for p in donnees.get("personnes", [])],
            delai_absence_min=float(donnees.get("delai_absence_min", defaut.delai_absence_min)),
            interrupteurs=[Interrupteur.depuis_dict(i) for i in donnees.get("interrupteurs", [])],
            entite_tempo_couleur=str(donnees.get("entite_tempo_couleur", defaut.entite_tempo_couleur)),
            entite_tempo_hc=str(donnees.get("entite_tempo_hc", defaut.entite_tempo_hc)),
            ignorer_tempo=bool(donnees.get("ignorer_tempo", defaut.ignorer_tempo)),
            tempo_indisponible_vrai=bool(
                donnees.get("tempo_indisponible_vrai", defaut.tempo_indisponible_vrai)
            ),
            tempo=ReglagesTempo.depuis_dict(donnees.get("tempo")),
            entite_temp_ext=str(donnees.get("entite_temp_ext", defaut.entite_temp_ext)),
            temp_ext_hysteresis=float(donnees.get("temp_ext_hysteresis", defaut.temp_ext_hysteresis)),
            temp_ext_delai_min=float(donnees.get("temp_ext_delai_min", defaut.temp_ext_delai_min)),
            temp_ext_indisponible_vrai=bool(
                donnees.get("temp_ext_indisponible_vrai", defaut.temp_ext_indisponible_vrai)
            ),
            chute_seuil=float(donnees.get("chute_seuil", defaut.chute_seuil)),
            chute_gel_min=float(donnees.get("chute_gel_min", defaut.chute_gel_min)),
            delai_echo_s=min(900.0, max(0.0, float(donnees.get("delai_echo_s", defaut.delai_echo_s)))),
            ouvertures=ReglagesOuvertures.depuis_dict(donnees.get("ouvertures")),
            solaire=ReglagesSolaire.depuis_dict(donnees.get("solaire")),
            anticipation=ReglagesAnticipation.depuis_dict(donnees.get("anticipation")),
        )


@dataclass
class Configuration:
    """Configuration complète, telle qu'elle est stockée et exportée."""

    plannings: dict[str, Planning] = field(default_factory=dict)
    programmes: dict[str, Programme] = field(default_factory=dict)
    modeles: dict[str, Modele] = field(default_factory=dict)
    chauffages: dict[str, Chauffage] = field(default_factory=dict)
    reglages: Reglages = field(default_factory=Reglages)
    relais: dict[str, Relais] = field(default_factory=dict)  # lot 3 : cascade solaire
    stocks: dict[str, Stock] = field(default_factory=dict)  # énergie : stocks de combustible
    electricite: PrixElectricite = field(default_factory=PrixElectricite)  # énergie : prix du kWh
    prevision: ReglagesPrevision = field(default_factory=ReglagesPrevision)  # prévision solaire (0.12.0)
    vacances: ReglagesVacances = field(default_factory=ReglagesVacances)  # mode vacances (0.12.0)
    prevision_courte: ReglagesPrevisionCourte = field(default_factory=ReglagesPrevisionCourte)  # 0.14.0
    enregistreur_jours: int = 14  # durée gardée par l'enregistreur d'analyse (0 = arrêté), 0.14.0
    bilan: ReglagesBilan = field(default_factory=ReglagesBilan)  # bilan énergétique (0.14.1)
    droits: ReglagesDroits = field(default_factory=ReglagesDroits)  # droits des utilisateurs (0.19.0)

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON."""
        return {
            "plannings": [p.vers_dict() for p in self.plannings.values()],
            "programmes": [p.vers_dict() for p in self.programmes.values()],
            "modeles": [m.vers_dict() for m in self.modeles.values()],
            "chauffages": [c.vers_dict() for c in self.chauffages.values()],
            "reglages": self.reglages.vers_dict(),
            "relais": [r.vers_dict() for r in self.relais.values()],
            "stocks": [s.vers_dict() for s in self.stocks.values()],
            "electricite": self.electricite.vers_dict(),
            "prevision": self.prevision.vers_dict(),
            "vacances": self.vacances.vers_dict(),
            "prevision_courte": self.prevision_courte.vers_dict(),
            "enregistreur_jours": self.enregistreur_jours,
            "bilan": self.bilan.vers_dict(),
            "droits": self.droits.vers_dict(),
        }

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any] | None) -> Configuration:
        """Reconstruit l'objet depuis le stockage JSON."""
        donnees = donnees or {}
        plannings = [Planning.depuis_dict(p) for p in donnees.get("plannings", [])]
        programmes = [Programme.depuis_dict(p) for p in donnees.get("programmes", [])]
        modeles = [Modele.depuis_dict(m) for m in donnees.get("modeles", [])]
        chauffages = [Chauffage.depuis_dict(c) for c in donnees.get("chauffages", [])]
        return cls(
            plannings={p.id: p for p in plannings},
            programmes={p.id: p for p in programmes},
            modeles={m.id: m for m in modeles},
            chauffages={c.entity_id: c for c in chauffages},
            reglages=Reglages.depuis_dict(donnees.get("reglages", {})),
            relais={
                r.entity_id: r for r in (Relais.depuis_dict(x) for x in donnees.get("relais", []))
            },
            stocks={s.id: s for s in (Stock.depuis_dict(x) for x in donnees.get("stocks", []))},
            electricite=PrixElectricite.depuis_dict(donnees.get("electricite")),
            prevision=ReglagesPrevision.depuis_dict(donnees.get("prevision")),
            vacances=ReglagesVacances.depuis_dict(donnees.get("vacances")),
            prevision_courte=ReglagesPrevisionCourte.depuis_dict(donnees.get("prevision_courte")),
            enregistreur_jours=_entier_borne(donnees.get("enregistreur_jours"), 14, 0, 60),
            bilan=ReglagesBilan.depuis_dict(donnees.get("bilan")),
            droits=ReglagesDroits.depuis_dict(donnees.get("droits")),
        )


def actionneur_en_marche(
    actionneur: Actionneur, arret: bool, hvac_mode: str, consigne: float | None,
    temperature_hors_gel: float, actif_solaire: bool,
) -> bool:
    """Indique si l'actionneur doit être sur ``valeur_marche`` (sinon ``valeur_arret``).

    Une action d'arrêt met toujours l'actionneur à l'arrêt. Ensuite :
    « solaire » ne met en marche que pendant le surplus solaire ; « chauffe »
    ne met en marche que si la consigne de chauffage dépasse le hors-gel
    (la climatisation, sans consigne de hors-gel, reste en marche) ;
    « decision » met en marche dès que la décision n'est pas un arrêt.
    """
    if arret or hvac_mode == "off":
        return False
    if actionneur.marche == "solaire":
        return actif_solaire
    if actionneur.marche == "chauffe" and hvac_mode == "heat":
        return consigne is not None and consigne > temperature_hors_gel
    return True


def _entier_borne(valeur: Any, defaut: int, mini: int, maxi: int) -> int:
    """Entier borné (valeur par défaut si illisible)."""
    try:
        return max(mini, min(maxi, int(valeur)))
    except (TypeError, ValueError):
        return defaut


def _duree_forcage(valeur: Any) -> float:
    """Durée de forçage proposée (min), bornée entre 5 min et 12 h ; 60 par défaut."""
    try:
        return min(720.0, max(5.0, float(valeur)))
    except (TypeError, ValueError):
        return 60.0
