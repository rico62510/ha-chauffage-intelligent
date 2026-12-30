"""Conditions du lot 2 : présence, Tempo, température extérieure, cycles, chute brutale.

Toutes ces règles viennent du cahier des charges (sections « Présence des
personnes », « Conditions d'activation » et « Stabilité des décisions et cycles
des appareils »). Ce module ne dépend pas de Home Assistant : le coordinateur
lui transmet les valeurs lues dans les capteurs.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import unicodedata

from .temps import TOLERANCE, ecoule

from .modeles import (
    CRITERE_AUCUN,
    CRITERE_ENTRE,
    CRITERE_INFERIEUR,
    CRITERE_SUPERIEUR,
    Chauffage,
)
from .textes import n_, nombre, tr

# 0.21.0 : couleurs Tempo affichées dans les raisons
NOMS_COULEURS = {"bleu": n_("bleu"), "blanc": n_("blanc"), "rouge": n_("rouge")}

# ----- Présence --------------------------------------------------------------------


def distance_en_km(valeur: float, unite: str | None) -> float:
    """Convertit une distance en kilomètres selon son unité (m, km, mi, ft, yd)."""
    unite = (unite or "km").strip().lower()
    facteurs = {"m": 0.001, "km": 1.0, "mi": 1.609344, "ft": 0.0003048, "yd": 0.0009144}
    return valeur * facteurs.get(unite, 1.0)


@dataclass
class MesurePersonne:
    """Ce que l'on sait d'une personne à un instant donné."""

    nom: str
    present: bool | None  # None = inconnu (capteur indisponible)
    distance_km: float | None = None


@dataclass
class EvaluateurPresence:
    """Présence globale de la maison, avec le délai avant de passer en Absent.

    * au moins une personne présente -> présence immédiate ;
    * toutes les personnes connues absentes depuis ``delai_min`` -> absence ;
    * personne de connu -> None (présence inconnue, traitée comme présente).
    """

    tous_absents_depuis: datetime | None = None

    def evaluer(
        self, mesures: list[MesurePersonne], maintenant: datetime, delai_min: float
    ) -> bool | None:
        """Renvoie True (présence), False (absence confirmée) ou None (inconnue)."""
        connues = [m for m in mesures if m.present is not None]
        if not connues:
            self.tous_absents_depuis = None
            return None
        if any(m.present for m in connues):
            self.tous_absents_depuis = None
            return True
        if self.tous_absents_depuis is None:
            self.tous_absents_depuis = maintenant
        if ecoule(self.tous_absents_depuis, maintenant, delai_min):
            return False
        return True  # délai pas encore écoulé : on reste en Présent


# ----- Tempo -----------------------------------------------------------------------


def normaliser_couleur(texte: str | None) -> str | None:
    """« Bleu », « BLEU », « blue »… -> « bleu » ; valeur inconnue -> None."""
    if not texte:
        return None
    simple = unicodedata.normalize("NFD", str(texte)).encode("ascii", "ignore").decode().strip().lower()
    correspondances = {
        "bleu": "bleu", "blue": "bleu",
        "blanc": "blanc", "white": "blanc",
        "rouge": "rouge", "red": "rouge",
    }
    return correspondances.get(simple)


def condition_tempo(
    chauffage: Chauffage,
    couleur: str | None,
    heures_creuses: bool | None,
    ignorer: bool,
    indisponible_vrai: bool,
) -> tuple[bool, str]:
    """Condition Tempo d'un chauffage : (vraie ?, raison si fausse)."""
    if ignorer or not chauffage.tempo_actif:
        return True, ""
    if couleur is None or heures_creuses is None:
        # 0.20.0 : réglage propre au chauffage, sinon réglage général
        permis = indisponible_vrai if chauffage.tempo_secours is None else chauffage.tempo_secours
        return (True, "") if permis else (False, tr("Tempo indisponible (secours : pas de chauffe)"))
    periode = "hc" if heures_creuses else "hp"
    actif = chauffage.tempo_grille.get(couleur, {}).get(periode, True)
    if actif:
        return True, ""
    return False, tr("Tempo {couleur} {periode}", couleur=tr(NOMS_COULEURS.get(couleur, couleur)),
                     periode=tr("HC") if heures_creuses else tr("HP"))


# ----- Température extérieure -------------------------------------------------------


def _cible_sans_delai(critere: str, temp: float, seuil: float, seuil2: float | None,
                      actuel: bool | None, hysteresis: float) -> bool:
    """Valeur visée par le critère, hystérésis comprise, sans tenir compte du délai.

    Exemple « inférieure à 15 °C », hystérésis 0,5 : le chauffage s'arrête
    au-dessus de 15,5 °C et repart sous 15 °C.
    """
    h = hysteresis if actuel is not None else 0.0
    if critere == CRITERE_INFERIEUR:
        return temp <= seuil + h if actuel else temp < seuil
    if critere == CRITERE_SUPERIEUR:
        return temp >= seuil - h if actuel else temp > seuil
    if critere == CRITERE_ENTRE and seuil2 is not None:
        bas, haut = min(seuil, seuil2), max(seuil, seuil2)
        if actuel:
            return bas - h <= temp <= haut + h
        return bas < temp < haut
    return True


@dataclass
class _EtatTempExt:
    """État mémorisé de la condition pour un chauffage."""

    valeur: bool | None = None
    candidat: bool | None = None
    candidat_depuis: datetime | None = None


@dataclass
class EvaluateurTempExt:
    """Condition de température extérieure, avec hystérésis et délai de confirmation."""

    etats: dict[str, _EtatTempExt] = field(default_factory=dict)

    def evaluer(
        self,
        chauffage: Chauffage,
        saison: str | None,
        temperature: float | None,
        maintenant: datetime,
        hysteresis: float,
        delai_min: float,
        indisponible_vrai: bool,
    ) -> tuple[bool, str]:
        """Condition du chauffage : (vraie ?, raison si fausse)."""
        critere = chauffage.temp_ext.get(saison or "", {})
        type_critere = critere.get("critere", CRITERE_AUCUN)
        seuil = critere.get("seuil")
        if type_critere == CRITERE_AUCUN or seuil is None:
            self.etats.pop(chauffage.entity_id, None)
            return True, ""
        if temperature is None:
            return (True, "") if indisponible_vrai else (False, tr("Température extérieure indisponible"))

        etat = self.etats.setdefault(chauffage.entity_id, _EtatTempExt())
        cible = _cible_sans_delai(type_critere, temperature, float(seuil), critere.get("seuil2"),
                                  etat.valeur, hysteresis)
        if etat.valeur is None:
            # Premier calcul (démarrage) : pas d'attente.
            etat.valeur = cible
        elif cible != etat.valeur:
            if etat.candidat != cible:
                etat.candidat, etat.candidat_depuis = cible, maintenant
            if ecoule(etat.candidat_depuis, maintenant, delai_min):
                etat.valeur = cible
                etat.candidat = etat.candidat_depuis = None
        else:
            etat.candidat = etat.candidat_depuis = None

        if etat.valeur:
            return True, ""
        return False, tr("Température extérieure {temperature} °C", temperature=nombre(temperature, 1))


# ----- Cycles des appareils --------------------------------------------------------


def attente_cycle(
    chauffage: Chauffage, allume: bool, depuis: datetime | None, veut_allumer: bool, maintenant: datetime
) -> str | None:
    """Renvoie la raison d'attendre avant un changement marche/arrêt, ou None si permis.

    * Arrêt demandé alors que l'appareil a démarré depuis moins que son cycle de
      démarrage ou que sa durée minimale de marche : on attend.
    * Marche demandée alors que l'appareil s'est arrêté depuis moins que son
      cycle d'arrêt ou que sa durée minimale d'arrêt : on attend.
    Un changement de consigne sans changement marche/arrêt n'est jamais bloqué.
    """
    if veut_allumer == allume or depuis is None:
        return None
    minutes = (maintenant - depuis + TOLERANCE).total_seconds() / 60  # tolérance : voir temps.py
    if allume:  # on veut éteindre
        attente = max(chauffage.duree_demarrage, chauffage.marche_min)
        libelle = tr("cycle de démarrage") if chauffage.duree_demarrage >= chauffage.marche_min else tr("marche minimale")
    else:  # on veut allumer
        attente = max(chauffage.duree_arret, chauffage.arret_min)
        libelle = tr("cycle d'arrêt") if chauffage.duree_arret >= chauffage.arret_min else tr("arrêt minimal")
    if minutes >= attente:
        return None
    reste = max(1, round(attente - minutes))
    return tr("En attente : {cycle} ({minutes} min)", cycle=libelle, minutes=reste)


def fin_attente_cycle(
    chauffage: Chauffage, allume: bool, depuis: datetime | None
) -> datetime | None:
    """Heure de fin de l'attente de cycle en cours (pour programmer le recalcul), ou None."""
    if depuis is None:
        return None
    if allume:
        minutes = max(chauffage.duree_demarrage, chauffage.marche_min)
    else:
        minutes = max(chauffage.duree_arret, chauffage.arret_min)
    return depuis + timedelta(minutes=minutes) if minutes else None


# ----- Chute brutale de température ------------------------------------------------


@dataclass
class SurveillanceChute:
    """Repère une chute brutale de la température d'une pièce (porte ouverte, courant d'air).

    Si la pièce perd au moins ``seuil`` °C en 5 minutes, aucune nouvelle
    décision n'est envoyée au chauffage pendant ``gel_min`` minutes.
    """

    historiques: dict[str, deque[tuple[datetime, float]]] = field(default_factory=dict)
    gels: dict[str, datetime] = field(default_factory=dict)

    def ajouter(self, entity_id: str, temperature: float | None, maintenant: datetime,
                seuil: float, gel_min: float) -> None:
        """Enregistre une mesure et déclenche le gel en cas de chute brutale."""
        if temperature is None or seuil <= 0:
            return
        historique = self.historiques.setdefault(entity_id, deque())
        historique.append((maintenant, temperature))
        limite = maintenant - timedelta(minutes=5)
        while historique and historique[0][0] < limite:
            historique.popleft()
        maximum = max(t for _, t in historique)
        if maximum - temperature >= seuil and entity_id not in self.gels:
            self.gels[entity_id] = maintenant + timedelta(minutes=gel_min)

    def gel_jusqua(self, entity_id: str, maintenant: datetime) -> datetime | None:
        """Fin du gel en cours pour ce chauffage, ou None."""
        fin = self.gels.get(entity_id)
        if fin is not None and maintenant >= fin:
            del self.gels[entity_id]
            self.historiques.pop(entity_id, None)  # on repart d'une mesure neuve
            return None
        return fin
