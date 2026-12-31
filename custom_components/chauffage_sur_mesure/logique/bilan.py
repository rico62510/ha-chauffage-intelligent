"""Bilan énergétique de la maison (0.14.1) : la base de l'onglet Analyse.

Trois niveaux, alimentés une fois par minute par le coordinateur, sans aucun calcul
lourd (le calcul de l'analyse se fera à la demande et la nuit, version 0.16) :

* **détail 5 min par pièce** (31 jours) : température, consigne appliquée, puissance
  électrique, fenêtre ouverte, source de la consigne — pour tracer les graphiques
  des événements expliqués (fenêtre ouverte → relance du radiateur…) ;
* **bilan horaire** (plusieurs années) : par pièce, températures et consignes
  moyennes (prévue et appliquée), énergie électrique, part solaire, énergie achetée,
  chaleur fournie (× rendement), minutes de chauffe, de fenêtre ouverte et de réglage
  manuel, coût ; pour la maison, température extérieure, mode, Tempo, et l'énergie
  des stocks (pellets, fuel) convertie en kWh ;
* **bilan journalier**, déduit des heures à minuit (degrés-jours, kWh, coût) ;
* **journal des événements** (plusieurs années) : fenêtres ouvertes, réglages manuels,
  changements de mode, enregistrés quand ils se terminent.

Unité de base : le kWh (stable), les euros n'en sont qu'une traduction au prix du moment.
Deux sortes de kWh : *achetés* (électricité du réseau, combustible) et *chaleur*
(ce que la maison reçoit : × rendement du poêle, × COP d'une clim).

Module pur (pas de Home Assistant).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

# Colonnes compactes (listes plutôt que dictionnaires : fichiers 3 à 4 fois plus petits)
COLONNES_DETAIL = ("instant", "t_int", "consigne", "elec_w", "fenetre", "source")
COLONNES_PIECE_HEURE = (
    "t_int", "consigne_prevue", "consigne", "elec_kwh", "solaire_kwh", "achat_kwh",
    "chaleur_kwh", "chauffe_min", "fenetre_min", "manuel_min", "eur",
    "demande_min",  # 0.16.1 : minutes où la zone demandait de la chaleur (partage du poêle)
)
ANCIENNES_COLONNES_PIECE_HEURE = COLONNES_PIECE_HEURE[:11]  # 0.14.x, reprises
SOURCES = ("planning", "manuelle", "absence", "ouverture", "solaire", "arret", "autre")
BASE_DJU = 18.0  # base des degrés-jours unifiés (°C)
PCI_DEFAUT = {"pellets": 4.8, "fuel": 10.0}  # kWh par kg / par litre
RENDEMENT_DEFAUT = {"pellets": 0.87, "fuel": 0.85}
DUREE_MAX_PAS_MIN = 5.0  # au-delà (Home Assistant arrêté), l'intervalle n'est pas compté


# 0.24.0 : repère de performance
DJU_SAISON_DEFAUT = 2300.0  # nord de la France, octobre à mi-mai (à adapter à sa région)
# limites hautes des classes A à F en kWh d'énergie primaire par m² et par an (au-delà : G),
# grille du DPE en vigueur (arrêté du 31 mars 2021)
SEUILS_CLASSES_DEFAUT = (70.0, 110.0, 180.0, 250.0, 330.0, 420.0)
# coefficient réglementaire de l'électricité (DPE) : (à partir du, valeur)
COEF_EP_ELEC_DATES = (("2021-07-01", 2.3), ("2026-01-01", 1.9), ("2027-01-01", 1.7))


def coef_ep_elec_du_jour(jour: str) -> float:
    """Coefficient d'énergie primaire de l'électricité en vigueur à une date ISO."""
    valeur = COEF_EP_ELEC_DATES[0][1]
    for debut, v in COEF_EP_ELEC_DATES:
        if jour >= debut:
            valeur = v
    return valeur


def _lire_seuils(valeur: Any) -> list[float]:
    """Six limites croissantes et positives, sinon la grille par défaut."""
    try:
        seuils = [float(v) for v in valeur]
    except (TypeError, ValueError):
        return list(SEUILS_CLASSES_DEFAUT)
    if len(seuils) != 6 or seuils[0] <= 0 or any(b <= a for a, b in zip(seuils, seuils[1:])):
        return list(SEUILS_CLASSES_DEFAUT)
    return seuils


@dataclass
class Piece:
    """Une pièce de la maison (0.14.2) : sa surface, ses chauffages, sa température de référence.

    Une pièce peut avoir plusieurs chauffages (salon : poêle + deux radiateurs) ; un
    chauffage n'appartient qu'à une pièce. Le bilan garde chaque chauffage séparément :
    le regroupement par pièce s'applique à l'analyse, et peut changer sans perdre
    l'historique.
    """

    id: str
    nom: str = ""
    surface_m2: float = 0.0
    chauffages: list[str] = field(default_factory=list)
    # capteur de température ou thermostat de référence ; vide = moyenne des chauffages
    temperature: str = ""

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON."""
        return {"id": self.id, "nom": self.nom, "surface_m2": self.surface_m2,
                "chauffages": list(self.chauffages), "temperature": self.temperature}


def proposer_pieces(zones: dict[str, str | None]) -> list[Piece]:
    """Pièces proposées d'après les zones Home Assistant des chauffages.

    ``zones`` : entity_id du chauffage -> nom de sa zone (None = sans zone : pièce à lui seul).
    """
    pieces: dict[str, Piece] = {}
    for entity_id, zone in zones.items():
        nom = zone or entity_id.split(".", 1)[-1].replace("_", " ").capitalize()
        cle = _identifiant(nom)
        piece = pieces.setdefault(cle, Piece(id=cle, nom=nom))
        piece.chauffages.append(entity_id)
    return list(pieces.values())


@dataclass
class ReglagesBilan:
    """Réglages du bilan : surfaces, combustibles, rendements, durées gardées."""

    actif: bool = True
    surface_m2: float = 0.0  # surface habitable chauffée (0 = inconnue)
    surfaces: dict[str, float] = field(default_factory=dict)  # 0.14.1, remplacé par les pièces (lu pour reprise)
    pieces: list[Piece] = field(default_factory=list)  # 0.14.2
    pci: dict[str, float] = field(default_factory=lambda: dict(PCI_DEFAUT))
    rendements: dict[str, float] = field(default_factory=lambda: dict(RENDEMENT_DEFAUT))
    # chauffage électrique -> chaleur fournie par kWh électrique (1 = radiateur ; 3 à 4 = clim réversible)
    rendements_chauffages: dict[str, float] = field(default_factory=dict)
    detail_jours: int = 31
    annees: int = 5
    # 0.16.1 : électricité auxiliaire (prise du poêle…) : {entite, chauffage}
    auxiliaires: list[dict[str, str]] = field(default_factory=list)
    # 0.16.1 : chauffages alimentés par chaque combustible (zones du poêle) et capteur de demande
    zones_combustible: dict[str, list[str]] = field(default_factory=dict)
    demandes: dict[str, str] = field(default_factory=dict)
    # 0.16.1 : apports gratuits
    entite_conso_maison: str = ""  # consommation électrique de la maison (W) ; vide = celle du surplus solaire
    entite_production: str = ""  # production solaire (W), indicateur d'ensoleillement ; vide = prévision / surplus
    part_electromenager: float = 0.8  # part de l'électricité hors chauffage restituée en chaleur
    occupant_w: float = 80.0  # chaleur d'une personne présente
    # 0.16.6 : jour écarté du calcul de déperdition si l'intérieur a varié de plus de x °C
    # entre le début et la fin de la journée (chaleur stockée ou rendue par les murs)
    variation_int_max: float = 0.5
    # 0.24.0 : repère de performance (échelle A à G, façon DPE, chauffage seul)
    dju_saison: float = DJU_SAISON_DEFAUT  # degrés-jours (base 18) d'une saison de chauffe normale chez soi
    coef_ep_elec: float = 0.0  # énergie primaire par kWh électrique acheté (0 = valeur réglementaire du jour)
    coef_ep_combustible: float = 1.0  # énergie primaire par kWh de combustible (bois, gaz, fioul : 1)
    seuils_classes: list[float] = field(default_factory=lambda: list(SEUILS_CLASSES_DEFAUT))

    def piece_de(self, entity_id: str) -> Piece | None:
        """Pièce d'un chauffage (None s'il n'est rangé dans aucune)."""
        return next((p for p in self.pieces if entity_id in p.chauffages), None)

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON."""
        return {
            "actif": self.actif, "surface_m2": self.surface_m2, "surfaces": dict(self.surfaces),
            "pieces": [p.vers_dict() for p in self.pieces],
            "pci": dict(self.pci), "rendements": dict(self.rendements),
            "rendements_chauffages": dict(self.rendements_chauffages),
            "detail_jours": self.detail_jours, "annees": self.annees,
            "auxiliaires": [dict(a) for a in self.auxiliaires],
            "zones_combustible": {k: list(v) for k, v in self.zones_combustible.items()},
            "demandes": dict(self.demandes),
            "entite_conso_maison": self.entite_conso_maison, "entite_production": self.entite_production,
            "part_electromenager": self.part_electromenager, "occupant_w": self.occupant_w,
            "variation_int_max": self.variation_int_max,
            "dju_saison": self.dju_saison, "coef_ep_elec": self.coef_ep_elec,
            "coef_ep_combustible": self.coef_ep_combustible, "seuils_classes": list(self.seuils_classes),
        }

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any] | None) -> ReglagesBilan:
        """Reconstruit les réglages (valeurs par défaut si absentes, bornées)."""
        d = donnees or {}
        return cls(
            actif=bool(d.get("actif", True)),
            surface_m2=max(0.0, _flottant(d.get("surface_m2"), 0.0)),
            surfaces={str(k): max(0.0, _flottant(v)) for k, v in (d.get("surfaces") or {}).items()},
            pieces=_lire_pieces(d.get("pieces")),
            pci={**PCI_DEFAUT, **{str(k): max(0.0, _flottant(v)) for k, v in (d.get("pci") or {}).items()}},
            rendements={**RENDEMENT_DEFAUT, **{
                str(k): min(1.0, max(0.1, _flottant(v, 0.85))) for k, v in (d.get("rendements") or {}).items()}},
            rendements_chauffages={
                str(k): min(8.0, max(0.1, _flottant(v, 1.0)))
                for k, v in (d.get("rendements_chauffages") or {}).items()},
            detail_jours=int(min(90, max(1, _flottant(d.get("detail_jours"), 31)))),
            annees=int(min(20, max(1, _flottant(d.get("annees"), 5)))),
            auxiliaires=[
                {"entite": str(a.get("entite")), "chauffage": str(a.get("chauffage") or "")}
                for a in d.get("auxiliaires") or [] if isinstance(a, dict) and a.get("entite")
            ],
            zones_combustible={
                str(k): [str(e) for e in v if isinstance(e, str)]
                for k, v in (d.get("zones_combustible") or {}).items() if isinstance(v, list)
            },
            demandes={str(k): str(v) for k, v in (d.get("demandes") or {}).items() if v},
            entite_conso_maison=str(d.get("entite_conso_maison") or ""),
            entite_production=str(d.get("entite_production") or ""),
            part_electromenager=min(1.0, max(0.0, _flottant(d.get("part_electromenager"), 0.8))),
            occupant_w=min(300.0, max(0.0, _flottant(d.get("occupant_w"), 80.0))),
            variation_int_max=min(5.0, max(0.1, _flottant(d.get("variation_int_max"), 0.5))),
            dju_saison=min(6000.0, max(100.0, _flottant(d.get("dju_saison"), DJU_SAISON_DEFAUT))),
            coef_ep_elec=min(5.0, max(0.0, _flottant(d.get("coef_ep_elec"), 0.0))),
            coef_ep_combustible=min(5.0, max(0.1, _flottant(d.get("coef_ep_combustible"), 1.0))),
            seuils_classes=_lire_seuils(d.get("seuils_classes")),
        )


@dataclass
class ReleveePiece:
    """Ce qu'on lit d'une pièce (d'un chauffage) à un instant."""

    t_int: float | None = None
    consigne_prevue: float | None = None  # consigne du planning/mode, sans réglage manuel
    consigne: float | None = None  # consigne réellement appliquée (None = éteint)
    elec_w: float | None = None  # puissance électrique (None = inconnue, ex. poêle)
    solaire: bool = False  # activé par la cascade du surplus solaire
    chauffe: bool = False
    fenetre: bool = False
    source: str = "planning"
    rendement: float = 1.0  # chaleur par kWh électrique
    demande: bool = False  # la zone demande de la chaleur (capteur du poêle, 0.16.1)
    capteurs_ouverts: list[str] = field(default_factory=list)  # capteurs d'ouverture ouverts (0.16.3)


@dataclass
class ReleveeMaison:
    """Ce qu'on lit de la maison à un instant."""

    t_ext: float | None = None
    mode: str | None = None
    tempo: str | None = None
    heures_creuses: bool | None = None
    prix_kwh: float | None = None
    # stock -> (énergie, quantité consommée depuis le relevé précédent : kg ou L)
    stocks: dict[str, tuple[str, float]] = field(default_factory=dict)
    # pièce -> température de référence (0.14.2)
    pieces_t: dict[str, float | None] = field(default_factory=dict)
    # 0.16.1 : électricité auxiliaire consommée depuis le relevé précédent (kWh), apports gratuits
    aux_kwh: dict[str, float] = field(default_factory=dict)
    electromenager_w: float | None = None  # maison hors chauffage et chauffe-eau
    pv_w: float | None = None  # production solaire (ensoleillement)
    occupants: int | None = None


class _Moyenne:
    """Moyenne pondérée par la durée (valeurs inconnues ignorées)."""

    __slots__ = ("somme", "poids")

    def __init__(self, somme: float = 0.0, poids: float = 0.0) -> None:
        self.somme, self.poids = somme, poids

    def ajouter(self, valeur: float | None, poids: float) -> None:
        if valeur is not None:
            self.somme += valeur * poids
            self.poids += poids

    def valeur(self, decimales: int = 2) -> float | None:
        return round(self.somme / self.poids, decimales) if self.poids > 0 else None

    def vers_liste(self) -> list[float]:
        return [self.somme, self.poids]


@dataclass
class Bilan:
    """Accumulation minute par minute ; fermeture des 5 min, des heures, des jours."""

    detail: dict[str, list[list[Any]]] = field(default_factory=dict)  # pièce -> lignes 5 min
    heures: list[dict[str, Any]] = field(default_factory=list)
    jours: list[dict[str, Any]] = field(default_factory=list)
    evenements: list[dict[str, Any]] = field(default_factory=list)
    en_cours: dict[str, Any] = field(default_factory=dict)  # tampons (reprise après redémarrage)
    _dernier: datetime | None = None

    # ---- Alimentation -----------------------------------------------------------------

    def ajouter(
        self, instant: datetime, maison: ReleveeMaison, pieces: dict[str, ReleveePiece],
        reglages: ReglagesBilan,
    ) -> dict[str, bool]:
        """Ajoute le relevé de la minute (heure locale). Renvoie ce qui a été fermé.

        Les valeurs d'un relevé valent pour l'intervalle qui le suit (jusqu'au relevé
        suivant, au plus 5 min) : l'énergie de la minute est comptée au relevé suivant.
        """
        instant = instant.replace(second=0, microsecond=0)
        ferme = {"detail": False, "heure": False, "jour": False, "evenement": False, "pris": False}
        precedent = self.en_cours.get("releve")
        debut = instant
        if precedent is not None:
            debut = datetime.fromisoformat(precedent["instant"])
            duree_min = (instant - debut).total_seconds() / 60
            if duree_min <= 0:
                return ferme  # même minute : ignorée
            if duree_min <= DUREE_MAX_PAS_MIN:
                self._accumuler(debut, duree_min, precedent, reglages)
            else:
                debut = instant  # reprise après un arrêt : rien n'est compté pour le trou
        # Stocks : quantité consommée depuis le relevé précédent (mesurée par le suivi des
        # stocks), rangée dans l'heure de cet intervalle
        if maison.stocks:
            self._ajouter_stocks(debut, maison.stocks, reglages)
        if maison.aux_kwh:
            self._ajouter_auxiliaires(debut, maison.aux_kwh, maison.prix_kwh)
        # Fermetures (5 min, heure, jour) quand on change de case
        ferme.update(self._fermer(instant, reglages))
        # Événements (fenêtres, réglages manuels, mode)
        if self._suivre_evenements(instant, maison, pieces):
            ferme["evenement"] = True
        self.en_cours["releve"] = _releve_vers_dict(instant, maison, pieces)
        ferme["pris"] = True
        return ferme

    def _accumuler(self, debut: datetime, duree_min: float, r: dict[str, Any], reglages: ReglagesBilan) -> None:
        """Ajoute l'intervalle [debut, debut + durée] aux tampons 5 min et heure."""
        h = duree_min / 60
        heure = self.en_cours.setdefault("heure", {"debut": _case_heure(debut).isoformat(), "pieces": {}, "maison": {}})
        cinq = self.en_cours.setdefault("cinq", {"debut": _case_cinq(debut).isoformat(), "pieces": {}})
        prix = r["maison"].get("prix_kwh")
        m = heure["maison"]
        for cle, valeur in (("t_ext", r["maison"].get("t_ext")),):
            moyenne = _Moyenne(*m.get(cle, [0.0, 0.0]))
            moyenne.ajouter(valeur, duree_min)
            m[cle] = moyenne.vers_liste()
        m["minutes"] = m.get("minutes", 0.0) + duree_min
        # Apports gratuits (0.16.1) : électroménager et soleil en kWh, occupants en personnes-heures
        for cle, champ in (("electromenager_kwh", "electromenager_w"), ("pv_kwh", "pv_w")):
            if r["maison"].get(champ) is not None:
                m[cle] = m.get(cle, 0.0) + max(0.0, r["maison"][champ]) * h / 1000
        if r["maison"].get("occupants") is not None:
            m["occupants_h"] = m.get("occupants_h", 0.0) + r["maison"]["occupants"] * h
        # Température de référence de chaque pièce (heure et 5 min)
        pieces_t = m.setdefault("pieces_t", {})
        cinq_t = cinq.setdefault("pieces_t", {})
        for cle, valeur in (r["maison"].get("pieces_t") or {}).items():
            for cible in (pieces_t, cinq_t):
                moyenne = _Moyenne(*cible.get(cle, [0.0, 0.0]))
                moyenne.ajouter(valeur, duree_min)
                cible[cle] = moyenne.vers_liste()
        if r["maison"].get("heures_creuses"):
            m["hc_min"] = m.get("hc_min", 0.0) + duree_min
        modes = m.setdefault("modes", {})
        mode = r["maison"].get("mode") or "inconnu"
        modes[mode] = modes.get(mode, 0.0) + duree_min
        if r["maison"].get("tempo"):
            m["tempo"] = r["maison"]["tempo"]
        for cle, p in r["pieces"].items():
            a = heure["pieces"].setdefault(cle, {})
            for champ in ("t_int", "consigne_prevue", "consigne"):
                moyenne = _Moyenne(*a.get(champ, [0.0, 0.0]))
                moyenne.ajouter(p.get(champ), duree_min)
                a[champ] = moyenne.vers_liste()
            elec = (p.get("elec_w") or 0.0) * h / 1000
            solaire = elec if p.get("solaire") else 0.0
            a["elec_kwh"] = a.get("elec_kwh", 0.0) + elec
            a["solaire_kwh"] = a.get("solaire_kwh", 0.0) + solaire
            a["achat_kwh"] = a.get("achat_kwh", 0.0) + elec - solaire
            a["chaleur_kwh"] = a.get("chaleur_kwh", 0.0) + elec * p.get("rendement", 1.0)
            a["eur"] = a.get("eur", 0.0) + (elec - solaire) * (prix or 0.0)
            for champ, vrai in (("chauffe_min", p.get("chauffe")), ("fenetre_min", p.get("fenetre")),
                                ("manuel_min", p.get("source") == "manuelle"), ("demande_min", p.get("demande"))):
                if vrai:
                    a[champ] = a.get(champ, 0.0) + duree_min
            c = cinq["pieces"].setdefault(cle, {})
            for champ in ("t_int", "consigne", "elec_w"):
                moyenne = _Moyenne(*c.get(champ, [0.0, 0.0]))
                moyenne.ajouter(p.get(champ), duree_min)
                c[champ] = moyenne.vers_liste()
            if p.get("fenetre"):
                c["fenetre"] = 1
            sources = c.setdefault("sources", {})
            sources[p.get("source") or "autre"] = sources.get(p.get("source") or "autre", 0.0) + duree_min

    def _ajouter_stocks(self, debut: datetime, stocks: dict[str, tuple[str, float]], reglages: ReglagesBilan) -> None:
        """kg / L consommés → kWh achetés (× pouvoir calorifique) et chaleur (× rendement)."""
        heure = self.en_cours.setdefault("heure", {"debut": _case_heure(debut).isoformat(), "pieces": {}, "maison": {}})
        cumul = heure["maison"].setdefault("stocks", {})
        for cle, (energie, quantite) in stocks.items():
            if quantite <= 0:
                continue
            achat = quantite * reglages.pci.get(energie, 0.0)
            s = cumul.setdefault(cle, [0.0, 0.0, 0.0])
            s[0] += quantite
            s[1] += achat
            s[2] += achat * reglages.rendements.get(energie, 1.0)

    def _ajouter_auxiliaires(self, debut: datetime, aux: dict[str, float], prix: float | None) -> None:
        """Électricité auxiliaire (kWh) et son coût, rangés dans l'heure de l'intervalle."""
        heure = self.en_cours.setdefault("heure", {"debut": _case_heure(debut).isoformat(), "pieces": {}, "maison": {}})
        cumul = heure["maison"].setdefault("aux", {})
        for cle, kwh in aux.items():
            if kwh <= 0:
                continue
            a = cumul.setdefault(cle, [0.0, 0.0])
            a[0] += kwh
            a[1] += kwh * (prix or 0.0)

    def _fermer(self, instant: datetime, reglages: ReglagesBilan) -> dict[str, bool]:
        """Ferme les cases 5 min / heure / jour dépassées par ``instant``."""
        ferme = {"detail": False, "heure": False, "jour": False}
        cinq = self.en_cours.get("cinq")
        if cinq and datetime.fromisoformat(cinq["debut"]) < _case_cinq(instant):
            for cle, c in cinq["pieces"].items():
                sources = c.get("sources") or {}
                self.detail.setdefault(cle, []).append([
                    cinq["debut"],
                    _Moyenne(*c.get("t_int", [0, 0])).valeur(1),
                    _Moyenne(*c.get("consigne", [0, 0])).valeur(1),
                    _arrondi(_Moyenne(*c.get("elec_w", [0, 0])).valeur(0)),
                    c.get("fenetre", 0),
                    max(sources, key=sources.get) if sources else None,
                ])
            for cle, moyenne in (cinq.get("pieces_t") or {}).items():
                t = _Moyenne(*moyenne).valeur(1)
                if t is not None:  # ligne de la pièce : température de référence seule
                    self.detail.setdefault(f"piece|{cle}", []).append([cinq["debut"], t, None, None, 0, None])
            del self.en_cours["cinq"]
            ferme["detail"] = True
            limite = (instant - timedelta(days=reglages.detail_jours)).isoformat()
            for cle in list(self.detail):
                lignes = [l for l in self.detail[cle] if l[0] >= limite]
                if lignes:
                    self.detail[cle] = lignes
                else:
                    del self.detail[cle]
        heure = self.en_cours.get("heure")
        if heure and datetime.fromisoformat(heure["debut"]) < _case_heure(instant):
            self.heures.append(_heure_vers_ligne(heure))
            del self.en_cours["heure"]
            ferme["heure"] = True
        if self.heures:
            jour_ouvert = self.en_cours.get("jour") or self.heures[-1]["h"][:10]
            if jour_ouvert < instant.date().isoformat():
                ligne = _jour_depuis_heures(jour_ouvert, [h for h in self.heures if h["h"][:10] == jour_ouvert], reglages)
                if ligne is not None and not any(j["j"] == jour_ouvert for j in self.jours):
                    self.jours.append(ligne)
                    ferme["jour"] = True
                self.en_cours["jour"] = instant.date().isoformat()
                limite = (instant - timedelta(days=365 * reglages.annees)).isoformat()
                self.heures = [h for h in self.heures if h["h"] >= limite]
                self.jours = [j for j in self.jours if j["j"] >= limite[:10]]
                self.evenements = [e for e in self.evenements if (e.get("fin") or e["debut"]) >= limite]
        return ferme

    def _suivre_evenements(self, instant: datetime, maison: ReleveeMaison, pieces: dict[str, ReleveePiece]) -> bool:
        """Ouvre / ferme les événements ; renvoie vrai si un événement a été enregistré."""
        ouverts: dict[str, dict[str, Any]] = self.en_cours.setdefault("evenements", {})
        enregistre = False
        iso = instant.isoformat()
        for cle, p in pieces.items():
            for type_, actif, extra in (
                ("fenetre", p.fenetre, {"t_debut": p.t_int, "capteurs": list(p.capteurs_ouverts)}),
                ("manuelle", p.source == "manuelle", {"consigne": p.consigne, "prevue": p.consigne_prevue}),
            ):
                cle_ev = f"{type_}|{cle}"
                if actif and cle_ev not in ouverts:
                    ouverts[cle_ev] = {"type": type_, "piece": cle, "debut": iso, **extra}
                elif not actif and cle_ev in ouverts:
                    ev = ouverts.pop(cle_ev)
                    ev["fin"] = iso
                    ev["minutes"] = round((instant - datetime.fromisoformat(ev["debut"])).total_seconds() / 60)
                    if type_ == "fenetre":
                        ev["t_fin"] = p.t_int
                    self.evenements.append(ev)
                    enregistre = True
        # Pièces disparues : événements clos
        for cle_ev in [c for c in ouverts if c.split("|", 1)[1] not in pieces and "|" in c]:
            ev = ouverts.pop(cle_ev)
            ev["fin"] = iso
            self.evenements.append(ev)
            enregistre = True
        mode_precedent = self.en_cours.get("mode")
        if maison.mode and mode_precedent and maison.mode != mode_precedent:
            self.evenements.append({"type": "mode", "debut": iso, "de": mode_precedent, "vers": maison.mode})
            enregistre = True
        if maison.mode:
            self.en_cours["mode"] = maison.mode
        return enregistre

    # ---- Lecture ----------------------------------------------------------------------

    def resume(self) -> dict[str, Any]:
        """Taille et période couverte (panneau)."""
        return {
            "heures": len(self.heures),
            "jours": len(self.jours),
            "evenements": len(self.evenements),
            "pieces_detail": len(self.detail),
            "lignes_detail": sum(len(v) for v in self.detail.values()),
            "debut": self.heures[0]["h"] if self.heures else None,
            "dernier_jour": self.jours[-1] if self.jours else None,
        }

    # ---- Stockage : deux fichiers (détail 5 min, bilan) --------------------------------

    def detail_vers_dict(self) -> dict[str, Any]:
        """Fichier du détail 5 min."""
        return {"colonnes": list(COLONNES_DETAIL), "pieces": self.detail}

    def bilan_vers_dict(self) -> dict[str, Any]:
        """Fichier du bilan (heures, jours, événements, tampons en cours)."""
        return {
            "colonnes_piece": list(COLONNES_PIECE_HEURE),
            "heures": self.heures, "jours": self.jours,
            "evenements": self.evenements, "en_cours": self.en_cours,
        }

    @classmethod
    def depuis_dicts(cls, detail: dict[str, Any] | None, bilan: dict[str, Any] | None) -> Bilan:
        """Reconstruit le bilan depuis ses deux fichiers (vide si absents)."""
        d, b = detail or {}, bilan or {}
        pieces = d.get("pieces") if d.get("colonnes") == list(COLONNES_DETAIL) else {}
        heures: list[dict[str, Any]] = []
        if b.get("colonnes_piece") == list(COLONNES_PIECE_HEURE):
            heures = b.get("heures") or []
        elif b.get("colonnes_piece") == list(ANCIENNES_COLONNES_PIECE_HEURE):  # reprise 0.14.x / 0.16.0
            heures = [{**h, "pieces": {k: list(v) + [0.0] for k, v in (h.get("pieces") or {}).items()}}
                      for h in b.get("heures") or []]
        return cls(
            detail={str(k): list(v) for k, v in (pieces or {}).items()},
            heures=list(heures),
            jours=list(b.get("jours") or []),
            evenements=list(b.get("evenements") or []),
            en_cours=dict(b.get("en_cours") or {}),
        )


# --- Fonctions internes ------------------------------------------------------------------

def _releve_vers_dict(instant: datetime, maison: ReleveeMaison, pieces: dict[str, ReleveePiece]) -> dict[str, Any]:
    return {
        "instant": instant.isoformat(),
        "maison": {
            "t_ext": maison.t_ext, "mode": maison.mode, "tempo": maison.tempo,
            "heures_creuses": maison.heures_creuses, "prix_kwh": maison.prix_kwh,
            "pieces_t": dict(maison.pieces_t),
            "electromenager_w": maison.electromenager_w, "pv_w": maison.pv_w, "occupants": maison.occupants,
        },
        "pieces": {cle: dict(p.__dict__) for cle, p in pieces.items()},
    }


def _heure_vers_ligne(heure: dict[str, Any]) -> dict[str, Any]:
    m = heure["maison"]
    modes = m.get("modes") or {}
    ligne: dict[str, Any] = {
        "h": heure["debut"],
        "min": round(m.get("minutes", 0.0), 1),
        "t_ext": _Moyenne(*m.get("t_ext", [0, 0])).valeur(1),
        "mode": max(modes, key=modes.get) if modes else None,
        "tempo": m.get("tempo"),
        "hc_min": round(m.get("hc_min", 0.0), 1),
        "stocks": {k: [round(v[0], 3), round(v[1], 3), round(v[2], 3)] for k, v in (m.get("stocks") or {}).items()},
        "pieces_t": {k: _Moyenne(*v).valeur(1) for k, v in (m.get("pieces_t") or {}).items()},
        "aux": {k: [round(v[0], 4), round(v[1], 4)] for k, v in (m.get("aux") or {}).items()},
        "electromenager_kwh": round(m.get("electromenager_kwh", 0.0), 3),
        "pv_kwh": round(m.get("pv_kwh", 0.0), 3),
        "occupants_h": round(m.get("occupants_h", 0.0), 2),
        "pieces": {},
    }
    for cle, a in heure["pieces"].items():
        ligne["pieces"][cle] = [
            _Moyenne(*a.get("t_int", [0, 0])).valeur(1),
            _Moyenne(*a.get("consigne_prevue", [0, 0])).valeur(1),
            _Moyenne(*a.get("consigne", [0, 0])).valeur(1),
            round(a.get("elec_kwh", 0.0), 3),
            round(a.get("solaire_kwh", 0.0), 3),
            round(a.get("achat_kwh", 0.0), 3),
            round(a.get("chaleur_kwh", 0.0), 3),
            round(a.get("chauffe_min", 0.0), 1),
            round(a.get("fenetre_min", 0.0), 1),
            round(a.get("manuel_min", 0.0), 1),
            round(a.get("eur", 0.0), 4),
            round(a.get("demande_min", 0.0), 1),
        ]
    return ligne


def _jour_depuis_heures(jour: str, heures: list[dict[str, Any]], reglages: ReglagesBilan) -> dict[str, Any] | None:
    """Bilan d'une journée : sommes et moyennes des heures, degrés-jours."""
    if not heures:
        return None
    i = {c: n for n, c in enumerate(COLONNES_PIECE_HEURE)}
    ext = _Moyenne()
    interieur = _Moyenne()
    totaux = {"elec_kwh": 0.0, "solaire_kwh": 0.0, "achat_kwh": 0.0, "chaleur_kwh": 0.0, "eur": 0.0}
    stocks: dict[str, list[float]] = {}
    pieces: dict[str, dict[str, float]] = {}
    modes: dict[str, float] = {}
    tempo = None
    gains = {"electromenager_kwh": 0.0, "pv_kwh": 0.0, "occupants_h": 0.0, "aux_kwh": 0.0, "aux_eur": 0.0}
    for h in heures:
        for k in ("electromenager_kwh", "pv_kwh", "occupants_h"):
            gains[k] += h.get(k, 0.0) or 0.0
        for v in (h.get("aux") or {}).values():
            gains["aux_kwh"] += v[0]
            gains["aux_eur"] += v[1]
        ext.ajouter(h.get("t_ext"), h.get("min", 60))
        if h.get("mode"):
            modes[h["mode"]] = modes.get(h["mode"], 0.0) + h.get("min", 60) / 60
        tempo = h.get("tempo") or tempo
        for cle, v in (h.get("stocks") or {}).items():
            s = stocks.setdefault(cle, [0.0, 0.0, 0.0])
            for n in range(3):
                s[n] += v[n]
        pieces_t = {k: v for k, v in (h.get("pieces_t") or {}).items() if v is not None}
        if pieces_t:
            # Moyenne des pièces pondérée par leur surface (1 si inconnue)
            surfaces = {p.id: p.surface_m2 for p in reglages.pieces}
            for cle, t in pieces_t.items():
                interieur.ajouter(t, (surfaces.get(cle) or 1.0) * h.get("min", 60))
        for cle, v in h["pieces"].items():
            if not pieces_t:
                poids = reglages.surfaces.get(cle) or 1.0
                interieur.ajouter(v[i["t_int"]], poids * h.get("min", 60))
            p = pieces.setdefault(cle, {k: 0.0 for k in ("elec_kwh", "achat_kwh", "chaleur_kwh", "chauffe_min", "fenetre_min", "manuel_min", "eur")})
            for k in p:
                p[k] += v[i[k]]
            for k in totaux:
                totaux[k] += v[i[k]]
    t_ext = ext.valeur(1)
    chaleur_stocks = sum(s[2] for s in stocks.values())
    achat_stocks = sum(s[1] for s in stocks.values())
    return {
        "j": jour,
        "t_ext": t_ext,
        "t_int": interieur.valeur(1),
        "dju": None if t_ext is None else round(max(0.0, BASE_DJU - t_ext), 1),
        "tempo": tempo,
        "modes_h": {k: round(v, 1) for k, v in modes.items()},
        **{k: round(v, 3) for k, v in totaux.items()},
        "stocks": {k: [round(x, 3) for x in v] for k, v in stocks.items()},
        "achat_total_kwh": round(totaux["achat_kwh"] + achat_stocks + gains["aux_kwh"], 3),
        "chaleur_total_kwh": round(totaux["chaleur_kwh"] + chaleur_stocks + gains["aux_kwh"], 3),
        **{k: round(v, 3) for k, v in gains.items()},
        "pieces": {k: {c: round(x, 3) for c, x in v.items()} for k, v in pieces.items()},
    }


def _identifiant(nom: str) -> str:
    """Identifiant simple d'une pièce à partir de son nom (« Couloir Rdc » -> « couloir_rdc »)."""
    import unicodedata
    texte = unicodedata.normalize("NFKD", nom).encode("ascii", "ignore").decode().lower()
    return "_".join("".join(c if c.isalnum() else " " for c in texte).split()) or "piece"


def _lire_pieces(donnees: Any) -> list[Piece]:
    """Pièces relues : identifiants uniques, chaque chauffage dans une seule pièce."""
    pieces: list[Piece] = []
    vus_id: set[str] = set()
    vus_chauffage: set[str] = set()
    for d in donnees or []:
        if not isinstance(d, dict):
            continue
        base = str(d.get("id") or _identifiant(str(d.get("nom") or "")))
        ident, n = base, 2
        while ident in vus_id:
            ident, n = f"{base}_{n}", n + 1
        vus_id.add(ident)
        chauffages = []
        for e in d.get("chauffages") or []:
            if isinstance(e, str) and e not in vus_chauffage:
                vus_chauffage.add(e)
                chauffages.append(e)
        pieces.append(Piece(
            id=ident, nom=str(d.get("nom") or ident), surface_m2=max(0.0, _flottant(d.get("surface_m2"))),
            chauffages=chauffages, temperature=str(d.get("temperature") or ""),
        ))
    return pieces


def _case_cinq(instant: datetime) -> datetime:
    return instant.replace(minute=instant.minute - instant.minute % 5, second=0, microsecond=0)


def _case_heure(instant: datetime) -> datetime:
    return instant.replace(minute=0, second=0, microsecond=0)


def _arrondi(valeur: float | None) -> int | None:
    return None if valeur is None else int(round(valeur))


def _flottant(valeur: Any, defaut: float = 0.0) -> float:
    try:
        return float(valeur)
    except (TypeError, ValueError):
        return defaut
