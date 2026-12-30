"""Forçage d'un relais de la cascade (0.14.3) : « chauffer le cumulus pendant X min ».

Le forçage allume le relais tout de suite, quel que soit le surplus solaire, pour une
durée choisie. Pendant ce temps, la cascade ne le touche pas (ni activation, ni coupure)
et sa consommation est retirée du surplus disponible pour les autres équipements.

Fin du forçage, la première de ces conditions :

* la durée est écoulée ;
* l'eau est chaude (option « fin anticipée ») : l'indicateur d'eau chaude passe à chaud
  pendant le forçage, ou le relais ne consomme plus (capteur de puissance sous le seuil
  « satisfait » de la cascade pendant le délai « satisfait », après 5 min de chauffe) ;
* l'utilisateur l'annule, ou la maison passe en mode Arrêt.

Module pur (pas de Home Assistant).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from .textes import tr

DUREE_MIN = 5.0  # minutes
DUREE_MAX = 720.0  # 12 h
DEMARRAGE_MIN = 5.0  # la consommation n'est pas jugée pendant les premières minutes


@dataclass
class Forcage:
    """Un forçage en cours."""

    debut: datetime
    fin: datetime
    chaud_au_debut: bool = False  # indicateur déjà « chaud » au départ : il ne met pas fin au forçage
    bas_depuis: datetime | None = None  # consommation sous le seuil depuis

    @classmethod
    def demarrer(cls, maintenant: datetime, duree_min: float, eau_chaude: bool) -> Forcage:
        """Nouveau forçage, durée bornée entre 5 min et 12 h."""
        duree = min(DUREE_MAX, max(DUREE_MIN, float(duree_min)))
        return cls(debut=maintenant, fin=maintenant + timedelta(minutes=duree), chaud_au_debut=eau_chaude)

    def restant_min(self, maintenant: datetime) -> float:
        """Minutes restantes (0 si écoulé)."""
        return max(0.0, (self.fin - maintenant).total_seconds() / 60)

    def evaluer(
        self,
        maintenant: datetime,
        *,
        eau_chaude: bool = False,
        puissance_w: float | None = None,
        puissance_nominale_w: float = 0.0,
        seuil_pct: float = 10.0,
        delai_min: float = 5.0,
        fin_si_chaud: bool = True,
    ) -> str | None:
        """None si le forçage continue, sinon la raison de sa fin (texte du journal)."""
        if maintenant >= self.fin:
            return tr("durée écoulée")
        if not fin_si_chaud:
            return None
        if eau_chaude and not self.chaud_au_debut:
            return tr("eau chaude (indicateur)")
        if not eau_chaude:
            self.chaud_au_debut = False  # redevenu froid : un retour au chaud finira le forçage
        if puissance_w is None or puissance_nominale_w <= 0:
            return None
        if maintenant - self.debut < timedelta(minutes=DEMARRAGE_MIN):
            return None
        if puissance_w < puissance_nominale_w * seuil_pct / 100:
            if self.bas_depuis is None:
                self.bas_depuis = maintenant
            elif maintenant - self.bas_depuis >= timedelta(minutes=delai_min):
                return tr("eau chaude (le cumulus ne consomme plus)")
        else:
            self.bas_depuis = None
        return None

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON (repris au redémarrage)."""
        return {
            "debut": self.debut.isoformat(), "fin": self.fin.isoformat(),
            "chaud_au_debut": self.chaud_au_debut,
            "bas_depuis": self.bas_depuis.isoformat() if self.bas_depuis else None,
        }

    @classmethod
    def depuis_dict(cls, d: dict[str, Any]) -> Forcage | None:
        """Reconstruit un forçage (None si illisible)."""
        try:
            return cls(
                debut=datetime.fromisoformat(d["debut"]), fin=datetime.fromisoformat(d["fin"]),
                chaud_au_debut=bool(d.get("chaud_au_debut", False)),
                bas_depuis=datetime.fromisoformat(d["bas_depuis"]) if d.get("bas_depuis") else None,
            )
        except (KeyError, TypeError, ValueError):
            return None
