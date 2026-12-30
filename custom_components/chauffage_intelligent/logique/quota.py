"""Chauffe-eau (cumulus électrique ou thermodynamique) : durée de chauffe quotidienne,
indicateur de température d'eau, rattrapage en heures creuses.

Principe (demandes du 19/12 et du 21/12/2026) :

* le chauffe-eau est un relais (switch) choisi par l'utilisateur dans la section
  « Chauffe-eau » de l'onglet Surplus solaire ; il participe à la cascade solaire ;
* il a besoin de chauffer une durée par jour (2,5 h par défaut, réglable) ;
  on compte le temps où son relais est en marche ;
* la journée de comptage commence à une heure réglable (06:00 par défaut, fin
  des heures creuses Tempo) et dure 24 h ;
* le surplus solaire remplit d'abord cette durée ; une fois atteinte, le relais
  peut sortir de la cascade (« plafond »), la place revient aux autres équipements ;
* aux heures creuses, si la durée n'est pas atteinte, le relais est mis en marche
  jusqu'à ce qu'elle le soit (« rattrapage »), puis coupé ; le rattrapage peut
  commencer un délai réglable après le début des heures creuses, pour ne pas
  démarrer en même temps que tous les autres consommateurs ;
* l'indicateur de température d'eau (facultatif) est soit un contact sec
  (on / off, l'utilisateur dit quel état veut dire « eau chaude »), soit une
  sonde de température avec une température maximale : eau chaude dès que la
  sonde atteint le maximum, de nouveau à chauffer quand elle redescend sous
  « maximum − hystérésis ». Tant que l'eau est chaude, le chauffe-eau est
  arrêté et sa durée du jour est tenue pour atteinte ;
* chauffe-eau thermodynamique : durées minimales de marche et d'arrêt, pour
  ne pas faire de cycles courts à la pompe à chaleur.

Ce module est pur (pas de Home Assistant) : le coordinateur lui passe les
états et l'heure.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Any
from .textes import nombre, tr


TYPES_CHAUFFE_EAU = ("electrique", "thermodynamique")


@dataclass
class ReglagesDureeQuotidienne:
    """Réglages du chauffe-eau porté par un relais. ``duree_h`` = 0 : pas de durée quotidienne."""

    chauffe_eau: bool = False  # ce relais est le chauffe-eau (section dédiée du panneau)
    type_chauffe_eau: str = "electrique"  # electrique | thermodynamique
    duree_h: float = 0.0
    plafonner_solaire: bool = True  # durée atteinte -> le relais sort de la cascade
    complement_hc: bool = True  # rattrapage aux heures creuses
    decalage_hc_min: float = 0.0  # rattrapage seulement x min après le début des HC
    heure_debut_journee: str = "06:00"  # début de la journée de comptage
    indicateur: str = ""  # contact sec (on/off) ou sonde de température ; vide = aucun
    indicateur_eau_chaude: str = "on"  # contact sec : état qui veut dire « eau chaude »
    temperature_max: float = 60.0  # sonde : eau chaude à partir de cette température
    hysteresis: float = 5.0  # sonde : de nouveau à chauffer sous max − hystérésis
    marche_min_min: float = 0.0  # durée minimale de marche (thermodynamique)
    arret_min_min: float = 0.0  # durée minimale d'arrêt (thermodynamique)
    # 0.18.2 : garde-fou du créneau de rattrapage, contrôle toutes les x min (0 = aucun)
    controle_min: float = 5.0

    @property
    def actif(self) -> bool:
        """Vrai quand une durée quotidienne est demandée."""
        return self.duree_h > 0

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON."""
        return {
            "chauffe_eau": self.chauffe_eau,
            "type_chauffe_eau": self.type_chauffe_eau,
            "duree_h": self.duree_h,
            "plafonner_solaire": self.plafonner_solaire,
            "complement_hc": self.complement_hc,
            "decalage_hc_min": self.decalage_hc_min,
            "heure_debut_journee": self.heure_debut_journee,
            "indicateur": self.indicateur,
            "indicateur_eau_chaude": self.indicateur_eau_chaude,
            "temperature_max": self.temperature_max,
            "hysteresis": self.hysteresis,
            "marche_min_min": self.marche_min_min,
            "arret_min_min": self.arret_min_min,
            "controle_min": self.controle_min,
        }

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any] | None) -> ReglagesDureeQuotidienne:
        """Reconstruit les réglages depuis le stockage JSON (valeurs par défaut sinon).

        Reprise des versions ≤ 0.7.2 : un relais avec une durée quotidienne devient
        le chauffe-eau. L'ancien « capteur de chauffe » (``entite_chauffe``) n'est pas
        repris : il n'avait pas le même sens que l'indicateur de température d'eau.
        """
        donnees = donnees or {}

        def nombre(cle: str, defaut: float) -> float:
            try:
                return max(0.0, float(donnees.get(cle, defaut)))
            except (TypeError, ValueError):
                return defaut

        duree = nombre("duree_h", 0.0)
        type_ce = str(donnees.get("type_chauffe_eau") or "electrique")
        return cls(
            chauffe_eau=bool(donnees.get("chauffe_eau", duree > 0)),
            type_chauffe_eau=type_ce if type_ce in TYPES_CHAUFFE_EAU else "electrique",
            duree_h=duree,
            plafonner_solaire=bool(donnees.get("plafonner_solaire", True)),
            complement_hc=bool(donnees.get("complement_hc", True)),
            decalage_hc_min=nombre("decalage_hc_min", 0.0),
            heure_debut_journee=str(donnees.get("heure_debut_journee") or "06:00"),
            indicateur=str(donnees.get("indicateur") or ""),
            indicateur_eau_chaude="off" if donnees.get("indicateur_eau_chaude") == "off" else "on",
            temperature_max=nombre("temperature_max", 60.0),
            hysteresis=nombre("hysteresis", 5.0),
            marche_min_min=nombre("marche_min_min", 0.0),
            arret_min_min=nombre("arret_min_min", 0.0),
            controle_min=min(60.0, nombre("controle_min", 5.0)),
        )


def lire_heure(texte: str) -> time:
    """« 06:00 » -> time(6, 0) ; valeur invalide -> 06:00."""
    try:
        heures, minutes = texte.split(":")[:2]
        return time(int(heures) % 24, int(minutes) % 60)
    except (ValueError, AttributeError):
        return time(6, 0)


def debut_journee(maintenant: datetime, heure: str) -> datetime:
    """Début de la journée de comptage qui contient ``maintenant``."""
    h = lire_heure(heure)
    debut = maintenant.replace(hour=h.hour, minute=h.minute, second=0, microsecond=0)
    if debut > maintenant:
        debut -= timedelta(days=1)
    return debut


@dataclass
class CompteurQuotidien:
    """Temps en marche compté depuis le début de la journée de comptage, et état de l'eau."""

    debut: datetime | None = None  # début de la journée comptée
    secondes: float = 0.0
    dernier: datetime | None = None  # dernière mise à jour
    chauffe: bool = False  # relais en marche à la dernière mise à jour
    eau_chaude: bool = False  # indicateur : eau chaude (durée tenue pour atteinte tant qu'elle l'est)

    def mettre_a_jour(
        self,
        reglages: ReglagesDureeQuotidienne,
        maintenant: datetime,
        en_marche: bool,
        depuis: datetime | None = None,
    ) -> list[str]:
        """Compte le temps en marche depuis la dernière mise à jour ; renvoie des lignes de journal.

        ``en_marche`` : le relais est en marche ; ``depuis`` : heure du dernier
        changement de son état (``last_changed`` dans Home Assistant). Avec elle,
        le comptage reste exact même si une mise à jour arrive en retard : avant ce
        changement l'état précédent s'appliquait, après lui l'état actuel.
        """
        evenements: list[str] = []
        debut = debut_journee(maintenant, reglages.heure_debut_journee)
        if self.debut != debut:
            if self.debut is not None:
                # Le temps écoulé avant la bascule compte pour la journée qui se termine :
                # il est simplement abandonné avec elle.
                evenements.append(
                    tr("Nouvelle journée : {heures} h de chauffe la veille", heures=nombre(self.heures(), 2))
                )
            self.debut = debut
            self.secondes = 0.0
            self.dernier = max(self.dernier, debut) if self.dernier else maintenant
        if self.dernier is not None and maintenant > self.dernier:
            if depuis is None or depuis > maintenant:
                # Heure de changement inconnue : l'état précédent s'applique jusqu'à maintenant.
                bascule = maintenant
            else:
                # Avant le changement : état précédent ; après : état actuel. Un changement
                # antérieur à la dernière mise à jour signifie un état constant depuis.
                bascule = max(depuis, self.dernier)
            if self.chauffe:
                self.secondes += (bascule - self.dernier).total_seconds()
            if en_marche:
                self.secondes += (maintenant - bascule).total_seconds()
        self.dernier = maintenant
        self.chauffe = en_marche
        return evenements

    def evaluer_eau(self, reglages: ReglagesDureeQuotidienne, etat: str | None) -> list[str]:
        """Met à jour « eau chaude » d'après l'état de l'indicateur ; renvoie des lignes de journal.

        ``etat`` : état brut de l'indicateur (« on », « off », « 58.5 »…) ; None ou
        indisponible : l'état précédent est conservé.
        """
        avant = self.eau_chaude
        self.eau_chaude = eau_chaude_indicateur(reglages, etat, self.eau_chaude)
        if self.eau_chaude and not avant:
            return [tr("Eau chaude ({etat}) : chauffe-eau arrêté, durée du jour tenue pour atteinte", etat=f"{etat}{' °C' if _nombre(etat) is not None else ''}")]
        if avant and not self.eau_chaude:
            return [tr("Eau à réchauffer ({etat})", etat=f"{etat}{' °C' if _nombre(etat) is not None else ''}")]
        return []

    def heures(self) -> float:
        """Temps de chauffe compté, en heures."""
        return self.secondes / 3600

    def atteint(self, reglages: ReglagesDureeQuotidienne) -> bool:
        """Vrai quand la durée du jour est atteinte (ou l'eau tenue pour chaude)."""
        return self.eau_chaude or self.secondes >= reglages.duree_h * 3600

    def restant_s(self, reglages: ReglagesDureeQuotidienne) -> float:
        """Secondes de chauffe encore nécessaires aujourd'hui."""
        if self.eau_chaude:
            return 0.0
        return max(0.0, reglages.duree_h * 3600 - self.secondes)

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON (repris au redémarrage)."""
        return {
            "debut": self.debut.isoformat() if self.debut else None,
            "secondes": self.secondes,
            "dernier": self.dernier.isoformat() if self.dernier else None,
            "chauffe": self.chauffe,
            "eau_chaude": self.eau_chaude,
        }

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any] | None) -> CompteurQuotidien:
        """Reconstruit le compteur ; au redémarrage, le temps d'arrêt n'est pas compté."""
        donnees = donnees or {}

        def date(cle: str) -> datetime | None:
            valeur = donnees.get(cle)
            return datetime.fromisoformat(valeur) if valeur else None

        return cls(
            debut=date("debut"),
            secondes=float(donnees.get("secondes") or 0.0),
            dernier=None,  # pas de comptage pendant que Home Assistant était arrêté
            chauffe=False,
            eau_chaude=bool(donnees.get("eau_chaude", False)),
        )


def _nombre(etat: str | None) -> float | None:
    """Valeur numérique d'un état, ou None."""
    try:
        return float(etat) if etat is not None else None
    except ValueError:
        return None


def eau_chaude_indicateur(reglages: ReglagesDureeQuotidienne, etat: str | None, precedent: bool) -> bool:
    """Eau chaude d'après l'indicateur (contact sec ou sonde), avec hystérésis pour la sonde.

    Sans indicateur : jamais chaude. Indicateur indisponible : état précédent conservé.
    """
    if not reglages.indicateur:
        return False
    if etat is None or etat in ("unavailable", "unknown", ""):
        return precedent
    temperature = _nombre(etat)
    if temperature is not None:
        if temperature >= reglages.temperature_max:
            return True
        if temperature <= reglages.temperature_max - reglages.hysteresis:
            return False
        return precedent
    if etat in ("on", "off"):
        return etat == reglages.indicateur_eau_chaude
    return precedent


def debut_rattrapage(reglages: ReglagesDureeQuotidienne, hc_depuis: datetime | None) -> datetime | None:
    """Heure à partir de laquelle le rattrapage est permis (début des HC + décalage)."""
    if hc_depuis is None:
        return None
    return hc_depuis + timedelta(minutes=reglages.decalage_hc_min)


def creneau_rattrapage(
    reglages: ReglagesDureeQuotidienne,
    compteur: CompteurQuotidien,
    hc_depuis: datetime,
    maintenant: datetime,
    report_s: float = 0.0,
) -> tuple[datetime, datetime] | None:
    """Créneau de fonctionnement du rattrapage (0.18.2) : départ = début des heures creuses
    + départ différé ; fin = départ + durée de chauffe qui manque (moins le report sur le
    solaire prévu). Calculé une fois par nuit puis figé par le coordinateur. None : rien à
    rattraper."""
    restant = compteur.restant_s(reglages) - report_s
    if not (reglages.actif and reglages.complement_hc) or compteur.atteint(reglages) or restant <= 1:
        return None
    depart = debut_rattrapage(reglages, hc_depuis) or hc_depuis
    return depart, max(depart, maintenant) + timedelta(seconds=restant)


def rattrapage_hc(
    reglages: ReglagesDureeQuotidienne,
    compteur: CompteurQuotidien,
    heures_creuses: bool | None,
    maintenant: datetime | None = None,
    hc_depuis: datetime | None = None,
    report_s: float = 0.0,
) -> bool:
    """Vrai quand le relais doit être mis en marche pour compléter sa durée en heures creuses.

    ``report_s`` : secondes reportées sur le solaire de la prochaine journée (prévision) :
    le rattrapage s'arrête quand il ne manque plus que ce temps.

    Avec un décalage, le rattrapage attend ``decalage_hc_min`` après le début des
    heures creuses (``hc_depuis``) ; début inconnu : pas d'attente.
    """
    if not (
        reglages.actif
        and reglages.complement_hc
        and heures_creuses is True
        and not compteur.atteint(reglages)
        and compteur.restant_s(reglages) > report_s + 1
    ):
        return False
    if reglages.decalage_hc_min > 0 and maintenant is not None and hc_depuis is not None:
        return maintenant >= debut_rattrapage(reglages, hc_depuis)
    return True


def eligible_cascade(reglages: ReglagesDureeQuotidienne, compteur: CompteurQuotidien) -> bool:
    """Faux quand l'eau est chaude, ou quand la durée du jour est atteinte et que le relais est plafonné."""
    if compteur.eau_chaude:
        return False
    return not (reglages.actif and reglages.plafonner_solaire and compteur.atteint(reglages))


def commande_cycles(
    reglages: ReglagesDureeQuotidienne,
    voulu: bool,
    en_marche: bool,
    depuis: datetime | None,
    maintenant: datetime,
    force: bool = False,
) -> tuple[bool, datetime | None]:
    """Commande à envoyer en respectant les durées minimales de marche et d'arrêt.

    Renvoie (marche ?, échéance) : l'échéance est l'heure à laquelle la commande
    voulue pourra partir (None si elle part tout de suite). ``force`` (mode Arrêt)
    ignore les durées minimales.
    """
    if force or voulu == en_marche or depuis is None:
        return voulu, None
    minimum = reglages.marche_min_min if en_marche else reglages.arret_min_min
    fin = depuis + timedelta(minutes=minimum)
    if minimum > 0 and maintenant < fin:
        return en_marche, fin
    return voulu, None
