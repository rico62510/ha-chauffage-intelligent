"""Source Tempo intégrée (0.20.0) : couleurs, heures creuses, tarifs et jours restants.

Les données viennent d'un service en ligne (par défaut api-couleur-tempo.fr, qui relaie RTE)
et sont gardées en cache : la couleur du lendemain est connue la veille vers 11 h, donc une
coupure d'Internet ou du service n'efface pas la couleur du jour en cours.

Règles Tempo :
* le « jour Tempo » va de 6 h à 6 h le lendemain : entre 0 h et 6 h, la couleur est celle
  de la veille (début du jour réglable) ;
* heures creuses de 22 h à 6 h chez EDF, 21 h à 7 h chez Octopus OctoTempo (réglables).

Ce module est pur (pas de Home Assistant) ; l'appel réseau est fait par ``source_tempo.py``.

Réponses du service (exemples réels) :
* ``/jourTempo/today`` → ``{"dateJour":"2026-12-30","codeJour":3,"periode":"2026-2027","libCouleur":"Rouge"}``
  (codeJour : 0 inconnu, 1 bleu, 2 blanc, 3 rouge) ;
* ``/tarifs`` → ``{"bleuHC":0.1356,"bleuHP":0.1654,…,"rougeHP":0.7295,"dateDebut":"2026-08-01"}`` ;
* ``/stats`` → ``{"joursBleusRestants":204,"joursBlancsRestants":24,"joursRougesRestants":16,…}``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any
from .textes import n_, tr

URL_DEFAUT = "https://www.api-couleur-tempo.fr/api"
CODES_COULEUR = {1: "bleu", 2: "blanc", 3: "rouge"}
COULEURS = ("bleu", "blanc", "rouge")

SOURCE_CAPTEURS = "capteurs"  # capteurs Home Assistant (intégration RTE Tempo ou autre)
SOURCE_API = "api"  # service en ligne, lu par l'intégration
SOURCES = (SOURCE_CAPTEURS, SOURCE_API)

# 0.20.1 : offres Tempo connues. Les jours de couleur viennent toujours de RTE ; seules les
# heures creuses et les prix changent d'un fournisseur à l'autre. Les prix ne sont jamais
# figés ici (ils changent souvent) : pour une offre autre qu'EDF, ils se saisissent dans la
# grille de l'onglet Énergie. Les heures restent modifiables (vérifier son contrat).
OFFRE_PERSO = "perso"
OFFRES: dict[str, dict[str, Any]] = {
    "edf_tempo": {"nom": n_("EDF Tempo (tarif réglementé)"), "hc_debut": "22:00", "hc_fin": "06:00",
                  "debut_jour": "06:00", "prix_auto": True},
    "octopus_octotempo": {"nom": "Octopus Energy OctoTempo", "hc_debut": "21:00", "hc_fin": "07:00",
                          "debut_jour": "06:00", "prix_auto": False},
    OFFRE_PERSO: {"nom": n_("Autre offre (réglages libres)")},
}


def appliquer_offre(reglages: ReglagesTempo, offre: str) -> ReglagesTempo:
    """Renvoie les réglages avec les heures et le choix de prix de l'offre (inconnue = inchangés)."""
    from dataclasses import replace
    valeurs = {k: v for k, v in OFFRES.get(offre, {}).items() if k != "nom"}
    return replace(reglages, offre=offre if offre in OFFRES else reglages.offre, **valeurs)

# États de la source, affichés sur la carte et dans le panneau
ETAT_OK = "ok"  # couleur connue, dernière lecture réussie
ETAT_DEGRADE = "degrade"  # couleur connue grâce au cache, mais le service ne répond plus
ETAT_PANNE = "panne"  # couleur du moment inconnue : réglage de secours appliqué


@dataclass
class ReglagesTempo:
    """Réglages de la source Tempo (onglet Général)."""

    source: str = SOURCE_CAPTEURS
    url: str = URL_DEFAUT
    offre: str = "edf_tempo"  # 0.20.1 : offre choisie (préremplit heures et prix)
    hc_debut: str = "22:00"  # début des heures creuses
    hc_fin: str = "06:00"  # fin des heures creuses
    debut_jour: str = "06:00"  # 0.20.1 : début du jour Tempo (RTE : 6 h), indépendant des HC
    heure_publication: str = "11:00"  # couleur du lendemain publiée vers cette heure
    intervalle_min: int = 60  # relecture normale (tarifs, jours restants)
    reessai_min: int = 15  # nouvel essai après un échec
    prix_auto: bool = True  # tarifs du service à la place de la grille saisie

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON."""
        return dict(self.__dict__)

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any] | None) -> ReglagesTempo:
        """Reconstruit les réglages ; valeurs par défaut si absentes ou invalides."""
        donnees = donnees or {}
        defaut = cls()
        source = donnees.get("source", defaut.source)
        offre = donnees.get("offre", defaut.offre)

        def heure(cle: str) -> str:
            texte = str(donnees.get(cle) or getattr(defaut, cle))
            return texte if lire_heure(texte) is not None else getattr(defaut, cle)

        def entier(cle: str, mini: int, maxi: int) -> int:
            try:
                return min(maxi, max(mini, int(donnees.get(cle, getattr(defaut, cle)))))
            except (TypeError, ValueError):
                return getattr(defaut, cle)

        return cls(
            source=source if source in SOURCES else defaut.source,
            url=str(donnees.get("url") or defaut.url).rstrip("/"),
            offre=offre if offre in OFFRES else OFFRE_PERSO,
            hc_debut=heure("hc_debut"), hc_fin=heure("hc_fin"), debut_jour=heure("debut_jour"),
            heure_publication=heure("heure_publication"),
            intervalle_min=entier("intervalle_min", 15, 24 * 60),
            reessai_min=entier("reessai_min", 1, 6 * 60),
            prix_auto=bool(donnees.get("prix_auto", defaut.prix_auto)),
        )


def lire_heure(texte: str) -> time | None:
    """« 22:00 » → time(22, 0) ; None si illisible."""
    try:
        h, m = str(texte).split(":")[:2]
        return time(int(h), int(m))
    except (TypeError, ValueError):
        return None


def heures_creuses(reglages: ReglagesTempo, instant: datetime) -> bool:
    """L'instant (heure locale) est-il en heures creuses ?"""
    debut, fin = lire_heure(reglages.hc_debut), lire_heure(reglages.hc_fin)
    t = instant.time()
    if debut <= fin:
        return debut <= t < fin
    return t >= debut or t < fin  # plage qui passe minuit (22 h - 6 h)


def jour_tempo(reglages: ReglagesTempo, instant: datetime) -> date:
    """Date du jour Tempo de l'instant : avant le début du jour Tempo (6 h), c'est encore la veille.

    0.20.1 : le début du jour est un réglage à part, car certaines offres (OctoTempo) ont des
    heures creuses jusqu'à 7 h alors que la couleur RTE change à 6 h.
    """
    debut = lire_heure(reglages.debut_jour)
    return (instant - timedelta(days=1)).date() if instant.time() < debut else instant.date()


@dataclass
class CacheTempo:
    """Couleurs connues par date, tarifs, jours restants et suivi des lectures."""

    jours: dict[str, str] = field(default_factory=dict)  # « 2026-12-30 » → « rouge »
    tarifs: dict[str, dict[str, float]] = field(default_factory=dict)  # bleu → {hc, hp}
    restants: dict[str, int] = field(default_factory=dict)  # bleu → jours restants
    lu_jours: datetime | None = None  # dernière lecture réussie des couleurs
    lu_extras: datetime | None = None  # dernière lecture réussie des tarifs et jours restants
    essai: datetime | None = None  # dernier essai (réussi ou non)
    erreur: str = ""  # dernière erreur (vide si la dernière lecture a réussi)
    echec_depuis: datetime | None = None  # première erreur de la série en cours

    # ----- Lecture ---------------------------------------------------------------------

    def couleur(self, reglages: ReglagesTempo, instant: datetime) -> str | None:
        """Couleur Tempo applicable à l'instant (heure locale), None si inconnue."""
        return self.jours.get(jour_tempo(reglages, instant).isoformat())

    def couleur_demain(self, reglages: ReglagesTempo, instant: datetime) -> str | None:
        """Couleur du prochain jour Tempo."""
        return self.jours.get((jour_tempo(reglages, instant) + timedelta(days=1)).isoformat())

    def prix(self, couleur: str | None, creuses: bool | None) -> float | None:
        """Prix du kWh donné par le service pour cette couleur et cette période."""
        if couleur is None or creuses is None:
            return None
        return (self.tarifs.get(couleur) or {}).get("hc" if creuses else "hp")

    def etat(self, reglages: ReglagesTempo, instant: datetime) -> str:
        """ok, degrade (couleur du cache, service muet) ou panne (couleur inconnue)."""
        if self.couleur(reglages, instant) is None:
            return ETAT_PANNE
        return ETAT_DEGRADE if self.erreur else ETAT_OK

    # ----- Quand relire ----------------------------------------------------------------

    def a_relire(self, reglages: ReglagesTempo, instant: datetime) -> bool:
        """Faut-il interroger le service maintenant ?

        * après un échec : toutes les ``reessai_min`` minutes, jusqu'à ce que le service réponde ;
        * couleur du jour inconnue : oui ;
        * couleur du lendemain inconnue après l'heure de publication : oui ;
        * sinon toutes les ``intervalle_min`` minutes (tarifs, jours restants, corrections).
        """
        if self.essai is not None and self.erreur:
            # après un échec : nouvel essai toutes les ``reessai_min`` minutes, jusqu'au retour
            return instant - self.essai >= timedelta(minutes=reglages.reessai_min)
        if self.couleur(reglages, instant) is None:
            return True
        publication = lire_heure(reglages.heure_publication)
        if self.couleur_demain(reglages, instant) is None and instant.time() >= publication:
            # sans attendre l'intervalle, mais pas plus d'une fois par réessai
            return self.essai is None or instant - self.essai >= timedelta(minutes=reglages.reessai_min)
        return self.essai is None or instant - self.essai >= timedelta(minutes=reglages.intervalle_min)

    # ----- Mise à jour -----------------------------------------------------------------

    def integrer_jour(self, donnees: dict[str, Any] | None) -> str | None:
        """Ajoute une réponse ``jourTempo`` ; renvoie la couleur, ou None si inconnue."""
        if not isinstance(donnees, dict):
            return None
        couleur = CODES_COULEUR.get(donnees.get("codeJour"))
        jour = str(donnees.get("dateJour") or "")[:10]
        try:
            date.fromisoformat(jour)
        except ValueError:
            return None
        if couleur:
            self.jours[jour] = couleur
        return couleur

    def integrer_tarifs(self, donnees: dict[str, Any] | None) -> None:
        """Ajoute une réponse ``tarifs`` (les tarifs nuls ou absents sont ignorés)."""
        if not isinstance(donnees, dict):
            return
        for couleur in COULEURS:
            for periode, cle in (("hc", f"{couleur}HC"), ("hp", f"{couleur}HP")):
                try:
                    valeur = float(donnees.get(cle))
                except (TypeError, ValueError):
                    continue
                if valeur > 0:
                    self.tarifs.setdefault(couleur, {})[periode] = valeur

    def integrer_stats(self, donnees: dict[str, Any] | None) -> None:
        """Ajoute une réponse ``stats`` (jours restants de chaque couleur)."""
        if not isinstance(donnees, dict):
            return
        for couleur, cle in (("bleu", "joursBleusRestants"), ("blanc", "joursBlancsRestants"),
                             ("rouge", "joursRougesRestants")):
            if isinstance(donnees.get(cle), int):
                self.restants[couleur] = donnees[cle]

    def noter_reussite(self, instant: datetime, extras: bool = False) -> None:
        """Lecture réussie : l'erreur s'efface ; les dates trop anciennes sont oubliées."""
        self.essai = self.lu_jours = instant
        if extras:
            self.lu_extras = instant
        self.erreur = ""
        self.echec_depuis = None
        limite = (instant - timedelta(days=7)).date().isoformat()
        self.jours = {j: c for j, c in self.jours.items() if j >= limite}

    def noter_echec(self, instant: datetime, erreur: str) -> None:
        """Lecture ratée : on garde le cache, on note l'erreur et depuis quand."""
        self.essai = instant
        self.erreur = erreur[:200] or "erreur inconnue"
        if self.echec_depuis is None:
            self.echec_depuis = instant

    # ----- Stockage --------------------------------------------------------------------

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON (repris au redémarrage)."""
        def iso(d: datetime | None) -> str | None:
            return d.isoformat() if d else None
        return {"jours": dict(self.jours), "tarifs": {c: dict(p) for c, p in self.tarifs.items()},
                "restants": dict(self.restants), "lu_jours": iso(self.lu_jours), "lu_extras": iso(self.lu_extras),
                "essai": iso(self.essai), "erreur": self.erreur, "echec_depuis": iso(self.echec_depuis)}

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any] | None) -> CacheTempo:
        """Reconstruit le cache (vide si absent)."""
        donnees = donnees or {}

        def lire(cle: str) -> datetime | None:
            try:
                return datetime.fromisoformat(donnees[cle]) if donnees.get(cle) else None
            except (TypeError, ValueError):
                return None

        return cls(
            jours={str(j): c for j, c in (donnees.get("jours") or {}).items() if c in COULEURS},
            tarifs={c: {p: float(v) for p, v in (t or {}).items() if p in ("hc", "hp")}
                    for c, t in (donnees.get("tarifs") or {}).items() if c in COULEURS},
            restants={c: int(v) for c, v in (donnees.get("restants") or {}).items() if c in COULEURS},
            lu_jours=lire("lu_jours"), lu_extras=lire("lu_extras"), essai=lire("essai"),
            erreur=str(donnees.get("erreur") or ""), echec_depuis=lire("echec_depuis"),
        )


def message_alerte(source: str, etat: str, cache: CacheTempo | None, capteur: str = "") -> str:
    """Texte de l'avertissement affiché sur la carte quand Tempo n'est pas fiable (vide si tout va bien).

    Le message dit clairement que l'intégration fonctionne et applique le réglage de secours,
    pour éviter de chercher une panne de l'intégration.
    """
    if etat == ETAT_OK:
        return ""
    if source == SOURCE_API:
        cause = tr("le service Tempo en ligne ne répond pas")
        if cache is not None and cache.erreur:
            cause += f" ({cache.erreur})"
    else:
        cause = tr("le capteur Tempo {capteur} est indisponible", capteur=capteur) if capteur else tr("aucun capteur Tempo n'est réglé")
    if etat == ETAT_DEGRADE:
        return tr("Tempo : {cause}. La couleur du jour, gardée en mémoire, reste utilisée ; l'intégration fonctionne normalement.", cause=cause)
    return tr("Tempo indisponible : {cause}. Les chauffages suivent leur réglage « si Tempo est indisponible » ; ce n'est pas une panne de l'intégration.", cause=cause)
