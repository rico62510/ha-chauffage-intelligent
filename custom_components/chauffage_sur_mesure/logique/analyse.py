"""Analyse énergétique (0.16.0) : l'écart entre deux périodes, expliqué par ses causes.

Calculée à la demande (onglet Analyse) et la nuit (période des 7 derniers jours), à
partir du bilan horaire, jamais en continu. Unité de base : le kWh de **chaleur fournie**
(électricité × rendement + combustibles × rendement) ; les kWh achetés et les euros
viennent ensuite.

Modèle : une maison perd de la chaleur en proportion de l'écart intérieur − extérieur.
Sur la période de référence on mesure ce coefficient H (kWh par degré-heure) ; on en
déduit ce qu'aurait consommé la période étudiée « avec le comportement de la référence »,
puis on répartit l'écart :

* **climat** : H × heures × (extérieur de référence − extérieur étudié) ;
* **réglages manuels** : H × degrés-heures où la consigne appliquée dépassait le planning ;
* **planning et présence** : le reste de l'écart de température intérieure ;
* **apports gratuits** (0.16.1) : électroménager (mesuré), occupants (estimés), soleil par
  les vitres (appris à partir de la production solaire) — plus d'apports, moins de chauffe ;
* **fenêtres ouvertes** : surcroît de chauffe estimé après chaque ouverture ;
* **non expliqué** : ce qui reste (vent, ouvertures non équipées, mesure du poêle…).

Le coefficient H tient compte des apports : H = (chaleur + apports) / degrés-heures.

Côté achat : la part solaire ; côté euros : le prix moyen de l'électricité.
Module pur (pas de Home Assistant).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from statistics import median
from typing import Any

from .bilan import COLONNES_PIECE_HEURE, ReglagesBilan, coef_ep_elec_du_jour
from .textes import langue as tr_langue, n_, tr

I = {c: n for n, c in enumerate(COLONNES_PIECE_HEURE)}
JOURS_FIABLES = 10  # déperditions « fiables » à partir de ce nombre de journées couvertes…
ECART_FIABLE = 0.25  # … et d'une fourchette (quartiles) de moins de ±25 % autour de la médiane
JOURS_SOLEIL_MIN = 5  # jours ensoleillés nécessaires pour apprendre l'apport du soleil
PV_JOUR_MIN_KWH = 1.0  # jour compté « ensoleillé » à partir de cette production
SEUIL_FAIBLE_PCT = 10.0  # « non expliqué » sous ce pourcentage : rien à signaler
FENETRE_APRES_MIN = 60  # surcroît de chauffe compté jusqu'à 1 h après la fermeture
FENETRE_MIN_MIN = 5  # ouverture plus courte : négligeable (un passage par la porte)


# --- Sélection --------------------------------------------------------------------------

def heures_entre(heures: list[dict[str, Any]], debut: datetime, fin: datetime) -> list[dict[str, Any]]:
    """Heures du bilan dans [debut, fin[ (heure locale, comparée sur la date et l'heure)."""
    a, b = debut.strftime("%Y-%m-%dT%H"), fin.strftime("%Y-%m-%dT%H")
    return [h for h in heures if a <= h["h"][:13] < b]


def periode_reference(debut: datetime, fin: datetime, reference: str) -> tuple[datetime, datetime]:
    """Période de comparaison : la précédente de même durée, ou la même un an plus tôt."""
    if reference == "annee":
        def an_avant(d: datetime) -> datetime:
            try:
                return d.replace(year=d.year - 1)
            except ValueError:  # 29 février
                return d.replace(year=d.year - 1, day=28)
        return an_avant(debut), an_avant(fin)
    duree = fin - debut
    return debut - duree, debut


# --- Agrégats ---------------------------------------------------------------------------

def _poids_chauffages(reglages: ReglagesBilan) -> dict[str, float]:
    """Part de surface de chaque chauffage (surface de sa pièce / nombre de chauffages)."""
    total = sum(p.surface_m2 for p in reglages.pieces if p.chauffages) or 0.0
    poids: dict[str, float] = {}
    for p in reglages.pieces:
        if not p.chauffages:
            continue
        part = (p.surface_m2 / total) if total else 1.0 / len(reglages.pieces)
        for e in p.chauffages:
            poids[e] = part / len(p.chauffages)
    return poids


def _t_int(h: dict[str, Any], reglages: ReglagesBilan) -> float | None:
    """Température intérieure de l'heure : pièces pondérées par la surface, sinon chauffages."""
    pieces_t = {k: v for k, v in (h.get("pieces_t") or {}).items() if v is not None}
    if pieces_t:
        surfaces = {p.id: p.surface_m2 for p in reglages.pieces}
        poids = {k: surfaces.get(k) or 1.0 for k in pieces_t}
        return sum(pieces_t[k] * poids[k] for k in pieces_t) / sum(poids.values())
    valeurs = [v[I["t_int"]] for v in h["pieces"].values() if v[I["t_int"]] is not None]
    return sum(valeurs) / len(valeurs) if valeurs else None


def _col(v: list[Any], nom: str) -> float:
    """Valeur d'une colonne de pièce (0 si absente : lignes d'une version précédente)."""
    i = I[nom]
    return (v[i] or 0.0) if len(v) > i else 0.0


def chaleur_heure(h: dict[str, Any]) -> float:
    """Chaleur fournie dans l'heure : électricité × rendement, combustibles, auxiliaires."""
    return (sum(v[I["chaleur_kwh"]] for v in h["pieces"].values())
            + sum(s[2] for s in (h.get("stocks") or {}).values())
            + sum(a[0] for a in (h.get("aux") or {}).values()))


def corriger_combustibles(
    heures: list[dict[str, Any]], corrections: dict[str, list[tuple[str, str, float]]] | None,
) -> list[dict[str, Any]]:
    """Applique aux heures les facteurs des inventaires (0.16.6).

    ``corrections`` : stock -> [(premier jour, dernier jour, facteur)] des périodes closes
    par un inventaire. Les quantités, kWh achetés et chaleur du combustible de ces jours
    sont multipliés par le facteur ; les autres heures (après le dernier inventaire)
    gardent l'estimation. Les heures d'origine ne sont pas modifiées (copies).
    """
    if not corrections:
        return heures
    sortie = []
    for h in heures:
        stocks = h.get("stocks")
        if not stocks:
            sortie.append(h)
            continue
        jour = h["h"][:10]
        nouveaux = {}
        for k, s in stocks.items():
            f = next((x for d, fin, x in corrections.get(k, []) if d <= jour <= fin), None)
            nouveaux[k] = [v * f for v in s] if f is not None else s
        sortie.append({**h, "stocks": nouveaux})
    return sortie


def resume_corrections(
    corrections: dict[str, list[tuple[str, str, float]]] | None, debut: str, fin: str,
) -> list[dict[str, Any]]:
    """Corrections qui touchent la période [debut, fin] (dates AAAA-MM-JJ), pour l'affichage."""
    return [{"stock": k, "debut": d, "fin": f, "ecart_pct": round(100 * (x - 1), 1)}
            for k, liste in (corrections or {}).items() for d, f, x in liste if d <= fin[:10] and f >= debut[:10]]


def gains_internes(h: dict[str, Any], reglages: ReglagesBilan) -> float:
    """Apports internes de l'heure (kWh) : électroménager restitué + occupants."""
    return ((h.get("electromenager_kwh") or 0.0) * reglages.part_electromenager
            + (h.get("occupants_h") or 0.0) * reglages.occupant_w / 1000)


def agreger(heures: list[dict[str, Any]], reglages: ReglagesBilan, solaire_s: float = 0.0,
            prix_stocks: dict[str, float] | None = None) -> dict[str, Any]:
    """Totaux d'une période : kWh, euros, températures, degrés-heures, modes, manuels."""
    poids = _poids_chauffages(reglages)
    total = {
        "heures": 0, "heures_mesurees": 0, "chaleur_kwh": 0.0, "achat_kwh": 0.0, "elec_kwh": 0.0,
        "solaire_kwh": 0.0, "achat_elec_kwh": 0.0, "eur_elec": 0.0, "combustibles_kwh": 0.0,
        "somme_ext": 0.0, "somme_int": 0.0, "dh": 0.0, "chaleur_mesuree_kwh": 0.0,
        "manuel_dh": 0.0, "manuel_h": 0.0, "fenetre_min": 0.0, "modes_h": {}, "dju": 0.0,
        "aux_kwh": 0.0, "gains_internes_kwh": 0.0, "pv_kwh": 0.0, "gains_mesures_kwh": 0.0,
        "eur_combustibles": 0.0,
    }
    prix_stocks = prix_stocks or {}
    par_jour: dict[str, dict[str, float]] = {}
    for h in heures:
        total["heures"] += 1
        chaleur = chaleur_heure(h)
        achat = sum(v[I["achat_kwh"]] for v in h["pieces"].values())
        for k, s in (h.get("stocks") or {}).items():
            achat += s[1]
            total["combustibles_kwh"] += s[1]
            total["eur_combustibles"] += s[0] * prix_stocks.get(k, 0.0)
        aux_kwh = sum(a[0] for a in (h.get("aux") or {}).values())
        aux_eur = sum(a[1] for a in (h.get("aux") or {}).values())
        achat += aux_kwh
        total["aux_kwh"] += aux_kwh
        gi = gains_internes(h, reglages)
        pv = h.get("pv_kwh") or 0.0
        total["gains_internes_kwh"] += gi
        total["pv_kwh"] += pv
        elec = sum(v[I["elec_kwh"]] for v in h["pieces"].values())
        total["chaleur_kwh"] += chaleur
        total["achat_kwh"] += achat
        total["elec_kwh"] += elec + aux_kwh
        total["solaire_kwh"] += sum(v[I["solaire_kwh"]] for v in h["pieces"].values())
        total["achat_elec_kwh"] += sum(v[I["achat_kwh"]] for v in h["pieces"].values()) + aux_kwh
        total["eur_elec"] += sum(v[I["eur"]] for v in h["pieces"].values()) + aux_eur
        total["fenetre_min"] += max((v[I["fenetre_min"]] for v in h["pieces"].values()), default=0.0)
        for e, v in h["pieces"].items():
            if v[I["manuel_min"]] > 0:
                total["manuel_h"] += v[I["manuel_min"]] / 60
                if v[I["consigne"]] is not None and v[I["consigne_prevue"]] is not None:
                    ecart = max(0.0, v[I["consigne"]] - v[I["consigne_prevue"]])
                    total["manuel_dh"] += poids.get(e, 0.0) * ecart * v[I["manuel_min"]] / 60
        mode = h.get("mode") or "inconnu"
        total["modes_h"][mode] = total["modes_h"].get(mode, 0) + 1
        t_ext, t_int = h.get("t_ext"), _t_int(h, reglages)
        jour = par_jour.setdefault(h["h"][:10], {"chaleur_kwh": 0.0, "achat_kwh": 0.0, "eur_elec": 0.0,
                                                  "solaire_kwh": 0.0, "ext": 0.0, "int": 0.0, "n": 0})
        jour["chaleur_kwh"] += chaleur
        jour["achat_kwh"] += achat
        jour["eur_elec"] += sum(v[I["eur"]] for v in h["pieces"].values())
        jour["solaire_kwh"] += sum(v[I["solaire_kwh"]] for v in h["pieces"].values())
        if t_ext is not None and t_int is not None:
            total["heures_mesurees"] += 1
            total["somme_ext"] += t_ext
            total["somme_int"] += t_int
            total["dh"] += max(0.0, t_int - t_ext)
            total["chaleur_mesuree_kwh"] += chaleur
            total["gains_mesures_kwh"] += gi + solaire_s * pv
            jour["ext"] += t_ext
            jour["int"] += t_int
            jour["n"] += 1
    jours = []
    for j, v in sorted(par_jour.items()):
        ext = v["ext"] / v["n"] if v["n"] else None
        jours.append({
            "j": j, "chaleur_kwh": round(v["chaleur_kwh"], 2), "achat_kwh": round(v["achat_kwh"], 2),
            "eur_elec": round(v["eur_elec"], 2), "solaire_kwh": round(v["solaire_kwh"], 2),
            "t_ext": None if ext is None else round(ext, 1),
            "t_int": round(v["int"] / v["n"], 1) if v["n"] else None,
            "dju": None if ext is None else round(max(0.0, 18.0 - ext) * v["n"] / 24, 1),
        })
        if ext is not None:
            total["dju"] += max(0.0, 18.0 - ext) * v["n"] / 24
    n = total["heures_mesurees"]
    total["t_ext"] = round(total["somme_ext"] / n, 2) if n else None
    total["t_int"] = round(total["somme_int"] / n, 2) if n else None
    total["kwh_par_dju"] = round(total["chaleur_kwh"] / total["dju"], 2) if total["dju"] > 0.5 else None
    total["gains_solaires_kwh"] = round(solaire_s * total["pv_kwh"], 2)
    total["eur_total"] = round(total["eur_elec"] + total["eur_combustibles"], 2)
    total["prix_moyen"] = round(total["eur_elec"] / total["achat_elec_kwh"], 4) if total["achat_elec_kwh"] > 0.05 else None
    total["jours"] = jours
    return total


# --- Fenêtres ---------------------------------------------------------------------------

def estimer_fenetre(evenement: dict[str, Any], detail: dict[str, list[list[Any]]]) -> float | None:
    """kWh électriques de surcroît après une ouverture (None si la pièce n'est pas électrique).

    Puissance du chauffage pendant l'ouverture et l'heure qui suit, moins sa puissance
    moyenne de l'heure qui précède, sur la même durée.
    """
    lignes = detail.get(evenement.get("piece", "")) or []
    if not lignes or not evenement.get("fin"):
        return None
    if (evenement.get("minutes") or 0) < FENETRE_MIN_MIN:
        # Un passage de quelques secondes ne refroidit pas la pièce : les cycles normaux du
        # radiateur dans l'heure suivante ne doivent pas lui être attribués (0.16.4)
        return 0.0
    debut = datetime.fromisoformat(evenement["debut"])
    fin = datetime.fromisoformat(evenement["fin"]) + timedelta(minutes=FENETRE_APRES_MIN)
    avant = debut - timedelta(hours=1)
    pendant, base = [], []
    for ligne in lignes:
        t = datetime.fromisoformat(ligne[0])
        if ligne[3] is None:
            continue
        if avant <= t < debut:
            base.append(ligne[3])
        elif debut <= t < fin:
            pendant.append(ligne[3])
    if not pendant or max(pendant) <= 0:
        return None  # pas de chauffe électrique (radiateur arrêté, pièce chauffée au poêle)
    reference = sum(base) / len(base) if base else 0.0
    surcroit = sum(max(0.0, w - reference) for w in pendant) * 5 / 60 / 1000
    return round(surcroit, 3)


def regrouper_evenements(
    evenements: list[dict[str, Any]], reglages: ReglagesBilan, detail: dict[str, list[list[Any]]],
) -> list[dict[str, Any]]:
    """Événements d'une période, regroupés et chiffrés si possible.

    Une même ouverture est vue par chaque chauffage qui surveille le capteur (porte
    d'entrée rattachée à l'entrée et au couloir) : les ouvertures de même début et même
    fin ne font qu'un événement, avec la liste des pièces concernées (0.16.3).
    """
    groupes: dict[tuple, dict[str, Any]] = {}
    for e in evenements:
        if e["type"] == "mode":
            groupes[("mode", e["debut"])] = {**e, "chauffages": [], "pieces": [], "kwh": None}
            continue
        piece = reglages.piece_de(e.get("piece", ""))
        nom = piece.nom if piece else e.get("piece")
        if e["type"] == "fenetre":
            cle = ("fenetre", e["debut"], e.get("fin"))
        else:
            cle = (e["type"], piece.id if piece else e.get("piece"), e["debut"], e.get("fin"))
        g = groupes.setdefault(cle, {
            **e, "piece_id": piece.id if piece else None, "chauffages": [], "pieces": [], "kwh": None,
            "capteurs": [],
        })
        g["chauffages"].append(e.get("piece"))
        if nom not in g["pieces"]:
            g["pieces"].append(nom)
        g["piece_nom"] = ", ".join(g["pieces"])
        for c in e.get("capteurs") or []:
            if c not in g["capteurs"]:
                g["capteurs"].append(c)
        if e["type"] == "fenetre":
            kwh = estimer_fenetre(e, detail)
            if kwh is not None:
                g["kwh"] = round((g["kwh"] or 0.0) + kwh, 3)
    return sorted(groupes.values(), key=lambda g: g["debut"], reverse=True)


# --- Décomposition ----------------------------------------------------------------------

def decomposer(a: dict[str, Any], b: dict[str, Any], fenetres_a: float, fenetres_b: float) -> dict[str, Any]:
    """Écart de chaleur A − B réparti par cause (kWh), puis achat et euros."""
    nA, nB = a["heures_mesurees"], b["heures_mesurees"]
    if nA == 0 or nB == 0 or b["dh"] <= 1:
        return {"possible": False, "raison": tr("Pas assez de mesures sur l'une des deux périodes.")}
    # Modèle : chaleur = H × degrés-heures − apports gratuits
    h = (b["chaleur_mesuree_kwh"] + b["gains_mesures_kwh"]) / b["dh"]  # kWh par degré-heure
    echelle = nA / nB
    reference = b["chaleur_mesuree_kwh"] * echelle
    gratuits = -(a["gains_mesures_kwh"] - b["gains_mesures_kwh"] * echelle)
    ext_a, ext_b = a["somme_ext"] / nA, b["somme_ext"] / nB
    int_a, int_b = a["somme_int"] / nA, b["somme_int"] / nB
    climat = h * nA * (ext_b - ext_a)
    interieur = h * nA * (int_a - int_b)
    manuel = h * (a["manuel_dh"] - b["manuel_dh"] * echelle)
    fenetres = fenetres_a - fenetres_b * echelle
    reste = a["chaleur_mesuree_kwh"] - reference - climat - interieur - fenetres - gratuits
    effets = [
        {"cause": "climat", "kwh": climat, "ext_a": ext_a, "ext_b": ext_b},
        {"cause": "manuel", "kwh": manuel, "heures": a["manuel_h"], "heures_ref": b["manuel_h"] * echelle},
        {"cause": "planning", "kwh": interieur - manuel, "int_a": int_a, "int_b": int_b,
         "ecart_hors_manuel": (interieur - manuel) / (h * nA) if h > 0 else 0.0,
         "absent_h": a["modes_h"].get("absent", 0), "absent_ref_h": b["modes_h"].get("absent", 0) * echelle},
        {"cause": "gratuits", "kwh": gratuits, "gains": a["gains_mesures_kwh"],
         "gains_ref": b["gains_mesures_kwh"] * echelle},
        {"cause": "fenetres", "kwh": fenetres, "minutes": a["fenetre_min"], "minutes_ref": b["fenetre_min"] * echelle},
        {"cause": "reste", "kwh": reste},
    ]
    for e in effets:
        for k, v in list(e.items()):
            if isinstance(v, float):
                e[k] = round(v, 2)
    solaire = a["solaire_kwh"] - b["solaire_kwh"] * echelle
    prix = (a["achat_elec_kwh"] * (a["prix_moyen"] - b["prix_moyen"])
            if a["prix_moyen"] is not None and b["prix_moyen"] is not None else None)
    return {
        "possible": True,
        "h_kwh_par_dh": round(h, 4),
        "deperdition_w_par_c": round(h * 1000),
        "reference_kwh": round(reference, 2),
        "etudiee_kwh": round(a["chaleur_mesuree_kwh"], 2),
        "ecart_kwh": round(a["chaleur_mesuree_kwh"] - reference, 2),
        "effets": effets,
        "solaire_kwh": round(solaire, 2),
        "prix_eur": None if prix is None else round(prix, 2),
    }


def expliquer(d: dict[str, Any], a: dict[str, Any], b: dict[str, Any]) -> list[dict[str, Any]]:
    """Le « pourquoi » : une phrase par cause notable, de la plus grande à la plus petite."""
    if not d.get("possible"):
        return [{"cause": "aucune", "kwh": 0, "texte": d.get("raison", tr("Analyse impossible."))}]
    fr = lambda v, n=1: (f"{v:,.{n}f}" if tr_langue() == "en" else f"{v:,.{n}f}".replace(",", " ").replace(".", ","))  # noqa: E731
    signe = lambda v: ("+" if v >= 0 else "−") + fr(abs(v)) + " kWh"  # noqa: E731
    total = abs(d["etudiee_kwh"]) or 1.0
    phrases = []
    for e in d["effets"]:
        k = e["kwh"]
        if e["cause"] == "climat":
            ecart = e["ext_a"] - e["ext_b"]
            if abs(ecart) < 0.1:
                continue
            texte = tr(n_("Plus froid : {ecart} °C de moins dehors en moyenne ({a} °C contre {b} °C)") if ecart < 0
                       else n_("Plus doux : {ecart} °C de plus dehors en moyenne ({a} °C contre {b} °C)"),
                       ecart=fr(abs(ecart)), a=fr(e['ext_a']), b=fr(e['ext_b']))
        elif e["cause"] == "manuel":
            if e["heures"] < 0.1 and e["heures_ref"] < 0.1:
                continue
            texte = tr("Réglages manuels : {heures} h de consigne changée à la main (contre {reference} h)",
                       heures=fr(e['heures'], 0), reference=fr(e['heures_ref'], 0))
        elif e["cause"] == "planning":
            ecart = e["ecart_hors_manuel"]  # écart d'intérieur hors réglages manuels
            if abs(ecart) < 0.05:
                continue
            absence = e["absent_h"] - e["absent_ref_h"]
            detail_absence = ""
            if abs(absence) >= 1:
                detail_absence = ", " + tr(n_("{heures} h d'absence de plus") if absence > 0 else n_("{heures} h d'absence de moins"),
                                           heures=fr(abs(absence), 0))
            texte = tr(n_("Planning et présence : intérieur plus chaud de {ecart} °C hors réglages manuels") if ecart >= 0
                       else n_("Planning et présence : intérieur plus frais de {ecart} °C hors réglages manuels"),
                       ecart=fr(abs(ecart))) + detail_absence
        elif e["cause"] == "gratuits":
            if abs(k) < 0.1:
                continue
            texte = tr("Apports gratuits : {gains} kWh (contre {reference}) — électroménager, occupants et soleil par les vitres",
                       gains=fr(e['gains']), reference=fr(e['gains_ref']))
        elif e["cause"] == "fenetres":
            if e["minutes"] < 1 and e["minutes_ref"] < 1:
                continue
            texte = tr("Fenêtres ouvertes : {minutes} min (contre {reference} min) ; surcroît estimé sur les radiateurs électriques seulement",
                       minutes=fr(e['minutes'], 0), reference=fr(e['minutes_ref'], 0))
        else:
            pct = 100 * abs(k) / total
            texte = (tr("Non expliqué : {pourcentage} % —", pourcentage=fr(pct, 0)) + " "
                     + (tr("faible, rien à signaler") if pct < SEUIL_FAIBLE_PCT
                        else tr("à surveiller : vent, ouvertures sans capteur, ou mesure du poêle")))
        phrases.append({"cause": e["cause"], "kwh": k, "texte": texte, "signe": signe(k)})
    phrases.sort(key=lambda p: (p["cause"] == "reste", -abs(p["kwh"])))
    if abs(d["solaire_kwh"]) >= 0.1 or a["solaire_kwh"] >= 0.1:
        phrases.append({"cause": "solaire", "kwh": -d["solaire_kwh"], "signe": signe(-d["solaire_kwh"]),
                        "texte": tr("Achat : le solaire a fourni {energie} kWh (contre {reference})", energie=fr(a['solaire_kwh']), reference=fr(b['solaire_kwh']))})
    if d.get("prix_eur") is not None and abs(d["prix_eur"]) >= 0.05:
        phrases.append({"cause": "prix", "kwh": 0, "eur": d["prix_eur"],
                        "signe": ("+" if d["prix_eur"] >= 0 else "−") + fr(abs(d["prix_eur"]), 2) + " €",
                        "texte": tr("Prix moyen de l'électricité : {prix} €/kWh contre {reference}", prix=fr(a['prix_moyen'], 4), reference=fr(b['prix_moyen'], 4))})
    return phrases


# --- Déperditions -----------------------------------------------------------------------

def deperditions(heures: list[dict[str, Any]], reglages: ReglagesBilan, surface_m2: float) -> dict[str, Any]:
    """Coefficient de déperdition mesuré sur des **journées entières** couvertes (0.16.2).

    Une maison chauffée au poêle et laissée refroidir la nuit ne reçoit presque rien de
    0 h à 6 h : la mesure de nuit donnait 0 W/°C. Sur 24 h, la chaleur stockée le soir est
    rendue la nuit, et le bilan s'équilibre : H = (chaleur + apports internes) / degrés-heures
    du jour. Seuls les jours peu ensoleillés comptent (le soleil fausserait H) ; les jours
    ensoleillés servent ensuite à apprendre l'apport du soleil (kWh de chaleur gratuite par
    kWh produit). « Fiable » à partir de 10 jours et d'une fourchette à ±25 %.
    """
    jours: dict[str, list[float]] = {}
    bornes: dict[str, list[float]] = {}  # jour -> [t_int de la première heure, de la dernière]
    for h in sorted(heures, key=lambda x: x["h"]):
        t_ext, t_int = h.get("t_ext"), _t_int(h, reglages)
        if t_ext is None or t_int is None:
            continue
        j = jours.setdefault(h["h"][:10], [0.0, 0.0, 0.0, 0])
        j[0] += chaleur_heure(h) + gains_internes(h, reglages)
        j[1] += max(0.0, t_int - t_ext)
        j[2] += h.get("pv_kwh") or 0.0
        j[3] += 1
        b = bornes.setdefault(h["h"][:10], [t_int, t_int])
        b[1] = t_int
    # 0.16.6 : un jour où l'intérieur s'est réchauffé (ou refroidi) de plus de
    # ``variation_int_max`` a stocké (ou rendu) de la chaleur dans les murs : écarté.
    stables = {k for k, (a, z) in bornes.items() if abs(z - a) <= reglages.variation_int_max}
    complets_tous = [k for k, v in jours.items() if v[3] >= 20 and v[1] > 24]  # au moins 1 °C d'écart moyen
    ecartes = sum(1 for k in complets_tous if k not in stables)
    complets = [jours[k] for k in complets_tous if k in stables]
    valeurs = sorted(1000 * q / dh for q, dh, pv, nb in complets if pv < PV_JOUR_MIN_KWH)
    vide = {"jours": 0, "statut": "apprentissage", "soleil_kwh_par_kwh": 0.0, "jours_soleil": 0,
            "jours_requis": JOURS_FIABLES, "jours_soleil_requis": JOURS_SOLEIL_MIN,
            "jours_ecartes": ecartes, "variation_int_max": reglages.variation_int_max}
    if not valeurs:
        return vide
    bas = valeurs[int(0.25 * (len(valeurs) - 1))]
    haut = valeurs[int(0.75 * (len(valeurs) - 1) + 0.5)]
    m = median(valeurs)
    fiable = len(valeurs) >= JOURS_FIABLES and (haut - bas) <= 2 * ECART_FIABLE * m
    h_kwh = m / 1000
    num = den = 0.0
    jours_soleil = 0
    for q, dh, pv, _nb in complets:
        if pv >= PV_JOUR_MIN_KWH:
            num += (h_kwh * dh - q) * pv
            den += pv * pv
            jours_soleil += 1
    soleil = min(2.0, max(0.0, num / den)) if den > 0 and jours_soleil >= JOURS_SOLEIL_MIN else 0.0
    return {
        **vide,
        "jours": len(valeurs), "statut": "fiable" if fiable else "apprentissage",
        "w_par_c": round(m), "bas": round(bas), "haut": round(haut),
        "w_par_c_m2": round(m / surface_m2, 2) if surface_m2 else None,
        "soleil_kwh_par_kwh": round(soleil, 3), "jours_soleil": jours_soleil,
    }


def repartition(heures: list[dict[str, Any]], reglages: ReglagesBilan) -> dict[str, Any]:
    """Chaleur par pièce (kWh et %), à titre indicatif.

    Électricité : au chauffage qui l'a consommée. Combustible : partagé entre les zones
    qu'il alimente, au prorata de la surface de leur pièce et de leurs minutes de demande
    de chaleur (sans capteur de demande : de la surface seule). Électricité auxiliaire : au chauffage indiqué, sinon « non réparti ».
    """
    par_chauffage: dict[str, float] = {}
    non_reparti = 0.0
    for h in heures:
        for e, v in h["pieces"].items():
            par_chauffage[e] = par_chauffage.get(e, 0.0) + v[I["chaleur_kwh"]]
        for k, s in (h.get("stocks") or {}).items():
            zones = [z for z in reglages.zones_combustible.get(k, []) if z]
            if not zones:
                non_reparti += s[2]
                continue
            # Poids d'une zone : surface de sa pièce (une grande pièce prend plus de chaleur),
            # × minutes de demande quand le capteur existe ; le temps de chauffe des zones
            # d'un même poêle est commun, il ne départage rien.
            surfaces = {z: ((reglages.piece_de(z).surface_m2 if reglages.piece_de(z) else 0.0) or 1.0) for z in zones}
            demandes = {z: _col(h["pieces"].get(z, []), "demande_min") for z in zones}
            poids = ({z: surfaces[z] * demandes[z] for z in zones} if sum(demandes.values()) > 0
                     else dict(surfaces))
            total = sum(poids.values())
            for z, p in poids.items():
                par_chauffage[z] = par_chauffage.get(z, 0.0) + s[2] * p / total
        for entite, a in (h.get("aux") or {}).items():
            cible = next((x.get("chauffage") for x in reglages.auxiliaires if x.get("entite") == entite), "")
            if cible:
                par_chauffage[cible] = par_chauffage.get(cible, 0.0) + a[0]
            else:
                non_reparti += a[0]
    total = sum(par_chauffage.values()) + non_reparti
    # 0.23.0 : la période peut couvrir plusieurs jours ; le ratio par m² se compare en
    # moyenne par jour (le total de la période grandit avec sa durée)
    jours = len(heures) / 24 if heures else 0.0
    par_jour = (lambda v: round(v / jours, 3)) if jours else (lambda v: None)  # noqa: E731
    pieces = []
    ranges: set[str] = set()
    for p in reglages.pieces:
        kwh = sum(par_chauffage.get(e, 0.0) for e in p.chauffages)
        ranges.update(p.chauffages)
        pieces.append({"id": p.id, "nom": p.nom, "surface_m2": p.surface_m2, "kwh": round(kwh, 2),
                       "pct": round(100 * kwh / total, 1) if total else 0.0,
                       "kwh_m2": round(kwh / p.surface_m2, 2) if p.surface_m2 else None,
                       "kwh_m2_jour": par_jour(kwh / p.surface_m2) if p.surface_m2 else None})
    hors_pieces = sum(v for e, v in par_chauffage.items() if e not in ranges) + non_reparti
    pieces.sort(key=lambda x: -x["kwh"])
    surface = reglages.surface_m2 or sum(p.surface_m2 for p in reglages.pieces)
    return {
        "total_kwh": round(total, 2), "surface_m2": surface,
        "kwh_m2": round(total / surface, 2) if surface else None,
        "kwh_m2_jour": par_jour(total / surface) if surface else None,
        "jours": round(jours, 1),
        "pieces": pieces, "non_reparti_kwh": round(hors_pieces, 2),
        "non_reparti_pct": round(100 * hors_pieces / total, 1) if total else 0.0,
    }


# --- Repère de performance (0.24.0) ------------------------------------------------------

CLASSES = "ABCDEFG"
DJU_MIN_REPERE = 10.0  # en dessous (période trop courte ou trop douce), pas de projection


def repere_performance(
    totaux: dict[str, Any], surface: float, reglages: ReglagesBilan, jour: str | None = None,
) -> dict[str, Any]:
    """Projette la période sur une saison de chauffe normale et la place sur l'échelle A à G.

    Chaleur et énergie achetée de la période sont ramenées à la saison par les degrés-jours
    (consommation proportionnelle à la rigueur du temps), puis rapportées au m². L'énergie
    primaire suit la convention du DPE : électricité achetée × coefficient réglementaire,
    combustible × 1. Repère indicatif : chauffage seul (ni eau chaude ni éclairage), usage
    réel et non conventionnel ; ce n'est pas un DPE.
    """
    jour = jour or date.today().isoformat()
    coef_elec = reglages.coef_ep_elec or coef_ep_elec_du_jour(jour)
    dju = float(totaux.get("dju") or 0.0)
    base = {"possible": False, "dju": round(dju, 1), "dju_saison": reglages.dju_saison,
            "dju_min": DJU_MIN_REPERE, "coef_ep_elec": coef_elec, "coef_ep_elec_auto": not reglages.coef_ep_elec,
            "coef_ep_combustible": reglages.coef_ep_combustible, "seuils": list(reglages.seuils_classes)}
    if surface <= 0:
        return {**base, "raison": "surface"}
    if dju < DJU_MIN_REPERE:
        return {**base, "raison": "dju"}
    facteur = reglages.dju_saison / dju / surface
    chaleur = float(totaux.get("chaleur_kwh") or 0.0)
    elec = float(totaux.get("achat_elec_kwh") or 0.0)
    combustibles = float(totaux.get("combustibles_kwh") or 0.0)
    finale = (elec + combustibles) * facteur
    primaire = (elec * coef_elec + combustibles * reglages.coef_ep_combustible) * facteur
    rang = next((i for i, seuil in enumerate(reglages.seuils_classes) if primaire < seuil), 6)
    return {
        **base, "possible": True,
        "chaleur_kwh_m2": round(chaleur * facteur, 1),
        "finale_kwh_m2": round(finale, 1),
        "primaire_kwh_m2": round(primaire, 1),
        "classe": CLASSES[rang],
    }


# --- Tout -------------------------------------------------------------------------------

def analyser(
    heures_a: list[dict[str, Any]], heures_b: list[dict[str, Any]], heures_nuits: list[dict[str, Any]],
    evenements_a: list[dict[str, Any]], evenements_b: list[dict[str, Any]],
    detail: dict[str, list[list[Any]]], reglages: ReglagesBilan,
    prix_stocks: dict[str, float] | None = None,
    corrections: dict[str, list[tuple[str, str, float]]] | None = None,
    jour: str | None = None,
) -> dict[str, Any]:
    """Analyse complète : totaux, décomposition, pourquoi, déperditions, événements.

    ``corrections`` : facteurs des inventaires de combustible (``corriger_combustibles``).
    """
    heures_a = corriger_combustibles(heures_a, corrections)
    heures_b = corriger_combustibles(heures_b, corrections)
    heures_nuits = corriger_combustibles(heures_nuits, corrections)
    surface = reglages.surface_m2 or sum(p.surface_m2 for p in reglages.pieces)
    dep = deperditions(heures_nuits, reglages, surface)
    soleil = dep.get("soleil_kwh_par_kwh", 0.0)
    a, b = agreger(heures_a, reglages, soleil, prix_stocks), agreger(heures_b, reglages, soleil, prix_stocks)
    groupes_a = regrouper_evenements(evenements_a, reglages, detail)
    groupes_b = regrouper_evenements(evenements_b, reglages, detail)
    fen_a = sum(g["kwh"] or 0.0 for g in groupes_a if g["type"] == "fenetre")
    fen_b = sum(g["kwh"] or 0.0 for g in groupes_b if g["type"] == "fenetre")
    d = decomposer(a, b, fen_a, fen_b)
    performance = repere_performance(a, surface, reglages, jour)
    for t in (a, b):
        for cle in ("somme_ext", "somme_int", "dh", "chaleur_mesuree_kwh", "manuel_dh", "gains_mesures_kwh"):
            t.pop(cle, None)
        for cle, v in list(t.items()):
            if isinstance(v, float):
                t[cle] = round(v, 2)
    return {
        "etudiee": a, "reference": b, "decomposition": d,
        "pourquoi": expliquer(d, a, b),
        "deperditions": dep,
        "repartition": repartition(heures_a, reglages),
        "performance": performance,
        "evenements": groupes_a[:200],
        "surface_m2": surface,
        "corrections": resume_corrections(
            corrections, min((h["h"] for h in heures_a + heures_b), default="9999"),
            max((h["h"] for h in heures_a + heures_b), default="0000")),
    }


def serie_evenement(
    evenement: dict[str, Any], detail: dict[str, list[list[Any]]], heures: list[dict[str, Any]],
    reglages: ReglagesBilan,
) -> dict[str, Any]:
    """Courbes d'un événement : 1 h avant à 2 h après (pièce, chauffages, extérieur)."""
    debut = datetime.fromisoformat(evenement["debut"]) - timedelta(hours=1)
    fin = datetime.fromisoformat(evenement.get("fin") or evenement["debut"]) + timedelta(hours=2)
    def fenetre(lignes):
        return [l for l in lignes if debut <= datetime.fromisoformat(l[0]) <= fin]
    chauffages = evenement.get("chauffages") or [evenement.get("piece")]
    piece = reglages.piece_de(chauffages[0]) if chauffages and chauffages[0] else None
    ext = [[h["h"], h.get("t_ext")] for h in heures
           if debut - timedelta(hours=1) <= datetime.fromisoformat(h["h"]) <= fin]
    return {
        "debut": debut.isoformat(), "fin": fin.isoformat(),
        "piece": fenetre(detail.get(f"piece|{piece.id}", [])) if piece else [],
        "chauffages": {c: fenetre(detail.get(c, [])) for c in chauffages if c},
        "exterieur": ext,
    }
