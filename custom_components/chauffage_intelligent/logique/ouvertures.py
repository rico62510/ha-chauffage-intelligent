"""Détection d'ouverture (lot 3) : fenêtre ou porte ouverte -> chauffage éteint.

Règles du cahier des charges (section « Détection d'ouverture ») :

* un capteur ouvert depuis plus de X minutes (2 min par défaut) coupe le chauffage ;
* le chauffage reprend quand tous ses capteurs sont fermés depuis plus de
  Y minutes (1 min par défaut).

Les heures d'ouverture et de fermeture viennent de ``last_changed`` des
capteurs ; ce module ne dépend pas de Home Assistant.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from .temps import ecoule
from .textes import tr


@dataclass
class EtatCapteur:
    """État d'un capteur d'ouverture à un instant donné."""

    entity_id: str
    nom: str
    ouvert: bool | None  # None = indisponible (ignoré)
    depuis: datetime  # heure du dernier changement d'état


@dataclass
class SuiviOuvertures:
    """Mémorise, par chauffage, s'il est coupé par une ouverture."""

    coupes: dict[str, str] = field(default_factory=dict)  # entity_id chauffage -> nom du capteur

    def evaluer(
        self,
        chauffage_id: str,
        capteurs: list[EtatCapteur],
        maintenant: datetime,
        delai_ouverture_min: float,
        delai_fermeture_min: float,
    ) -> str | None:
        """Renvoie la raison de coupure (« Fenêtre ouverte : … ») ou None.

        Un capteur indisponible n'ouvre ni ne ferme rien.
        """
        connus = [c for c in capteurs if c.ouvert is not None]
        ouverts = [c for c in connus if c.ouvert]
        if chauffage_id in self.coupes:
            # Déjà coupé : on attend que tout soit fermé depuis Y minutes.
            if ouverts:
                return tr("Coupé : {ouverture} ouvert", ouverture=ouverts[0].nom)
            derniere_fermeture = max((c.depuis for c in connus), default=None)
            if derniere_fermeture is None or ecoule(derniere_fermeture, maintenant, delai_fermeture_min):
                del self.coupes[chauffage_id]
                return None
            return tr("Coupé : {ouverture} refermé, reprise imminente", ouverture=self.coupes[chauffage_id])
        longs = [
            c for c in ouverts if ecoule(c.depuis, maintenant, delai_ouverture_min)
        ]
        if longs:
            self.coupes[chauffage_id] = longs[0].nom
            return tr("Coupé : {ouverture} ouvert", ouverture=longs[0].nom)
        return None
