"""Prévision solaire calibrée et report du rattrapage du chauffe-eau (0.12.0).

Principe (demandes du 21/12/2026) :

* la prévision de production vient d'une intégration (Forecast.Solar : production
  prévue aujourd'hui et demain, en kWh) ;
* elle est **calibrée** chaque jour : rapport entre la production *possible* mesurée
  (capteur Victron d'irradiance, qui donne la production possible même quand la
  batterie pleine bride les panneaux) et la prévision du même jour, relevée avant le
  lever du soleil. Le coefficient est la médiane des 14 derniers rapports ;
* surplus prévu pour la prochaine journée solaire = prévision × coefficient −
  consommation de la maison pendant la production − charge de la batterie ;
* (0.12.1) la consommation de la maison se règle de préférence en **puissance de
  fond** (W) : elle est multipliée par la durée de production de la journée, mesurée
  chaque jour sur le capteur de production possible (médiane des 7 derniers jours,
  à défaut la durée du jour entre lever et coucher du soleil). Ainsi la valeur suit
  les saisons (≈ 8 h de production en décembre, ≈ 15 h en juin). Le réglage en
  kWh par journée reste disponible ;
* si ce surplus (diminué d'une marge de sécurité) dépasse ce dont le chauffe-eau
  aura besoin le lendemain, l'excédent est **reporté** : le rattrapage de la nuit
  en heures creuses est réduit d'autant, voire supprimé.

Module pur (pas de Home Assistant).
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

JOURS_CALIBRATION = 14
COEF_MIN, COEF_MAX = 0.2, 3.0
HEURE_RELEVE = 6  # la prévision du jour est relevée avant 6 h (avant la production)
PREVISION_MIN_KWH = 0.3  # jours de prévision trop faible : rapport non significatif
SEUIL_PRODUCTION_W = 50.0  # au-delà, l'heure compte comme « heure de production »
JOURS_DUREE = 7  # médiane de la durée de production sur les derniers jours
MODES_CONSO = ("puissance", "journee")


def _flottant(valeur: Any, defaut: float = 0.0) -> float:
    try:
        return float(valeur) if valeur not in (None, "") else defaut
    except (TypeError, ValueError):
        return defaut


@dataclass
class ReglagesPrevision:
    """Réglages de la prévision solaire et du report du rattrapage du chauffe-eau."""

    actif: bool = False
    entite_prevision_jour: str = ""  # kWh prévus aujourd'hui (ex. sensor.energy_production_today)
    entite_prevision_demain: str = ""  # kWh prévus demain (ex. sensor.energy_production_tomorrow)
    entite_production_possible: str = ""  # W possibles en direct (capteur d'irradiance Victron)
    mode_conso: str = "puissance"  # puissance (W × heures de production) | journee (kWh fixes)
    conso_maison_w: float = 600.0  # puissance de fond de la maison pendant la production
    conso_maison_kwh: float = 3.0  # consommée par la maison pendant les heures de production
    batterie_kwh: float = 0.0  # prise par la batterie avant qu'il y ait du surplus
    marge_pct: float = 20.0  # marge de sécurité sur le surplus prévu

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON."""
        return dict(self.__dict__)

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any] | None) -> ReglagesPrevision:
        """Reconstruit les réglages (valeurs par défaut si absentes)."""
        d = donnees or {}
        # Configurations antérieures à 0.12.1 : seule la valeur en kWh existait
        mode = d.get("mode_conso") or ("journee" if "conso_maison_kwh" in d else "puissance")
        return cls(
            actif=bool(d.get("actif", False)),
            mode_conso=mode if mode in MODES_CONSO else "puissance",
            conso_maison_w=max(0.0, _flottant(d.get("conso_maison_w"), 600.0)),
            entite_prevision_jour=str(d.get("entite_prevision_jour") or ""),
            entite_prevision_demain=str(d.get("entite_prevision_demain") or ""),
            entite_production_possible=str(d.get("entite_production_possible") or ""),
            conso_maison_kwh=max(0.0, _flottant(d.get("conso_maison_kwh"), 3.0)),
            batterie_kwh=max(0.0, _flottant(d.get("batterie_kwh"))),
            marge_pct=min(90.0, max(0.0, _flottant(d.get("marge_pct"), 20.0))),
        )

    def conso_journee_kwh(self, heures_production: float | None) -> float:
        """Consommation de la maison pendant la journée solaire (kWh).

        En mode « puissance », puissance de fond × durée de production ; sans durée
        connue, on retombe sur la valeur en kWh.
        """
        if self.mode_conso == "puissance" and heures_production is not None:
            return self.conso_maison_w * heures_production / 1000
        return self.conso_maison_kwh


@dataclass
class SuiviPrevision:
    """Production possible mesurée par jour et prévision du jour relevée le matin."""

    possible: dict[str, float] = field(default_factory=dict)  # jour -> kWh possibles mesurés
    prevue: dict[str, float] = field(default_factory=dict)  # jour -> kWh prévus (relevé avant 6 h)
    heures: dict[str, float] = field(default_factory=dict)  # jour -> heures de production mesurées
    lecture: tuple[datetime, float] | None = None  # dernière puissance possible lue

    def mettre_a_jour(
        self, maintenant: datetime, puissance_possible_w: float | None, prevision_jour_kwh: float | None,
    ) -> None:
        """Intègre la production possible et relève la prévision du jour avant 6 h."""
        jour = maintenant.date().isoformat()
        if self.lecture is not None:
            depuis, watts = self.lecture
            if maintenant > depuis and watts > 0:
                cle = depuis.date().isoformat()
                self.possible[cle] = self.possible.get(cle, 0.0) + watts * (maintenant - depuis).total_seconds() / 3_600_000
            if maintenant > depuis and watts >= SEUIL_PRODUCTION_W:
                cle = depuis.date().isoformat()
                self.heures[cle] = self.heures.get(cle, 0.0) + (maintenant - depuis).total_seconds() / 3600
        self.lecture = (maintenant, puissance_possible_w) if puissance_possible_w is not None else None
        if prevision_jour_kwh is not None and maintenant.hour < HEURE_RELEVE:
            self.prevue[jour] = prevision_jour_kwh
        limite = (maintenant.date() - timedelta(days=60)).isoformat()
        for dico in (self.possible, self.prevue, self.heures):
            for ancien in [j for j in dico if j < limite]:
                del dico[ancien]

    def coefficient(self, aujourd_hui: date) -> tuple[float, int]:
        """(coefficient de calibration, nombre de jours utilisés) ; 1,0 sans historique."""
        rapports = []
        for n in range(1, JOURS_CALIBRATION + 1):
            cle = (aujourd_hui - timedelta(days=n)).isoformat()
            prevue = self.prevue.get(cle)
            if prevue is not None and prevue >= PREVISION_MIN_KWH and cle in self.possible:
                rapports.append(self.possible[cle] / prevue)
        if not rapports:
            return 1.0, 0
        return min(COEF_MAX, max(COEF_MIN, statistics.median(rapports))), len(rapports)

    def duree_production(self, aujourd_hui: date) -> tuple[float | None, int]:
        """(durée de production en heures, jours mesurés) : médiane des derniers jours
        complets ; (None, 0) sans mesure."""
        durees = [self.heures[c] for n in range(1, JOURS_DUREE + 1)
                  if (c := (aujourd_hui - timedelta(days=n)).isoformat()) in self.heures]
        if not durees:
            return None, 0
        return statistics.median(durees), len(durees)

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON."""
        return {"possible": self.possible, "prevue": self.prevue, "heures": self.heures}

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any] | None) -> SuiviPrevision:
        """Reconstruit le suivi."""
        d = donnees or {}
        return cls({str(k): _flottant(v) for k, v in (d.get("possible") or {}).items()},
                   {str(k): _flottant(v) for k, v in (d.get("prevue") or {}).items()},
                   {str(k): _flottant(v) for k, v in (d.get("heures") or {}).items()})


def surplus_prevu(
    reglages: ReglagesPrevision, prevision_kwh: float | None, coefficient: float,
    heures_production: float | None = None,
) -> float | None:
    """Surplus prévu (kWh) pour la prochaine journée solaire, ou None sans prévision."""
    if prevision_kwh is None:
        return None
    conso = reglages.conso_journee_kwh(heures_production)
    return max(0.0, prevision_kwh * coefficient - conso - reglages.batterie_kwh)


def report_rattrapage_s(
    reglages: ReglagesPrevision, surplus_kwh: float | None, puissance_w: float,
    besoin_demain_h: float, restant_s: float,
) -> float:
    """Secondes du rattrapage de cette nuit reportées sur le solaire de la prochaine journée.

    Le surplus utile (après marge) couvre d'abord la durée du lendemain ; l'excédent
    remplace une partie (ou tout) du temps qui manque aujourd'hui.
    """
    if not reglages.actif or surplus_kwh is None or puissance_w <= 0 or restant_s <= 0:
        return 0.0
    utile_kwh = surplus_kwh * (1 - reglages.marge_pct / 100)
    excedent_kwh = utile_kwh - besoin_demain_h * puissance_w / 1000
    if excedent_kwh <= 0:
        return 0.0
    return min(restant_s, excedent_kwh * 1000 / puissance_w * 3600)
