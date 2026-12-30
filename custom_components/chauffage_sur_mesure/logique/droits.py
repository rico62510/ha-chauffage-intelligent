"""Droits des utilisateurs (0.19.0).

Chaque utilisateur Home Assistant reçoit un profil ; chaque profil ajoute des droits
à ceux du profil précédent :

* ``lecture``        : voir la carte du tableau de bord ;
* ``utilisateur``    : + changer le mode de la maison (Automatique, Présent forcé,
  Invité, Arrêt), forcer un chauffe-eau, voir les coûts ;
* ``superviseur``    : + ouvrir le panneau en lecture seule (analyse, énergie, journal) ;
* ``gestionnaire``   : + modifier les plannings, les saisons (programmes) et les modèles,
  c'est-à-dire les plages horaires et les consignes ;
* ``administrateur`` : tout, y compris les réglages et les droits.

Un administrateur de Home Assistant est toujours ``administrateur`` ici. Un appel sans
utilisateur (automatisation, script, intégration) n'est pas limité : les droits portent
sur les personnes, pas sur les automatismes. Les changements faits directement sur un
thermostat (appli du fabricant, thermostat mural) ne sont pas concernés.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .textes import n_

PROFILS: tuple[str, ...] = ("lecture", "utilisateur", "superviseur", "gestionnaire", "administrateur")
NOMS_PROFILS: dict[str, str] = {
    "lecture": n_("Lecture"),
    "utilisateur": n_("Utilisateur"),
    "superviseur": n_("Superviseur"),
    "gestionnaire": n_("Gestionnaire"),
    "administrateur": n_("Administrateur"),
}

# Droit -> premier profil qui le possède (les profils suivants l'ont aussi)
DROITS: dict[str, str] = {
    "carte": "lecture",
    "modes": "utilisateur",
    "couts": "utilisateur",
    "panneau": "superviseur",
    "plannings": "gestionnaire",
    "reglages": "administrateur",
}

# Parties de la configuration qu'un gestionnaire peut modifier (droit « plannings »)
PARTIES_PLANNINGS: tuple[str, ...] = ("plannings", "programmes", "modeles")

PROFIL_PAR_DEFAUT = "utilisateur"  # comportement d'avant la 0.19.0 pour la carte


def rang(profil: str) -> int:
    """Rang d'un profil (0 = lecture) ; un profil inconnu vaut « lecture »."""
    return PROFILS.index(profil) if profil in PROFILS else 0


def a_le_droit(profil: str, droit: str) -> bool:
    """Le profil possède-t-il ce droit ? Un droit inconnu n'est accordé qu'à l'administrateur."""
    return rang(profil) >= rang(DROITS.get(droit, "administrateur"))


def droits_du_profil(profil: str) -> dict[str, Any]:
    """Tous les droits d'un profil, pour le panneau et la carte."""
    return {"profil": profil, "nom": NOMS_PROFILS.get(profil, profil),
            **{droit: a_le_droit(profil, droit) for droit in DROITS}}


@dataclass
class ReglagesDroits:
    """Profil de chaque utilisateur Home Assistant (par identifiant d'utilisateur)."""

    defaut: str = PROFIL_PAR_DEFAUT  # profil d'un utilisateur non listé
    utilisateurs: dict[str, str] = field(default_factory=dict)

    def profil(self, user_id: str | None, est_admin: bool = False) -> str:
        """Profil d'un utilisateur ; administrateur HA ou appel sans utilisateur : administrateur."""
        if user_id is None or est_admin:
            return "administrateur"
        profil = self.utilisateurs.get(user_id, self.defaut)
        return profil if profil in PROFILS else self.defaut

    def peut(self, user_id: str | None, est_admin: bool, droit: str) -> bool:
        """L'utilisateur a-t-il ce droit ?"""
        return a_le_droit(self.profil(user_id, est_admin), droit)

    def panneau_pour_non_admins(self) -> bool:
        """Un utilisateur non administrateur peut-il ouvrir le panneau ?"""
        return a_le_droit(self.defaut, "panneau") or any(
            a_le_droit(p, "panneau") for p in self.utilisateurs.values()
        )

    def vers_dict(self) -> dict[str, Any]:
        """Dictionnaire pour le stockage JSON."""
        return {"defaut": self.defaut, "utilisateurs": dict(self.utilisateurs)}

    @classmethod
    def depuis_dict(cls, donnees: dict[str, Any] | None) -> ReglagesDroits:
        """Reconstruit les réglages ; les profils inconnus sont ignorés."""
        donnees = donnees or {}
        defaut = donnees.get("defaut", PROFIL_PAR_DEFAUT)
        if defaut not in PROFILS or defaut == "administrateur":
            defaut = PROFIL_PAR_DEFAUT
        return cls(
            defaut=defaut,
            utilisateurs={
                str(u): str(p) for u, p in (donnees.get("utilisateurs") or {}).items() if p in PROFILS
            },
        )


def fusionner_plannings(actuelle: dict[str, Any], proposee: dict[str, Any]) -> dict[str, Any]:
    """Configuration enregistrée par un gestionnaire : seules les parties « plannings »
    (plannings, programmes, modèles) sont reprises de ``proposee`` ; tout le reste vient de
    la configuration ``actuelle``. Les deux sont des dictionnaires de stockage."""
    resultat = dict(actuelle)
    for partie in PARTIES_PLANNINGS:
        if partie in proposee:
            resultat[partie] = proposee[partie]
    return resultat
