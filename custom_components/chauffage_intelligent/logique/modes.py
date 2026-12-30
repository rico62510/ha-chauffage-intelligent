"""Gestion des modes : Arrêt, Absent, Présent, Invité et Présent forcé.

Règles (cahier des charges, section « Modes de fonctionnement et priorités ») :

1. **Arrêt** : prime sur tout. Seule une action manuelle d'un utilisateur
   identifié permet d'en sortir ; aucun automatisme (présence, minuteur,
   interrupteur, retour de 23h59) ne peut le quitter.
2. **Invité** : consigne y sur les chauffages concernés pendant une durée X
   (ou jusqu'à une heure fixe). Les autres chauffages suivent Présent ou Absent.
3. **Présent forcé** : quand le mode Absent est actif ; prend fin à minuit ou
   dès qu'une personne est de nouveau présente.
4. **Absent** : automatique, quand toutes les personnes sont absentes (lot 2).
5. **Présent** : par défaut.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from .textes import tr

MODE_AUTOMATIQUE = "automatique"
MODE_PRESENT_FORCE = "present_force"
MODE_INVITE = "invite"
MODE_ARRET = "arret"
MODES_DEMANDABLES = (MODE_AUTOMATIQUE, MODE_PRESENT_FORCE, MODE_INVITE, MODE_ARRET)

# Mode effectif de la maison (hors Invité, qui ne touche que certains chauffages).
EFFECTIF_ARRET = "arret"
EFFECTIF_ABSENT = "absent"
EFFECTIF_PRESENT = "present"


# Valeur par défaut de ``mettre_a_jour`` : présence non fournie, donc inchangée.
_INCHANGEE: Any = object()


class ArretVerrouille(Exception):
    """Sortie du mode Arrêt refusée : seule une personne identifiée peut le quitter."""


@dataclass
class EtatModes:
    """Photographie des modes à un instant donné."""

    effectif: str  # arret / absent / present
    present_force: bool
    invite_actif: bool
    invite_fin: datetime | None
    invite_chauffages: list[str] | None  # None = les chauffages marqués « invité »
    mode_demande: str  # automatique / present_force / invite / arret
    invite_consigne: float | None = None  # consigne imposée par le service activer_invite (lot 4)
    vacances: str | None = None  # raison « Vacances … » quand une période est en cours (0.12.0)


@dataclass
class GestionnaireModes:
    """État des modes demandés, avec leurs échéances. Sérialisable pour le redémarrage."""

    arret: bool = False
    present_force_jusqua: datetime | None = None
    invite_fin: datetime | None = None
    invite_chauffages: list[str] | None = None
    invite_consigne: float | None = None  # consigne y imposée pour ce mode Invité, sinon réglages
    # Présent forcé : se termine-t-il au retour d'une personne ? (False quand il
    # vient d'un interrupteur réglé ainsi : il dure alors jusqu'à minuit)
    present_force_fin_retour: bool = True
    # Interrupteur qui a demandé le Présent forcé (pour le remettre au repos à minuit)
    present_force_source: str | None = None
    # Présence globale : True = au moins une personne présente, False = tout le
    # monde absent, None = inconnue (traitée comme présente). Alimentée au lot 2.
    presence: bool | None = None
    _derniere_presence: bool | None = field(default=None, repr=False)

    # ----- Demandes -------------------------------------------------------------

    def demander(
        self,
        mode: str,
        maintenant: datetime,
        utilisateur_identifie: bool,
        duree_h: float | None = None,
        heure_fin: datetime | None = None,
        chauffages: list[str] | None = None,
        consigne: float | None = None,
        fin_au_retour: bool = True,
        source: str | None = None,
    ) -> None:
        """Applique une demande de mode venant du tableau de bord ou d'un service.

        ``fin_au_retour`` / ``source`` (Présent forcé) : fin au retour d'une
        personne ou seulement à minuit ; interrupteur à l'origine de la demande.

        ``consigne`` (mode Invité seulement) : consigne y imposée pour ce mode
        Invité ; sinon celle du chauffage ou des réglages.

        ``utilisateur_identifie`` doit être vrai pour quitter le mode Arrêt : un
        appel sans utilisateur (automatisation, interrupteur) est refusé.
        """
        if mode not in MODES_DEMANDABLES:
            raise ValueError(tr("Mode inconnu : {mode}", mode=mode))
        if self.arret and mode != MODE_ARRET and not utilisateur_identifie:
            raise ArretVerrouille(
                tr("Le mode Arrêt ne peut être quitté que par une action manuelle.")
            )

        if mode != MODE_PRESENT_FORCE and mode != MODE_INVITE:
            self.present_force_source = None
        if mode == MODE_ARRET:
            self.arret = True
            self.present_force_jusqua = None
            self.invite_fin = None
            self.invite_chauffages = None
        elif mode == MODE_AUTOMATIQUE:
            self.arret = False
            self.present_force_jusqua = None
            self.invite_fin = None
            self.invite_chauffages = None
        elif mode == MODE_PRESENT_FORCE:
            self.arret = False
            self.present_force_jusqua = fin_de_journee(maintenant)
            self.present_force_fin_retour = fin_au_retour
            self.present_force_source = source
        elif mode == MODE_INVITE:
            self.arret = False
            if heure_fin is not None:
                self.invite_fin = heure_fin
            else:
                self.invite_fin = maintenant + timedelta(hours=duree_h if duree_h else 4.0)
            self.invite_chauffages = list(chauffages) if chauffages else None
            self.invite_consigne = consigne

    def arreter_invite(self) -> None:
        """Met fin au mode Invité avant son échéance."""
        self.invite_fin = None
        self.invite_chauffages = None
        self.invite_consigne = None

    # ----- Évolution dans le temps ---------------------------------------------

    def mettre_a_jour(self, maintenant: datetime, presence: bool | None = _INCHANGEE) -> bool:
        """Fait expirer ce qui doit l'être ; renvoie True si quelque chose a changé.

        * Présent forcé : fin à minuit, ou dès qu'une personne redevient présente
          (sauf s'il vient d'un interrupteur réglé « jusqu'à minuit »).
        * Invité : fin à l'échéance.
        * Arrêt : jamais d'expiration automatique.
        """
        change = False
        if presence is not _INCHANGEE and presence != self.presence:
            self._derniere_presence = self.presence
            self.presence = presence
            change = True
        if self.present_force_jusqua is not None:
            retour = (
                self.present_force_fin_retour
                and self.presence is True
                and self._derniere_presence is False
            )
            if maintenant >= self.present_force_jusqua or retour:
                self.present_force_jusqua = None
                change = True
        if self.invite_fin is not None and maintenant >= self.invite_fin:
            self.arreter_invite()
            change = True
        self._derniere_presence = self.presence
        return change

    def etat(self, maintenant: datetime) -> EtatModes:
        """Mode effectif et détails à l'instant donné."""
        present_force = (
            self.present_force_jusqua is not None and maintenant < self.present_force_jusqua
        )
        invite_actif = self.invite_fin is not None and maintenant < self.invite_fin and not self.arret

        if self.arret:
            effectif = EFFECTIF_ARRET
        elif self.presence is False and not present_force:
            effectif = EFFECTIF_ABSENT
        else:
            effectif = EFFECTIF_PRESENT

        if self.arret:
            demande = MODE_ARRET
        elif invite_actif:
            demande = MODE_INVITE
        elif present_force:
            demande = MODE_PRESENT_FORCE
        else:
            demande = MODE_AUTOMATIQUE

        return EtatModes(
            effectif=effectif,
            present_force=present_force,
            invite_actif=invite_actif,
            invite_fin=self.invite_fin if invite_actif else None,
            invite_chauffages=self.invite_chauffages if invite_actif else None,
            mode_demande=demande,
            invite_consigne=self.invite_consigne if invite_actif else None,
        )

    # ----- Sauvegarde ------------------------------------------------------------

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON (dates au format ISO)."""
        def iso(valeur: datetime | None) -> str | None:
            """Date au format ISO, ou None."""
            return valeur.isoformat() if valeur else None

        return {
            "arret": self.arret,
            "present_force_jusqua": iso(self.present_force_jusqua),
            "invite_fin": iso(self.invite_fin),
            "invite_chauffages": self.invite_chauffages,
            "invite_consigne": self.invite_consigne,
            "present_force_fin_retour": self.present_force_fin_retour,
            "present_force_source": self.present_force_source,
        }

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any] | None) -> GestionnaireModes:
        """Reconstruit l'état des modes depuis le stockage JSON."""
        donnees = donnees or {}

        def date(valeur: str | None) -> datetime | None:
            """Date relue depuis le format ISO, ou None."""
            return datetime.fromisoformat(valeur) if valeur else None

        return cls(
            arret=bool(donnees.get("arret", False)),
            present_force_jusqua=date(donnees.get("present_force_jusqua")),
            invite_fin=date(donnees.get("invite_fin")),
            invite_chauffages=donnees.get("invite_chauffages"),
            invite_consigne=donnees.get("invite_consigne"),
            present_force_fin_retour=bool(donnees.get("present_force_fin_retour", True)),
            present_force_source=donnees.get("present_force_source"),
        )


def fin_de_journee(maintenant: datetime) -> datetime:
    """Minuit (00h00) à la fin du jour en cours."""
    return (maintenant + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
