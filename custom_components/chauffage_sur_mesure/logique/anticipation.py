"""Anticipation du retour (lot 3).

Un trajet court ne laisse pas le temps d'atteindre la consigne : en mode
Absent, la consigne du planning est rétablie avant le retour prévu.

* **Prédictif** : les heures de retour de chaque personne sont enregistrées
  par jour de la semaine ; l'heure habituelle est la médiane des retours des
  N derniers jours (21 par défaut), dès qu'il y en a au moins 3.
* **Heure manuelle** par jour de la semaine, utilisée tant que l'historique est
  insuffisant ou si la personne le préfère.
* **Préchauffage** : de « heure prévue − préavance du chauffage » jusqu'à
  « heure prévue + retard maximal » (60 min) ; après, retour à la consigne z.
* **Rapprochement** : une personne qui se rapproche et passe sous son seuil
  d'anticipation (rayon + 10 km par défaut) déclenche aussi le préchauffage.

Ce module ne dépend pas de Home Assistant.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from statistics import median
from typing import Any

from .modeles import Personne, ReglagesAnticipation
from .planning import texte_heure
from .textes import tr

ABSENCE_MIN_POUR_RETOUR = timedelta(minutes=15)  # une absence plus courte n'est pas un « retour »
RECUL_RAPPROCHEMENT_KM = 0.5  # la distance doit remonter de plus que ça pour annuler le rapprochement


@dataclass
class HeurePrevue:
    """Heure de retour prévue pour un jour, et d'où elle vient."""

    minutes: int  # minutes depuis minuit
    source: str  # « habituelle (n retours) » ou « manuelle »


@dataclass
class HistoriqueRetours:
    """Heures de retour enregistrées, par personne (entity_id)."""

    retours: dict[str, list[datetime]] = field(default_factory=dict)
    _absent_depuis: dict[str, datetime] = field(default_factory=dict)
    _present: dict[str, bool] = field(default_factory=dict)

    def mettre_a_jour(self, personne_id: str, present: bool | None, maintenant: datetime) -> bool:
        """Suit la présence d'une personne ; renvoie True si un retour vient d'être enregistré."""
        if present is None:
            return False
        avant = self._present.get(personne_id)
        self._present[personne_id] = present
        if present is False and avant is not False:
            self._absent_depuis[personne_id] = maintenant
            return False
        if present and avant is False:
            depuis = self._absent_depuis.pop(personne_id, None)
            if depuis is not None and maintenant - depuis >= ABSENCE_MIN_POUR_RETOUR:
                self.retours.setdefault(personne_id, []).append(maintenant)
                return True
        return False

    def nettoyer(self, maintenant: datetime, jours: int) -> None:
        """Oublie les retours plus anciens que la période d'historique."""
        limite = maintenant - timedelta(days=jours)
        for personne_id, liste in self.retours.items():
            self.retours[personne_id] = [r for r in liste if r >= limite]

    def heure_prevue(
        self, personne: Personne, jour: int, maintenant: datetime, reglages: ReglagesAnticipation
    ) -> HeurePrevue | None:
        """Heure de retour prévue pour ce jour de la semaine (0 = lundi), ou None."""
        limite = maintenant - timedelta(days=reglages.historique_jours)
        minutes = [
            r.hour * 60 + r.minute
            for r in self.retours.get(personne.entity_id, [])
            if r >= limite and r.weekday() == jour
        ]
        manuelle = personne.heures_retour.get(str(jour))
        if len(minutes) >= reglages.retours_min and not (personne.preferer_manuel and manuelle is not None):
            return HeurePrevue(int(median(minutes)), tr("habituelle ({n} retours)", n=len(minutes)))
        if manuelle is not None:
            return HeurePrevue(int(manuelle), tr("manuelle"))
        return None

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage de l'état (repris au redémarrage)."""
        return {p: [r.isoformat() for r in liste] for p, liste in self.retours.items()}

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any] | None) -> HistoriqueRetours:
        """Reconstruit l'historique depuis le stockage."""
        return cls(
            retours={
                str(p): [datetime.fromisoformat(r) for r in liste]
                for p, liste in (donnees or {}).items()
            }
        )


@dataclass
class SuiviRapprochement:
    """Repère qu'une personne se rapproche sous son seuil d'anticipation."""

    distances: dict[str, float] = field(default_factory=dict)
    minimum: dict[str, float] = field(default_factory=dict)  # plus petite distance depuis le début du rapprochement
    rapproche: dict[str, bool] = field(default_factory=dict)

    def mettre_a_jour(self, personne: Personne, distance_km: float | None) -> bool:
        """Renvoie True tant que la personne se rapproche sous son seuil."""
        cle = personne.entity_id
        if distance_km is None:
            return self.rapproche.get(cle, False)
        precedente = self.distances.get(cle)
        self.distances[cle] = distance_km
        if distance_km > personne.seuil_km or distance_km <= personne.rayon_km:
            # Hors de la zone d'anticipation (trop loin, ou déjà arrivé).
            self.rapproche[cle] = False
            self.minimum.pop(cle, None)
            return False
        if self.rapproche.get(cle):
            plus_proche = min(self.minimum.get(cle, distance_km), distance_km)
            self.minimum[cle] = plus_proche
            if distance_km > plus_proche + RECUL_RAPPROCHEMENT_KM:
                self.rapproche[cle] = False  # elle repart
                self.minimum.pop(cle, None)
            return self.rapproche[cle]
        if precedente is not None and distance_km < precedente:
            self.rapproche[cle] = True
            self.minimum[cle] = distance_km
            return True
        return False


def raison_prechauffage(
    personnes: list[Personne],
    historique: HistoriqueRetours,
    rapprochements: dict[str, bool],
    distances: dict[str, float | None],
    preavance_min: float,
    maintenant: datetime,
    reglages: ReglagesAnticipation,
) -> str | None:
    """Raison du préchauffage pour un chauffage (sa préavance), ou None.

    À appeler seulement en mode Absent : c'est l'appelant qui décide.
    """
    for personne in personnes:
        if not personne.anticipation:
            continue
        nom = personne.nom or personne.entity_id
        if rapprochements.get(personne.entity_id):
            distance = distances.get(personne.entity_id)
            if distance is not None:
                return tr("Préchauffage : {nom} se rapproche ({distance} km)", nom=nom, distance=f"{distance:.0f}")
            return tr("Préchauffage : {nom} se rapproche", nom=nom)
        prevue = historique.heure_prevue(personne, maintenant.weekday(), maintenant, reglages)
        if prevue is None:
            continue
        instant = maintenant.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(
            minutes=prevue.minutes
        )
        debut = instant - timedelta(minutes=preavance_min)
        fin = instant + timedelta(minutes=reglages.retard_max_min)
        if debut <= maintenant < fin:
            return tr("Préchauffage : retour de {nom} prévu à {heure} ({source})", nom=nom, heure=texte_heure(prevue.minutes), source=prevue.source)
    return None
