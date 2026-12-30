"""Surplus solaire en cascade (lot 3).

Quand la production dépasse la consommation, les équipements de la cascade
sont activés un par un, par rang de priorité, tant que le surplus couvre la
puissance du suivant plus une marge. En cas de soutirage réseau, de décharge
de la batterie ou de batterie sous le seuil, les derniers activés sont coupés.

Règles reprises du cahier des charges et de l'automatisation actuelle
« Chauffage - Délestage solaire » :

* surplus ≥ puissance du suivant + marge pendant le délai d'activation
  (5 min) -> il est activé ; au plus une activation par intervalle (1 min) ;
* déficit pendant le délai de désactivation (3 min) -> les derniers activés
  sont coupés jusqu'à couvrir le déficit ;
* un équipement coupé attend un temps de repos (5 min) avant d'être réactivé ;
* cascade non autorisée (mode Arrêt, Absent si non permis, poêle arrêté…)
  -> tout est coupé immédiatement.

Priorité avec saut et retour (0.13.0, mode « saut », par défaut) :

* le rang reste une priorité mais ne bloque plus : si le prioritaire ne tient pas
  dans le surplus, le premier équipement suivant qui tient est activé (saut) ;
* retour : quand le surplus mesuré **plus** la puissance des équipements actifs
  moins prioritaires couvre le prioritaire (puissance + marge) pendant le délai de
  retour, ces équipements sont délogés (du rang le plus bas vers le haut, juste ce
  qu'il faut) et le prioritaire est activé dans le même tour ;
* un équipement n'est délogé qu'après une marche minimale ; délogé, il respecte
  le temps de repos ;
* en déficit, on coupe toujours le moins prioritaire d'abord (rang le plus bas) ;
* un équipement actif qui consomme moins de ``seuil_satisfait_pct`` % de sa
  puissance pendant ``delai_satisfait_min`` est « satisfait » (cumulus chaud,
  thermostat en pause) : il reste en marche mais ne compte plus pour sa puissance
  nominale dans le calcul du retour.

Surplus lissé et batterie tampon (0.13.1) :

* ``LissageSurplus`` : les décisions portent sur la moyenne pondérée dans le temps
  du surplus et du déficit des ``lissage_min`` dernières minutes, pour qu'un nuage
  d'une minute ne coupe ni ne démarre rien ; la fenêtre repart de zéro à chaque
  changement de la cascade (la puissance du nouvel équipement fausserait la moyenne) ;
* batterie tampon : au-dessus de ``tampon_soc`` % de charge, un déficit jusqu'à
  ``tampon_max_w`` est pris sur la batterie pendant au plus ``tampon_duree_min``
  d'affilée au lieu de couper un équipement (aucun équipement n'est ajouté pendant ce
  temps). Sous ce seuil, ou au-delà de la puissance ou de la durée, la coupure
  reprend normalement ; sous ``soc_min``, tout est coupé comme avant.

Le mode « strict » garde l'ancien fonctionnement : le suivant dans l'ordre des
rangs attend d'avoir sa place.

Le calcul de la puissance de surplus est fait par ``mesurer_surplus`` ; la
cascade elle-même ne dépend pas de Home Assistant.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .modeles import SOURCE_ESTIMATION, ReglagesSolaire
from .temps import ecoule
from .textes import n_, tr

SEUIL_JOURNAL_TAMPON_W = 200.0  # déficit pris sur la batterie : journalisé à partir de…
ECART_SANS_EFFET_MIN = 60  # équipement activé sans effet : écarté de la cascade pendant…


@dataclass
class MesureSurplus:
    """Puissances lues sur les capteurs, ramenées à « surplus » et « déficit » (W)."""

    surplus_w: float  # puissance disponible pour un équipement de plus
    deficit_w: float  # puissance qui manque (soutirage ou décharge), 0 si aucun
    soc_ok: bool  # batterie au-dessus du seuil (ou pas de capteur)
    detail: str  # explication lisible, pour le journal et le panneau
    soc: float | None = None  # état de charge de la batterie (%), si connu


def mesurer_surplus(
    reglages: ReglagesSolaire,
    reseau_w: float | None,
    production: float | None,
    consommation_w: float | None,
    batterie_w: float | None,
    soc: float | None,
) -> MesureSurplus:
    """Calcule surplus et déficit selon la source choisie.

    * ``injection`` : réseau ramené à « positif = soutirage » ; surplus = injection,
      déficit = soutirage.
    * ``estimation`` : surplus = production × facteur − consommation, ou la
      puissance de charge de la batterie si elle est plus grande ; déficit =
      consommation au-delà de la production, décharge de la batterie, ou
      soutirage si un capteur réseau est donné (la plus grande des trois).
    """
    soc_ok = soc is None or soc >= reglages.soc_min
    soutirage = None
    if reseau_w is not None:
        soutirage = reseau_w if reglages.reseau_positif_soutirage else -reseau_w

    if reglages.source == SOURCE_ESTIMATION:
        surplus = 0.0
        estime = 0.0
        morceaux: list[str] = []
        if production is not None and consommation_w is not None:
            estime = production * reglages.facteur_production - consommation_w
            surplus = max(surplus, estime)
            morceaux.append(tr("surplus estimé {estime} W (production {production} W − consommation {consommation} W)",
                               estime=f"{estime:.0f}", production=f"{production * reglages.facteur_production:.0f}",
                               consommation=f"{consommation_w:.0f}"))
        if batterie_w is not None and batterie_w > 0:
            # Seule la charge venant du soleil compte : la nuit (heures creuses), le
            # chargeur peut remplir la batterie depuis le réseau (0.13.3).
            charge = batterie_w if production is None else min(batterie_w, max(0.0, production * reglages.facteur_production))
            surplus = max(surplus, charge)
            if charge < batterie_w:
                morceaux.append(tr("charge batterie {batterie} W dont {charge} W solaire", batterie=f"{batterie_w:.0f}", charge=f"{charge:.0f}"))
            else:
                morceaux.append(tr("charge batterie {batterie} W", batterie=f"{batterie_w:.0f}"))
        deficit = 0.0
        if production is not None and consommation_w is not None and estime < 0:
            # La consommation (équipements de la cascade compris) dépasse la production.
            deficit = -estime
        if batterie_w is not None and batterie_w < 0:
            deficit = max(deficit, -batterie_w)
        if soutirage is not None and soutirage > 0:
            deficit = max(deficit, soutirage)
        detail = ", ".join(morceaux) or tr("capteurs indisponibles")
    else:
        if soutirage is None:
            return MesureSurplus(0.0, 0.0, soc_ok, tr("capteur réseau indisponible"))
        surplus = max(0.0, -soutirage)
        deficit = max(0.0, soutirage)
        detail = tr("injection {puissance} W", puissance=f"{surplus:.0f}") if surplus else tr("soutirage {puissance} W", puissance=f"{deficit:.0f}")
    if soc is not None:
        detail += ", " + tr("batterie {charge} %", charge=f"{soc:.0f}")
    return MesureSurplus(max(0.0, surplus), deficit, soc_ok, detail, soc)


@dataclass
class LissageSurplus:
    """Moyenne glissante (pondérée par la durée) du surplus et du déficit."""

    echantillons: list[tuple[datetime, float, float]] = field(default_factory=list)

    def vider(self) -> None:
        """Repart de zéro (la cascade vient de changer)."""
        self.echantillons.clear()

    def lisser(self, mesure: MesureSurplus, maintenant: datetime, fenetre_min: float) -> MesureSurplus:
        """Ajoute la mesure et renvoie la mesure lissée sur la fenêtre (instantanée si 0)."""
        if fenetre_min <= 0:
            return mesure
        self.echantillons.append((maintenant, mesure.surplus_w, mesure.deficit_w))
        debut = maintenant - timedelta(minutes=fenetre_min)
        # On garde le dernier échantillon antérieur à la fenêtre : il vaut jusqu'au suivant.
        while len(self.echantillons) > 1 and self.echantillons[1][0] <= debut:
            self.echantillons.pop(0)
        if len(self.echantillons) == 1:
            return mesure
        total = surplus = deficit = 0.0
        for (t, s, d), (t_suivant, _, _) in zip(self.echantillons, self.echantillons[1:] + [(maintenant, 0, 0)]):
            duree = (t_suivant - max(t, debut)).total_seconds()
            if duree <= 0:
                continue
            total += duree
            surplus += s * duree
            deficit += d * duree
        if total <= 0:
            return mesure
        moy_s, moy_d = surplus / total, deficit / total
        detail = f"{mesure.detail} — " + tr("moyenne {minutes} min :", minutes=f"{fenetre_min:g}") + " "
        detail += tr("surplus {puissance} W", puissance=f"{moy_s:.0f}") if moy_s >= moy_d else tr("déficit {puissance} W", puissance=f"{moy_d:.0f}")
        # Surplus et déficit se compensent sur la fenêtre : on garde le solde.
        solde = moy_s - moy_d
        return MesureSurplus(max(0.0, solde), max(0.0, -solde), mesure.soc_ok, detail, mesure.soc)


@dataclass
class Equipement:
    """Équipement candidat de la cascade, à un instant donné."""

    cle: str  # entity_id du chauffage ou du relais
    nom: str
    rang: int
    puissance_w: float
    eligible: bool = True  # faux : coupé, exclu, en mode Arrêt… (retiré de la cascade)
    puissance_reelle_w: float | None = None  # consommation mesurée quand il est actif (None : inconnue)


@dataclass
class Cascade:
    """État de la cascade : équipements actifs, dans l'ordre de leur activation."""

    actifs: list[str] = field(default_factory=list)
    surplus_depuis: datetime | None = None
    deficit_depuis: datetime | None = None
    derniere_activation: datetime | None = None
    coupes_a: dict[str, datetime] = field(default_factory=dict)
    actif_depuis: dict[str, datetime] = field(default_factory=dict)  # début de marche de chaque actif
    retour_depuis: datetime | None = None  # retour possible confirmé depuis…
    retour_cle: str | None = None  # … pour cet équipement prioritaire
    sous_seuil_depuis: dict[str, datetime] = field(default_factory=dict)  # consommation sous le seuil
    satisfaits: set[str] = field(default_factory=set)
    tampon_depuis: datetime | None = None  # déficit pris sur la batterie depuis…
    a_consomme: set[str] = field(default_factory=set)  # actifs ayant consommé depuis leur activation
    sans_effet: dict[str, datetime] = field(default_factory=dict)  # écartés (sans effet) jusqu'à…

    def prochaine_echeance(self, reglages: ReglagesSolaire) -> datetime | None:
        """Heure à laquelle un délai en cours (surplus ou déficit) sera écoulé, ou None.

        Permet au coordinateur de recalculer exactement à ce moment, sans attendre
        la vérification de la minute suivante.
        """
        echeances = []
        if self.surplus_depuis is not None:
            fin = self.surplus_depuis + timedelta(minutes=reglages.delai_activation_min)
            if self.derniere_activation is not None:
                fin = max(fin, self.derniere_activation + timedelta(minutes=reglages.intervalle_activation_min))
            echeances.append(fin)
        if self.deficit_depuis is not None:
            echeances.append(self.deficit_depuis + timedelta(minutes=reglages.delai_desactivation_min))
        if self.retour_depuis is not None:
            echeances.append(self.retour_depuis + timedelta(minutes=reglages.delai_retour_min))
        return min(echeances) if echeances else None

    def tout_couper(self, maintenant: datetime) -> list[str]:
        """Coupe tous les équipements actifs ; renvoie ceux qui ont été coupés."""
        coupes = list(self.actifs)
        for cle in coupes:
            self.coupes_a[cle] = maintenant
        self.actifs.clear()
        self.surplus_depuis = self.deficit_depuis = None
        self._oublier_retour()
        return coupes

    def _oublier_retour(self) -> None:
        self.retour_depuis = None
        self.retour_cle = None

    def _retirer(self, cle: str, maintenant: datetime) -> None:
        """Sort un équipement de la cascade (coupé ou délogé) : il entre au repos."""
        if cle in self.actifs:
            self.actifs.remove(cle)
        self.coupes_a[cle] = maintenant
        self.actif_depuis.pop(cle, None)
        self.sous_seuil_depuis.pop(cle, None)
        self.satisfaits.discard(cle)
        self.a_consomme.discard(cle)

    def _activer(self, equipement: Equipement, maintenant: datetime) -> None:
        self.actifs.append(equipement.cle)
        self.actif_depuis[equipement.cle] = maintenant
        self.derniere_activation = maintenant
        self.surplus_depuis = None
        self._oublier_retour()

    def _suivre_satisfaction(self, par_cle: dict[str, Equipement], reglages: ReglagesSolaire, maintenant: datetime) -> list[str]:
        """Repère les actifs qui ne consomment presque plus (cumulus chaud, thermostat en pause).

        Un équipement qui n'a jamais consommé depuis son activation est « sans effet » :
        il est retiré de la cascade et écarté un moment (journal à l'appui).
        """
        evenements: list[str] = []
        a_ecarter: list[str] = []
        for cle in self.actifs:
            e = par_cle.get(cle)
            if e is None or e.puissance_reelle_w is None or e.puissance_w <= 0:
                continue
            if e.puissance_reelle_w < e.puissance_w * reglages.seuil_satisfait_pct / 100:
                debut = self.sous_seuil_depuis.setdefault(cle, maintenant)
                if cle not in self.satisfaits and ecoule(debut, maintenant, reglages.delai_satisfait_min):
                    if cle not in self.a_consomme:
                        # N'a jamais consommé depuis son activation : ce n'est pas une pièce
                        # à température, l'activation n'a pas d'effet (consigne trop basse,
                        # module qui ne répond pas…). Il libère sa place pour un moment.
                        a_ecarter.append(cle)
                        evenements.append(tr(
                            "Surplus solaire : {nom} activé sans effet (0 W depuis {delai} min) — vérifier sa consigne pendant le surplus ou son module ; écarté {ecart} min",
                            nom=e.nom, delai=f"{reglages.delai_satisfait_min:g}", ecart=ECART_SANS_EFFET_MIN))
                    else:
                        self.satisfaits.add(cle)
                        evenements.append(tr("Surplus solaire : {nom} satisfait (consomme {puissance} W), il ne compte plus", nom=e.nom, puissance=f"{e.puissance_reelle_w:.0f}"))
            else:
                self.a_consomme.add(cle)
                self.sous_seuil_depuis.pop(cle, None)
                self.satisfaits.discard(cle)
        for cle in a_ecarter:
            self._retirer(cle, maintenant)
            self.sans_effet[cle] = maintenant + timedelta(minutes=ECART_SANS_EFFET_MIN)
        return evenements

    def _tampon(self, mesure: MesureSurplus, reglages: ReglagesSolaire, maintenant: datetime, evenements: list[str]) -> bool:
        """Vrai si le déficit peut être pris sur la batterie (batterie tampon)."""
        if (
            reglages.tampon_soc <= 0 or mesure.soc is None or mesure.soc < reglages.tampon_soc
            or mesure.deficit_w > reglages.tampon_max_w
        ):
            return False
        if self.tampon_depuis is None:
            self.tampon_depuis = maintenant
            if mesure.deficit_w >= SEUIL_JOURNAL_TAMPON_W:  # pas de journal pour quelques watts
                evenements.append(tr(
                    "Surplus solaire : déficit de {deficit} W pris sur la batterie ({charge} %), au plus {minutes} min",
                    deficit=f"{mesure.deficit_w:.0f}", charge=f"{mesure.soc:.0f}", minutes=f"{reglages.tampon_duree_min:g}"))
            return True
        if ecoule(self.tampon_depuis, maintenant, reglages.tampon_duree_min):
            return False  # trop long : la coupure normale reprend (tampon_depuis reste posé)
        return True

    def _puissance_liberable(self, e: Equipement) -> float:
        """Puissance que rendrait l'équipement actif s'il était coupé."""
        if e.cle in self.satisfaits:
            return e.puissance_reelle_w or 0.0
        if e.puissance_reelle_w is not None:
            return e.puissance_reelle_w
        return e.puissance_w

    def evaluer(
        self,
        equipements: list[Equipement],
        mesure: MesureSurplus,
        autorise: bool,
        reglages: ReglagesSolaire,
        maintenant: datetime,
    ) -> list[str]:
        """Fait évoluer la cascade ; renvoie les événements à journaliser."""
        evenements: list[str] = []
        par_cle = {e.cle: e for e in equipements}
        if not autorise:
            for cle in self.tout_couper(maintenant):
                evenements.append(tr("Surplus solaire : {nom} coupé (cascade non autorisée)", nom=par_cle[cle].nom if cle in par_cle else cle))
            return evenements

        # Un équipement qui n'est plus éligible sort tout de suite de la cascade.
        for cle in list(self.actifs):
            if cle not in par_cle or not par_cle[cle].eligible:
                self._retirer(cle, maintenant)
        evenements += self._suivre_satisfaction(par_cle, reglages, maintenant)

        deficit = mesure.deficit_w > 0 or not mesure.soc_ok
        if deficit and mesure.soc_ok and self.actifs and self._tampon(mesure, reglages, maintenant, evenements):
            # Nuage passager absorbé par la batterie : on ne coupe rien, on n'ajoute rien.
            self.surplus_depuis = self.deficit_depuis = None
            self._oublier_retour()
            return evenements
        if not deficit or not mesure.soc_ok:
            self.tampon_depuis = None
        if deficit:
            self._oublier_retour()
        if deficit and self.actifs:
            self.surplus_depuis = None
            if self.deficit_depuis is None:
                self.deficit_depuis = maintenant
            if ecoule(self.deficit_depuis, maintenant, reglages.delai_desactivation_min):
                # On coupe les derniers activés jusqu'à couvrir le déficit (au moins un).
                libere = 0.0
                while self.actifs and (libere < mesure.deficit_w or libere == 0):
                    # Le moins prioritaire d'abord (rang le plus bas), puis le dernier activé.
                    cle = max(reversed(self.actifs), key=lambda c: par_cle[c].rang if c in par_cle else 10**6)
                    self._retirer(cle, maintenant)
                    libere += par_cle[cle].puissance_w if cle in par_cle else 0
                    raison = tr("batterie sous le seuil") if not mesure.soc_ok else mesure.detail
                    evenements.append(tr("Surplus solaire : {nom} coupé ({raison})", nom=par_cle[cle].nom if cle in par_cle else cle, raison=raison))
                    if not mesure.soc_ok:
                        break  # batterie basse : un par délai
                self.deficit_depuis = maintenant  # le suivant attend un nouveau délai
            return evenements
        self.deficit_depuis = None
        if deficit:
            self.surplus_depuis = None
            return evenements

        # Candidats : éligibles, non actifs, hors temps de repos, dans l'ordre des rangs.
        candidats = [
            e for e in sorted(equipements, key=lambda e: (e.rang, e.nom))
            if e.eligible and e.cle not in self.actifs
            and not (self.coupes_a.get(e.cle) is not None and not ecoule(self.coupes_a[e.cle], maintenant, reglages.repos_min))
            and not (e.cle in self.sans_effet and maintenant < self.sans_effet[e.cle])
        ]
        if not candidats:
            self.surplus_depuis = None
            self._oublier_retour()
            return evenements
        besoin = lambda e: e.puissance_w + reglages.marge_w  # noqa: E731
        prioritaire = candidats[0]
        candidat = prioritaire if mesure.surplus_w >= besoin(prioritaire) else None

        if candidat is None and reglages.mode_cascade != "strict":
            # Retour : déloger des moins prioritaires pour faire place au prioritaire ?
            delogeables = sorted(
                (par_cle[c] for c in self.actifs if c in par_cle and par_cle[c].rang > prioritaire.rang
                 and ecoule(self.actif_depuis.get(c, maintenant - timedelta(days=1)), maintenant, reglages.marche_min_delogement_min)),
                key=lambda e: -e.rang,
            )
            victimes, disponible = [], mesure.surplus_w
            for e in delogeables:
                if disponible >= besoin(prioritaire):
                    break
                victimes.append(e)
                disponible += self._puissance_liberable(e)
            if victimes and disponible >= besoin(prioritaire):
                self.surplus_depuis = None
                if self.retour_cle != prioritaire.cle or self.retour_depuis is None:
                    self.retour_cle, self.retour_depuis = prioritaire.cle, maintenant
                if ecoule(self.retour_depuis, maintenant, reglages.delai_retour_min):
                    for e in victimes:
                        self._retirer(e.cle, maintenant)
                    self._activer(prioritaire, maintenant)
                    noms = ", ".join(e.nom for e in victimes)
                    evenements.append(tr(
                        n_("Surplus solaire : {noms} délogés au profit de {prioritaire} (surplus possible {disponible} W ≥ {besoin} W)")
                        if len(victimes) > 1 else
                        n_("Surplus solaire : {noms} délogé au profit de {prioritaire} (surplus possible {disponible} W ≥ {besoin} W)"),
                        noms=noms, prioritaire=prioritaire.nom, disponible=f"{disponible:.0f}", besoin=f"{besoin(prioritaire):.0f}"))
                return evenements
            self._oublier_retour()
            # Saut : le premier équipement suivant qui tient dans le surplus.
            candidat = next((e for e in candidats[1:] if mesure.surplus_w >= besoin(e)), None)
        else:
            self._oublier_retour()

        if candidat is None:
            self.surplus_depuis = None
            return evenements
        if self.surplus_depuis is None:
            self.surplus_depuis = maintenant
        intervalle_ok = self.derniere_activation is None or ecoule(
            self.derniere_activation, maintenant, reglages.intervalle_activation_min
        )
        if (
            ecoule(self.surplus_depuis, maintenant, reglages.delai_activation_min)
            and intervalle_ok
        ):
            self._activer(candidat, maintenant)
            saute = " — " + tr("{nom} sauté ({surplus} W < {besoin} W)", nom=prioritaire.nom, surplus=f"{mesure.surplus_w:.0f}", besoin=f"{besoin(prioritaire):.0f}") if candidat is not prioritaire else ""
            evenements.append(tr("Surplus solaire : {nom} activé ({detail})", nom=candidat.nom, detail=mesure.detail) + saute)
        return evenements
