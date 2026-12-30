"""Mode vacances (0.12.0) : périodes lues dans un calendrier Home Assistant
(calendrier local, Google Agenda…) ou saisies dans le panneau.

Pendant une période de vacances (en mode Automatique) :

* chaque chauffage reçoit son action d'arrêt (hors-gel, ou arrêt selon son réglage) ;
* la maison est considérée absente (la cascade solaire suit le réglage
  « actif aussi en mode Absent ») ;
* le rattrapage du chauffe-eau en heures creuses est suspendu (réglable) ;
* le mode vacances se termine « anticipation » heures avant la fin de la période,
  pour que la maison soit chaude au retour.

Les modes manuels (Présent forcé, Invité, Arrêt) restent prioritaires.
Module pur (pas de Home Assistant).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from .textes import tr


@dataclass
class PeriodeVacances:
    """Période saisie dans le panneau (dates et heures locales, AAAA-MM-JJTHH:MM)."""

    nom: str = ""
    debut: str = ""
    fin: str = ""

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON."""
        return {"nom": self.nom, "debut": self.debut, "fin": self.fin}


@dataclass
class ReglagesVacances:
    """Réglages du mode vacances."""

    actif: bool = False
    source: str = "calendrier"  # calendrier | interne
    entite_calendrier: str = ""  # calendar.xxx
    mot_cle: str = ""  # vide = tous les événements du calendrier
    periodes: list[PeriodeVacances] = field(default_factory=list)
    anticipation_h: float = 6.0  # fin du mode vacances avant la fin de la période
    suspendre_chauffe_eau: bool = True  # pas de rattrapage en heures creuses pendant les vacances

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON."""
        return {
            "actif": self.actif, "source": self.source, "entite_calendrier": self.entite_calendrier,
            "mot_cle": self.mot_cle, "periodes": [p.vers_dict() for p in self.periodes],
            "anticipation_h": self.anticipation_h, "suspendre_chauffe_eau": self.suspendre_chauffe_eau,
        }

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any] | None) -> ReglagesVacances:
        """Reconstruit les réglages (valeurs par défaut si absentes)."""
        d = donnees or {}
        try:
            anticipation = max(0.0, float(d.get("anticipation_h", 6.0)))
        except (TypeError, ValueError):
            anticipation = 6.0
        return cls(
            actif=bool(d.get("actif", False)),
            source="interne" if d.get("source") == "interne" else "calendrier",
            entite_calendrier=str(d.get("entite_calendrier") or ""),
            mot_cle=str(d.get("mot_cle") or ""),
            periodes=[PeriodeVacances(str(p.get("nom") or ""), str(p.get("debut") or ""), str(p.get("fin") or ""))
                      for p in d.get("periodes") or []],
            anticipation_h=anticipation,
            suspendre_chauffe_eau=bool(d.get("suspendre_chauffe_eau", True)),
        )


def _lire(texte: str | None, fuseau) -> datetime | None:
    """Date et heure (ISO, avec ou sans fuseau ; date seule = minuit) dans le fuseau donné."""
    if not texte:
        return None
    try:
        valeur = datetime.fromisoformat(str(texte).replace(" ", "T"))
    except ValueError:
        return None
    return valeur.replace(tzinfo=fuseau) if valeur.tzinfo is None else valeur.astimezone(fuseau)


@dataclass
class Vacances:
    """Période de vacances en cours."""

    nom: str
    fin: datetime  # fin de la période
    fin_mode: datetime  # fin du mode vacances (fin − anticipation)


def vacances_en_cours(
    reglages: ReglagesVacances, maintenant: datetime,
    calendrier: tuple[str, dict[str, Any]] | None = None,
) -> Vacances | None:
    """Période de vacances qui s'applique maintenant, ou None.

    ``calendrier`` : (état, attributs) de l'entité calendar : « on » pendant un
    événement, avec ``message``, ``start_time`` et ``end_time``.
    """
    if not reglages.actif:
        return None
    fuseau = maintenant.tzinfo
    anticipation = timedelta(hours=reglages.anticipation_h)
    candidats: list[tuple[str, datetime | None, datetime | None]] = []
    if reglages.source == "calendrier":
        if calendrier is None or calendrier[0] != "on":
            return None
        attributs = calendrier[1]
        nom = str(attributs.get("message") or tr("Vacances"))
        if reglages.mot_cle and reglages.mot_cle.lower() not in nom.lower():
            return None
        candidats.append((nom, _lire(attributs.get("start_time"), fuseau), _lire(attributs.get("end_time"), fuseau)))
    else:
        candidats = [(p.nom or tr("Vacances"), _lire(p.debut, fuseau), _lire(p.fin, fuseau)) for p in reglages.periodes]
    for nom, debut, fin in candidats:
        if debut is None or fin is None or not debut <= maintenant < fin:
            continue
        if maintenant < fin - anticipation:
            return Vacances(nom, fin, fin - anticipation)
    return None
