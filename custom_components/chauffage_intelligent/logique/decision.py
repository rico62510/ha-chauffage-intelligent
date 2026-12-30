"""Algorithme de décision par chauffage (lots 1 à 3).

Ordre d'application (cahier des charges, section « Algorithme de décision ») ;
la première étape qui arrête le chauffage met fin au calcul :

1. Mode Arrêt -> action d'arrêt, y compris pour les chauffages exclus.
2. Chauffage exclu -> aucune commande.
2 bis. Fenêtre ou porte ouverte depuis plus de X min -> action d'arrêt
   (calculé par ``ouvertures.py``, transmis dans ``ouverture``).
3. Chauffage hors service (case « En service » décochée) -> action d'arrêt.
4. Saison inconnue, pas de modèle, pas de programme ou pas de planning pour le
   jour -> action d'arrêt.
5. Condition Tempo ou température extérieure fausse -> action d'arrêt
   (calculées par ``conditions.py`` et transmises dans ``condition_fausse``).
6. Mode HVAC de la saison sur « off » -> arrêt.
6 bis. Plage d'arrêt du planning (0.16.7) -> action d'arrêt.
   Un réglage manuel encore valable (fait en mode Présent) l'emporte sur les arrêts
   des étapes 5, 6 et 6 bis jusqu'au début de la plage suivante (0.16.7) ; les arrêts
   des étapes 1 à 4 (mode Arrêt, vacances, ouverture, hors service, pas de planning)
   restent prioritaires.
7. Consigne : Invité (chauffage concerné) -> y ; sinon Absent (si le chauffage
   suit le mode Absent) -> z de la
   saison, ou plage du planning pendant un préchauffage (anticipation du
   retour) ; sinon consigne manuelle encore valable ; sinon plage du planning.
7 bis. Bonus du surplus solaire : +Δ en chauffage, −Δ en climatisation,
   borné par la consigne maximale (ou minimale) de la cascade.
8. Arrondi au pas du thermostat et respect des limites.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .modeles import (
    ARRET_HORS_GEL,
    NOMS_SAISONS,
    Chauffage,
    Configuration,
)
from .modes import EFFECTIF_ABSENT, EFFECTIF_ARRET, EtatModes
from .planning import plage_en_cours, texte_heure
from .textes import heure, langue as tr_langue, tr


@dataclass
class EtatThermostat:
    """Ce que l'on sait du thermostat dans Home Assistant."""

    disponible: bool = True
    modes_hvac: tuple[str, ...] = ("heat", "off")
    pas: float | None = None
    temperature_min: float | None = None
    temperature_max: float | None = None


@dataclass
class ConsigneManuelle:
    """Réglage fait à la main sur le thermostat, gardé jusqu'au début de la plage suivante.

    ``temperature`` : consigne réglée à la main (None = inchangée).
    ``hvac_mode`` : mode réglé à la main, par exemple « off » (None = inchangé).
    ``tempo`` (0.16.9) : période Tempo au moment du réglage (« bleu_hp »…) pour un
    chauffage soumis à Tempo ; le réglage prend fin au changement de période.
    """

    temperature: float | None
    jusqua: datetime
    hvac_mode: str | None = None
    tempo: str | None = None

    def vers_dict(self) -> dict:
        """Dictionnaire pour le stockage JSON."""
        return {
            "temperature": self.temperature,
            "jusqua": self.jusqua.isoformat(),
            "hvac_mode": self.hvac_mode,
            "tempo": self.tempo,
        }

    @classmethod
    def depuis_dict(cls, donnees: dict) -> ConsigneManuelle:
        """Reconstruit l'objet depuis le stockage JSON."""
        temperature = donnees.get("temperature")
        return cls(
            temperature=None if temperature is None else float(temperature),
            jusqua=datetime.fromisoformat(donnees["jusqua"]),
            hvac_mode=donnees.get("hvac_mode"),
            tempo=donnees.get("tempo"),
        )


@dataclass
class Decision:
    """Ce que l'intégration demande au thermostat."""

    hvac_mode: str  # heat / cool / off
    consigne: float | None  # None = ne pas toucher à la consigne
    raison: str
    arret: bool = False  # True quand c'est une action d'arrêt
    # 0.16.7 : arrêt venant du planning, de Tempo ou de la température extérieure, que
    # l'utilisateur peut lever à la main jusqu'à la plage suivante (pas un arrêt de sécurité)
    leve_par_manuel: bool = False
    # 0.17.0 : étape de la chaîne qui a donné la décision (carte « automate ») :
    # mode, fenetre, service, planning, tempo, exterieur, saison, plage (arrêts),
    # invite, absent, manuel, consigne (consignes)
    etape: str = ""


def _etape(decision: Decision, etape: str) -> Decision:
    """Note l'étape de la chaîne de décision et renvoie la décision."""
    decision.etape = etape
    return decision


def arrondir(valeur: float, pas: float) -> float:
    """Arrondit au pas le plus proche (0,5 °C ou 1 °C)."""
    if pas <= 0:
        return valeur
    return round(round(valeur / pas) * pas, 2)


def borner(valeur: float, *limites: tuple[float | None, float | None]) -> float:
    """Ramène la valeur dans toutes les limites (min, max) fournies."""
    for minimum, maximum in limites:
        if minimum is not None:
            valeur = max(valeur, minimum)
        if maximum is not None:
            valeur = min(valeur, maximum)
    return valeur


def decision_arret(chauffage: Chauffage, raison: str) -> Decision:
    """Action d'arrêt du chauffage : off, ou chauffe au hors-gel (jamais off)."""
    if chauffage.action_arret == ARRET_HORS_GEL:
        return Decision("heat", chauffage.temperature_hors_gel, tr("{raison} (hors-gel)", raison=raison), arret=True)
    return Decision("off", None, raison, arret=True)


def decision_ouverture(
    config: Configuration,
    chauffage: Chauffage,
    saison: str | None,
    thermostat: EtatThermostat,
    raison: str,
) -> Decision:
    """Ouverture détectée : thermostat au hors-gel, ou action d'arrêt du chauffage.

    Au hors-gel, le thermostat reste en chauffe : un poêle s'arrête de lui-même
    (consigne atteinte) sans passer par son cycle d'arrêt complet.
    """
    if config.reglages.ouvertures.action != ARRET_HORS_GEL:
        return decision_arret(chauffage, raison)
    modele = config.modeles.get(chauffage.modele_id or "")
    climatisation = modele is not None and saison is not None and modele.mode_hvac(saison) == "cool"
    sans_chauffage = bool(thermostat.modes_hvac) and "heat" not in thermostat.modes_hvac
    if climatisation or sans_chauffage:
        return Decision("off", None, raison, arret=True)
    return Decision("heat", chauffage.temperature_hors_gel, tr("{raison} (hors-gel)", raison=raison), arret=True)


def decider(
    config: Configuration,
    chauffage: Chauffage,
    modes: EtatModes,
    saison: str | None,
    maintenant: datetime,
    thermostat: EtatThermostat | None = None,
    manuelle: ConsigneManuelle | None = None,
    condition_fausse: str | None = None,
    ouverture: str | None = None,
    prechauffage: str | None = None,
    bonus_solaire: bool = False,
) -> Decision | None:
    """Décision pour un chauffage. ``None`` = ne rien envoyer (chauffage exclu).

    ``condition_fausse`` : raison d'une condition d'activation fausse (Tempo,
    température extérieure), ou None si toutes les conditions activées sont vraies
    (ou levées par le surplus solaire).
    ``ouverture`` : raison d'une coupure par fenêtre ouverte, ou None.
    ``prechauffage`` : raison du préchauffage avant un retour (mode Absent), ou None.
    ``bonus_solaire`` : le chauffage est activé par la cascade du surplus solaire.
    """
    thermostat = thermostat or EtatThermostat()

    # 1. Mode Arrêt : tout s'arrête, même les chauffages exclus.
    if modes.effectif == EFFECTIF_ARRET:
        return _etape(decision_arret(chauffage, tr("Mode Arrêt")), "mode")

    # 2. Chauffage exclu : l'intégration ne lui envoie rien.
    if chauffage.exclu:
        return None

    # 2 ter. Vacances (mode Automatique) : action d'arrêt (hors-gel ou arrêt selon le chauffage).
    if modes.vacances:
        return _etape(decision_arret(chauffage, modes.vacances), "mode")

    # 2 bis. Fenêtre ou porte ouverte : hors-gel (réglage par défaut), sauf
    # climatisation ou thermostat sans mode chauffage, éteints.
    if ouverture:
        return _etape(decision_ouverture(config, chauffage, saison, thermostat, ouverture), "fenetre")

    # 3. Chauffage hors service (arrêt forcé).
    if not chauffage.zone_active:
        return _etape(decision_arret(chauffage, tr("Hors service (arrêt forcé)")), "service")

    # 4. Saison, modèle, programme et planning.
    if saison is None:
        return _etape(decision_arret(chauffage, tr("Saison inconnue")), "planning")
    modele = config.modeles.get(chauffage.modele_id or "")
    if modele is None:
        return _etape(decision_arret(chauffage, tr("Aucun modèle affecté")), "planning")
    nom_saison = tr(NOMS_SAISONS.get(saison, saison))
    plage = plage_en_cours(config, chauffage, saison, maintenant)
    if plage is None:
        return _etape(decision_arret(chauffage, tr("Pas de planning ce jour ({saison})", saison=nom_saison)), "planning")

    # Réglage manuel encore valable : il lève les arrêts des étapes 5, 6 et 6 bis.
    # (pas en mode Absent pour un chauffage qui le suit : l'absence l'emporte alors).
    manuel_valide = (manuelle is not None and maintenant < manuelle.jusqua
                     and not (modes.effectif == EFFECTIF_ABSENT and chauffage.suit_absence))
    invites = modes.invite_chauffages
    concerne_invite = modes.invite_actif and (
        chauffage.entity_id in invites if invites is not None else chauffage.invite
    )

    def arret_levable(raison: str, etape: str) -> Decision:
        decision = decision_arret(chauffage, raison)
        decision.leve_par_manuel = True
        decision.etape = etape
        return decision

    # 5. Conditions Tempo et température extérieure.
    if condition_fausse and not manuel_valide:
        return arret_levable(tr("Coupé : {condition}", condition=condition_fausse),
                             "tempo" if condition_fausse.startswith("Tempo") else "exterieur")

    # 6. Mode HVAC imposé par le modèle pour la saison.
    hvac = modele.mode_hvac(saison)
    if hvac == "off":
        if not manuel_valide:
            return arret_levable(tr("Modèle {modele} : arrêt en {saison}", modele=modele.nom, saison=nom_saison), "saison")
        hvac = "heat"  # réglage manuel : le mode réglé à la main est repris plus bas
    if hvac not in thermostat.modes_hvac and "heat" in thermostat.modes_hvac:
        hvac = "heat"  # thermostat sans climatisation : on reste en chauffage

    # 6 bis. Plage d'arrêt du planning (sauf mode Invité ou réglage manuel).
    if plage.arret and not concerne_invite and not manuel_valide:
        return arret_levable(tr("Planning {planning}, plage {heure} : arrêt", planning=plage.planning.nom, heure=texte_heure(plage.debut)), "plage")

    # 7. Consigne.
    if concerne_invite:
        if modes.invite_consigne is not None:
            consigne = modes.invite_consigne  # imposée par le service activer_invite
        elif chauffage.consigne_invite is not None:
            consigne = chauffage.consigne_invite
        else:
            consigne = config.reglages.consigne_invite
        raison = tr("Mode Invité")
        etape = "invite"
    elif modes.effectif == EFFECTIF_ABSENT and not chauffage.suit_absence and not (
        manuelle is not None and maintenant < manuelle.jusqua
    ):
        # Chauffage qui ne suit pas le mode Absent : il garde son planning.
        consigne = plage.temperature
        raison = tr("Planning {planning}, plage {heure} (ne suit pas le mode Absent)", planning=plage.planning.nom, heure=texte_heure(plage.debut))
        etape = "consigne"
    elif modes.effectif == EFFECTIF_ABSENT and prechauffage:
        consigne = plage.temperature
        raison = tr("{prechauffage} — planning {planning}, plage {heure}", prechauffage=prechauffage, planning=plage.planning.nom, heure=texte_heure(plage.debut))
        etape = "absent"
    elif modes.effectif == EFFECTIF_ABSENT and chauffage.suit_absence:
        # L'absence ne fait jamais chauffer plus (ni refroidir plus) que le planning :
        # un sèche-serviettes à 7 °C reste à 7 °C, un poêle à 21 °C descend à la consigne z.
        absence = config.reglages.consigne_absence.get(saison, 16.0)
        if hvac == "cool":
            consigne = max(absence, plage.temperature)
        else:
            consigne = min(absence, plage.temperature)
        raison = tr("Mode Absent ({saison})", saison=nom_saison)
        etape = "absent"
        if consigne != absence:
            raison += " — " + tr("planning plus bas ({planning})", planning=plage.planning.nom)
    elif manuelle is not None and maintenant < manuelle.jusqua:
        raison = tr("Réglage manuel jusqu'à {heure}", heure=heure(manuelle.jusqua.hour * 60 + manuelle.jusqua.minute))
        etape = "manuel"
        if manuelle.hvac_mode == "off":
            return Decision("off", None, raison, etape="manuel")
        if manuelle.hvac_mode in thermostat.modes_hvac:
            hvac = manuelle.hvac_mode
        consigne = manuelle.temperature if manuelle.temperature is not None else plage.temperature
    else:
        consigne = plage.temperature
        raison = tr("Planning {planning}, plage {heure}", planning=plage.planning.nom, heure=texte_heure(plage.debut))
        etape = "consigne"

    # 7 bis. Bonus du surplus solaire, sans jamais dépasser la limite de la cascade
    # (si la consigne est déjà au-delà, elle est gardée telle quelle).
    if bonus_solaire and chauffage.solaire.mode_consigne == "fixe":
        # Consigne imposée pendant le surplus (jamais en dessous du planning en chauffage,
        # jamais au-dessus en climatisation).
        cible = chauffage.solaire.consigne_surplus
        consigne = min(consigne, cible) if hvac == "cool" else max(consigne, cible)
        raison += " — " + tr("surplus solaire : consigne {consigne} °C", consigne=f"{cible:g}" if tr_langue() == "en" else f"{cible:g}".replace(".", ","))
    elif bonus_solaire and chauffage.solaire.bonus:
        solaire = chauffage.solaire
        if hvac == "cool":
            consigne = max(consigne - solaire.bonus, min(consigne, solaire.consigne_min))
        else:
            consigne = min(consigne + solaire.bonus, max(consigne, solaire.consigne_max))
        bonus = f"{solaire.bonus:g}" if tr_langue() == "en" else f"{solaire.bonus:g}".replace(".", ",")
        raison += " + " + tr("surplus solaire ({bonus} °C)", bonus=f"{'−' if hvac == 'cool' else '+'}{bonus}")

    # 8. Arrondi et limites.
    pas = thermostat.pas or config.reglages.pas_consigne
    consigne = borner(
        consigne,
        (chauffage.consigne_min, chauffage.consigne_max),
        (thermostat.temperature_min, thermostat.temperature_max),
    )
    consigne = arrondir(consigne, pas)
    return Decision(hvac, consigne, raison, etape=etape)


def retenir(decision: Decision, hvac_actuel: str, consigne_actuelle: float | None, motif: str) -> Decision:
    """Décision « on ne change rien » : garde l'état actuel du thermostat et explique pourquoi.

    Utilisée pendant un cycle de l'appareil ou un gel après chute de température :
    la décision voulue sera envoyée à la fin de l'attente, si elle est toujours valable.
    """
    return Decision(
        hvac_actuel,
        consigne_actuelle,
        tr("{motif} — prévu ensuite : {raison}", motif=motif, raison=decision.raison),
        arret=decision.arret,
        leve_par_manuel=decision.leve_par_manuel,
        etape=decision.etape,
    )
