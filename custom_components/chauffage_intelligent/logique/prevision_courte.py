"""Prévision solaire courte, de +15 min à +4 h (0.14.0).

Principe (« persistance intelligente », demande du 22/12/2026) :

1. **Ciel clair théorique** : à partir de la position du soleil (calculée ici, sans
   dépendance) et du plan des panneaux (inclinaison, orientation, puissance crête),
   on calcule la puissance qu'ils produiraient par ciel parfaitement dégagé. Un
   facteur d'installation (pertes, étalonnage du capteur) est appris sur les
   mesures : le 95e centile du rapport mesure / théorie des 14 derniers jours.
2. **Indice de ciel clair** k = production possible mesurée (capteur Victron) /
   ciel clair théorique, moyenné sur les 30 dernières minutes. 0,9 ≈ beau temps,
   0,3 ≈ couvert.
3. **Projection** : l'indice mesuré « persiste » et glisse vers celui de la prévision
   météo (courbe quart-horaire d'Open-Meteo Solar Forecast, attribut ``watts``)
   à mesure que l'horizon s'éloigne : poids de la mesure = 1 − h / 8 h (≈ 0,9 à
   +1 h, 0,5 à +4 h). Sans courbe météo, l'indice mesuré seul est projeté.
4. **Précision** : chaque prévision à +1 h et +4 h est mémorisée puis comparée à
   l'énergie réellement mesurée ; l'écart relatif sur 7 jours dit si la prévision
   est digne de confiance (servira à l'« emprunt à la batterie »).

Module pur (pas de Home Assistant). Les heures sont en UTC (datetime « aware »).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any
from .textes import n_

PAS_MIN = 15  # résolution de la courbe prévue
HORIZON_H = 4
FENETRE_INDICE_MIN = 30
HORIZON_GLISSEMENT_H = 8.0  # poids de la mesure = 1 − h / 8
FACTEUR_DEFAUT = 0.85
SEUIL_JOUR_ENSOLEILLE = 0.6  # 95e centile d'un jour où le soleil s'est montré (0.14.4)
JOURS_FACTEUR = 14
JOURS_PRECISION = 7
ALBEDO = 0.2


def _flottant(valeur: Any, defaut: float = 0.0) -> float:
    try:
        return float(valeur) if valeur not in (None, "") else defaut
    except (TypeError, ValueError):
        return defaut


# --- Position du soleil (algorithme NOAA simplifié, précision ≈ 0,5°) ---------------

def position_soleil(latitude: float, longitude: float, instant: datetime) -> tuple[float, float]:
    """(élévation, azimut) du soleil en degrés ; azimut 0 = nord, 90 = est, 180 = sud."""
    t = instant.astimezone(timezone.utc)
    jour = t.timetuple().tm_yday
    heure = t.hour + t.minute / 60 + t.second / 3600
    gamma = 2 * math.pi / 365 * (jour - 1 + (heure - 12) / 24)
    eqtime = 229.18 * (0.000075 + 0.001868 * math.cos(gamma) - 0.032077 * math.sin(gamma)
                       - 0.014615 * math.cos(2 * gamma) - 0.040849 * math.sin(2 * gamma))
    decl = (0.006918 - 0.399912 * math.cos(gamma) + 0.070257 * math.sin(gamma)
            - 0.006758 * math.cos(2 * gamma) + 0.000907 * math.sin(2 * gamma)
            - 0.002697 * math.cos(3 * gamma) + 0.00148 * math.sin(3 * gamma))
    temps_solaire = heure * 60 + eqtime + 4 * longitude
    angle_horaire = math.radians(temps_solaire / 4 - 180)
    lat = math.radians(latitude)
    cos_zenith = math.sin(lat) * math.sin(decl) + math.cos(lat) * math.cos(decl) * math.cos(angle_horaire)
    cos_zenith = max(-1.0, min(1.0, cos_zenith))
    zenith = math.acos(cos_zenith)
    elevation = 90 - math.degrees(zenith)
    sin_z = math.sin(zenith)
    if sin_z < 1e-6:
        return elevation, 180.0
    cos_az = (math.sin(decl) - math.sin(lat) * cos_zenith) / (math.cos(lat) * sin_z)
    azimut = math.degrees(math.acos(max(-1.0, min(1.0, cos_az))))
    if angle_horaire > 0:
        azimut = 360 - azimut
    return elevation, azimut


def puissance_ciel_clair(
    latitude: float, longitude: float, instant: datetime,
    inclinaison: float, orientation: float, crete_w: float,
) -> float:
    """Puissance (W) d'un plan de panneaux par ciel clair (modèle de Meinel, isotrope)."""
    elevation, azimut = position_soleil(latitude, longitude, instant)
    if elevation <= 0.5:
        return 0.0
    cos_z = math.sin(math.radians(elevation))
    masse_air = 1 / (cos_z + 0.50572 * (6.07995 + elevation) ** -1.6364)
    dni = 1353 * 0.7 ** (masse_air ** 0.678)  # rayonnement direct normal (W/m²)
    dhi = 0.1 * dni  # diffus par ciel clair
    ghi = dni * cos_z + dhi
    beta = math.radians(inclinaison)
    cos_incidence = (
        cos_z * math.cos(beta)
        + math.sin(math.radians(90 - elevation)) * math.sin(beta) * math.cos(math.radians(azimut - orientation))
    )
    poa = max(0.0, dni * cos_incidence) + dhi * (1 + math.cos(beta)) / 2 + ghi * ALBEDO * (1 - math.cos(beta)) / 2
    return crete_w * poa / 1000


# --- Réglages, suivi et prévision ----------------------------------------------------

@dataclass
class ReglagesPrevisionCourte:
    """Plan des panneaux et source de la courbe météo."""

    actif: bool = False
    inclinaison: float = 45.0
    orientation: float = 235.0
    puissance_crete_w: float = 10000.0
    entite_courbe: str = ""  # capteur avec attribut « watts » (Open-Meteo Solar Forecast)
    entite_courbe_demain: str = ""

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON."""
        return dict(self.__dict__)

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any] | None) -> ReglagesPrevisionCourte:
        """Reconstruit les réglages (valeurs par défaut si absentes)."""
        d = donnees or {}
        return cls(
            actif=bool(d.get("actif", False)),
            inclinaison=min(90.0, max(0.0, _flottant(d.get("inclinaison"), 45.0))),
            orientation=_flottant(d.get("orientation"), 235.0) % 360,
            puissance_crete_w=max(0.0, _flottant(d.get("puissance_crete_w"), 10000.0)),
            entite_courbe=str(d.get("entite_courbe") or ""),
            entite_courbe_demain=str(d.get("entite_courbe_demain") or ""),
        )


def courbe_depuis_attribut(watts: Any) -> dict[datetime, float]:
    """Courbe {instant UTC: W} lue dans l'attribut « watts » (clés ISO 8601)."""
    courbe: dict[datetime, float] = {}
    if not isinstance(watts, dict):
        return courbe
    for cle, valeur in watts.items():
        try:
            instant = datetime.fromisoformat(str(cle))
        except ValueError:
            continue
        if instant.tzinfo is None:
            continue
        courbe[instant.astimezone(timezone.utc)] = _flottant(valeur)
    return courbe


def valeur_courbe(courbe: dict[datetime, float], instant: datetime) -> float | None:
    """Valeur de la courbe à l'instant (interpolation linéaire), None hors de la courbe."""
    if not courbe:
        return None
    points = sorted(courbe)
    if instant < points[0] or instant > points[-1]:
        return None
    for a, b in zip(points, points[1:]):
        if a <= instant <= b:
            if b == a:
                return courbe[a]
            ratio = (instant - a).total_seconds() / (b - a).total_seconds()
            return courbe[a] + (courbe[b] - courbe[a]) * ratio
    return courbe[points[-1]]


@dataclass
class SuiviPrevisionCourte:
    """Mesures récentes, facteur d'installation appris et précision des prévisions."""

    # (instant UTC ISO, mesure W, ciel clair W) des 30 dernières minutes
    recentes: list[tuple[str, float, float]] = field(default_factory=list)
    # jour -> liste des rapports mesure / théorie (soleil assez haut), pour le facteur
    rapports: dict[str, list[float]] = field(default_factory=dict)
    # prévisions en attente de vérification : [échéance ISO, horizon h, kWh prévus, début ISO]
    en_attente: list[list[Any]] = field(default_factory=list)
    # énergie mesurée par quart d'heure (clé ISO du début) — 5 h glissantes
    quarts: dict[str, float] = field(default_factory=dict)
    # jour -> {"h1": [prévu, réel], "h4": [prévu, réel]} cumulés
    precision: dict[str, dict[str, list[float]]] = field(default_factory=dict)
    _derniere: Any = field(default=None, repr=False, compare=False)  # (instant, W) précédents

    def facteur(self, aujourd_hui: date) -> tuple[float, int]:
        """(facteur d'installation, jours ensoleillés utilisés).

        0.14.4 : appris seulement sur les jours où le soleil s'est montré. Un jour couvert
        dit combien les nuages ont pris, pas ce que l'installation sait faire : avant, deux
        jours gris de décembre faisaient tomber le facteur à son minimum (0,4). Un jour
        compte s'il a au moins 20 mesures et que son 95e centile atteint 0,6 ; le facteur
        est la médiane de ces 95e centiles. Aucun jour ensoleillé sur 14 jours : 0,85.
        """
        pics: list[float] = []
        for n in range(1, JOURS_FACTEUR + 1):
            liste = self.rapports.get((aujourd_hui - timedelta(days=n)).isoformat())
            if not liste or len(liste) < 20:
                continue
            triee = sorted(liste)
            pic = triee[int(0.95 * (len(triee) - 1))]
            if pic >= SEUIL_JOUR_ENSOLEILLE:
                pics.append(pic)
        if not pics:
            return FACTEUR_DEFAUT, 0
        pics.sort()
        milieu = len(pics) // 2
        mediane = pics[milieu] if len(pics) % 2 else (pics[milieu - 1] + pics[milieu]) / 2
        return min(2.0, max(0.4, mediane)), len(pics)

    def ajouter_mesure(self, instant: datetime, mesure_w: float, clair_w: float, crete_w: float) -> None:
        """Mémorise une mesure (instant UTC) et sa valeur de ciel clair (facteur = 1)."""
        cle = instant.isoformat()
        self.recentes.append((cle, mesure_w, clair_w))
        limite = instant - timedelta(minutes=FENETRE_INDICE_MIN)
        self.recentes = [r for r in self.recentes if datetime.fromisoformat(r[0]) >= limite]
        if clair_w > 0.15 * crete_w and mesure_w > 0:
            jour = instant.date().isoformat()
            liste = self.rapports.setdefault(jour, [])
            if len(liste) < 2000:
                liste.append(round(mesure_w / clair_w, 3))
        # Énergie par quart d'heure (pour vérifier les prévisions)
        if self._derniere is not None:
            ecart_h = (instant - self._derniere[0]).total_seconds() / 3600
            if 0 < ecart_h < 0.5:
                # l'énergie de l'intervalle est rangée dans le quart d'heure où il commence
                precedent = self._derniere[0]
                cle_q = precedent.replace(
                    minute=precedent.minute - precedent.minute % PAS_MIN, second=0, microsecond=0
                ).isoformat()
                self.quarts[cle_q] = self.quarts.get(cle_q, 0.0) + self._derniere[1] * ecart_h / 1000
        self._derniere = (instant, mesure_w)
        limite_q = instant - timedelta(hours=HORIZON_H + 1)
        self.quarts = {k: v for k, v in self.quarts.items() if datetime.fromisoformat(k) >= limite_q}
        limite_j = (instant.date() - timedelta(days=max(JOURS_FACTEUR, JOURS_PRECISION) + 1)).isoformat()
        self.rapports = {j: v for j, v in self.rapports.items() if j >= limite_j}
        self.precision = {j: v for j, v in self.precision.items() if j >= limite_j}

    def indice_mesure(self, facteur: float) -> float | None:
        """Indice de ciel clair des 30 dernières minutes (None la nuit ou sans mesure)."""
        mesure = sum(r[1] for r in self.recentes)
        clair = sum(r[2] for r in self.recentes) * facteur
        if clair <= 0 or len(self.recentes) < 3:
            return None
        return max(0.0, min(1.3, mesure / clair))

    def memoriser(self, maintenant: datetime, prevision: dict[str, Any]) -> None:
        """Mémorise les énergies prévues à +1 h et +4 h (au plus une fois par quart d'heure)."""
        debut = maintenant.replace(minute=maintenant.minute - maintenant.minute % PAS_MIN, second=0, microsecond=0)
        if any(a[3] == debut.isoformat() for a in self.en_attente):
            return
        for horizon, cle in ((1, "kwh_1h"), (4, "kwh_4h")):
            if prevision.get(cle) is not None:
                fin = debut + timedelta(hours=horizon)
                self.en_attente.append([fin.isoformat(), horizon, prevision[cle], debut.isoformat()])

    def verifier(self, maintenant: datetime) -> None:
        """Compare les prévisions échues à l'énergie mesurée et cumule l'écart du jour."""
        restantes = []
        for fin_iso, horizon, prevu, debut_iso in self.en_attente:
            fin = datetime.fromisoformat(fin_iso)
            if fin > maintenant:
                restantes.append([fin_iso, horizon, prevu, debut_iso])
                continue
            debut = datetime.fromisoformat(debut_iso)
            reel = sum(v for k, v in self.quarts.items() if debut <= datetime.fromisoformat(k) < fin)
            if prevu < 0.05 and reel < 0.05:
                continue  # nuit : rien à juger
            jour = fin.date().isoformat()
            cumul = self.precision.setdefault(jour, {}).setdefault(f"h{horizon}", [0.0, 0.0, 0.0])
            cumul[0] += prevu
            cumul[1] += reel
            cumul[2] += abs(prevu - reel)
        self.en_attente = restantes

    def ecart(self, aujourd_hui: date, horizon: int = 4) -> tuple[float | None, int]:
        """(écart relatif moyen sur 7 jours en %, jours mesurés) pour l'horizon donné."""
        abs_total = reel_total = 0.0
        jours = 0
        for n in range(0, JOURS_PRECISION):
            cumul = self.precision.get((aujourd_hui - timedelta(days=n)).isoformat(), {}).get(f"h{horizon}")
            if cumul and cumul[1] > 0.2:
                abs_total += cumul[2]
                reel_total += cumul[1]
                jours += 1
        if reel_total <= 0:
            return None, 0
        return round(100 * abs_total / reel_total, 1), jours

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON."""
        return {
            "recentes": self.recentes, "rapports": self.rapports, "en_attente": self.en_attente,
            "quarts": self.quarts, "precision": self.precision,
        }

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any] | None) -> SuiviPrevisionCourte:
        """Reconstruit le suivi (vide si absent)."""
        d = donnees or {}
        return cls(
            recentes=[tuple(r) for r in d.get("recentes") or [] if isinstance(r, (list, tuple)) and len(r) == 3],
            rapports={str(k): [float(x) for x in v] for k, v in (d.get("rapports") or {}).items()},
            en_attente=[list(a) for a in d.get("en_attente") or [] if isinstance(a, (list, tuple)) and len(a) == 4],
            quarts={str(k): _flottant(v) for k, v in (d.get("quarts") or {}).items()},
            precision={str(k): v for k, v in (d.get("precision") or {}).items() if isinstance(v, dict)},
        )


def prevoir(
    reglages: ReglagesPrevisionCourte,
    latitude: float, longitude: float,
    maintenant: datetime,
    indice: float | None,
    facteur: float,
    courbe_meteo: dict[datetime, float],
) -> dict[str, Any]:
    """Courbe prévue des 4 prochaines heures (pas de 15 min) et énergies à +1/+2/+4 h.

    Chaque point : ciel clair × facteur × indice projeté, où l'indice projeté mêle
    l'indice mesuré et celui de la courbe météo selon l'horizon.
    """
    points: list[dict[str, Any]] = []
    debut = maintenant.replace(second=0, microsecond=0)
    energies = {1: 0.0, 2: 0.0, 4: 0.0}
    pas_h = PAS_MIN / 60
    for i in range(1, int(HORIZON_H * 60 / PAS_MIN) + 1):
        instant = debut + timedelta(minutes=i * PAS_MIN)
        clair = puissance_ciel_clair(
            latitude, longitude, instant, reglages.inclinaison, reglages.orientation, reglages.puissance_crete_w
        ) * facteur
        meteo = valeur_courbe(courbe_meteo, instant)
        k_meteo = (meteo / clair) if (meteo is not None and clair > 1) else None
        if k_meteo is not None:
            k_meteo = max(0.0, min(1.3, k_meteo))
        h = i * pas_h
        poids = max(0.0, 1 - h / HORIZON_GLISSEMENT_H)
        if indice is not None and k_meteo is not None:
            k = poids * indice + (1 - poids) * k_meteo
        elif indice is not None:
            k = indice
        elif k_meteo is not None:
            k = k_meteo
        else:
            k = None
        watts = None if k is None else max(0.0, clair * k)
        points.append({"instant": instant.isoformat(), "w": None if watts is None else round(watts)})
        if watts is not None:
            for horizon in energies:
                if h <= horizon + 1e-9:
                    energies[horizon] += watts * pas_h / 1000
    connu = any(p["w"] is not None for p in points)
    return {
        "indice": None if indice is None else round(indice, 2),
        "facteur": round(facteur, 2),
        "kwh_1h": round(energies[1], 2) if connu else None,
        "kwh_2h": round(energies[2], 2) if connu else None,
        "kwh_4h": round(energies[4], 2) if connu else None,
        "courbe": points,
        "source": n_("mesure + météo") if indice is not None and courbe_meteo else (n_("mesure") if indice is not None else (n_("météo") if courbe_meteo else n_("aucune"))),
    }
