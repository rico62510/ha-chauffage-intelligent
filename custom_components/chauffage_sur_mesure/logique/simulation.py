"""Simulateur de coût (0.23.0) : « et si la consigne avait été de x °C de plus ou de moins ? ».

On part de l'historique réel d'une période (bilan horaire de chaque chauffage) et on
recalcule la chaleur, l'énergie achetée et le coût avec une consigne décalée de
``ecart`` °C, pour toute la maison ou pour une pièce.

Modèle (volontairement simple, le même que l'onglet Analyse) :

* la maison perd ``H`` kWh de chaleur par heure et par degré d'écart avec l'extérieur
  (coefficient de déperdition). ``H`` vient de l'apprentissage s'il est fiable, sinon
  de la période elle-même (chaleur + apports gratuits) / degrés-heures — sur plusieurs
  jours, la chaleur stockée le soir et rendue la nuit s'équilibre ;
* chaque chauffage représente la part de surface de sa pièce (partagée entre les
  chauffages de la pièce), parmi les chauffages qui ont réellement chauffé sur la période ;
* chaque heure où le chauffage avait une consigne, l'intérieur simulé suit la nouvelle
  consigne dans la limite de l'écart demandé : baisser la consigne ne change rien si la
  pièce était déjà plus fraîche que la nouvelle consigne ; la monter ne change rien si
  elle était déjà plus chaude ;
* une baisse ne peut pas économiser, sur une journée, plus que la chaleur que le
  chauffage a réellement fournie ce jour-là (un chauffage arrêté n'économise rien) ;
* la chaleur gagnée ou économisée est payée au « mélange » réel du chauffage sur la
  période : électricité achetée (au prix réel, solaire compris) et combustible (au prix
  du stock), dans les proportions où il a chauffé ; un chauffage qui n'a pas chauffé
  prend le mélange moyen de la maison.

L'inertie (temps de remise en température) et l'effet sur l'humidité ou le confort ne
sont pas simulés : le résultat est un ordre de grandeur, d'autant plus juste que la
période est longue.

Module pur (pas de Home Assistant).
"""
from __future__ import annotations

from typing import Any

from .analyse import I, _col, _poids_chauffages, _t_int, chaleur_heure, corriger_combustibles, gains_internes
from .bilan import ReglagesBilan
from .textes import tr

ECART_MAX = 5.0  # °C, de part et d'autre
DH_MIN = 24.0  # degrés-heures minimum pour mesurer H sur la période


def _mesurer_h(heures: list[dict[str, Any]], reglages: ReglagesBilan) -> tuple[float | None, int]:
    """H (kWh par degré-heure) mesuré sur la période, et nombre d'heures mesurées."""
    chaleur = dh = 0.0
    n = 0
    for h in heures:
        t_ext, t_int = h.get("t_ext"), _t_int(h, reglages)
        if t_ext is None or t_int is None:
            continue
        chaleur += chaleur_heure(h) + gains_internes(h, reglages)
        dh += max(0.0, t_int - t_ext)
        n += 1
    if dh < DH_MIN or chaleur <= 0:
        return None, n
    return chaleur / dh, n


def _parts_combustible(h: dict[str, Any], reglages: ReglagesBilan) -> dict[str, dict[str, tuple[float, float]]]:
    """Combustible de l'heure partagé entre les zones : chauffage -> stock -> (chaleur kWh, quantité).

    Même règle que la « Chaleur par pièce » de l'analyse : surface de la pièce de la zone,
    × minutes de demande de chaleur quand elles sont connues.
    """
    parts: dict[str, dict[str, tuple[float, float]]] = {}
    for k, s in (h.get("stocks") or {}).items():
        zones = [z for z in reglages.zones_combustible.get(k, []) if z]
        if not zones:
            continue
        surfaces = {z: ((reglages.piece_de(z).surface_m2 if reglages.piece_de(z) else 0.0) or 1.0) for z in zones}
        demandes = {z: _col(h["pieces"].get(z, []), "demande_min") for z in zones}
        poids = ({z: surfaces[z] * demandes[z] for z in zones} if sum(demandes.values()) > 0 else dict(surfaces))
        total = sum(poids.values()) or 1.0
        for z, p in poids.items():
            chaleur, quantite = parts.setdefault(z, {}).get(k, (0.0, 0.0))
            parts[z][k] = (chaleur + s[2] * p / total, quantite + s[0] * p / total)
    return parts


class _Melange:
    """Chaleur fournie par un chauffage et ce qu'elle a coûté, par énergie."""

    def __init__(self) -> None:
        self.chaleur_elec = 0.0  # kWh de chaleur venus de l'électricité
        self.achat_elec = 0.0  # kWh d'électricité achetés (hors solaire)
        self.eur_elec = 0.0
        self.chaleur_stock: dict[str, float] = {}
        self.quantite_stock: dict[str, float] = {}

    @property
    def chaleur(self) -> float:
        return self.chaleur_elec + sum(self.chaleur_stock.values())

    def ajouter(self, autre: _Melange) -> None:
        self.chaleur_elec += autre.chaleur_elec
        self.achat_elec += autre.achat_elec
        self.eur_elec += autre.eur_elec
        for k, v in autre.chaleur_stock.items():
            self.chaleur_stock[k] = self.chaleur_stock.get(k, 0.0) + v
        for k, v in autre.quantite_stock.items():
            self.quantite_stock[k] = self.quantite_stock.get(k, 0.0) + v

    def traduire(self, chaleur: float, prix_stocks: dict[str, float]) -> dict[str, Any]:
        """kWh de chaleur -> électricité achetée, euros, quantités de combustible."""
        total = self.chaleur
        resultat: dict[str, Any] = {"achat_elec_kwh": 0.0, "eur_elec": 0.0, "stocks": {}, "eur": 0.0}
        if total <= 0:
            return resultat
        if self.chaleur_elec > 0:
            part = chaleur * self.chaleur_elec / total
            resultat["achat_elec_kwh"] = part * self.achat_elec / self.chaleur_elec
            resultat["eur_elec"] = part * self.eur_elec / self.chaleur_elec
        for k, c in self.chaleur_stock.items():
            if c <= 0:
                continue
            quantite = chaleur * c / total * self.quantite_stock.get(k, 0.0) / c
            resultat["stocks"][k] = {"quantite": quantite, "eur": quantite * prix_stocks.get(k, 0.0)}
        resultat["eur"] = resultat["eur_elec"] + sum(s["eur"] for s in resultat["stocks"].values())
        return resultat


def simuler(
    heures: list[dict[str, Any]], reglages: ReglagesBilan, ecart: float, piece: str = "",
    prix_stocks: dict[str, float] | None = None, h_appris: float | None = None,
    corrections: dict[str, list[tuple[str, str, float]]] | None = None,
) -> dict[str, Any]:
    """Écart de chaleur, d'énergie achetée et de coût si la consigne avait été décalée.

    ``ecart`` : °C (négatif = consigne plus basse) ; ``piece`` : identifiant de la pièce
    (vide = toute la maison) ; ``h_appris`` : coefficient de déperdition appris et fiable
    (kWh par degré-heure), sinon mesuré sur la période.
    """
    prix_stocks = prix_stocks or {}
    ecart = max(-ECART_MAX, min(ECART_MAX, float(ecart)))
    heures = corriger_combustibles(heures, corrections)
    h_periode, n_mesurees = _mesurer_h(heures, reglages)
    h = h_appris if h_appris else h_periode
    if not heures or h is None:
        return {"possible": False, "heures": len(heures),
                "raison": tr("Pas assez de mesures sur la période pour estimer les déperditions de la maison.")}
    poids = _poids_chauffages(reglages)
    if piece:
        p = next((x for x in reglages.pieces if x.id == piece), None)
        if p is None:
            return {"possible": False, "heures": len(heures), "raison": tr("Pièce inconnue.")}
        visees = set(p.chauffages)
    else:
        visees = set(poids)
    # 1. Mélange réel de chaque chauffage, et chaleur fournie par jour (plafond des économies)
    melanges: dict[str, _Melange] = {}
    chaleur_jour: dict[tuple[str, str], float] = {}
    for heure in heures:
        jour = heure["h"][:10]
        combustibles = _parts_combustible(heure, reglages)
        for e, v in heure["pieces"].items():
            m = melanges.setdefault(e, _Melange())
            m.chaleur_elec += v[I["chaleur_kwh"]] or 0.0
            m.achat_elec += v[I["achat_kwh"]] or 0.0
            m.eur_elec += v[I["eur"]] or 0.0
            for k, (c, q) in combustibles.get(e, {}).items():
                m.chaleur_stock[k] = m.chaleur_stock.get(k, 0.0) + c
                m.quantite_stock[k] = m.quantite_stock.get(k, 0.0) + q
            fournie = (v[I["chaleur_kwh"]] or 0.0) + sum(c for c, _q in combustibles.get(e, {}).values())
            chaleur_jour[(e, jour)] = chaleur_jour.get((e, jour), 0.0) + fournie
    maison = _Melange()
    for m in melanges.values():
        maison.ajouter(m)
    # Les déperditions de la maison sont compensées par les chauffages qui ont réellement
    # chauffé : les parts de surface sont réparties entre eux seuls (une chambre jamais
    # chauffée ne « porte » pas de déperditions que sa consigne pourrait changer).
    actifs = {e: p for e, p in poids.items() if melanges.get(e) and melanges[e].chaleur > 0}
    somme = sum(actifs.values())
    if somme > 0:
        poids = {e: p / somme for e, p in actifs.items()}
    # 2. Chaleur en plus ou en moins, heure par heure, plafonnée par jour pour une baisse
    delta_jour: dict[tuple[str, str], float] = {}
    heures_touchees = 0
    for heure in heures:
        touchee = False
        for e, v in heure["pieces"].items():
            if e not in visees or e not in poids:
                continue
            consigne, t = v[I["consigne"]], v[I["t_int"]]
            if consigne is None or t is None:
                continue  # chauffage arrêté ou sans mesure : la consigne n'agit pas
            nouvelle = consigne + ecart
            dt = max(ecart, min(0.0, nouvelle - t)) if ecart < 0 else min(ecart, max(0.0, nouvelle - t))
            if dt == 0:
                continue
            cle = (e, heure["h"][:10])
            delta_jour[cle] = delta_jour.get(cle, 0.0) + h * poids[e] * dt
            touchee = True
        heures_touchees += touchee
    # 3. Traduction en énergie achetée et en euros, par chauffage puis par pièce
    total = {"chaleur_kwh": 0.0, "achat_elec_kwh": 0.0, "eur_elec": 0.0, "stocks": {}, "eur": 0.0}
    par_chauffage: dict[str, dict[str, Any]] = {}
    for (e, jour), dq in delta_jour.items():
        if dq < 0:
            dq = max(dq, -chaleur_jour.get((e, jour), 0.0))
        melange = melanges.get(e)
        if melange is None or melange.chaleur <= 0:
            melange = maison
        traduit = melange.traduire(dq, prix_stocks)
        c = par_chauffage.setdefault(e, {"chaleur_kwh": 0.0, "eur": 0.0})
        c["chaleur_kwh"] += dq
        c["eur"] += traduit["eur"]
        total["chaleur_kwh"] += dq
        total["achat_elec_kwh"] += traduit["achat_elec_kwh"]
        total["eur_elec"] += traduit["eur_elec"]
        total["eur"] += traduit["eur"]
        for k, s in traduit["stocks"].items():
            t = total["stocks"].setdefault(k, {"quantite": 0.0, "eur": 0.0})
            t["quantite"] += s["quantite"]
            t["eur"] += s["eur"]
    # Réel de la période, pour situer l'écart
    reel = {"chaleur_kwh": maison.chaleur, "achat_elec_kwh": maison.achat_elec, "eur_elec": maison.eur_elec,
            "stocks": {k: {"quantite": q, "eur": q * prix_stocks.get(k, 0.0)} for k, q in maison.quantite_stock.items()}}
    reel["eur"] = reel["eur_elec"] + sum(s["eur"] for s in reel["stocks"].values())
    pieces = []
    for p in reglages.pieces:
        lignes = [par_chauffage[e] for e in p.chauffages if e in par_chauffage]
        if not lignes:
            continue
        pieces.append({"id": p.id, "nom": p.nom, "chaleur_kwh": round(sum(x["chaleur_kwh"] for x in lignes), 2),
                       "eur": round(sum(x["eur"] for x in lignes), 2)})
    pieces.sort(key=lambda x: x["eur"])
    arrondir = lambda d: {k: (round(v, 3) if isinstance(v, float) else  # noqa: E731
                              {s: {a: round(b, 3) for a, b in x.items()} for s, x in v.items()} if k == "stocks" else v)
                          for k, v in d.items()}
    return {
        "possible": True,
        "ecart": ecart, "piece": piece,
        "heures": len(heures), "heures_mesurees": n_mesurees, "heures_touchees": heures_touchees,
        "deperdition_w_par_c": round(h * 1000), "source_deperdition": "apprentissage" if h_appris else "periode",
        "simule": arrondir(total), "reel": arrondir(reel),
        "pct": round(100 * total["eur"] / reel["eur"], 1) if reel["eur"] > 0.01 else None,
        "pieces": pieces,
    }
