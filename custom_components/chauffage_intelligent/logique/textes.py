"""Messages produits par l'intégration dans la langue de Home Assistant (0.21.0).

Raisons affichées sous chaque chauffage, journal, avertissements, erreurs : ces textes sont
fabriqués côté serveur, une fois pour tous les utilisateurs. Ils suivent donc la langue du
système Home Assistant (Paramètres → Système → Général), comme les notifications de HA ;
l'interface (panneau, carte) suit, elle, la langue de chaque utilisateur.

Le français est la langue source et le texte français sert de clé, comme dans le panneau :
``tr("Mode Absent ({saison})", saison=...)``. Les traductions sont lues dans les mêmes
catalogues ``frontend/langues/<code>.json`` que l'interface. ``n_()`` marque un texte traduit
plus tard (tables). Module pur : la langue est fixée par ``definir_langue`` au démarrage.
"""
from __future__ import annotations

from typing import Any

from .langues import LANGUES

_ETAT: dict[str, Any] = {"langue": "fr", "catalogue": {}}


class _Parametres(dict):
    """Laisse tel quel un paramètre {x} absent (jamais d'erreur dans un message)."""

    def __missing__(self, cle: str) -> str:
        return "{" + cle + "}"


def code_langue(langue_ha: str | None) -> str:
    """« en-GB » → « en » ; langue non proposée → anglais."""
    code = str(langue_ha or "fr").lower().replace("_", "-").split("-")[0]
    return code if code in LANGUES else "en"


def definir_langue(langue: str, catalogue: dict[str, str] | None) -> None:
    """Fixe la langue des messages et son catalogue (vide pour le français)."""
    _ETAT["langue"] = langue
    _ETAT["catalogue"] = dict(catalogue or {}) if langue != "fr" else {}


def langue() -> str:
    """Langue actuelle des messages (« fr », « en »…)."""
    return _ETAT["langue"]


def n_(texte: str) -> str:
    """Marque un texte à traduire sans le traduire tout de suite (tables de libellés)."""
    return texte


def tr(texte: str, **parametres: Any) -> str:
    """Traduction du texte français, avec ses paramètres {nom} remplacés."""
    modele = (_ETAT["catalogue"].get(texte) if _ETAT["langue"] != "fr" else None) or texte
    return modele.format_map(_Parametres(parametres)) if parametres else modele


def nombre(valeur: float, decimales: int = 1) -> str:
    """Nombre lisible : virgule décimale, sauf en anglais (« 19,5 » / « 19.5 »)."""
    texte = f"{valeur:.{decimales}f}"
    return texte if _ETAT["langue"] == "en" else texte.replace(".", ",")


def heure(minutes: int) -> str:
    """Heure lisible : « 06h30 » en français, « 06:30 » ailleurs."""
    separateur = "h" if _ETAT["langue"] == "fr" else ":"
    return f"{minutes // 60:02d}{separateur}{minutes % 60:02d}"
