"""Simulateur de coût (0.23.0) : « et si la consigne avait été de x °C de plus ou de moins ? ».

On part de l'historique réel d'une période (bilan horaire de chaque chauffage) et on
recalcule la chaleur, l'énergie achetée et le coût avec une consigne décalée de
``ecart`` °C, pour toute la maison ou pour une pièce.

Modèle (volontairement simple, le même que l'onglet Analyse) :

* la maison perd ``H`` kWh de chaleur par heure et par degré d'écart avec l'extérieur
  (coefficient de déperdition). ``H`` vient de l'apprentissage s'il est fiable, sinon
  de la période elle-même (chaleur + apports gratuits) / degrés-heures — sur plusieurs
  jours, la chaleur stockée le soir et rendue la nuit s'équilibre ;
* chaque pièce réellement chauffée sur la période porte une part des déperditions
  proportionnelle à sa surface ; sa consigne est la plus haute de ses chauffages en
  marche (au salon, le poêle mène, pas les radiateurs d'appoint réglés plus bas) ;
* chaque heure où la pièce avait une consigne, l'intérieur simulé suit la nouvelle
  consigne si la pièce a tenu sa consigne sur la journée (chauffée, et en moyenne pas plus
  fraîche que sa consigne) ; sinon, heure par heure (voir ``ecart_interieur``) :
  une pièce qui n'atteignait pas sa consigne ne chauffera pas plus en la montant, une
  pièce chauffée par ailleurs au-dessus de sa consigne ne consommera pas moins en la
  baissant ;
* une baisse ne peut pas économiser, sur une journée, plus que la chaleur que la pièce
  a réellement reçue ce jour-là (une pièce non chauffée n'économise rien) ;
* la chaleur gagnée ou économisée est payée au « mélange » réel du chauffage sur la
  période dans la pièce : électricité achetée (au prix réel, solaire compris) et
  combustible (au prix du stock), dans les proportions où elle a été chauffée.

L'inertie (temps de remise en température) et l'effet sur l'humidité ou le confort ne
sont pas simulés : le résultat est un ordre de grandeur, d'autant plus juste que la
période est longue.

Module pur (pas de Home Assistant).
"""
from __future__ import annotations

from typing import Any

from .analyse import I, _col, _t_int, chaleur_heure, corriger_combustibles, gains_internes
from .bilan import ReglagesBilan
from .textes import tr

ECART_MAX = 5.0  # °C, de part et d'autre
DH_MIN = 24.0  # degrés-heures minimum pour mesurer H sur la période


TOLERANCE = 0.5  # °C : une pièce à moins de 0,5 °C de sa consigne est « tenue » à la consigne


def ecart_interieur(t: float, consigne: float, ecart: float, chauffe: bool = False) -> float:
    """Changement de la température intérieure (°C) si la consigne est décalée de ``ecart``,
    pour une heure d'une pièce qui n'a pas tenu sa consigne sur la journée.

    ``chauffe`` : la pièce a reçu de la chaleur de ses chauffages pendant l'heure.

    * pièce à sa consigne (à ±0,5 °C), ou au-dessus alors qu'elle chauffait
      (dépassement d'un poêle qui finit son cycle) : elle suit le décalage ;
    * pièce plus fraîche que sa consigne (chauffage au maximum, ou arrêté par une
      condition) : monter la consigne n'y change rien ; la baisser ne change quelque
      chose que si la nouvelle consigne passe sous la température de la pièce ;
    * pièce plus chaude que sa consigne sans chauffer (apports gratuits, chaleur venue
      d'à côté) : la baisser n'y change rien ; la monter ne compte qu'au-delà de la
      température atteinte.
    """
    nouvelle = consigne + ecart
    if t < consigne - TOLERANCE:
        return min(0.0, nouvelle - t) if ecart < 0 else 0.0
    if t > consigne + TOLERANCE and not chauffe:
        return max(0.0, nouvelle - t) if ecart > 0 else 0.0
    return ecart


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
    # Unité de calcul : la pièce (sa consigne est la plus haute de ses chauffages en marche :
    # au salon, le poêle à 20 °C mène, les radiateurs d'appoint à 16 °C n'y changent rien).
    # Un chauffage rangé dans aucune pièce forme sa propre unité.
    unite_de = {}
    for e in {e for heure in heures for e in heure["pieces"]}:
        p = reglages.piece_de(e)
        unite_de[e] = p.id if p else e
    surfaces = {p.id: p.surface_m2 for p in reglages.pieces}
    noms = {p.id: (p.nom or p.id) for p in reglages.pieces}
    if piece and piece not in surfaces:
        return {"possible": False, "heures": len(heures), "raison": tr("Pièce inconnue.")}
    # 1. Mélange réel de chaque pièce, et chaleur fournie par jour (plafond des économies)
    melanges: dict[str, _Melange] = {}
    chaleur_jour: dict[tuple[str, str], float] = {}
    for heure in heures:
        jour = heure["h"][:10]
        combustibles = _parts_combustible(heure, reglages)
        for e, v in heure["pieces"].items():
            u = unite_de[e]
            m = melanges.setdefault(u, _Melange())
            m.chaleur_elec += v[I["chaleur_kwh"]] or 0.0
            m.achat_elec += v[I["achat_kwh"]] or 0.0
            m.eur_elec += v[I["eur"]] or 0.0
            for k, (c, q) in combustibles.get(e, {}).items():
                m.chaleur_stock[k] = m.chaleur_stock.get(k, 0.0) + c
                m.quantite_stock[k] = m.quantite_stock.get(k, 0.0) + q
            fournie = (v[I["chaleur_kwh"]] or 0.0) + sum(c for c, _q in combustibles.get(e, {}).values())
            chaleur_jour[(u, jour)] = chaleur_jour.get((u, jour), 0.0) + fournie
    maison = _Melange()
    for m in melanges.values():
        maison.ajouter(m)
    # Les déperditions de la maison sont compensées par les pièces réellement chauffées,
    # au prorata de leur surface (une chambre jamais chauffée ne « porte » pas de
    # déperditions que sa consigne pourrait changer).
    actives = {u: (surfaces.get(u) or 1.0) for u, m in melanges.items() if m.chaleur > 0}
    somme = sum(actives.values()) or 1.0
    poids = {u: v / somme for u, v in actives.items()}
    # 2. Chaleur en plus ou en moins. La régulation se juge sur la journée, pas sur l'heure :
    #    un poêle tient sa consigne par cycles (dépassement puis arrêt), une heure isolée
    #    au-dessus ou en dessous ne dit rien. Une pièce chauffée ce jour-là et en moyenne
    #    pas plus fraîche que sa consigne suit le décalage toutes ses heures de consigne ;
    #    sinon on applique la règle heure par heure (``ecart_interieur``).
    releves: dict[tuple[str, str], list[tuple[float, float, str]]] = {}  # (unité, jour) -> [(t, consigne, heure)]
    for heure in heures:
        par_unite: dict[str, list[float]] = {}  # unité -> [consigne la plus haute, somme t, n]
        for e, v in heure["pieces"].items():
            consigne, t = v[I["consigne"]], v[I["t_int"]]
            if consigne is None:
                continue  # chauffage arrêté : sa consigne n'agit pas
            a = par_unite.setdefault(unite_de[e], [consigne, 0.0, 0])
            a[0] = max(a[0], consigne)
            if t is not None:
                a[1] += t
                a[2] += 1
        for u, (consigne, somme_t, n) in par_unite.items():
            if u not in poids or (piece and u != piece):
                continue
            t = (heure.get("pieces_t") or {}).get(u)
            if t is None:
                if not n:
                    continue
                t = somme_t / n
            releves.setdefault((u, heure["h"][:10]), []).append((t, consigne, heure["h"]))
    delta_jour: dict[tuple[str, str], float] = {}
    touchees: set[str] = set()
    for (u, jour), lignes in releves.items():
        chauffee = chaleur_jour.get((u, jour), 0.0) > 0.05
        tenue = chauffee and sum(t - c for t, c, _h in lignes) / len(lignes) >= -TOLERANCE
        for t, c, quand in lignes:
            dt = ecart if tenue else ecart_interieur(t, c, ecart)
            if dt == 0:
                continue
            delta_jour[(u, jour)] = delta_jour.get((u, jour), 0.0) + h * poids[u] * dt
            touchees.add(quand)
    heures_touchees = len(touchees)
    # 3. Traduction en énergie achetée et en euros, par pièce
    total = {"chaleur_kwh": 0.0, "achat_elec_kwh": 0.0, "eur_elec": 0.0, "stocks": {}, "eur": 0.0}
    par_unite_res: dict[str, dict[str, Any]] = {}
    for (u, jour), dq in delta_jour.items():
        if dq < 0:
            dq = max(dq, -chaleur_jour.get((u, jour), 0.0))
        melange = melanges.get(u)
        if melange is None or melange.chaleur <= 0:
            melange = maison
        traduit = melange.traduire(dq, prix_stocks)
        c = par_unite_res.setdefault(u, {"chaleur_kwh": 0.0, "eur": 0.0})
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
    pieces = [{"id": u, "nom": noms.get(u, u), "chaleur_kwh": round(v["chaleur_kwh"], 2), "eur": round(v["eur"], 2)}
              for u, v in par_unite_res.items()]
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
